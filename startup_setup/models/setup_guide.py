from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StartupSetupGuide(models.Model):
    """A configuration task suggested for a module.

    Guides are data records shipped with this module (data/guides_*.xml);
    every step of a plan gets one checklist line per guide of its module.
    """

    _name = "startup.setup.guide"
    _description = "Configuration guide of a module"
    _order = "module_name, sequence, id"

    module_name = fields.Char(required=True, index=True, help="Technical name of the module the task belongs to.")
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    body = fields.Html(help="What to do and why.")
    target_type = fields.Selection(
        [
            ("none", "Nothing to open"),
            ("settings", "Settings of the module"),
            ("menu", "Menu"),
            ("action", "Action"),
        ],
        default="none",
        required=True,
    )
    target_ref = fields.Char(
        "Target XML ID",
        help="External ID of the menu or action to open, e.g. stock.menu_action_warehouse_form.",
    )

    @api.constrains("target_type", "target_ref")
    def _check_target(self):
        for guide in self:
            if guide.target_type in ("menu", "action") and not guide.target_ref:
                raise UserError(_("Guide %s: set the XML ID of the menu or action to open.", guide.name))

    def _target_action(self, step):
        """Return the action that opens the target of this guide for ``step``."""
        self.ensure_one()
        if self.target_type == "settings":
            return step.action_open_settings()
        if self.target_type == "none":
            return False
        record = self.env.ref(self.target_ref, raise_if_not_found=False)
        if not record:
            raise UserError(
                _(
                    "%(ref)s is not available: the module that provides it is not installed yet.",
                    ref=self.target_ref,
                )
            )
        if self.target_type == "menu":
            if not record.action:
                raise UserError(_("The menu %s does not open anything.", record.complete_name))
            record = record.action
        return record.sudo()._get_action_dict()


class StartupSetupCheck(models.Model):
    """A guide task of one step, with its done flag."""

    _name = "startup.setup.check"
    _description = "Configuration task of a setup step"
    _order = "sequence, id"

    step_id = fields.Many2one("startup.setup.step", required=True, ondelete="cascade", index=True)
    guide_id = fields.Many2one("startup.setup.guide", required=True, ondelete="cascade")
    sequence = fields.Integer(related="guide_id.sequence", store=True)
    name = fields.Char(related="guide_id.name")
    body = fields.Html(related="guide_id.body")
    target_type = fields.Selection(related="guide_id.target_type")
    done = fields.Boolean()

    _sql_constraints = [
        ("step_guide_unique", "unique(step_id, guide_id)", "A guide appears once per step."),
    ]

    def action_open_target(self):
        self.ensure_one()
        return self.guide_id._target_action(self.step_id)

    def action_toggle_done(self):
        for check in self:
            check.done = not check.done
        return True
