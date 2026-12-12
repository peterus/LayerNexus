"""Data migration moving Spoolman mappings and free part colors into the filament catalog.

Rules (applied in this order, deterministic by ``pk``):

1. Every ``SpoolmanFilamentMapping`` becomes a ``Filament`` (name falls back to
   ``"Filament #<id>"``, hex only if valid, Orca profile carried over). A name
   collision gets the suffix ``" (<spoolman id>)"``.
2. Parts with a mapped ``spoolman_filament_id`` get that filament.
3. Parts with an unmapped ``spoolman_filament_id`` are logged as a warning (pks in
   the message) and then fall through to rule 4: the old part form copied the
   Spoolman material/color into ``Part.material`` / ``color``, and that data would
   otherwise be lost once those columns are dropped.
4. Parts without a mapped filament (no ``spoolman_filament_id`` or an unmapped one)
   but with ``material`` / ``color`` get one filament per distinct stripped
   ``(material, color)`` pair. An existing filament of the same name is reused only
   if its ``color_hex`` matches and it has no Orca filament profile (those parts were
   estimated without one, so a profile would make their estimate stale); otherwise
   the name gets ``" (2)"``, ``" (3)"``, ...
5. All other parts keep ``filament=None``.

Hex colors are stored upper-case without ``"#"``. Accepted inputs: ``RRGGBB``,
``#RRGGBB``, ``RRGGBBAA`` / ``#RRGGBBAA`` and 7 hex digits without ``"#"`` (an
``RRGGBBAA`` value the old view cut to 7 characters); for the alpha forms the first
six digits are kept. Anything else is stored as ``""``. Names are truncated so that
any suffix fits into the 255-character unique ``Filament.name``.

Reverse: this migration is a no-op when reversed. Rolling back below 0047/0050 loses
all filament assignments (the Spoolman columns are gone and the created filaments are
not mapped back), so restore the database backup instead of migrating backwards.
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
TRUNCATED_RGBA_RE = re.compile(r"[0-9A-Fa-f]{7,8}")


def _normalize_hex(value: str | None) -> str:
    """Return ``value`` as upper-case 6-digit hex without ``"#"``, or ``""`` if it is not one.

    ``RRGGBB`` and ``#RRGGBB`` are accepted as is; 8 hex digits (``RRGGBBAA``, with or
    without ``"#"``) and 7 hex digits without ``"#"`` (an ``RRGGBBAA`` value truncated by
    the old 7-character field) keep the first six (the RGB part).
    """
    text = (value or "").strip()
    text = text.removeprefix("#")
    if TRUNCATED_RGBA_RE.fullmatch(text):
        text = text[:6]
    return text.upper() if HEX_RE.fullmatch(text) else ""


def _fit(base: str, suffix: str = "") -> str:
    """Join ``base`` and ``suffix``, truncating ``base`` so the result fits ``Filament.name``.

    The truncated base is right-stripped so a cut after a space gives no double space.
    """
    return f"{base[: NAME_MAX_LENGTH - len(suffix)].rstrip()}{suffix}"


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

    # name -> (pk, color_hex, has_profile) of every filament, including any that already exist.
    filaments: dict[str, tuple[int, str, bool]] = {
        name: (pk, color_hex, profile_id is not None)
        for pk, name, color_hex, profile_id in Filament.objects.values_list(
            "pk", "name", "color_hex", "orca_filament_profile_id"
        )
    }

    def create(name: str, color_hex: str, profile_id: int | None) -> int:
        filament = Filament.objects.create(name=name, color_hex=color_hex, orca_filament_profile_id=profile_id)
        filaments[name] = (filament.pk, color_hex, profile_id is not None)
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

    # Rule 3: parts with an unmapped Spoolman id -> log them, then they fall through to rule 4.
    orphan_pks = list(
        unlinked.filter(spoolman_filament_id__isnull=False)
        .exclude(spoolman_filament_id__in=mapped_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if orphan_pks:
        logger.warning(
            "Filament migration: %d part(s) reference a Spoolman filament without mapping; they get a "
            "filament from their material/color text if any, otherwise none: pks %s",
            len(orphan_pks),
            orphan_pks,
        )

    # Rule 4 (+ 5): free material / color texts -> one filament per distinct pair. ``unlinked`` is
    # lazy, so the parts linked by rule 2 are gone; what is left has no or an unmapped Spoolman id.
    pairs: dict[tuple[str, str], list[int]] = {}
    free_parts = unlinked.order_by("pk")
    for pk, material, color in free_parts.values_list("pk", "material", "color"):
        key = ((material or "").strip(), (color or "").strip())
        if any(key):
            pairs.setdefault(key, []).append(pk)

    for (material, color), part_pks in pairs.items():
        base = " ".join(v for v in (material, color) if v)
        color_hex = _normalize_hex(color)
        # Reuse is allowed at every step of the chain, not only for ``base``: two pairs with the
        # same name and hex (e.g. ("PLA", "red") and ("PLA red", "")) that both get pushed to
        # "PLA red (2)" share one filament instead of producing "(2)" and "(3)". A filament with an
        # Orca profile is never reused: the free parts were estimated without a profile.
        for candidate in _numbered(base):
            existing = filaments.get(candidate)
            if existing is None:
                filament_id = create(candidate, color_hex, None)
                break
            if existing[1] == color_hex and not existing[2]:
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
