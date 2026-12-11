"""Tests for the Spoolman-to-catalog data migration (``0049_migrate_spoolman_filaments``).

Spoolman filament mappings and free part material/color texts are built at
``0048``; the real migration must turn them into ``Filament`` rows and link the
parts deterministically (by ``pk``) without ever storing an invalid hex color or
an empty / over-long name.
"""

from __future__ import annotations

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("core", "0048_filament_permissions")]
AFTER = [("core", "0049_migrate_spoolman_filaments")]
LOGGER = "core.migrations"


class SpoolmanFilamentMigrationTests(TransactionTestCase):
    """Run ``0049`` on mappings and parts built at ``0048``."""

    def setUp(self) -> None:
        super().setUp()
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        self.Mapping = apps.get_model("core", "SpoolmanFilamentMapping")
        self.Filament = apps.get_model("core", "Filament")
        self.OrcaFilamentProfile = apps.get_model("core", "OrcaFilamentProfile")
        self.Project = apps.get_model("core", "Project")
        self.Part = apps.get_model("core", "Part")
        self.project = self.Project.objects.create(name="Legacy Project")

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def _run(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(AFTER)

    def _part(self, name: str = "Part", **fields: object):
        return self.Part.objects.create(name=name, project=self.project, **fields)

    def _filament_of(self, part):
        part.refresh_from_db()
        return part.filament

    # --- Rule 1: every mapping becomes a filament -------------------------------------------

    def test_rule1_mapping_becomes_filament_with_profile_and_hex(self) -> None:
        profile = self.OrcaFilamentProfile.objects.create(name="Generic PETG")
        self.Mapping.objects.create(
            spoolman_filament_id=7,
            spoolman_filament_name="Prusament PETG Galaxy Black",
            spoolman_color_hex="#1a1a1a",
            orca_filament_profile=profile,
        )
        self._run()
        filament = self.Filament.objects.get()
        self.assertEqual(filament.name, "Prusament PETG Galaxy Black")
        self.assertEqual(filament.color_hex, "1A1A1A")
        self.assertEqual(filament.orca_filament_profile_id, profile.pk)
        self.assertTrue(filament.is_active)

    def test_rule1_mapping_without_hash_and_invalid_hex(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name="A", spoolman_color_hex="00ff00")
        self.Mapping.objects.create(spoolman_filament_id=2, spoolman_filament_name="B", spoolman_color_hex="#fff")
        self.Mapping.objects.create(spoolman_filament_id=3, spoolman_filament_name="C", spoolman_color_hex="zzzzzz")
        self.Mapping.objects.create(spoolman_filament_id=4, spoolman_filament_name="D", spoolman_color_hex="")
        self._run()
        hexes = dict(self.Filament.objects.values_list("name", "color_hex"))
        self.assertEqual(hexes, {"A": "00FF00", "B": "", "C": "", "D": ""})

    def test_mapping_without_name_gets_placeholder_name(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=42, spoolman_filament_name="")
        self.Mapping.objects.create(spoolman_filament_id=43, spoolman_filament_name="   ")
        self._run()
        self.assertEqual(
            sorted(self.Filament.objects.values_list("name", flat=True)),
            ["Filament #42", "Filament #43"],
        )

    def test_rule1_name_collision_gets_spoolman_id_suffix(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=5, spoolman_filament_name="PLA Red")
        self.Mapping.objects.create(spoolman_filament_id=9, spoolman_filament_name="PLA Red")
        self._run()
        self.assertEqual(
            list(self.Filament.objects.order_by("pk").values_list("name", flat=True)),
            ["PLA Red", "PLA Red (9)"],
        )

    def test_rule1_suffix_collision_terminates_with_unique_names(self) -> None:
        # The suffixed name of mapping 9 is already taken by mapping 3's literal name.
        self.Mapping.objects.create(spoolman_filament_id=3, spoolman_filament_name="PLA Red (9)")
        self.Mapping.objects.create(spoolman_filament_id=5, spoolman_filament_name="PLA Red")
        self.Mapping.objects.create(spoolman_filament_id=9, spoolman_filament_name="PLA Red")
        self._run()
        names = list(self.Filament.objects.values_list("name", flat=True))
        self.assertEqual(len(names), 3)
        self.assertEqual(len(set(names)), 3)
        self.assertIn("PLA Red", names)
        self.assertIn("PLA Red (9)", names)

    def test_rule1_collision_with_preexisting_filament(self) -> None:
        self.Filament.objects.create(name="PLA Red")
        self.Mapping.objects.create(spoolman_filament_id=5, spoolman_filament_name="PLA Red")
        self._run()
        self.assertTrue(self.Filament.objects.filter(name="PLA Red (5)").exists())

    def test_long_mapping_name_with_suffix_is_truncated_to_fit(self) -> None:
        long_name = "X" * 255
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name=long_name)
        self.Mapping.objects.create(spoolman_filament_id=2, spoolman_filament_name=long_name)
        self._run()
        names = list(self.Filament.objects.order_by("pk").values_list("name", flat=True))
        self.assertEqual(names[0], long_name)
        self.assertEqual(len(names[1]), 255)
        self.assertTrue(names[1].endswith(" (2)"))

    def test_truncated_name_has_no_double_space_before_suffix(self) -> None:
        # Truncating at 255 - len(" (2)") = 251 cuts right after the space at index 250.
        long_name = f"{'A' * 250} {'B' * 4}"
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name=long_name)
        self.Mapping.objects.create(spoolman_filament_id=2, spoolman_filament_name=long_name)
        self._run()
        second = self.Filament.objects.order_by("pk").values_list("name", flat=True)[1]
        self.assertEqual(second, f"{'A' * 250} (2)")
        self.assertNotIn("  ", second)

    # --- Rule 2: parts with a mapped Spoolman id -------------------------------------------

    def test_rule2_part_with_mapped_spoolman_id_gets_that_filament(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=7, spoolman_filament_name="PETG Black")
        part = self._part(spoolman_filament_id=7, material="PETG", color="Black")
        self._run()
        self.assertEqual(self._filament_of(part).name, "PETG Black")
        self.assertEqual(self.Filament.objects.count(), 1)

    # --- Rule 3: parts with an unmapped Spoolman id ----------------------------------------

    def test_rule3_unmapped_spoolman_id_is_logged_and_falls_through_to_free_pair(self) -> None:
        orphan = self._part("Orphan", spoolman_filament_id=99, material="PLA", color="Red")
        free = self._part("Free", material=" PLA", color="Red ")
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            self._run()
        self.assertTrue(any(str(orphan.pk) in line for line in logs.output))
        filament = self._filament_of(orphan)
        self.assertEqual(filament.name, "PLA Red")
        self.assertEqual(filament.color_hex, "")
        self.assertIsNone(filament.orca_filament_profile_id)
        # Grouped with a free part of the same (stripped) pair.
        self.assertEqual(self._filament_of(free).pk, filament.pk)
        self.assertEqual(self.Filament.objects.count(), 1)

    def test_rule3_unmapped_spoolman_id_without_texts_stays_empty_and_is_logged(self) -> None:
        orphan = self._part("Orphan", spoolman_filament_id=99, material="", color="  ")
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            self._run()
        self.assertTrue(any(str(orphan.pk) in line for line in logs.output))
        self.assertIsNone(self._filament_of(orphan))
        self.assertEqual(self.Filament.objects.count(), 0)

    # --- Rule 4: free material / color -----------------------------------------------------

    def test_rule4_free_material_and_color_become_filament(self) -> None:
        part = self._part(material="PLA", color="F72323")
        self._run()
        filament = self._filament_of(part)
        self.assertEqual(filament.name, "PLA F72323")
        self.assertEqual(filament.color_hex, "F72323")
        self.assertIsNone(filament.orca_filament_profile_id)

    def test_rule4_material_only_and_color_only(self) -> None:
        material_only = self._part("M", material="  PETG  ", color="   ")
        color_only = self._part("C", material="", color="Blue")
        self._run()
        self.assertEqual(self._filament_of(material_only).name, "PETG")
        self.assertEqual(self._filament_of(color_only).name, "Blue")

    def test_non_hex_free_color_goes_into_name_not_hex(self) -> None:
        part = self._part(material="PLA", color="red")
        self._run()
        filament = self._filament_of(part)
        self.assertEqual(filament.name, "PLA red")
        self.assertEqual(filament.color_hex, "")

    def test_hash_prefixed_hex_is_normalized(self) -> None:
        part = self._part(material="PLA", color="#ff0000")
        self._run()
        self.assertEqual(self._filament_of(part).color_hex, "FF0000")

    def test_seven_char_hex_without_hash_keeps_first_six(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name="M", spoolman_color_hex="ff0000f")
        self.Mapping.objects.create(spoolman_filament_id=2, spoolman_filament_name="N", spoolman_color_hex="#00ff00")
        self.Mapping.objects.create(spoolman_filament_id=3, spoolman_filament_name="O", spoolman_color_hex="#00ff0")
        part = self._part(material="PLA", color="00FF00A")
        bad = self._part("Bad", material="PLA", color="00FF00G")
        self._run()
        hexes = dict(self.Filament.objects.filter(name__in=["M", "N", "O"]).values_list("name", "color_hex"))
        self.assertEqual(hexes, {"M": "FF0000", "N": "00FF00", "O": ""})
        self.assertEqual(self._filament_of(part).color_hex, "00FF00")
        self.assertEqual(self._filament_of(bad).color_hex, "")

    def test_eight_digit_rgba_hex_keeps_first_six(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name="P", spoolman_color_hex="ff0000ff")
        self.Mapping.objects.create(spoolman_filament_id=2, spoolman_filament_name="Q", spoolman_color_hex="#00ff0080")
        self.Mapping.objects.create(spoolman_filament_id=3, spoolman_filament_name="R", spoolman_color_hex="#00ff008")
        self._run()
        hexes = dict(self.Filament.objects.filter(name__in=["P", "Q", "R"]).values_list("name", "color_hex"))
        self.assertEqual(hexes, {"P": "FF0000", "Q": "00FF00", "R": "00FF00"})

    def test_two_parts_same_material_color_share_one_filament(self) -> None:
        first = self._part("A", material="PLA", color="red")
        second = self._part("B", material=" PLA ", color="red ")
        self._run()
        self.assertEqual(self.Filament.objects.count(), 1)
        self.assertEqual(self._filament_of(first).pk, self._filament_of(second).pk)

    def test_rule4_reuses_mapping_filament_with_same_hex(self) -> None:
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name="PLA red", spoolman_color_hex="")
        part = self._part(material="PLA", color="red")
        self._run()
        self.assertEqual(self.Filament.objects.count(), 1)
        self.assertEqual(self._filament_of(part).name, "PLA red")

    def test_rule4_does_not_reuse_mapping_filament_with_orca_profile(self) -> None:
        # Reusing it would give the part a filament profile it never had; its estimate would go stale.
        profile = self.OrcaFilamentProfile.objects.create(name="Profile", orca_name="Profile")
        self.Mapping.objects.create(
            spoolman_filament_id=1,
            spoolman_filament_name="PLA red",
            spoolman_color_hex="",
            orca_filament_profile=profile,
        )
        part = self._part(material="PLA", color="red")
        self._run()
        filament = self._filament_of(part)
        self.assertEqual(filament.name, "PLA red (2)")
        self.assertIsNone(filament.orca_filament_profile_id)
        self.assertEqual(self.Filament.objects.get(name="PLA red").orca_filament_profile_id, profile.pk)

    def test_rule4_collision_with_different_hex_gets_numbered_suffix(self) -> None:
        self.Mapping.objects.create(
            spoolman_filament_id=1, spoolman_filament_name="PLA FF0000", spoolman_color_hex="00FF00"
        )
        self.Mapping.objects.create(
            spoolman_filament_id=2, spoolman_filament_name="PLA FF0000 (2)", spoolman_color_hex="0000FF"
        )
        part = self._part(material="PLA", color="FF0000")
        self._run()
        filament = self._filament_of(part)
        self.assertEqual(filament.name, "PLA FF0000 (3)")
        self.assertEqual(filament.color_hex, "FF0000")

    def test_rule4_long_free_name_with_suffix_is_truncated(self) -> None:
        material, color = "M" * 100, "C" * 100
        long_name = f"{material} {color}"
        self.Mapping.objects.create(spoolman_filament_id=1, spoolman_filament_name=long_name, spoolman_color_hex="")
        self.Mapping.objects.create(
            spoolman_filament_id=2, spoolman_filament_name=long_name + "x", spoolman_color_hex="ABCDEF"
        )
        part = self._part(material=material, color=color)
        self._run()
        self.assertEqual(self._filament_of(part).name, long_name)

    def test_names_never_exceed_max_length(self) -> None:
        base = "N" * 253
        for sid in range(1, 15):
            self.Mapping.objects.create(spoolman_filament_id=sid, spoolman_filament_name=base)
        self._run()
        names = list(self.Filament.objects.values_list("name", flat=True))
        self.assertEqual(len(set(names)), 14)
        self.assertTrue(all(0 < len(name) <= 255 for name in names))

    def test_rule4_reuses_matching_filament_along_the_suffix_chain(self) -> None:
        # "PLA red" is taken by a mapping with another hex; both pairs land on "PLA red (2)"
        # (same name, same empty hex) and must share it instead of producing "(2)" and "(3)".
        self.Mapping.objects.create(
            spoolman_filament_id=1, spoolman_filament_name="PLA red", spoolman_color_hex="FF0000"
        )
        first = self._part("A", material="PLA", color="red")
        second = self._part("B", material="PLA red", color="")
        self._run()
        self.assertEqual(self._filament_of(first).name, "PLA red (2)")
        self.assertEqual(self._filament_of(first).pk, self._filament_of(second).pk)
        self.assertFalse(self.Filament.objects.filter(name="PLA red (3)").exists())

    def test_part_with_existing_filament_is_left_untouched(self) -> None:
        existing = self.Filament.objects.create(name="Already set", color_hex="123456")
        self.Mapping.objects.create(spoolman_filament_id=7, spoolman_filament_name="PETG Black")
        mapped = self._part("Mapped", spoolman_filament_id=7, filament=existing)
        free = self._part("Free", material="PLA", color="red", filament=existing)
        self._run()
        self.assertEqual(self._filament_of(mapped).pk, existing.pk)
        self.assertEqual(self._filament_of(free).pk, existing.pk)
        self.assertFalse(self.Filament.objects.filter(name="PLA red").exists())

    # --- Rule 5: parts without anything ----------------------------------------------------

    def test_rule5_part_without_anything_stays_empty(self) -> None:
        part = self._part(material="", color="")
        blank = self._part("Blank", material="  ", color=" ")
        self._run()
        self.assertIsNone(self._filament_of(part))
        self.assertIsNone(self._filament_of(blank))
        self.assertEqual(self.Filament.objects.count(), 0)

    def test_mixed_scenario_is_deterministic(self) -> None:
        self.Mapping.objects.create(
            spoolman_filament_id=10, spoolman_filament_name="PETG", spoolman_color_hex="#000000"
        )
        mapped = self._part("Mapped", spoolman_filament_id=10)
        free = self._part("Free", material="PETG", color="")
        orphan = self._part("Orphan", spoolman_filament_id=11)
        nothing = self._part("Nothing")
        with self.assertLogs(LOGGER, level="WARNING"):
            self._run()
        self.assertEqual(self._filament_of(mapped).name, "PETG")
        # Same name, different hex ("" vs "000000") -> numbered suffix, not reused.
        self.assertEqual(self._filament_of(free).name, "PETG (2)")
        self.assertIsNone(self._filament_of(orphan))
        self.assertIsNone(self._filament_of(nothing))
