import tempfile
import unittest
from pathlib import Path

from odoo_startup_tools.modfile import parse
from odoo_startup_tools.resolver import index, resolve


def addon(root, repo, name, depends=(), **extra):
    path = Path(root, repo, name)
    path.mkdir(parents=True)
    manifest = dict(name=name, depends=list(depends), **extra)
    (path / "__manifest__.py").write_text(repr(manifest), encoding="utf-8")


class TestModuleFile(unittest.TestCase):
    def test_areas_duplicates_and_errors(self):
        parsed = parse(
            "﻿# comment\n## area: mrp | Manufacturing\nmrp_tag\nweb #git\n"
            "mrp_tag\nbad name here\n## area: sales\nsale_x\n"
        )
        self.assertEqual(parsed.areas, {"mrp": "Manufacturing", "sales": "sales"})
        self.assertEqual(parsed.modules["web"], ("mrp", "git"))
        self.assertEqual(parsed.modules["sale_x"], ("sales", None))
        self.assertEqual(parsed.duplicates, [("mrp_tag", 5)])
        self.assertEqual(parsed.errors, [(6, "bad name here")])

    def test_module_outside_area_is_an_error(self):
        self.assertEqual(parse("mrp_tag\n").errors, [(1, "mrp_tag")])


class TestResolver(unittest.TestCase):
    def test_dependencies_come_first(self):
        with tempfile.TemporaryDirectory() as root:
            addon(root, "r", "a", ["b", "sale"])
            addon(root, "r", "b", external_dependencies={"python": ["lib"]})
            result = resolve(["a"], index(root), {"sale"})
        self.assertEqual(result.order, ["b", "a"])
        self.assertEqual(result.core, {"sale"})
        self.assertEqual(result.python, {"lib"})

    def test_missing_cycle_and_not_installable(self):
        with tempfile.TemporaryDirectory() as root:
            addon(root, "r", "a", ["b", "gone"])
            addon(root, "r", "b", ["a"])
            addon(root, "r", "c", installable=False)
            result = resolve(["a", "c"], index(root), set())
        self.assertEqual(result.missing, {"gone": {"a"}})
        self.assertEqual(result.cycles, [["a", "b", "a"]])
        self.assertEqual(result.not_installable, {"c"})


if __name__ == "__main__":
    unittest.main()
