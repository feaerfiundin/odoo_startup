"""Parser of a module list file.

Pure Python, no Odoo import: the repository's unit tests load it directly.

Accepted format (the one of docker_odoo_openmes and odoo_startup)::

    ## area: mrp | Manufacturing      starts an area (odoo_startup)
    # ==========                      a comment line between two rule lines
    # MRP E PIANIFICAZIONE            names the area (docker_odoo_openmes)
    # ==========
    mrp_tag                           one module per line
    mrp_note #git                     optional folder hint, ignored here
    # any other comment line is ignored
"""
import re

NAME_RE = re.compile(r"^[a-z0-9_]+$")
AREA_RE = re.compile(r"^##\s*area:\s*([a-z0-9_]+)\s*(?:\|\s*(.+?))?\s*$")
RULE_RE = re.compile(r"^#\s*[=\-─━#*]{5,}\s*$")
HINTS = {"#git", "#apps"}


def _area_title(lines, index):
    """Title of an area written as a comment between two rule lines, or None."""
    if 0 < index < len(lines) - 1:
        before, line, after = (lines[i].strip() for i in (index - 1, index, index + 1))
        if RULE_RE.match(before) and RULE_RE.match(after) and not RULE_RE.match(line):
            return line.lstrip("#").strip() or None
    return None


def parse(text):
    """Parse a module list.

    :param str text: content of the file
    :returns: ``(modules, errors)``. ``modules`` lists ``(name, area)`` in file
        order, each name once (later duplicates are dropped); ``area`` is ""
        before the first area. ``errors`` lists ``(line number, line)`` of
        lines that are neither comments nor a valid module name.
    """
    lines = text.lstrip("﻿").splitlines()
    modules, seen, errors = [], set(), []
    area = ""
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        match = AREA_RE.match(line)
        if match:
            area = (match.group(2) or match.group(1)).strip()
            continue
        if line.startswith("#") and line.split()[0] not in HINTS:
            title = _area_title(lines, index)
            if title:
                area = title
            continue
        names = []
        for token in line.split():
            if token in HINTS:
                continue
            if token.startswith("#"):  # trailing comment
                break
            names.append(token)
        if len(names) != 1 or not NAME_RE.match(names[0]):
            errors.append((index + 1, line))
            continue
        if names[0] not in seen:
            seen.add(names[0])
            modules.append((names[0], area))
    return modules, errors
