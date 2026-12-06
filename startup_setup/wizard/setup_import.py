import base64
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError

from ..lib import module_list
from ..models.setup_step import is_core_module


class StartupSetupImport(models.TransientModel):
    """Read a module list and create a plan with every module to install, in order."""

    _name = "startup.setup.import"
    _description = "Import a module list"

    file = fields.Binary("Module list", required=True, help="modules.txt: one technical name per line.")
    filename = fields.Char()
    name = fields.Char("Plan name", help="Defaults to the file name and the date.")

    def _read_text(self):
        try:
            return base64.b64decode(self.file).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise UserError(_("The file is not a UTF-8 text file.")) from error

    def _resolve(self, listed):
        """Return the install order of the listed modules and their dependencies.

        Depth first, in list order: every module comes after its dependencies.
        :param listed: list of ``(name, area)`` from the file
        :returns: ``(order, area, required_by)`` where ``order`` lists names,
            ``area`` maps name -> area (dependencies take the area of the first
            listed module that needs them) and ``required_by`` maps name -> set
            of listed modules
        """
        modules = {m.name: m for m in self.env["ir.module.module"].search([])}
        order, done, visiting = [], set(), set()
        area, required_by = {}, defaultdict(set)

        def visit(name, root, root_area):
            if name != root:
                required_by[name].add(root)
            area.setdefault(name, root_area)
            if name in done or name in visiting:
                return  # visiting: a cycle, reported by the step state
            visiting.add(name)
            module = modules.get(name)
            if module:
                for dep in module.dependencies_id.mapped("name"):
                    visit(dep, root, root_area)
            visiting.discard(name)
            done.add(name)
            order.append(name)

        for name, list_area in listed:
            visit(name, name, list_area)
        return order, area, required_by, modules

    def action_import(self):
        self.ensure_one()
        listed, errors = module_list.parse(self._read_text())
        if not listed:
            raise UserError(_("The file lists no module."))
        self.env["ir.module.module"].sudo().update_list()
        order, area, required_by, modules = self._resolve(listed)
        names = {name for name, _area in listed}
        plan = self.env["startup.setup.plan"].create(
            {
                "name": self.name or "%s %s" % (self.filename or "modules.txt", fields.Date.today()),
                "filename": self.filename,
                "import_errors": "\n".join("%d: %s" % e for e in errors) or False,
                "step_ids": [
                    fields.Command.create(
                        {
                            "sequence": index * 10,
                            "module_name": name,
                            "module_id": modules[name].id if name in modules else False,
                            "area": area.get(name) or _("Other"),
                            "origin": "listed" if name in names else "dependency",
                            "required_by": ", ".join(sorted(required_by[name] - {name})) or False,
                            "is_core": is_core_module(name),
                        }
                    )
                    for index, name in enumerate(order, 1)
                ],
            }
        )
        plan.step_ids._sync_checks()
        return {
            "type": "ir.actions.act_window",
            "res_model": "startup.setup.plan",
            "res_id": plan.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }
