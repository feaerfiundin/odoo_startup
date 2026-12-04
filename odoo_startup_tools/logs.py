"""Decide from an Odoo log whether an install or update went well."""
import re

LEVEL_RE = re.compile(r"^\d{4}-\d\d-\d\d [\d:,]+ \d+ (ERROR|CRITICAL) ")
FATAL = (
    "Some modules are not loaded",
    "Some modules have inconsistent states",
    "invalid module names, ignored",
    "Failed to load registry",
    "Failed to initialize database",
)


def problems(text, ignore=()):
    """Return the log lines that must block a release."""
    patterns = [re.compile(p) for p in ignore]
    found = []
    for line in text.splitlines():
        if not (LEVEL_RE.match(line) or any(f in line for f in FATAL)):
            continue
        if not any(p.search(line) for p in patterns):
            found.append(line)
    return found
