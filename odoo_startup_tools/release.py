"""Build a release: real copies of the addons plus a pinned Odoo image."""
import hashlib
import shutil
import time
from pathlib import Path

from .config import read_json, write_json
from .modfile import parse
from .resolver import index, read_manifest, resolve
from .sources import commit, parse_repos
from .system import Error, run

# import names used in manifests whose pip name differs
PIP_NAMES = {
    "Crypto": "pycryptodome",
    "OpenSSL": "pyOpenSSL",
    "dateutil": "python-dateutil",
    "ldap": "python-ldap",
    "stdnum": "python-stdnum",
    "yaml": "PyYAML",
}

DOCKERFILE = """FROM {base}
USER root
COPY requirements.txt /tmp/release-requirements.txt
RUN if [ -s /tmp/release-requirements.txt ]; then \\
    python3 -m pip install --no-cache-dir --break-system-packages \\
        -r /tmp/release-requirements.txt; fi
USER odoo
"""

CORE_SCRIPT = (
    "import os, odoo.addons as a\n"
    "for p in a.__path__:\n"
    "    for d in os.listdir(p):\n"
    "        if os.path.isfile(os.path.join(p, d, '__manifest__.py')): print(d)\n"
)


def tree_hash(directory):
    """Hash of names and contents of a directory; symlinks are refused."""
    digest = hashlib.sha256()
    directory = Path(directory)
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise Error("symlink not allowed in addons: %s" % path)
        if "__pycache__" in path.parts or not path.is_file():
            continue
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def copy_addons(sources, destination):
    """Copy module directories; links are followed only inside their repository."""
    destination.mkdir(parents=True)
    for name, source in sources.items():
        root = source.parent.resolve()
        for path in source.rglob("*"):
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                raise Error("%s: link pointing outside its repository: %s" % (name, path))
        shutil.copytree(
            source,
            destination / name,
            symlinks=False,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
        )
    run(["chmod", "-R", "a+rX", destination])


def list_releases(config):
    if not config.releases.is_dir():
        return []
    return sorted(p.parent.name for p in config.releases.glob("*/release.json"))


def load(config, release_id):
    info = read_json(config.releases / release_id / "release.json")
    if info is None:
        raise Error("unknown release: %s" % release_id)
    return info


def verify(config, info):
    """The release on disk and its image are still the ones that were built."""
    addons = config.releases / info["id"] / "addons"
    if tree_hash(addons) != info["content_hash"]:
        raise Error("release %s: addons changed after the build" % info["id"])
    found = run(["docker", "image", "inspect", "-f", "{{.Id}}", info["image"]], check=False)
    if found.out.strip() != info["image_id"]:
        raise Error("release %s: image %s is missing or changed" % (info["id"], info["image"]))


def base_digest(image):
    run(["docker", "pull", "-q", image])
    out = run(["docker", "image", "inspect", "-f", "{{index .RepoDigests 0}}", image]).out
    return out.strip()


def build(config, log=print):
    """Return (release id, True when new)."""
    wanted = parse(config.modules_file.read_text(encoding="utf-8"))
    if wanted.errors:
        raise Error("invalid lines in modules.txt: %s" % wanted.errors)
    base = base_digest(config.odoo["base_image"])
    core = set(
        run(["docker", "run", "--rm", "--entrypoint", "python3", base, "-c", CORE_SCRIPT]).out.split()
    )
    hints = {name: hint for name, (_, hint) in wanted.modules.items()}
    result = resolve(wanted.modules, index(config.sources), core, hints)
    problems = ["missing: %s (needed by %s)" % (n, ", ".join(sorted(p)))
                for n, p in sorted(result.missing.items())]
    problems += ["not installable: %s" % n for n in sorted(result.not_installable)]
    problems += ["cycle: %s" % " -> ".join(c) for c in result.cycles]
    problems += ["in more than one repository: %s" % n for n in sorted(result.ambiguous)]
    if problems:
        raise Error("release refused:\n  " + "\n  ".join(problems))

    release_id = time.strftime("%Y%m%d-%H%M%S")
    directory = config.releases / release_id
    try:
        copy_addons(result.sources, directory / "addons")
        content = tree_hash(directory / "addons")
        listed = list(wanted.modules)
        previous = list_releases(config)
        previous = [r for r in previous if r != release_id]
        if previous:
            last = load(config, previous[-1])
            if (last["content_hash"], last["base"], last["listed"]) == (content, base, listed):
                shutil.rmtree(directory)
                return last["id"], False

        requirements = sorted({PIP_NAMES.get(p, p) for p in result.python})
        (directory / "requirements.txt").write_text("".join(r + "\n" for r in requirements))
        (directory / "Dockerfile").write_text(DOCKERFILE.format(base=base))
        image = "%s:%s" % (config.odoo["image_name"], release_id)
        log("building image %s" % image)
        with (directory / "build.log").open("wb") as out:
            done = run(["docker", "build", "-t", image, directory], check=False, stdout=out)
        if done.returncode:
            kept = config.releases / "build-failed.log"
            shutil.copy(directory / "build.log", kept)
            raise Error("image build failed, see %s" % kept)

        urls = {name: url for name, url, _ in parse_repos(config.repos_file.read_text())}
        modules = {}
        for name, path in result.sources.items():
            manifest = read_manifest(path)
            modules[name] = {"repo": path.parent.name, "version": manifest.get("version", "")}
        used = sorted({m["repo"] for m in modules.values()})
        write_json(
            directory / "release.json",
            {
                "id": release_id,
                "base": base,
                "image": image,
                "image_id": run(["docker", "image", "inspect", "-f", "{{.Id}}", image]).out.strip(),
                "content_hash": content,
                "listed": listed,
                "order": result.order,
                "areas": {n: a for n, (a, _) in wanted.modules.items()},
                "core": sorted(core),
                "core_needed": sorted(result.core),
                "modules": modules,
                "repos": {r: {"url": urls.get(r), "commit": commit(config.sources / r)} for r in used},
                "load": "base,web" + (",queue_job" if "queue_job" in modules else ""),
            },
        )
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return release_id, True
