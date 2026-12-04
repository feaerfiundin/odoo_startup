import tempfile
import unittest
from pathlib import Path

from odoo_startup_tools import deploy, logs, release
from odoo_startup_tools.sources import parse_repos
from odoo_startup_tools.system import Error


class TestSources(unittest.TestCase):
    def test_repos_file(self):
        text = "# c\nhttps://x/OCA/web.git 18.0\nhttps://x/me/mod dev # note\n"
        self.assertEqual(
            parse_repos(text),
            [("web", "https://x/OCA/web.git", "18.0"), ("mod", "https://x/me/mod", "dev")],
        )
        for bad in ("https://x/a.git\n", "https://x/a.git 1\nhttps://y/a 1\n"):
            with self.assertRaises(Error):
                parse_repos(bad)


class TestCopy(unittest.TestCase):
    def test_copy_is_real_and_hash_detects_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp, "repo", "mod")
            module.mkdir(parents=True)
            (module / "__manifest__.py").write_text("{}")
            target = Path(tmp, "release")
            release.copy_addons({"mod": module}, target)
            self.assertFalse((target / "mod").is_symlink())
            before = release.tree_hash(target)
            (module / "__manifest__.py").write_text("{'name': 'new'}")
            self.assertEqual(release.tree_hash(target), before)
            (target / "mod" / "__manifest__.py").write_text("x")
            self.assertNotEqual(release.tree_hash(target), before)

    def test_link_outside_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp, "repo", "mod")
            module.mkdir(parents=True)
            (module / "secret").symlink_to("/etc/hostname")
            with self.assertRaises(Error):
                release.copy_addons({"mod": module}, Path(tmp, "release"))


class TestLogs(unittest.TestCase):
    def test_errors_block_unless_ignored(self):
        text = (
            "2026-01-01 10:00:00,000 7 INFO db odoo: ok ERROR in text\n"
            "2026-01-01 10:00:00,000 7 ERROR db odoo: boom\n"
            "2026-01-01 10:00:00,000 7 WARNING db odoo: Some modules are not loaded\n"
        )
        self.assertEqual(len(logs.problems(text)), 2)
        self.assertEqual(len(logs.problems(text, ["boom"])), 1)


class TestGate(unittest.TestCase):
    info = {"id": "2", "content_hash": "h", "image_id": "i",
            "modules": {"a": {}}, "core": ["base"]}
    result = {"ok": True, "content_hash": "h", "image_id": "i", "against": "1"}

    def test_promotion_rules(self):
        current = {"id": "1"}
        self.assertIsNone(deploy.gate(self.info, self.result, current))
        self.assertTrue(deploy.gate(self.info, None, current))
        self.assertTrue(deploy.gate(self.info, dict(self.result, ok=False), current))
        self.assertTrue(deploy.gate(self.info, dict(self.result, image_id="x"), current))
        self.assertTrue(deploy.gate(self.info, self.result, {"id": "0"}))
        self.assertTrue(deploy.gate(self.info, self.result, None))

    def test_module_states(self):
        states = deploy.module_states("a|installed\nb|installed\nbase|to upgrade\nc|uninstalled\n")
        states["base"] = "to upgrade"
        self.assertEqual(deploy.unavailable(states, self.info), ["b"])
        self.assertEqual(len(deploy.state_problems({"a": "to install"}, ["a"])), 2)


if __name__ == "__main__":
    unittest.main()
