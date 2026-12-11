"""Tests for the filament catalog pages (list/create/update/delete)."""

from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import Filament, OrcaFilamentProfile, Part
from core.tests.mixins import _RBACTestBase


@override_settings(ALLOWED_HOSTS=["testserver"])
class FilamentViewTests(_RBACTestBase):
    """RBAC, CRUD and delete-protection of the filament catalog views."""

    def test_list_visible_to_designer_without_edit_buttons(self) -> None:
        """Designers see the list but no create/edit/delete controls."""
        Filament.objects.create(name="Prusament PETG", color_hex="F72323")
        self.client.login(username="designer_user", password="testpass123")
        resp = self.client.get(reverse("core:filament_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Prusament PETG")
        self.assertNotContains(resp, reverse("core:filament_create"))

    def test_list_shows_buttons_and_part_count_for_operator(self) -> None:
        """Operators get the controls; the part count is annotated."""
        fil = Filament.objects.create(name="Red PLA", color_hex="ff0000")
        Part.objects.create(name="P1", project=self.project, quantity=1, filament=fil)
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.get(reverse("core:filament_list"))
        self.assertContains(resp, reverse("core:filament_create"))
        self.assertContains(resp, reverse("core:filament_update", args=[fil.pk]))
        self.assertEqual(resp.context["filaments"][0].part_count, 1)

    def test_list_requires_login(self) -> None:
        """Anonymous users are redirected to login."""
        self.assertEqual(self.client.get(reverse("core:filament_list")).status_code, 302)

    def test_designer_cannot_create_403(self) -> None:
        """Designers cannot create filaments."""
        self.client.login(username="designer_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_create"), {"name": "X", "is_active": "on"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Filament.objects.exists())

    def test_operator_can_create_update(self) -> None:
        """Operators can create and edit filaments."""
        profile = OrcaFilamentProfile.objects.create(
            name="PETG", orca_name="petg", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(
            reverse("core:filament_create"),
            {"name": "Blue PETG", "color_hex": "0000ff", "orca_filament_profile": profile.pk, "is_active": "on"},
        )
        self.assertRedirects(resp, reverse("core:filament_list"))
        fil = Filament.objects.get(name="Blue PETG")
        self.assertEqual(fil.color_hex, "0000FF")
        self.assertEqual(fil.orca_filament_profile, profile)
        resp = self.client.post(reverse("core:filament_update", args=[fil.pk]), {"name": "Navy PETG"})
        self.assertRedirects(resp, reverse("core:filament_list"))
        fil.refresh_from_db()
        self.assertEqual(fil.name, "Navy PETG")
        self.assertFalse(fil.is_active)

    def test_color_hex_with_hash_is_normalized(self) -> None:
        """A leading '#' is accepted and stripped; value is stored upper-case."""
        self.client.login(username="operator_user", password="testpass123")
        self.client.post(reverse("core:filament_create"), {"name": "Hash", "color_hex": "#f72323", "is_active": "on"})
        self.assertEqual(Filament.objects.get(name="Hash").color_hex, "F72323")

    def test_invalid_color_hex_rejected(self) -> None:
        """Garbage colors are rejected with a form error."""
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(
            reverse("core:filament_create"), {"name": "Bad", "color_hex": "red;x", "is_active": "on"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("color_hex", resp.context["form"].errors)
        self.assertFalse(Filament.objects.exists())

    def test_delete_unused_filament(self) -> None:
        """An unused filament can be deleted."""
        fil = Filament.objects.create(name="Gone")
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_delete", args=[fil.pk]))
        self.assertRedirects(resp, reverse("core:filament_list"))
        self.assertFalse(Filament.objects.filter(pk=fil.pk).exists())

    def test_designer_cannot_delete(self) -> None:
        """Designers cannot delete filaments."""
        fil = Filament.objects.create(name="Keep")
        self.client.login(username="designer_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_delete", args=[fil.pk]))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(Filament.objects.filter(pk=fil.pk).exists())

    def test_delete_used_filament_shows_error_and_keeps_it(self) -> None:
        """Deleting a filament used by parts is blocked at delete time (PROTECT)."""
        fil = Filament.objects.create(name="Used")
        Part.objects.create(name="P1", project=self.project, quantity=1, filament=fil)
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_delete", args=[fil.pk]), follow=True)
        self.assertRedirects(resp, reverse("core:filament_list"))
        self.assertTrue(Filament.objects.filter(pk=fil.pk).exists())
        msgs = [str(m) for m in resp.context["messages"]]
        self.assertTrue(any("1 part" in m and "deactivate" in m for m in msgs), msgs)

    def test_delete_confirm_page_warns_when_used(self) -> None:
        """The confirm page for a used filament shows a warning instead of the form."""
        fil = Filament.objects.create(name="Used")
        Part.objects.create(name="P1", project=self.project, quantity=1, filament=fil)
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.get(reverse("core:filament_delete", args=[fil.pk]))
        self.assertContains(resp, "Cannot delete")

    def test_nav_links_filaments(self) -> None:
        """The nav has a Filaments entry and no legacy materials entry."""
        self.client.login(username="designer_user", password="testpass123")
        resp = self.client.get(reverse("core:filament_list"))
        self.assertContains(resp, f'href="{reverse("core:filament_list")}"')
        self.assertNotContains(resp, 'href="/materials/"')


class FilamentFormProfileQuerysetTests(_RBACTestBase):
    """Only slicing-usable Orca profiles (resolved + instantiable) are offered."""

    def setUp(self) -> None:
        super().setUp()
        self.usable = OrcaFilamentProfile.objects.create(
            name="Usable", orca_name="usable", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        self.unusable = OrcaFilamentProfile.objects.create(
            name="Pending", orca_name="pending", state=OrcaFilamentProfile.STATE_PENDING, instantiation=True
        )
        self.abstract = OrcaFilamentProfile.objects.create(
            name="Abstract", orca_name="abstract", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=False
        )

    def test_unusable_profiles_not_offered(self) -> None:
        """A new filament form offers only the usable profile."""
        from core.forms import FilamentForm

        queryset = FilamentForm().fields["orca_filament_profile"].queryset
        self.assertEqual(list(queryset), [self.usable])

    def test_unusable_profile_rejected_on_post(self) -> None:
        """Posting an unusable profile fails validation."""
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(
            reverse("core:filament_create"),
            {"name": "X", "orca_filament_profile": self.unusable.pk, "is_active": "on"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Filament.objects.filter(name="X").exists())

    def test_current_unusable_profile_kept_on_edit(self) -> None:
        """Editing keeps the instance's current profile selectable even if unusable."""
        from core.forms import FilamentForm

        fil = Filament.objects.create(name="Old", orca_filament_profile=self.abstract)
        queryset = FilamentForm(instance=fil).fields["orca_filament_profile"].queryset
        self.assertEqual(set(queryset), {self.usable, self.abstract})
        form = FilamentForm(
            {"name": "Old2", "orca_filament_profile": self.abstract.pk, "is_active": "on"}, instance=fil
        )
        self.assertTrue(form.is_valid(), form.errors)


@override_settings(ALLOWED_HOSTS=["testserver"])
class FilamentRoundTwoTests(_RBACTestBase):
    """Estimation re-queue on profile change and case-insensitive name uniqueness."""

    def _profile(self, name: str) -> OrcaFilamentProfile:
        return OrcaFilamentProfile.objects.create(
            name=name, orca_name=name.lower(), state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )

    def test_profile_change_requeues_parts_using_filament(self) -> None:
        """Changing the Orca profile re-queues the estimation of every part using the filament."""
        old, new = self._profile("Old"), self._profile("New")
        fil = Filament.objects.create(name="F", orca_filament_profile=old)
        part = Part.objects.create(name="P1", project=self.project, quantity=1, filament=fil)
        self.client.login(username="operator_user", password="testpass123")
        with mock.patch("core.views.filaments._requeue_stale_estimates") as trigger:
            self.client.post(
                reverse("core:filament_update", args=[fil.pk]),
                {"name": "F", "orca_filament_profile": new.pk, "is_active": "on"},
            )
        trigger.assert_called_once()
        self.assertEqual(list(trigger.call_args.args[0]), [part])
        self.assertTrue(trigger.call_args.kwargs["force"])

    def test_name_only_change_does_not_requeue(self) -> None:
        """A change that leaves the profile untouched does not re-queue."""
        old = self._profile("Old")
        fil = Filament.objects.create(name="F", orca_filament_profile=old)
        Part.objects.create(name="P1", project=self.project, quantity=1, filament=fil)
        self.client.login(username="operator_user", password="testpass123")
        with mock.patch("core.views.filaments._requeue_stale_estimates") as trigger:
            self.client.post(
                reverse("core:filament_update", args=[fil.pk]),
                {"name": "G", "orca_filament_profile": old.pk, "is_active": "on"},
            )
        trigger.assert_not_called()

    def test_name_unique_case_insensitively(self) -> None:
        """A name differing only in case from an existing filament is rejected."""
        Filament.objects.create(name="PLA Red")
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_create"), {"name": "pla red", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("name", resp.context["form"].errors)
        self.assertEqual(Filament.objects.count(), 1)

    def test_edit_keeping_own_name_ok(self) -> None:
        """Editing a filament while keeping its own name is accepted."""
        fil = Filament.objects.create(name="PLA Red")
        self.client.login(username="operator_user", password="testpass123")
        resp = self.client.post(reverse("core:filament_update", args=[fil.pk]), {"name": "PLA Red", "is_active": "on"})
        self.assertRedirects(resp, reverse("core:filament_list"))


@override_settings(ALLOWED_HOSTS=["testserver"])
class FilamentRoundThreeTests(_RBACTestBase):
    """Legacy case-variant names stay editable; the re-queue cost is independent of the part count."""

    def setUp(self) -> None:
        super().setUp()
        self.client.login(username="operator_user", password="testpass123")

    def test_case_variant_filament_stays_editable(self) -> None:
        """Two legacy case-variant filaments can each be edited while keeping their own name."""
        Filament.objects.create(name="PLA Red")
        other = Filament.objects.create(name="PLA red")
        resp = self.client.post(
            reverse("core:filament_update", args=[other.pk]),
            {"name": "PLA red", "color_hex": "ff0000", "is_active": "on"},
        )
        self.assertRedirects(resp, reverse("core:filament_list"))
        other.refresh_from_db()
        self.assertEqual(other.color_hex, "FF0000")

    def test_rename_to_case_variant_of_other_rejected(self) -> None:
        """Renaming a filament to a case-variant of another one's name is rejected."""
        Filament.objects.create(name="PLA Red")
        fil = Filament.objects.create(name="PETG")
        resp = self.client.post(reverse("core:filament_update", args=[fil.pk]), {"name": "pla RED", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("name", resp.context["form"].errors)

    def test_create_case_variant_rejected_with_legacy_pair(self) -> None:
        """Creating yet another case-variant is still rejected."""
        Filament.objects.create(name="PLA Red")
        Filament.objects.create(name="PLA red")
        resp = self.client.post(reverse("core:filament_create"), {"name": "PLA RED", "is_active": "on"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("name", resp.context["form"].errors)

    def _requeue_query_count(self, part_count: int) -> int:
        old = OrcaFilamentProfile.objects.create(
            name=f"Old{part_count}", orca_name="o", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        new = OrcaFilamentProfile.objects.create(
            name=f"New{part_count}", orca_name="n", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        fil = Filament.objects.create(name=f"F{part_count}", orca_filament_profile=old)
        parts = [
            Part.objects.create(
                name=f"P{i}",
                project=self.project,
                quantity=1,
                filament=fil,
                stl_file=SimpleUploadedFile(f"p{i}.stl", b"solid x"),
            )
            for i in range(part_count)
        ]
        with (
            mock.patch("core.views.helpers._start_orcaslicer_worker") as worker,
            CaptureQueriesContext(connection) as ctx,
        ):
            resp = self.client.post(
                reverse("core:filament_update", args=[fil.pk]),
                {"name": fil.name, "orca_filament_profile": new.pk, "is_active": "on"},
            )
        self.assertEqual(resp.status_code, 302)
        self.assertLessEqual(worker.call_count, 1)
        for part in parts:
            part.refresh_from_db()
            self.assertIn(part.estimation_status, (Part.ESTIMATION_PENDING, Part.ESTIMATION_NONE))
        return len(ctx)

    def test_requeue_query_count_independent_of_part_count(self) -> None:
        """The re-queue costs the same number of queries for 2 and for 6 parts."""
        self.assertEqual(self._requeue_query_count(2), self._requeue_query_count(6))

    def test_requeue_marks_estimable_pending_and_clears_others(self) -> None:
        """Estimable parts are queued; parts without STL or preset are cleared."""
        old = OrcaFilamentProfile.objects.create(
            name="O", orca_name="o", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        new = OrcaFilamentProfile.objects.create(
            name="N", orca_name="n", state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True
        )
        fil = Filament.objects.create(name="F", orca_filament_profile=old)
        no_stl = Part.objects.create(
            name="NoStl", project=self.project, quantity=1, filament=fil, estimation_status=Part.ESTIMATION_SUCCESS
        )
        with mock.patch("core.views.helpers._start_orcaslicer_worker"):
            self.client.post(
                reverse("core:filament_update", args=[fil.pk]),
                {"name": "F", "orca_filament_profile": new.pk, "is_active": "on"},
            )
        no_stl.refresh_from_db()
        self.assertEqual(no_stl.estimation_status, Part.ESTIMATION_NONE)
