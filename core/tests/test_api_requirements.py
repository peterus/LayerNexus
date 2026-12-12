"""Requirements + completeness (validate) read tests for the build API."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.models import Filament, OrcaFilamentProfile, Part, Project


class ApiRequirementsTests(APITestCase):
    """The ``requirements`` and ``validate`` actions expose aggregate + completeness data."""

    def setUp(self) -> None:
        """Authenticate a plain (read-only) user — both actions are reads."""
        self.user = User.objects.create_user("viewer", password="x")
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_requirements_aggregate_keys(self) -> None:
        """GET /projects/{id}/requirements/ returns the JSON-safe aggregate payload."""
        project = Project.objects.create(name="Assembly")
        filament = Filament.objects.create(name="Red PLA", color_hex="ff0000")
        Part.objects.create(
            project=project,
            quantity=2,
            name="Gear",
            filament=filament,
            filament_used_grams=10.0,
            filament_used_meters=3.0,
            estimation_status=Part.ESTIMATION_SUCCESS,
        )
        resp = self.client.get(f"/api/v1/projects/{project.pk}/requirements/")
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data["total_parts_count"], 2)
        self.assertEqual(data["total_filament_grams"], 20.0)
        self.assertEqual(data["total_filament_meters"], 6.0)
        self.assertIn("total_hardware_cost", data)
        # Nested model objects must be sanitised to JSON-safe id/name dicts.
        self.assertEqual(len(data["filament_requirements"]), 1)
        fil = data["filament_requirements"][0]
        self.assertEqual(fil["filament_id"], filament.pk)
        self.assertEqual(fil["filament_name"], "Red PLA")
        self.assertEqual(fil["colors"], ["FF0000"])
        self.assertTrue(all(set(p) >= {"id", "name"} for p in fil["parts"]))
        self.assertIn("hardware_requirements", data)

    def test_requirements_group_by_filament(self) -> None:
        """Parts are grouped by catalog filament; parts without one form a separate group."""
        project = Project.objects.create(name="Assembly")
        profile = OrcaFilamentProfile.objects.create(name="PETG", settings={"filament_type": ["PETG"]})
        petg = Filament.objects.create(name="PETG red", color_hex="ff0000", orca_filament_profile=profile)
        pla = Filament.objects.create(name="PLA", color_hex="")
        for name, filament in (("a", petg), ("b", petg), ("c", pla), ("d", None)):
            Part.objects.create(project=project, quantity=1, name=name, filament=filament, filament_used_grams=2.0)
        rows = {r["filament_name"]: r for r in project.filament_requirements()}
        self.assertEqual(set(rows), {"PETG red", "PLA", "—"})
        self.assertEqual(rows["PETG red"]["total_grams"], 4.0)
        self.assertEqual(rows["PETG red"]["material"], "PETG")
        self.assertEqual(rows["PETG red"]["colors"], ["FF0000"])
        self.assertEqual(rows["PLA"]["colors"], [])
        self.assertEqual(rows["PLA"]["material"], "—")
        self.assertIsNone(rows["—"]["filament_id"])
        self.assertEqual(project.filament_requirements()[-1]["filament_id"], None)

    def test_requirements_has_no_variant_progress(self) -> None:
        """The old per-variant progress is gone from the payload."""
        project = Project.objects.create(name="Assembly")
        resp = self.client.get(f"/api/v1/projects/{project.pk}/requirements/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("variant_progress", resp.data)

    def test_totals_use_tree_multiplier(self) -> None:
        """Totals multiply part quantity by every sub-project quantity up the chain."""
        root = Project.objects.create(name="R")
        sub = Project.objects.create(name="S", parent=root, quantity=2)
        leaf = Project.objects.create(name="T", parent=sub, quantity=3)
        Part.objects.create(project=leaf, quantity=4, name="p", filament_used_grams=1.5)
        resp = self.client.get(f"/api/v1/projects/{root.pk}/requirements/")
        self.assertEqual(resp.data["total_parts_count"], 24)
        self.assertEqual(resp.data["total_filament_grams"], 36.0)

    def test_validate_flags_missing_stl(self) -> None:
        """A part without an STL is reported as an issue and the project is not ``ok``."""
        project = Project.objects.create(name="Assembly")
        part = Part.objects.create(
            project=project, quantity=1, name="Bracket", filament=Filament.objects.create(name="F1")
        )
        resp = self.client.get(f"/api/v1/projects/{project.pk}/validate/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["ok"])
        issues = resp.data["issues"]
        self.assertTrue(any(i["part_id"] == part.pk and "stl" in i["issue"].lower() for i in issues))

    def test_validate_reports_missing_filament(self) -> None:
        """A missing filament and estimation errors are both flagged."""
        project = Project.objects.create(name="Assembly")
        stl = SimpleUploadedFile("m.stl", b"solid m\nendsolid m\n")
        part = Part.objects.create(
            project=project,
            quantity=1,
            name="Panel",
            stl_file=stl,
            filament=None,
            estimation_status=Part.ESTIMATION_ERROR,
        )
        resp = self.client.get(f"/api/v1/projects/{project.pk}/validate/")
        self.assertFalse(resp.data["ok"])
        my_issues = [i["issue"].lower() for i in resp.data["issues"] if i["part_id"] == part.pk]
        self.assertIn("missing filament.", my_issues)
        self.assertTrue(any("error" in i or "estimation" in i for i in my_issues))

    def test_validate_flags_empty_project(self) -> None:
        """A project with no parts is flagged as not ``ok`` with an empty-project issue."""
        project = Project.objects.create(name="Nothing")
        resp = self.client.get(f"/api/v1/projects/{project.pk}/validate/")
        self.assertFalse(resp.data["ok"])
        self.assertTrue(any(i["part_id"] is None for i in resp.data["issues"]))

    def test_validate_ok_for_complete_project(self) -> None:
        """A fully-specified project validates as ``ok`` with no issues."""
        project = Project.objects.create(name="Complete")
        stl = SimpleUploadedFile("g.stl", b"solid g\nendsolid g\n")
        Part.objects.create(
            project=project,
            quantity=1,
            name="Gear",
            stl_file=stl,
            filament=Filament.objects.create(name="F2"),
            filament_used_grams=5.0,
            estimation_status=Part.ESTIMATION_SUCCESS,
        )
        resp = self.client.get(f"/api/v1/projects/{project.pk}/validate/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["ok"], resp.data["issues"])
        self.assertEqual(resp.data["issues"], [])
