"""Tests for dashboard, statistics, and admin dashboard views."""

from django.contrib.auth.models import Group
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.models import Part, PrintJobPart, Project
from core.tests.mixins import TestDataMixin, make_completed_job


@override_settings(ALLOWED_HOSTS=["testserver"])
class DashboardViewTests(TestDataMixin, TestCase):
    """Tests for the dashboard view."""

    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")

    def test_dashboard_status(self):
        resp = self.client.get(reverse("core:dashboard"))
        self.assertEqual(resp.status_code, 200)

    def test_dashboard_context(self):
        resp = self.client.get(reverse("core:dashboard"))
        self.assertIn("projects", resp.context)
        self.assertIn("recent_jobs", resp.context)

    def test_dashboard_cards_prefetch_aggregates_no_n_plus_1(self):
        """Shown dashboard cards must render aggregates from cache (no N+1)."""
        root = Project.objects.create(name="Deep Root")
        sub = Project.objects.create(name="Deep Sub", parent=root, quantity=2)
        for proj in (root, sub):
            part = Part.objects.create(name=f"{proj.name}-p", project=proj, quantity=2)
            job = make_completed_job()
            PrintJobPart.objects.create(print_job=job, part=part, quantity=1)

        resp = self.client.get(reverse("core:dashboard"))
        self.assertEqual(resp.status_code, 200)
        shown = list(resp.context["projects"])
        self.assertTrue(any(p.pk == root.pk for p in shown))
        # Every shown card's recursive aggregates must already be prefetched.
        with self.assertNumQueries(0):
            for p in shown:
                _ = p.total_parts_count
                _ = p.progress_percent
                _ = p.aggregated_status


@override_settings(ALLOWED_HOSTS=["testserver"])
class MaterialsListViewTests(TestDataMixin, TestCase):
    """Tests for the Spoolman-backed materials list view."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username="testuser", password="testpass123")

    def test_list_200(self):
        r = self.client.get(reverse("core:materialprofile_list"))
        self.assertEqual(r.status_code, 200)


@override_settings(ALLOWED_HOSTS=["testserver"])
class StatisticsViewTests(TestDataMixin, TestCase):
    """Tests for the statistics view."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username="testuser", password="testpass123")

    def test_statistics_200(self):
        r = self.client.get(reverse("core:statistics"))
        self.assertEqual(r.status_code, 200)

    def test_statistics_has_context(self):
        r = self.client.get(reverse("core:statistics"))
        self.assertIn("total_projects", r.context)
        self.assertIn("total_parts", r.context)
        self.assertIn("total_jobs", r.context)

    def test_total_parts_sums_part_quantities(self):
        """total_parts is the sum of Part.quantity over all parts, including sub-project parts."""
        sub = Project.objects.create(name="Sub", parent=self.project, quantity=5)
        Part.objects.create(name="Sub Part", project=sub, quantity=4)
        # Fixture parts: 3 + 1; new part: 4 (sub-project quantity is not multiplied in).
        r = self.client.get(reverse("core:statistics"))
        self.assertEqual(r.context["total_parts"], 8)
        r = self.client.get(reverse("core:dashboard"))
        self.assertEqual(r.context["total_parts"], 8)

    def test_material_breakdown_from_parts(self):
        """material_breakdown groups parts by the material of their filament's Orca profile."""
        from core.models import Filament, OrcaFilamentProfile

        pla = Filament.objects.create(
            name="PLA",
            orca_filament_profile=OrcaFilamentProfile.objects.create(name="a", settings={"filament_type": ["PLA"]}),
        )
        pla2 = Filament.objects.create(
            name="PLA 2",
            orca_filament_profile=OrcaFilamentProfile.objects.create(name="b", settings={"filament_type": ["PLA"]}),
        )
        petg = Filament.objects.create(
            name="PETG",
            orca_filament_profile=OrcaFilamentProfile.objects.create(name="c", settings={"filament_type": ["PETG"]}),
        )
        Part.objects.all().update(filament=None)
        Part.objects.create(name="PLA 1", project=self.other_project, quantity=2, filament=pla)
        Part.objects.create(name="PLA 2", project=self.other_project, quantity=3, filament=pla2)
        Part.objects.create(name="PETG 1", project=self.other_project, quantity=7, filament=petg)
        unassigned = Part.objects.filter(filament__isnull=True)
        none_count, none_qty = unassigned.count(), sum(p.quantity for p in unassigned)
        r = self.client.get(reverse("core:statistics"))
        breakdown = {row["material"]: (row["count"], row["total_qty"]) for row in r.context["material_breakdown"]}
        self.assertEqual(breakdown, {"PLA": (2, 5), "PETG": (1, 7), "—": (none_count, none_qty)})


