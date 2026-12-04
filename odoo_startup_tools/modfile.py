"""Parser of the module list file (pure Python, no Odoo needed).

Format::

    ## area: mrp | Manufacturing     starts an area
    mrp_tag                          one module per line
    mrp_note #git                    optional folder hint (#git or #apps)
    # any other line starting with "#" is a comment
"""
import re
from dataclasses import dataclass, field

AREA_RE = re.compile(r"^##\s*area:\s*([a-z0-9_]+)\s*(?:\|\s*(.+?))?\s*$")
NAME_RE = re.compile(r"^[a-z0-9_]+$")
HINTS = {"#git": "git", "#apps": "apps"}


@dataclass
class ModuleList:
    areas: dict = field(default_factory=dict)  # key -> title
    modules: dict = field(default_factory=dict)  # name -> (area key, hint)
    duplicates: list = field(default_factory=list)  # (name, line number)
    errors: list = field(default_factory=list)  # (line number, text)


def parse(text):
    result = ModuleList()
    area = None
    for number, raw in enumerate(text.lstrip("﻿").splitlines(), 1):
        line = raw.strip()
        match = AREA_RE.match(line)
        if match:
            area = match.group(1)
            result.areas.setdefault(area, match.group(2) or area)
            continue
        tokens = line.split()
        if not tokens or (tokens[0].startswith("#") and tokens[0] not in HINTS):
            continue
        hint = next((HINTS[t] for t in tokens if t in HINTS), None)
        names = [t for t in tokens if t not in HINTS]
        if len(names) != 1 or not NAME_RE.match(names[0]) or area is None:
            result.errors.append((number, line))
            continue
        if names[0] in result.modules:
            result.duplicates.append((names[0], number))
            continue
        result.modules[names[0]] = (area, hint)
    return result
