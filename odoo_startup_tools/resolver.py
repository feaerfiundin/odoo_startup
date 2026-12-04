"""Index addon sources and resolve a module list with its dependencies."""
import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Resolution:
    order: list = field(default_factory=list)  # dependencies come first
    sources: dict = field(default_factory=dict)  # name -> directory
    core: set = field(default_factory=set)  # Odoo modules needed
    missing: dict = field(default_factory=dict)  # name -> who needs it
    not_installable: set = field(default_factory=set)
    ambiguous: dict = field(default_factory=dict)  # name -> directories
    cycles: list = field(default_factory=list)
    python: set = field(default_factory=set)
    binaries: set = field(default_factory=set)


def read_manifest(path):
    """Read a manifest without executing it."""
    text = (Path(path) / "__manifest__.py").read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Dict):
            return ast.literal_eval(node.value)
    raise ValueError("no dictionary in manifest: %s" % path)


def index(repos_root, apps_root=None):
    """Map module name -> directories.

    Git sources are ``repos_root/<repo>/<module>``, unpacked apps are
    ``apps_root/<module>``; git comes first.
    """
    found = {}
    manifests = sorted(Path(repos_root).glob("*/*/__manifest__.py"))
    if apps_root:
        manifests += sorted(Path(apps_root).glob("*/__manifest__.py"))
    for manifest in manifests:
        found.setdefault(manifest.parent.name, []).append(manifest.parent)
    return found


def _is_app(path):
    return path.parent.name == "repos_apps"


def resolve(names, available, core, hints=None):
    """Depth-first resolution; ``core`` is the set of modules shipped by Odoo."""
    result = Resolution()
    done, stack = set(), []

    def visit(name, parent):
        if name in core:
            result.core.add(name)
            return
        if name in stack:
            result.cycles.append(stack[stack.index(name) :] + [name])
            return
        if name not in available:
            result.missing.setdefault(name, set()).add(parent or "(list)")
            return
        if name in done:
            return
        if len(available[name]) > 1:
            result.ambiguous[name] = available[name]
        paths = available[name]
        hint = (hints or {}).get(name)
        if hint:
            paths = [p for p in paths if _is_app(p) == (hint == "apps")]
            if not paths:
                result.missing.setdefault(name, set()).add(parent or "(list)")
                return
        path = paths[0]
        manifest = read_manifest(path)
        if not manifest.get("installable", True):
            result.not_installable.add(name)
        external = manifest.get("external_dependencies") or {}
        result.python.update(external.get("python") or [])
        result.binaries.update(external.get("bin") or [])
        stack.append(name)
        for dependency in manifest.get("depends") or []:
            visit(dependency, name)
        stack.pop()
        done.add(name)
        result.order.append(name)
        result.sources[name] = path

    for name in names:
        visit(name, None)
    return result
