"""Tests for the ``Filament`` admin re-queue of stale estimates."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Filament, OrcaFilamentProfile


@override_settings(ALLOWED_HOSTS=["testserver"])
class FilamentAdminTests(TestCase):
    """Changing the Orca profile in the admin must re-queue estimates like the catalog view."""

    def setUp(self) -> None:
        self.admin_user = get_user_model().objects.create_superuser("root", "root@example.com", "testpass123")
        self.client.login(username="root", password="testpass123")
        self.profile = OrcaFilamentProfile.objects.create(name="Generic PLA")
        self.filament = Filament.objects.create(name="Red PLA", color_hex="FF0000")

    def _post(self, **overrides: object) -> None:
        data = {"name": self.filament.name, "color_hex": "FF0000", "is_active": "on", "orca_filament_profile": ""}
        data.update(overrides)
        response = self.client.post(reverse("admin:core_filament_change", args=[self.filament.pk]), data)
        self.assertEqual(response.status_code, 302)

    def test_profile_change_requeues_estimates(self) -> None:
        with mock.patch("core.admin._requeue_stale_estimates") as requeue:
            self._post(orca_filament_profile=self.profile.pk)
        requeue.assert_called_once()
        self.assertTrue(requeue.call_args.kwargs["force"])

    def test_name_only_change_does_not_requeue(self) -> None:
        with mock.patch("core.admin._requeue_stale_estimates") as requeue:
            self._post(name="Renamed PLA")
        requeue.assert_not_called()
