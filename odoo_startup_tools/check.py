"""Check a module list file against the addon sources.

    python3 -m odoo_startup_tools.check modules.txt --repos DIR --core core.txt

Exit code 1 when something would block a release.
"""
import argparse
import sys
from pathlib import Path

from .modfile import parse
from .resolver import index, resolve


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("list", type=Path)
    parser.add_argument("--repos", required=True, type=Path)
    parser.add_argument("--apps", type=Path)
    parser.add_argument("--core", required=True, type=Path)
    args = parser.parse_args(argv)

    wanted = parse(args.list.read_text(encoding="utf-8"))
    available = index(args.repos, args.apps)
    core = set(args.core.read_text(encoding="utf-8").split())
    hints = {name: hint for name, (_, hint) in wanted.modules.items()}
    result = resolve(wanted.modules, available, core, hints)

    print("areas: %d, modules listed: %d" % (len(wanted.areas), len(wanted.modules)))
    for number, line in wanted.errors:
        print("INVALID line %d: %s" % (number, line))
    for name, number in wanted.duplicates:
        print("duplicate line %d: %s" % (number, name))
    for name, parents in sorted(result.missing.items()):
        print("MISSING %s (needed by %s)" % (name, ", ".join(sorted(parents))))
    for name in sorted(result.not_installable):
        print("NOT INSTALLABLE %s" % name)
    for name, paths in sorted(result.ambiguous.items()):
        print("AMBIGUOUS %s: %s" % (name, ", ".join(p.parent.name for p in paths)))
    for cycle in result.cycles:
        print("CYCLE %s" % " -> ".join(cycle))
    extra = sorted(set(result.order) - set(wanted.modules))
    print("added as dependencies: %s" % (", ".join(extra) or "-"))
    print("Odoo modules required: %s" % ", ".join(sorted(result.core)))
    print("python libraries: %s" % (", ".join(sorted(result.python)) or "-"))
    print("system programs: %s" % (", ".join(sorted(result.binaries)) or "-"))
    print("repositories used: %s" % ", ".join(sorted({p.parent.name for p in result.sources.values()})))
    blocking = wanted.errors or result.missing or result.not_installable or result.cycles
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
