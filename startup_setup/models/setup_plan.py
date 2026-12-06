from odoo import _, api, fields, models
from odoo.exceptions import UserError

FOCUS_PARAM = "startup_setup.focus_step"


class StartupSetupPlan(models.Model):
    """An imported module list: its modules and their dependencies in install order."""

    _name = "startup.setup.plan"
    _description = "Module setup plan"
    _order = "id desc"

    name = fields.Char(required=True)
    filename = fields.Char(readonly=True)
    step_ids = fields.One2many("startup.setup.step", "plan_id")
    import_errors = fields.Text(readonly=True, help="Lines of the file that are not module names.")
    count_total = fields.Integer(compute="_compute_counts")
    count_pending = fields.Integer(compute="_compute_counts")
    count_configure = fields.Integer(compute="_compute_counts")
    count_done = fields.Integer(compute="_compute_counts")
    count_problem = fields.Integer(compute="_compute_counts")
    next_step_id = fields.Many2one("startup.setup.step", compute="_compute_counts")

    @api.depends("step_ids")
    def _compute_counts(self):
        for plan in self:
            steps = plan.step_ids
            plan.count_total = len(steps)
            plan.count_pending = len(steps.filtered(lambda s: s.state == "pending"))
            plan.count_configure = len(steps.filtered(lambda s: s.state == "configure"))
            plan.count_done = len(steps.filtered(lambda s: s.state == "done"))
            plan.count_problem = len(steps.filtered(lambda s: s.state in ("missing", "blocked")))
            plan.next_step_id = steps.sorted("sequence").filtered(lambda s: s.state == "pending")[:1]

    def action_install_next(self):
        """Install the first module still to install (its dependencies come before it)."""
        self.ensure_one()
        if not self.next_step_id:
            raise UserError(_("Every installable module of this plan is installed."))
        return self.next_step_id.action_install()

    def action_refresh_guides(self):
        """Add the checklist lines of guides added after the import."""
        self.step_ids._sync_checks()
        return True

    def _open_steps(self, states):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("startup_setup.action_startup_setup_step")
        action["domain"] = [("plan_id", "=", self.id), ("state", "in", states)]
        action["context"] = {"search_default_group_area": 1}
        return action

    def action_open_pending(self):
        return self._open_steps(["pending"])

    def action_open_configure(self):
        return self._open_steps(["configure"])

    def action_open_done(self):
        return self._open_steps(["done"])

    def action_open_problem(self):
        return self._open_steps(["missing", "blocked"])

    @api.model
    def _action_open_current(self):
        """Action of the menu entry: the step installed last, if it still needs
        configuring, otherwise the latest plan (or the import wizard)."""
        params = self.env["ir.config_parameter"].sudo()
        step = self.env["startup.setup.step"].browse(int(params.get_param(FOCUS_PARAM) or 0)).exists()
        params.set_param(FOCUS_PARAM, "")
        if step and step.state == "configure":
            return step._form_action()
        plan = step.plan_id or self.search([], limit=1)
        if not plan:
            return self.env["ir.actions.actions"]._for_xml_id("startup_setup.action_startup_setup_import")
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": plan.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }
