"""Tests of startup_setup/lib/module_list.py (loaded without Odoo)."""
import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "startup_setup" / "lib" / "module_list.py"
SPEC = importlib.util.spec_from_file_location("module_list", PATH)
module_list = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module_list)


class TestModuleList(unittest.TestCase):
    def test_areas_between_rules(self):
        text = (
            "# header comment\n"
            "base_first\n"
            "# ======\n"
            "# VENDITE - Must have\n"
            "# ======\n"
            "sale_a\n"
            "# Vendite - già presenti\n"
            "sale_b #git\n"
        )
        modules, errors = module_list.parse(text)
        self.assertEqual(errors, [])
        self.assertEqual(
            modules,
            [("base_first", ""), ("sale_a", "VENDITE - Must have"), ("sale_b", "VENDITE - Must have")],
        )

    def test_area_directive_and_hints(self):
        text = "## area: mrp | Manufacturing\nmrp_tag\n#apps mrp_note\nmrp_x # trailing\n## area: base\nqueue_job\n"
        modules, errors = module_list.parse(text)
        self.assertEqual(errors, [])
        self.assertEqual(
            modules,
            [("mrp_tag", "Manufacturing"), ("mrp_note", "Manufacturing"), ("mrp_x", "Manufacturing"), ("queue_job", "base")],
        )

    def test_duplicates_and_errors(self):
        modules, errors = module_list.parse("﻿a_mod\nBad-Name\na_mod\ntwo names\n")
        self.assertEqual(modules, [("a_mod", "")])
        self.assertEqual(errors, [(2, "Bad-Name"), (4, "two names")])

    def test_real_list(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "modules.txt"
        modules, errors = module_list.parse(path.read_text(encoding="utf-8"))
        self.assertEqual(errors, [])
        self.assertTrue(modules)


if __name__ == "__main__":
    unittest.main()
