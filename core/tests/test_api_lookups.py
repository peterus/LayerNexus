"""Lookup-read tests for the build API (filaments, print presets)."""

from __future__ import annotations

from django.contrib.auth.models import Group, User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.models import Filament, OrcaFilamentProfile, OrcaPrintPreset


class ApiLookupTests(APITestCase):
    """The read-only lookup endpoints expose valid FK choices to API clients."""

    def setUp(self) -> None:
        """Authenticate a plain (read-only) user — lookups only need authentication."""
        self.user = User.objects.create_user("viewer", password="x")
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_filaments_endpoint_lists_catalog(self) -> None:
        """GET /filaments/ returns the catalog entries with their lookup fields."""
        profile = OrcaFilamentProfile.objects.create(name="Generic PETG", settings={"filament_type": ["PETG"]})
        Filament.objects.create(name="Galaxy Black", color_hex="1A1A1A", orca_filament_profile=profile)
        resp = self.client.get("/api/v1/filaments/")
        self.assertEqual(resp.status_code, 200, resp.data)
        results = resp.data["results"] if isinstance(resp.data, dict) and "results" in resp.data else resp.data
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["name"], "Galaxy Black")
        self.assertEqual(row["color_hex"], "1A1A1A")
        self.assertEqual(row["material"], "PETG")
        self.assertEqual(row["orca_filament_profile"], profile.pk)
        self.assertTrue(row["is_active"])

    def test_print_presets_only_resolved_instantiable(self) -> None:
        """GET /print-presets/ returns only resolved + instantiable presets."""
        wanted = OrcaPrintPreset.objects.create(
            name="0.20mm Standard",
            state=OrcaPrintPreset.STATE_RESOLVED,
            instantiation=True,
        )
        # Non-instantiable (template only) — must be excluded.
        OrcaPrintPreset.objects.create(
            name="fdm_process_common",
            state=OrcaPrintPreset.STATE_RESOLVED,
            instantiation=False,
        )
        # Pending (unresolved) — must be excluded.
        OrcaPrintPreset.objects.create(
            name="0.28mm Draft",
            state=OrcaPrintPreset.STATE_PENDING,
            instantiation=True,
        )
        resp = self.client.get("/api/v1/print-presets/")
        self.assertEqual(resp.status_code, 200, resp.data)
        results = resp.data["results"] if isinstance(resp.data, dict) and "results" in resp.data else resp.data
        self.assertEqual([r["id"] for r in results], [wanted.pk])
        self.assertEqual(results[0]["name"], "0.20mm Standard")

    def test_lookups_require_authentication(self) -> None:
        """Anonymous clients are rejected from the lookup endpoints."""
        self.client.credentials()
        self.assertEqual(self.client.get("/api/v1/filaments/").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/print-presets/").status_code, 401)

    def test_filaments_endpoint_is_read_only_even_for_admin(self) -> None:
        """POST /filaments/ is 405 for a user who may write through the API."""
        admin = User.objects.create_user("admin", password="x")
        admin.groups.add(Group.objects.get(name="Admin"))
        token = Token.objects.create(user=admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        resp = self.client.post("/api/v1/filaments/", {"name": "New", "color_hex": "112233"}, format="json")
        self.assertEqual(resp.status_code, 405)
        self.assertFalse(Filament.objects.exists())