@override_settings(ALLOWED_HOSTS=["testserver"])
class DashboardEnhancedTests(TestDataMixin, TestCase):
    """Tests for the enhanced dashboard."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username="testuser", password="testpass123")

    def test_dashboard_has_statistics(self):
        r = self.client.get(reverse("core:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("total_projects", r.context)
        self.assertIn("total_parts", r.context)
        self.assertIn("active_jobs", r.context)
        self.assertIn("completed_jobs", r.context)


class AdminDashboardViewTests(TestDataMixin, TestCase):
    """Tests for the AdminDashboardView."""

    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")
        self.url = reverse("core:admin_dashboard")

    def test_admin_can_access(self):
        """Admin users can access the admin dashboard."""
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)

    def test_non_admin_denied(self):
        """Non-admin users receive a 403."""
        # other_user has no Admin group
        designer_group = Group.objects.get(name="Designer")
        self.other_user.groups.add(designer_group)
        self.client.login(username="otheruser", password="otherpass123")
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)

    def test_operator_denied(self):
        """Operator users also receive a 403."""
        operator_group = Group.objects.get(name="Operator")
        self.other_user.groups.add(operator_group)
        self.client.login(username="otheruser", password="otherpass123")
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)

    def test_nav_visible_for_admin(self):
        """Admin Dashboard link is visible in navigation for admins."""
        resp = self.client.get(reverse("core:dashboard"))
        self.assertContains(resp, "admin-dashboard/")

    def test_nav_hidden_for_non_admin(self):
        """Admin Dashboard link is hidden for non-admin users."""
        designer_group = Group.objects.get(name="Designer")
        self.other_user.groups.add(designer_group)
        self.client.login(username="otheruser", password="otherpass123")
        resp = self.client.get(reverse("core:dashboard"))
        self.assertNotContains(resp, "admin-dashboard/")

    def test_context_contains_system_stats(self):
        """Context includes expected system statistic keys."""
        resp = self.client.get(self.url)
        for key in [
            "total_projects",
            "total_parts",
            "total_users",
            "total_printers",
            "total_jobs",
            "total_storage_mb",
        ]:
            self.assertIn(key, resp.context, f"Missing context key: {key}")

    def test_context_contains_estimation_data(self):
        """Context includes unified queue and estimation breakdown data."""
        resp = self.client.get(self.url)
        for key in [
            "queue_active",
            "queue_waiting",
            "queue_errors",
            "queue_active_count",
            "queue_waiting_count",
            "queue_error_count",
            "parts_estimated",
            "parts_estimating_count",
            "parts_pending_count",
            "parts_error_count",
        ]:
            self.assertIn(key, resp.context, f"Missing context key: {key}")

    def test_context_contains_recent_activity(self):
        """Context includes recent projects, parts, and jobs."""
        resp = self.client.get(self.url)
        self.assertIn("recent_projects", resp.context)
        self.assertIn("recent_parts", resp.context)
        self.assertIn("recent_jobs", resp.context)

    def test_error_parts_displayed(self):
        """Parts with estimation errors appear in queue_errors."""
        self.part.estimation_status = Part.ESTIMATION_ERROR
        self.part.estimation_error = "Test error"
        self.part.save()
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["queue_error_count"], 1)
        self.assertEqual(resp.context["parts_error_count"], 1)
        self.assertEqual(resp.context["queue_errors"][0]["type"], "estimation")

    def test_estimating_parts_displayed(self):
        """Parts actively estimating appear in queue_active."""
        self.part.estimation_status = Part.ESTIMATION_ESTIMATING
        self.part.save()
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["queue_active_count"], 1)
        self.assertEqual(resp.context["parts_estimating_count"], 1)
        self.assertEqual(resp.context["queue_active"][0]["type"], "estimation")

    def test_pending_parts_displayed(self):
        """Parts waiting for estimation appear in queue_waiting."""
        self.part.estimation_status = Part.ESTIMATION_PENDING
        self.part.save()
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["queue_waiting_count"], 1)
        self.assertEqual(resp.context["parts_pending_count"], 1)
        self.assertEqual(resp.context["queue_waiting"][0]["type"], "estimation")

    def test_unauthenticated_denied(self):
        """Unauthenticated users get a 403."""
        self.client.logout()
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)
