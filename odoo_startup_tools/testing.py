"""Try a release in a disposable environment without network access.

Two runs: all listed modules on an empty database, then (when production
exists) the update of a neutralized copy of the production database.
"""
import os
import time

from . import deploy, logs
from .config import read_json, write_json
from .release import load, verify
from .system import Error, run

TEST_CONF = """[options]
addons_path = /mnt/extra-addons
data_dir = /var/lib/odoo
running_env = test
"""

HEALTH = (
    "import urllib.request as u; "
    "u.urlopen('http://127.0.0.1:8069/web/login?db=%s', timeout=120).read()"
)


class Sandbox:
    """Private network (no way out), PostgreSQL and a filestore volume."""

    def __init__(self, config, info):
        self.config, self.info = config, info
        self.name = "os-test-%d" % os.getpid()
        self.db = self.name + "-db"
        self.volume = self.name + "-data"

    def __enter__(self):
        self.conf = self.config.releases / self.info["id"] / "test-odoo.conf"
        self.conf.write_text(TEST_CONF)
        self.conf.chmod(0o644)
        run(["docker", "network", "create", "--internal", self.name])
        run(["docker", "volume", "create", self.volume])
        run(["docker", "run", "-d", "--name", self.db, "--network", self.name,
             "--network-alias", "db", "-e", "POSTGRES_USER=odoo",
             "-e", "POSTGRES_PASSWORD=odoo", "-e", "POSTGRES_DB=postgres",
             self.config.postgres["image"]])
        deploy.wait(lambda: run(
            ["docker", "exec", self.db, "pg_isready", "-h", "127.0.0.1", "-U", "odoo"],
            check=False).returncode == 0, "test database")
        return self

    def __exit__(self, *exc):
        for args in (["rm", "-f", "-v", self.name + "-odoo", self.name + "-web", self.db],
                     ["volume", "rm", "-f", self.volume],
                     ["network", "rm", self.name]):
            run(["docker", *args], check=False)

    def psql(self, database, sql):
        return run(["docker", "exec", self.db, "psql", "-U", "odoo", "-d", database,
                    "-v", "ON_ERROR_STOP=1", "-tAc", sql]).out

    def odoo_args(self, container):
        addons = self.config.releases / self.info["id"] / "addons"
        return ["docker", "run", "--name", container, "--network", self.name,
                "-e", "HOST=db", "-e", "USER=odoo", "-e", "PASSWORD=odoo",
                "-v", "%s:/mnt/extra-addons:ro" % addons,
                "-v", "%s:/var/lib/odoo" % self.volume,
                "-v", "%s:/etc/odoo/odoo.conf:ro" % self.conf]

    def odoo(self, args, log_path):
        """Run an Odoo command to completion, appending to ``log_path``."""
        container = self.name + "-odoo"
        with log_path.open("ab") as out:
            done = run(self.odoo_args(container) + [self.info["image"], "odoo", *args],
                       check=False, stdout=out, timeout=self.config.test["timeout"])
        run(["docker", "rm", "-f", container], check=False)
        return done.returncode

    def serves(self, database):
        container = self.name + "-web"
        run(self.odoo_args(container) + [
            "-d", self.info["image"], "odoo", "-d", database,
            "--db-filter=^%s$" % database, "--load=" + self.info["load"]])
        try:
            deploy.wait(lambda: run(
                ["docker", "exec", container, "python3", "-c", HEALTH % database],
                check=False).returncode == 0, "test web server", seconds=300)
        finally:
            run(["docker", "rm", "-f", container], check=False)


def check_result(config, sandbox, database, code, log_path, expected):
    found = []
    if code:
        found.append("Odoo exited with code %s" % code)
    text = log_path.read_text(errors="replace")
    found += logs.problems(text, config.test["ignore_errors"])
    states = deploy.module_states(sandbox.psql(
        database, "SELECT name, state FROM ir_module_module"))
    found += deploy.state_problems(states, expected)
    return found


def clean_install(config, info, sandbox, log_path):
    args = ["-d", "clean", "-i", ",".join(info["listed"]), "--without-demo=all",
            "--load=" + info["load"], "--stop-after-init"]
    if config.test["tags"]:
        args += ["--test-enable", "--test-tags", config.test["tags"]]
    code = sandbox.odoo(args, log_path)
    found = check_result(config, sandbox, "clean", code, log_path, info["listed"])
    if not found:
        sandbox.serves("clean")
    return found


def upgrade(config, info, sandbox, log_path, work):
    """Update a neutralized copy of production with the release."""
    database = config.odoo["database"]
    dump = work / "upgrade.dump"
    try:
        deploy.dump_database(config, dump)
        sandbox.psql("postgres", 'CREATE DATABASE "%s"' % database)
        with dump.open("rb") as source:
            run(["docker", "exec", "-i", sandbox.db, "pg_restore", "-U", "odoo",
                 "--no-owner", "--exit-on-error", "-d", database], stdin=source)
    finally:
        dump.unlink(missing_ok=True)
    run(["docker", "run", "--rm", "-u", "0", "--entrypoint", "sh",
         "-v", "%s:/src:ro" % config.data, "-v", "%s:/dst" % sandbox.volume,
         info["image"], "-c", "cp -a /src/. /dst/"])

    before = deploy.module_states(sandbox.psql(
        database, "SELECT name, state FROM ir_module_module"))
    lost = deploy.unavailable(before, info)
    if lost:
        return ["installed in production but not in the release: " + ", ".join(lost)]

    if sandbox.odoo(["neutralize", "-d", database], log_path):
        return ["neutralization failed, see %s" % log_path]
    code = sandbox.odoo(["-d", database, "-u", "all", "--load=" + info["load"],
                         "--stop-after-init"], log_path)
    installed = [n for n, s in before.items() if s in ("installed", "to upgrade")]
    found = check_result(config, sandbox, database, code, log_path, installed)
    if not found:
        sandbox.serves(database)
    return found


def test(config, release_id, log=print):
    info = load(config, release_id)
    verify(config, info)
    directory = config.releases / release_id
    current = read_json(config.current_file)
    result = {
        "ok": False,
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "content_hash": info["content_hash"],
        "image_id": info["image_id"],
        "against": current["id"] if current else None,
        "problems": [],
    }
    write_json(directory / "test.json", result)
    steps = [("clean", clean_install)]
    if current:
        steps.append(("upgrade", lambda *a: upgrade(*a, directory)))
    for name, step in steps:
        log("test: %s" % name)
        log_path = directory / ("test-%s.log" % name)
        log_path.write_bytes(b"")
        try:
            with Sandbox(config, info) as sandbox:
                found = step(config, info, sandbox, log_path)
        except Error as exc:
            found = [str(exc)]
        result["problems"] += ["%s: %s" % (name, p) for p in found]
        write_json(directory / "test.json", result)
    result["ok"] = not result["problems"]
    write_json(directory / "test.json", result)
    return result
