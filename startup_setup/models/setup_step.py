import logging
import os

from lxml import etree

import odoo
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.modules.module import get_module_path

from .setup_plan import FOCUS_PARAM

_logger = logging.getLogger(__name__)

ODOO_DIR = os.path.dirname(odoo.__file__) + os.sep
INSTALLED = ("installed", "to upgrade")
STATES = [
    ("missing", "Not available"),
    ("blocked", "Blocked"),
    ("pending", "To install"),
    ("configure", "To configure"),
    ("done", "Done"),
]


def is_core_module(name):
    """True when the module ships with Odoo itself (not in an extra addons path)."""
    path = get_module_path(name, display_warning=False)
    return bool(path) and os.path.realpath(path).startswith(ODOO_DIR)


def record_error(dbname, step_ids, message):
    """Save an install error on steps with a new cursor: the request's one is rolled back."""
    with odoo.sql_db.db_connect(dbname).cursor() as cr:
        cr.execute("UPDATE startup_setup_step SET last_error = %s WHERE id = ANY(%s)", (message, list(step_ids)))


class StartupSetupStep(models.Model):
    """One module of a plan: listed in the file or needed by a listed module."""

    _name = "startup.setup.step"
    _description = "Module setup step"
    _order = "plan_id, sequence, id"
    _rec_name = "module_name"

    plan_id = fields.Many2one("startup.setup.plan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(help="Install order: dependencies come first.")
    module_name = fields.Char("Technical name", required=True, readonly=True)
    module_id = fields.Many2one("ir.module.module", "Module record", readonly=True, ondelete="set null")
    shortdesc = fields.Char("Module", related="module_id.shortdesc")
    summary = fields.Char(related="module_id.summary")
    author = fields.Char(related="module_id.author")
    website = fields.Char(related="module_id.website")
    description_html = fields.Html(related="module_id.description_html")
    module_state = fields.Selection(related="module_id.state", string="Module state")
    area = fields.Char(readonly=True)
    origin = fields.Selection(
        [("listed", "In the list"), ("dependency", "Dependency")], required=True, readonly=True
    )
    required_by = fields.Char(readonly=True, help="Modules of the list that need this one.")
    is_core = fields.Boolean("Odoo module", readonly=True, help="Ships with Odoo (not OCA or third party).")
    state = fields.Selection(STATES, compute="_compute_state", search="_search_state")
    problem = fields.Char(compute="_compute_state")
    configured = fields.Boolean(readonly=True)
    configured_date = fields.Datetime(readonly=True)
    installed_date = fields.Datetime(readonly=True)
    last_error = fields.Text(readonly=True)
    notes = fields.Text()
    check_ids = fields.One2many("startup.setup.check", "step_id", string="Guide")
    checks_todo = fields.Integer(compute="_compute_config_items")
    settings_field_ids = fields.Many2many("ir.model.fields", compute="_compute_config_items", string="Settings")
    settings_app = fields.Char(compute="_compute_config_items")
    menu_ids = fields.Many2many("ir.ui.menu", compute="_compute_config_items", string="Menus")
    has_config = fields.Boolean(compute="_compute_config_items")

    # ── State ────────────────────────────────────────────────────────────────

    def _problem(self, module, cache, path=()):
        """Why ``module`` cannot be installed, or "" (recursive on dependencies)."""
        if module.id in cache:
            return cache[module.id]
        if module.state in INSTALLED:
            cache[module.id] = ""
            return ""
        if module.state == "uninstallable":
            cache[module.id] = _("%s is not installable", module.name)
            return cache[module.id]
        if module.id in path:
            return _("dependency cycle through %s", module.name)
        problem = ""
        for dep in module.dependencies_id:
            if not dep.depend_id:
                problem = _("%(dep)s, needed by %(mod)s, is not available", dep=dep.name, mod=module.name)
            else:
                problem = self._problem(dep.depend_id, cache, path + (module.id,))
            if problem:
                break
        cache[module.id] = problem
        return problem

    @api.depends("module_id.state", "configured", "check_ids.done")
    def _compute_state(self):
        cache = {}
        for step in self:
            module = step.module_id
            step.problem = ""
            if not module or module.state == "uninstallable":
                step.state = "missing"
                step.problem = _("Module not found in the addons path, or not installable for this version.")
            elif module.state in INSTALLED:
                step.state = "done" if step.configured or not step.has_config else "configure"
            else:
                step.problem = self._problem(module, cache)
                step.state = "blocked" if step.problem else "pending"

    def _search_state(self, operator, value):
        if operator not in ("=", "!=", "in", "not in"):
            raise UserError(_("Unsupported search on the state of a setup step."))
        values = {value} if isinstance(value, str) else set(value)
        ids = self.search([]).filtered(lambda s: s.state in values).ids
        return [("id", "in" if operator in ("=", "in") else "not in", ids)]

    # ── What to configure ────────────────────────────────────────────────────

    def _owned_records(self, model):
        """Records of ``model`` created by this step's module (through its XML IDs)."""
        data = self.env["ir.model.data"].sudo().search([("module", "=", self.module_name), ("model", "=", model)])
        return self.env[model].sudo().browse(data.mapped("res_id")).exists()

    @api.model
    def _settings_apps(self):
        """Map setting field name -> app (section) of the settings form."""
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        apps = {}
        for node in etree.fromstring(arch).iter("field"):
            app = next(node.iterancestors("app"), None)
            if app is not None and node.get("name"):
                apps.setdefault(node.get("name"), app.get("name"))
        return apps

    @api.depends("module_id.state", "check_ids.done")
    def _compute_config_items(self):
        apps = None
        for step in self:
            installed = step.module_id.state in INSTALLED
            fields_ = step._owned_records("ir.model.fields").filtered(
                lambda f: f.model == "res.config.settings"
            ) if installed else self.env["ir.model.fields"]
            menus = step._owned_records("ir.ui.menu").filtered("action") if installed else self.env["ir.ui.menu"]
            step.settings_field_ids = fields_
            step.menu_ids = menus
            step.checks_todo = len(step.check_ids.filtered(lambda c: not c.done))
            step.has_config = bool(fields_ or menus or step.check_ids)
            step.settings_app = False
            if fields_:
                apps = self._settings_apps() if apps is None else apps
                step.settings_app = next((apps[f.name] for f in fields_ if apps.get(f.name)), False)

    def _sync_checks(self):
        """Create the checklist lines of the guides of each step's module."""
        guides = self.env["startup.setup.guide"].search([("module_name", "in", self.mapped("module_name"))])
        for step in self:
            have = step.check_ids.guide_id
            missing = guides.filtered(lambda g: g.module_name == step.module_name) - have
            if missing:
                step.check_ids = [fields.Command.create({"guide_id": g.id}) for g in missing]

    # ── Actions ──────────────────────────────────────────────────────────────

    def _form_action(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }


    def action_install(self):
        """Install this step's module alone.

        Its dependencies must already be installed: install the earlier steps
        first. Afterwards the interface reloads on this step, to configure it.
        """
        self.ensure_one()
        if self.state != "pending":
            raise UserError(_("%s is not waiting to be installed.", self.module_name))
        todo = self.module_id.dependencies_id.depend_id.filtered(lambda m: m.state not in INSTALLED)
        if todo:
            raise UserError(
                _(
                    "Install these modules first, one at a time: %s",
                    ", ".join(sorted(todo.mapped("name"))),
                )
            )
        return self._install(focus="step:%d" % self.id)

    def action_install_selected(self):
        """Install the selected modules together, in one operation.

        Steps that are not waiting to be installed are skipped. Dependencies
        not installed yet are installed with them (Odoo resolves them). If one
        module fails, Odoo rolls back the whole operation and the error is
        kept on every selected step. Afterwards the interface reloads on the plan.
        """
        steps = self.filtered(lambda s: s.state == "pending")
        if not steps:
            raise UserError(_("None of the selected modules is waiting to be installed."))
        return steps._install(focus="plan:%d" % steps[0].plan_id.id)

    def _install(self, focus):
        """Install the modules of these steps in one operation.

        :param str focus: what the interface opens afterwards: "step:<id>" or "plan:<id>"
        :returns: the action that reloads the interface (or a module's setup wizard)
        """
        ids, names, dbname = self.ids, sorted(self.mapped("module_name")), self.env.cr.dbname
        plan_ids = self.plan_id.ids
        _logger.info("startup_setup: installing %s", ", ".join(names))
        try:
            result = self.module_id.button_immediate_install()
        except Exception as error:  # noqa: BLE001 - shown to the user and saved on the steps
            _logger.exception("startup_setup: installing %s failed", ", ".join(names))
            record_error(dbname, ids, str(error))
            raise UserError(
                _("Installing %(names)s failed:\n%(error)s", names=", ".join(names), error=error)
            ) from error
        # The registry was rebuilt: use the new model class.
        Step = self.env[self._name]
        now = fields.Datetime.now()
        Step.browse(ids).write({"last_error": False})
        # Every step of the plans whose module is now installed (dependencies
        # installed along with the selection included).
        installed = Step.search([("plan_id", "in", plan_ids), ("installed_date", "=", False)]).filtered(
            lambda s: s.module_id.state in INSTALLED
        )
        installed.write({"installed_date": now})
        installed._sync_checks()
        self.env["ir.config_parameter"].sudo().set_param(FOCUS_PARAM, focus)
        if result and result.get("type") == "ir.actions.act_window":
            return result  # a configuration wizard of a module (ir.actions.todo): show it first
        action = self.env.ref("startup_setup.action_startup_setup_current")
        return {"type": "ir.actions.client", "tag": "reload", "params": {"action_id": action.id}}

    def action_open_settings(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("base_setup.action_general_configuration")
        action["context"] = {"module": self.settings_app or "general_settings", "bin_size": False}
        return action

    def action_mark_configured(self):
        self.write({"configured": True, "configured_date": fields.Datetime.now()})
        return True

    def action_reopen(self):
        self.write({"configured": False, "configured_date": False})
        return True

    def action_open_module(self):
        self.ensure_one()
        if not self.module_id:
            raise UserError(_("%s is not in the addons path.", self.module_name))
        return {
            "type": "ir.actions.act_window",
            "res_model": "ir.module.module",
            "res_id": self.module_id.id,
            "view_mode": "form",
            "views": [(False, "form")],
        }

    def action_open_menu(self):
        """Open the menu given in the context (button of the menu list)."""
        menu = self.env["ir.ui.menu"].browse(self.env.context.get("menu_id")).exists()
        if not menu.action:
            raise UserError(_("This menu does not open anything."))
        return menu.action.sudo()._get_action_dict()
