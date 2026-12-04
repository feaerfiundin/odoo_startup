"""Clone and update the git sources, away from anything production reads."""
import shutil
from pathlib import Path

from .system import Error, run


def parse_repos(text):
    """``URL branch`` per line; return [(name, url, branch)]."""
    repos, names = [], set()
    for number, raw in enumerate(text.splitlines(), 1):
        tokens = raw.split("#", 1)[0].split()
        if not tokens:
            continue
        if len(tokens) != 2:
            raise Error("repos line %d: expected 'URL branch'" % number)
        url, branch = tokens
        name = url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
        if name in names or name in ("", ".", ".."):
            raise Error("repos line %d: duplicate or invalid name %r" % (number, name))
        names.add(name)
        repos.append((name, url, branch))
    return repos


def fetch(repos, directory, log=print):
    """Bring every repository to the head of its branch. Any failure is fatal."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, url, branch in repos:
        path = directory / name
        if path.is_dir():
            origin = run(["git", "-C", path, "config", "remote.origin.url"], check=False)
            if origin.out.strip() != url:
                shutil.rmtree(path)
        if not path.is_dir():
            run(["git", "clone", "-q", "--depth", "1", "--branch", branch, "--", url, path])
        else:
            run(["git", "-C", path, "fetch", "-q", "--depth", "1", "origin", branch])
            run(["git", "-C", path, "reset", "-q", "--hard", "FETCH_HEAD"])
            run(["git", "-C", path, "clean", "-q", "-ffdx"])
        log("  %s %s" % (name, commit(path)[:10]))
    wanted = {name for name, _, _ in repos}
    for path in directory.iterdir():
        if path.is_dir() and path.name not in wanted:
            shutil.rmtree(path)


def commit(path):
    return run(["git", "-C", path, "rev-parse", "HEAD"]).out.strip()
