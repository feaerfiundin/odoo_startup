"""Safe publishing of Odoo addons.

    python3 -m odoo_startup_tools --root DIR <command>
"""
import argparse
import subprocess
import sys

from . import deploy, release, testing
from .config import Config, read_json
from .sources import fetch, parse_repos
from .system import Error, locked


def do_fetch(config):
    fetch(parse_repos(config.repos_file.read_text(encoding="utf-8")), config.sources)


def do_build(config):
    release_id, new = release.build(config)
    print("release %s %s" % (release_id, "built" if new else "already up to date"))
    return release_id


def do_test(config, release_id):
    result = testing.test(config, release_id)
    for problem in result["problems"][:40]:
        print("  " + problem)
    print("release %s: %s" % (release_id, "PASSED" if result["ok"] else "FAILED"))
    return result["ok"]


def notify(config, message):
    command = config.test["notify_command"]
    if command:
        subprocess.run(command, shell=True, input=message.encode(), check=False)


def do_check(config):
    """Unattended: fetch, build, test and report. Never promotes."""
    try:
        do_fetch(config)
        release_id = do_build(config)
        current = read_json(config.current_file)
        if current and current["id"] == release_id:
            return True
        previous = read_json(config.releases / release_id / "test.json")
        if previous and previous["against"] == (current["id"] if current else None):
            return previous["ok"]
        ok = do_test(config, release_id)
    except Error as exc:
        notify(config, "Odoo update check failed: %s\n" % exc)
        raise
    notify(config, "Odoo release %s: %s\n" % (
        release_id, "passed, ready to promote" if ok else "FAILED, not promotable"))
    return ok


def status(config):
    current = read_json(config.current_file)
    print("production: %s" % (current["id"] if current else "-"))
    for release_id in release.list_releases(config):
        result = read_json(config.releases / release_id / "test.json")
        state = "not tested" if not result else "passed" if result["ok"] else "FAILED"
        print("  %s  %s" % (release_id, state))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="odoo_startup_tools",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="working directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "fetch", "build", "check", "status"):
        commands.add_parser(name)
    commands.add_parser("test").add_argument("release", nargs="?")
    promote = commands.add_parser("promote")
    promote.add_argument("release")
    promote.add_argument("--yes", action="store_true")
    commands.add_parser("rollback").add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            print("created: %s" % ", ".join(deploy.init(args.root)))
            return 0
        config = Config(args.root)
        if args.command == "status":
            status(config)
            return 0
        with locked(config.root / ".lock"):
            if args.command == "fetch":
                do_fetch(config)
            elif args.command == "build":
                do_build(config)
            elif args.command == "check":
                return 0 if do_check(config) else 1
            elif args.command == "test":
                releases = release.list_releases(config)
                if not args.release and not releases:
                    raise Error("no release to test")
                return 0 if do_test(config, args.release or releases[-1]) else 1
            elif args.command == "promote":
                confirm(args.yes, "Put release %s in production?" % args.release)
                saved = deploy.promote(config, args.release)
                print("release %s in production; backup: %s" % (args.release, saved or "-"))
            else:
                saved = deploy.latest_backup(config)
                confirm(args.yes, "Restore %s? Data entered after it will no longer be "
                                  "in the live database." % saved.name)
                deploy.restore(config, saved)
                print("restored %s" % saved)
    except Error as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    return 0


def confirm(yes, question):
    if yes:
        return
    if not sys.stdin.isatty() or input(question + " [type yes] ").strip() != "yes":
        raise Error("not confirmed")


if __name__ == "__main__":
    sys.exit(main())
