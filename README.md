# odoo_startup

Bootstrap and safe publishing of a set of Odoo 18.0 addons.

**Status: early work.** Only the module list checker exists.

## Module list

One module per line, grouped by area (see `examples/modules.txt`):

    ## area: mrp | Manufacturing
    mrp_tag

## Check a list

    python3 -m odoo_startup_tools.check modules.txt \
        --repos /path/to/repos_git --apps /path/to/repos_apps --core core_modules.txt

`core_modules.txt` holds the names of the modules shipped with Odoo, one per
line. The exit code is 1 when something would block a release: invalid lines,
missing or non installable modules, dependency cycles.

## Planned

1. Releases: copy (no symlinks) of the listed addons, with the commit of each source.
2. Tests of Odoo and addon updates on a neutralized copy of the production database.
3. Manual promotion and rollback (code, database and filestore together).
4. `startup_setup` Odoo module: guided installation and configuration by area.

## Tests

    python3 -m unittest

## License

AGPL-3.0-or-later.
