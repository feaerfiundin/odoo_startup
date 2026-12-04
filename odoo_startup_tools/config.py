"""Working directory layout and settings."""
import json
import tomllib
from pathlib import Path

from .system import Error

DEFAULTS = {
    "odoo": {"base_image": "odoo:18.0", "image_name": "odoo-startup", "database": "odoo"},
    "postgres": {"image": "postgres:17-alpine"},
    "production": {"compose_project": "odoo-startup", "http_port": 8069},
    "test": {
        "tags": "",
        "ignore_errors": [],
        "timeout": 7200,
        "notify_command": "",
    },
}


class Config:
    def __init__(self, root):
        self.root = Path(root).resolve()
        path = self.root / "config.toml"
        if not path.is_file():
            raise Error("%s not found: run 'init' first" % path)
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for section, values in DEFAULTS.items():
            merged = dict(values, **data.get(section, {}))
            unknown = set(merged) - set(values)
            if unknown:
                raise Error("unknown settings in [%s]: %s" % (section, unknown))
            setattr(self, section, merged)
        self.modules_file = self.root / "modules.txt"
        self.repos_file = self.root / "repos.txt"
        self.sources = self.root / "sources"
        self.releases = self.root / "releases"
        self.backups = self.root / "backups"
        self.production_dir = self.root / "production"
        self.addons = self.production_dir / "addons"
        self.data = self.production_dir / "data"
        self.current_file = self.production_dir / "release.json"


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
