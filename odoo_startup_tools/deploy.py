"""Production: manual promotion of a tested release, and the way back."""
import secrets
import shutil
import time
from pathlib import Path

from . import logs
from .config import read_json, write_json
from .release import load, tree_hash, verify
from .system import Error, run

TEMPLATES = Path(__file__).parent / "templates"


def wait(ready, what, seconds=180):
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            raise Error("timeout waiting for %s" % what)
        time.sleep(3)


# -- pure checks -----------------------------------------------------------

def module_states(output):
    """Parse ``name|state`` lines from psql."""
    return dict(line.split("|", 1) for line in output.split() if "|" in line)


def state_problems(states, expected):
    found = ["module %s left in state '%s'" % (n, s)
             for n, s in sorted(states.items()) if s.startswith("to ")]
    found += ["module %s is not installed" % n
              for n in sorted(expected) if states.get(n) != "installed"]
    return found


def unavailable(states, info):
    """Installed modules that the release (and Odoo itself) cannot provide."""
    available = set(info["modules"]) | set(info["core"])
    return sorted(n for n, s in states.items()
                  if s in ("installed", "to upgrade") and n not in available)


def gate(info, result, current):
    """Why a release must not be promoted, or None."""
    if not result:
        return "the release has not been tested"
    if not result["ok"]:
        return "the last test failed"
    if (result["content_hash"], result["image_id"]) != (info["content_hash"], info["image_id"]):
        return "the test refers to different files or image"
    if result["against"] != (current["id"] if current else None):
        return "production changed since the test: test again"
    if current and current["id"] == info["id"]:
        return "this release is already in production"
    return None


# -- production ------------------------------------------------------------

def compose(config, *args):
    return ["docker", "compose", "-p", config.production["compose_project"],
            "--project-directory", config.root, "-f", config.root / "compose.yml",
            "--env-file", config.root / "secrets.env",
            "--env-file", config.root / "compose.env", *args]


def write_env(config, info):
    (config.root / "compose.env").write_text(
        "ODOO_IMAGE=%s\nODOO_LOAD=%s\nPOSTGRES_IMAGE=%s\nHTTP_PORT=%d\nODOO_DB=%s\n"
        % (info["image"], info["load"], config.postgres["image"],
           config.production["http_port"], config.odoo["database"]))


def start_database(config):
    run(compose(config, "up", "-d", "db"))
    wait(lambda: run(compose(config, "exec", "-T", "db", "pg_isready", "-h", "127.0.0.1",
                             "-U", "odoo"), check=False).returncode == 0, "database")


def psql(config, sql, database="postgres"):
    return run(compose(config, "exec", "-T", "db", "psql", "-U", "odoo", "-d", database,
                       "-v", "ON_ERROR_STOP=1", "-tAc", sql)).out


def database_exists(config, name):
    return bool(psql(config, "SELECT 1 FROM pg_database WHERE datname='%s'" % name).strip())


def dump_database(config, path):
    start_database(config)
    path.touch(mode=0o600)
    with path.open("wb") as out:
        done = run(compose(config, "exec", "-T", "db", "sh", "-c",
                           'pg_dump -U odoo -Fc "%s" 2>/tmp/dump.err' % config.odoo["database"]),
                   check=False, stdout=out)
    if done.returncode:
        raise Error("pg_dump failed")


def helper(config, image, script, *volumes):
    """Run a shell script as root, to handle files owned by the Odoo user."""
    args = ["docker", "run", "--rm", "-u", "0", "--entrypoint", "sh"]
    for volume in volumes:
        args += ["-v", volume]
    run(args + [image, "-ec", script])


def install_addons(config, info):
    """Copy the release into the folder Odoo loads (no links)."""
    source = config.releases / info["id"] / "addons"
    new, old = config.production_dir / "addons.new", config.production_dir / "addons.old"
    for path in (new, old):
        shutil.rmtree(path, ignore_errors=True)
    shutil.copytree(source, new)
    run(["chmod", "-R", "a+rX", new])
    if tree_hash(new) != info["content_hash"]:
        raise Error("copy of the addons does not match the release")
    if config.addons.exists():
        config.addons.rename(old)
    new.rename(config.addons)
    shutil.rmtree(old, ignore_errors=True)


def backup(config, info):
    """Database and filestore, taken with Odoo stopped."""
    directory = config.backups / time.strftime("%Y%m%d-%H%M%S")
    directory.mkdir(parents=True, mode=0o700)
    dump_database(config, directory / "db.dump")
    helper(config, info["image"], "tar -C /src -cf /dst/data.tar . && chmod 644 /dst/data.tar",
           "%s:/src:ro" % config.data, "%s:/dst" % directory)
    write_json(directory / "backup.json",
               {"release": info["id"], "database": config.odoo["database"]})
    return directory


