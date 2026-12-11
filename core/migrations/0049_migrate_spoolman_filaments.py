"""Data migration moving Spoolman mappings and free part colors into the filament catalog.

Rules (applied in this order, deterministic by ``pk``):

1. Every ``SpoolmanFilamentMapping`` becomes a ``Filament`` (name falls back to
   ``"Filament #<id>"``, hex only if valid, Orca profile carried over). A name
   collision gets the suffix ``" (<spoolman id>)"``.
2. Parts with a mapped ``spoolman_filament_id`` get that filament.
3. Parts with an unmapped ``spoolman_filament_id`` keep ``filament=None``; their
   pks are logged as a warning.
4. Parts without ``spoolman_filament_id`` but with ``material`` / ``color`` get one
   filament per distinct stripped ``(material, color)`` pair. An existing filament
   of the same name is reused only if its ``color_hex`` matches, otherwise the
   name gets ``" (2)"``, ``" (3)"``, ...
5. All other parts keep ``filament=None``.

Hex colors are stored upper-case without ``"#"``; anything that is not exactly six
hex digits is stored as ``""``. Names are truncated so that any suffix fits into
the 255-character unique ``Filament.name``.
"""

import itertools
import logging
import re
from collections.abc import Iterator

from django.db import migrations

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = 255
UPDATE_CHUNK_SIZE = 500
HEX_RE = re.compile(r"[0-9A-Fa-f]{6}")


def _normalize_hex(value: str | None) -> str:
    """Return ``value`` as upper-case 6-digit hex without ``"#"``, or ``""`` if it is not one."""
    text = (value or "").strip()
    if text.startswith("#"):
        text = text[1:]
    return text.upper() if HEX_RE.fullmatch(text) else ""


def _fit(base: str, suffix: str = "") -> str:
    """Join ``base`` and ``suffix``, truncating ``base`` so the result fits ``Filament.name``."""
    return f"{base[: NAME_MAX_LENGTH - len(suffix)]}{suffix}"


def _numbered(base: str, first_suffix: str = "") -> Iterator[str]:
    """Yield the candidate names ``base``, ``base<first_suffix>``, then ``... (2)``, ``... (3)``, ...

    The numbered candidates are all distinct (each ends in its own ``" (n)"``), so iterating
    until a free name is found always terminates.
    """
    yield _fit(base)
    stem = base
    if first_suffix:
        stem = _fit(base, first_suffix)
        yield stem
    for number in itertools.count(2):
        yield _fit(stem, f" ({number})")


def _assign(Part, part_pks: list[int], filament_id: int) -> None:
    """Point the given parts at ``filament_id`` with chunked bulk updates (no ``save()``)."""
    for start in range(0, len(part_pks), UPDATE_CHUNK_SIZE):
        Part.objects.filter(pk__in=part_pks[start : start + UPDATE_CHUNK_SIZE]).update(filament_id=filament_id)


def migrate_forward(apps, schema_editor) -> None:
    """Create catalog filaments from Spoolman mappings and free part texts and link the parts."""
    Filament = apps.get_model("core", "Filament")
    Mapping = apps.get_model("core", "SpoolmanFilamentMapping")
    Part = apps.get_model("core", "Part")

    # name -> (pk, color_hex) of every filament, including any that already exist.
    filaments: dict[str, tuple[int, str]] = {
        name: (pk, color_hex) for pk, name, color_hex in Filament.objects.values_list("pk", "name", "color_hex")
    }

    def create(name: str, color_hex: str, profile_id: int | None) -> int:
        filament = Filament.objects.create(name=name, color_hex=color_hex, orca_filament_profile_id=profile_id)
        filaments[name] = (filament.pk, color_hex)
        return filament.pk

    unlinked = Part.objects.filter(filament__isnull=True)

    # Rule 1 + 2: mappings -> filaments, parts with a mapped Spoolman id -> that filament.
    mapped_ids: set[int] = set()
    for mapping in Mapping.objects.order_by("pk"):
        sid = mapping.spoolman_filament_id
        base = (mapping.spoolman_filament_name or "").strip() or f"Filament #{sid}"
        name = next(n for n in _numbered(base, f" ({sid})") if n not in filaments)
        filament_id = create(name, _normalize_hex(mapping.spoolman_color_hex), mapping.orca_filament_profile_id)
        mapped_ids.add(sid)
        unlinked.filter(spoolman_filament_id=sid).update(filament_id=filament_id)

    # Rule 3: parts with an unmapped Spoolman id stay empty -> log them.
    orphan_pks = list(
        unlinked.filter(spoolman_filament_id__isnull=False)
        .exclude(spoolman_filament_id__in=mapped_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if orphan_pks:
        logger.warning(
            "Filament migration: %d part(s) reference a Spoolman filament without mapping and keep no "
            "filament: pks %s",
            len(orphan_pks),
            orphan_pks,
        )

    # Rule 4 (+ 5): free material / color texts -> one filament per distinct pair.
    pairs: dict[tuple[str, str], list[int]] = {}
    free_parts = unlinked.filter(spoolman_filament_id__isnull=True).order_by("pk")
    for pk, material, color in free_parts.values_list("pk", "material", "color"):
        key = ((material or "").strip(), (color or "").strip())
        if any(key):
            pairs.setdefault(key, []).append(pk)

    for (material, color), part_pks in pairs.items():
        base = " ".join(v for v in (material, color) if v)
        color_hex = _normalize_hex(color)
        for candidate in _numbered(base):
            existing = filaments.get(candidate)
            if existing is None:
                filament_id = create(candidate, color_hex, None)
                break
            if existing[1] == color_hex:
                filament_id = existing[0]
                break
        _assign(Part, part_pks, filament_id)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0048_filament_permissions"),
    ]

    operations = [
        migrations.RunPython(migrate_forward, migrations.RunPython.noop),
    ]
