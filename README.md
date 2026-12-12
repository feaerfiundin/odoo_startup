> **Archiviato.** Questo progetto ora è in [feaerfiundin/odoo-modules](https://github.com/feaerfiundin/odoo-modules) (modulo startup_setup, strumenti in tools/odoo_startup). Questo repository non è più aggiornato.

# odoo_startup

Safe publishing of a set of Odoo 18.0 addons, and their guided setup (`startup_setup`).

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

## Guided setup: the `startup_setup` module

An Odoo module that installs the modules of a list **one at a time** and helps
configure each of them, Odoo's own modules included.

1. Make the addons of the list available to Odoo (for example with this
   repository's releases or with docker_odoo_openmes), put `startup_setup` in
   the addons path and install it.
2. *Startup Setup > Configuration > Import a module list*: upload
   `modules.txt`. Areas come from `## area: key | Title` lines or from a comment
   between two rule lines (`# ====`). Nothing is installed yet: the plan lists
   every module and every dependency in install order (dependencies first),
   marking those not found or blocked by a missing dependency.
3. *Install the next module* installs only the next module (its dependencies
   are already installed), then the interface reloads on that module's page.
   If the install fails, Odoo rolls it back and the error is kept on the step.
   To install several modules together, in one operation:
   - *Install the next modules* installs the next *Modules per batch* (10 by
     default) of the plan;
   - in the list of steps (*To install*), select any modules and press
     *Install*: their missing dependencies are installed with them.

   If one module of a batch fails, Odoo rolls back the whole batch and the
   error is kept on every selected step. In production keep batches small:
   the whole batch must finish within the worker time limit (`limit_time_real`).
4. The page of a module shows what to configure:
   - **Guide**: hand-written tasks (data/guides_*.xml, in Italian) for the key
     modules: company and fiscal data, accounting, Italian localization (e-invoicing,
     VAT registers, RiBa, delivery notes), warehouse, sales, purchases,
     manufacturing, quality, management system, maintenance, commissions,
     queue_job, OpenMES connector. Each task opens its menu or settings and has
     a done flag;
   - **Settings**: the options the module adds to the Settings, with a button
     that opens the right section;
   - **Menus**: the menu entries it adds;
   - description and notes.

   *Mark as configured* closes the step. Modules with nothing to configure are
   done as soon as they are installed.

Guides are records (*Configuration > Guides*): add or edit them there, or in
the data files to keep them under version control (an upgrade of the module
resets the shipped ones). *Refresh guides* adds new guides to an existing plan.

Only the Settings group (`base.group_system`) sees the module.

## Not covered yet

- Updates of PostgreSQL major versions and of applications other than Odoo.

## Tests

    python3 -m unittest discover -s tests -t .

## License

AGPL-3.0-or-later.