def restore(config, directory):
    """Bring database, filestore, addons and image back to a backup."""
    meta = read_json(directory / "backup.json")
    if not meta:
        raise Error("%s is not a complete backup" % directory)
    info = load(config, meta["release"])
    verify(config, info)
    database, stamp = meta["database"], time.strftime("%Y%m%d%H%M%S")
    run(compose(config, "stop", "odoo"), check=False)
    start_database(config)
    # restore beside the live database, swap only when it succeeded
    staging = "%s_restore_%s" % (database, stamp)
    psql(config, 'CREATE DATABASE "%s"' % staging)
    with (directory / "db.dump").open("rb") as source:
        run(compose(config, "exec", "-T", "db", "pg_restore", "-U", "odoo", "--no-owner",
                    "--exit-on-error", "-d", staging), stdin=source)
    if database_exists(config, database):
        psql(config, 'ALTER DATABASE "%s" RENAME TO "%s_replaced_%s"' % (database, database, stamp))
    psql(config, 'ALTER DATABASE "%s" RENAME TO "%s"' % (staging, database))
    helper(config, info["image"], "find /dst -mindepth 1 -delete && tar -C /dst -xf /src/data.tar",
           "%s:/src:ro" % directory, "%s:/dst" % config.data)
    install_addons(config, info)
    write_env(config, info)
    write_json(config.current_file, {"id": info["id"]})
    start_odoo(config)


def start_odoo(config):
    run(compose(config, "up", "-d", "--force-recreate", "odoo"))
    health = ("import urllib.request as u; u.urlopen("
              "'http://127.0.0.1:8069/web/login', timeout=120).read()")
    wait(lambda: run(compose(config, "exec", "-T", "odoo", "python3", "-c", health),
                     check=False).returncode == 0, "Odoo web server", seconds=300)


def update_database(config, info, exists, log_path):
    database = config.odoo["database"]
    action = ["-u", "all"] if exists else ["-i", "base", "--without-demo=all"]
    with log_path.open("wb") as out:
        done = run(compose(config, "run", "--rm", "--no-deps", "-T", "odoo", "odoo",
                           "-d", database, *action, "--load=" + info["load"],
                           "--stop-after-init"),
                   check=False, stdout=out)
    found = ["Odoo exited with code %s" % done.returncode] if done.returncode else []
    found += logs.problems(log_path.read_text(errors="replace"), config.test["ignore_errors"])
    states = module_states(psql(config, "SELECT name, state FROM ir_module_module", database))
    found += state_problems(states, ["base"])
    if found:
        raise Error("update failed (%s):\n  %s" % (log_path, "\n  ".join(found[:20])))


def promote(config, release_id, log=print):
    info = load(config, release_id)
    verify(config, info)
    current = read_json(config.current_file)
    reason = gate(info, read_json(config.releases / release_id / "test.json"), current)
    if reason:
        raise Error("promotion refused: " + reason)

    database = config.odoo["database"]
    config.data.mkdir(parents=True, exist_ok=True)
    previous = load(config, current["id"]) if current else None
    write_env(config, previous or info)
    start_database(config)
    exists = database_exists(config, database)
    if exists and not previous:
        raise Error("database %s exists but no release is recorded: refusing" % database)
    saved = None
    run(compose(config, "stop", "odoo"), check=False)
    try:
        if previous:
            log("backup")
            saved = backup(config, previous)
        install_addons(config, info)
        write_env(config, info)
        helper(config, info["image"], "chown -R odoo:odoo /dst", "%s:/dst" % config.data)
        log("updating the database")
        update_database(config, info, exists, config.releases / release_id / "promote.log")
        write_json(config.current_file, {"id": release_id})
        start_odoo(config)
    except BaseException:
        log("promotion failed: restoring")
        if saved:
            restore(config, saved)
        elif previous:
            write_env(config, previous)
            start_odoo(config)
        else:
            run(compose(config, "stop", "odoo"), check=False)
            if not exists and database_exists(config, database):
                psql(config, 'DROP DATABASE "%s" WITH (FORCE)' % database)
            config.current_file.unlink(missing_ok=True)
        raise
    return saved


def latest_backup(config):
    found = sorted(config.backups.glob("*/backup.json")) if config.backups.is_dir() else []
    if not found:
        raise Error("no backup available")
    return found[-1].parent


# -- first setup -----------------------------------------------------------

def init(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o750)
    created = []
    for name in ("config.toml", "compose.yml", "odoo.conf"):
        target = root / name
        if not target.exists():
            text = (TEMPLATES / name).read_text()
            target.write_text(text.replace("@ADMIN_PASSWD@", secrets.token_urlsafe(24)))
            target.chmod(0o644)
            created.append(name)
    env = root / "secrets.env"
    if not env.exists():
        env.touch(mode=0o600)
        env.write_text("POSTGRES_PASSWORD=%s\n" % secrets.token_urlsafe(24))
        created.append(env.name)
    for name in ("production/data", "releases", "sources", "backups"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return created
