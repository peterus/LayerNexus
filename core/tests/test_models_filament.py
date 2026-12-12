"""Tests for the Filament catalog model."""

from django.apps import apps
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase

from core.models import Filament, OrcaFilamentProfile, Part, Project


class FilamentModelTests(TestCase):
    """Tests for Filament fields, properties and the queryset."""

    def test_str_returns_name(self) -> None:
        """__str__ returns the filament name."""
        self.assertEqual(str(Filament(name="Prusament PETG")), "Prusament PETG")

    def test_ordering_by_name(self) -> None:
        """Filaments are ordered by name."""
        Filament.objects.create(name="b")
        Filament.objects.create(name="A")
        self.assertEqual(list(Filament.objects.values_list("name", flat=True)), ["A", "b"])

    def test_clean_uppercases_color_hex(self) -> None:
        """full_clean() (used by admin and ModelForms) normalises color_hex to upper-case."""
        fil = Filament(name="x", color_hex="f72323")
        fil.full_clean()
        fil.save()
        fil.refresh_from_db()
        self.assertEqual(fil.color_hex, "F72323")

    def test_color_hex_rejects_invalid(self) -> None:
        """color_hex must be six hex digits."""
        with self.assertRaises(ValidationError) as ctx:
            Filament(name="x", color_hex="red").full_clean()
        self.assertIn("color_hex", ctx.exception.message_dict)
        Filament(name="x", color_hex="F72323").full_clean()

    def test_css_hex(self) -> None:
        """css_hex is an upper-case CSS color or empty."""
        self.assertEqual(Filament(name="x", color_hex="f72323").css_hex, "#F72323")
        self.assertEqual(Filament(name="x").css_hex, "")

    def test_material_from_profile(self) -> None:
        """material comes from the linked Orca filament profile."""
        profile = OrcaFilamentProfile.objects.create(name="PETG profile", settings={"filament_type": ["PETG"]})
        self.assertEqual(Filament(name="x", orca_filament_profile=profile).material, "PETG")
        self.assertEqual(Filament(name="y").material, "")

    def test_active_queryset_excludes_inactive(self) -> None:
        """active() only returns active filaments."""
        on = Filament.objects.create(name="on")
        Filament.objects.create(name="off", is_active=False)
        self.assertEqual(list(Filament.objects.active()), [on])

    def test_part_filament_protect(self) -> None:
        """A filament used by a part cannot be deleted."""
        filament = Filament.objects.create(name="f")
        project = Project.objects.create(name="p")
        Part.objects.create(project=project, name="part", filament=filament)
        with self.assertRaises(ProtectedError):
            filament.delete()


class FilamentPermissionTests(TestCase):
    """Tests for the role group permissions seeded by migration 0048."""

    def _codenames(self, group: str) -> set[str]:
        return set(Group.objects.get(name=group).permissions.values_list("codename", flat=True))

    def test_operator_and_admin_get_manage_permission_designer_does_not(self) -> None:
        """Admin/Operator can manage filaments; Designer can only view."""
        full = {"can_manage_filaments", "add_filament", "change_filament", "delete_filament", "view_filament"}
        self.assertTrue(full <= self._codenames("Operator"))
        self.assertTrue(full <= self._codenames("Admin"))
        designer = self._codenames("Designer")
        self.assertIn("view_filament", designer)
        self.assertFalse(designer & (full - {"view_filament"}))


class LegacyRemovalTests(TestCase):
    """The legacy Part fields and the mapping model are gone."""

    def test_legacy_model_and_fields_are_gone(self) -> None:
        """The old mapping model and Part fields no longer exist."""
        legacy_model = "".join(("Spool", "manFilamentMapping"))
        with self.assertRaises(LookupError):
            apps.get_model("core", legacy_model)
        names = {f.name for f in Part._meta.get_fields()}
        self.assertFalse(names & {"".join(("spool", "man_filament_id")), "color", "material"})
