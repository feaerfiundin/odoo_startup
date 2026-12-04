# odoo_startup

Safe publishing of a set of Odoo 18.0 addons, and (planned) their guided setup.

Production never reads the git sources. It loads a **copy** (no symlinks) of a
release that was built, tested and then promoted by hand.

## Requirements

Debian (or any Linux) with Python 3.11+, git, Docker and Docker Compose; a user
allowed to run Docker. Only the Python standard library is used.

## First setup

    python3 -m odoo_startup_tools --root /srv/odoo_startup init

Then in that directory:

- `modules.txt`: the addons to publish, grouped by area (see `examples/`);
- `repos.txt`: their repositories, one `URL branch` per line;
- `config.toml`: database name, port, test options;
- `odoo.conf`, `compose.yml`: production configuration, edit as needed;
- `secrets.env`: generated database password. Keep it private.

## Daily use

All commands take `--root DIR`.

| Command | What it does |
|---|---|
| `fetch` | Updates the git sources |
| `build` | Copies the addons and their dependencies into a new release and builds its image |
| `test [release]` | Tries the release without network access |
| `check` | `fetch`, `build` and `test` when something changed; never promotes |
| `status` | Releases, test results and what is in production |
| `promote <release>` | Puts a tested release in production (asks for confirmation) |
| `rollback` | Restores the latest backup (asks for confirmation) |

### A release

Pins the commit of every repository, the digest of the Odoo base image, the
Python libraries (in its own image) and a hash of the copied files. It is
refused when a module is missing, not installable, in two repositories, or part
of a dependency cycle.

### The test

Runs in a private Docker network with no way out, so no mail, e-invoice or
external call can leave.

1. Installs **all listed addons** on an empty database.
2. When production exists, **updates a neutralized copy** of its database and
   filestore (`-u all`).

It fails on any `ERROR` or `CRITICAL` log line, on modules not left in a clean
state, on addons installed in production but absent from the release, or when
the web server does not answer. Known harmless errors can be listed in
`ignore_errors`.

A passing test lowers the risk, it does not remove it: it cannot find mistakes
that only show up while people work. This is why promotion keeps a backup.

### Promotion and rollback

`promote` is refused unless the last test passed for exactly these files and
against what is in production now. It stops Odoo, backs up database and
filestore, copies the addons, updates the database and checks the web server.
If a step fails it restores the previous state.

`rollback` restores code, image, database and filestore together: **data entered
after the backup is no longer in the live database**. The replaced database is
kept as `<name>_replaced_<date>` until you drop it.

Releases, images and backups are not pruned: watch the disk space. Copy the
backups to another machine; they live on the same disk as production.

## Automatic update tests

    # /etc/cron.d/odoo-startup
    0 3 * * 0 USER cd /opt/odoo_startup && python3 -m odoo_startup_tools --root /srv/odoo_startup check

Set `notify_command` in `config.toml` to be told the outcome.

## Checking a list only

    python3 -m odoo_startup_tools.check modules.txt \
        --repos /path/to/repos --core core_modules.txt

## Not covered yet

- The `startup_setup` Odoo module (guided installation and configuration).
- Updates of PostgreSQL major versions and of applications other than Odoo.

## Tests

    python3 -m unittest

## License

AGPL-3.0-or-later.
