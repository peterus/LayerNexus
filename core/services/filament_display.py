"""Shared helpers to label and colour filaments shown in the UI."""

import re
from collections.abc import Iterable

from core.models import Filament, Part

# Strict 6-digit hex colour, with or without leading "#". Anything else is never rendered.
_HEX_RE = re.compile(r"#?[0-9a-fA-F]{6}")


def safe_hex(value: str | None) -> str:
    """Return ``value`` as a ``#RRGGBB`` string, or ``""`` if it is not a strict 6-digit hex colour."""
    if not value or not _HEX_RE.fullmatch(value):
        return ""
    return value if value.startswith("#") else f"#{value}"


def filament_label(filament: Filament | None) -> str:
    """Return the display label of a catalog filament: its name, or ``""`` without a filament."""
    return filament.name if filament else ""


def filament_badges(parts: Iterable[Part]) -> list[dict[str, str]]:
    """Return the distinct filaments of ``parts`` as ``{"label", "hex"}`` dicts (``hex`` may be empty).

    Parts are grouped by ``filament_id``; parts without a filament are skipped.
    Callers should ``select_related("filament")`` to avoid one query per part.
    The result is sorted by label.
    """
    badges: dict[int, dict[str, str]] = {}
    for part in parts:
        filament = part.filament
        if filament is None or filament.pk in badges:
            continue
        badges[filament.pk] = {"label": filament_label(filament), "hex": safe_hex(filament.css_hex)}
    return sorted(badges.values(), key=lambda badge: badge["label"].lower())
