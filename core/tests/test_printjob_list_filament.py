"""Tests for the Filament column and filter on the print job list."""

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import Filament, Part, PrintJob, PrintJobPart, PrintJobPlate, SpoolmanFilamentMapping
from core.services.filament_display import filament_badges, filament_label, safe_hex
from core.tests.mixins import TestDataMixin, complete_plate


class FilamentDisplayHelperTests(TestCase):
    """Tests for the shared label / hex helpers."""

    def test_safe_hex_accepts_with_and_without_hash(self):
        self.assertEqual(safe_hex("ff0000"), "#ff0000")
        self.assertEqual(safe_hex("#00AaFF"), "#00AaFF")

    def test_safe_hex_rejects_invalid(self):
        for value in ("", "red", "#fff", "ff00zz", "#ff0000;background:url(x)", "ff00001", None):
            self.assertEqual(safe_hex(value), "", value)

    def test_safe_hex_rejects_non_hex(self):
        for value in ("red", "#12345", "12345g", "#1234567", "javascript:x"):
            self.assertEqual(safe_hex(value), "", value)

    def test_filament_label_is_name_or_empty(self):
        self.assertEqual(filament_label(Filament(name="Galaxy Black PLA")), "Galaxy Black PLA")
        self.assertEqual(filament_label(None), "")

    def test_filament_badges_skips_parts_without_filament(self):
        filament = Filament.objects.create(name="Red", color_hex="ff0000")
        badges = filament_badges([Part(name="a", filament=filament), Part(name="b"), Part(name="c", filament=filament)])
        self.assertEqual(badges, [{"label": "Red", "hex": "#FF0000"}])


@override_settings(ALLOWED_HOSTS=["testserver"])
class PrintJobListFilamentTests(TestDataMixin, TestCase):
    """Filament column and multi-select filter."""

    def setUp(self):
        super().setUp()
        self.client.login(username="testuser", password="testpass123")
        self.url = reverse("core:printjob_list")
        SpoolmanFilamentMapping.objects.create(
            spoolman_filament_id=1, spoolman_filament_name="Galaxy Black PLA", spoolman_color_hex="112233"
        )
        SpoolmanFilamentMapping.objects.create(
            spoolman_filament_id=2, spoolman_filament_name="Signal Red PETG", spoolman_color_hex="ff0000"
        )
        self.fil_a = Filament.objects.create(name="Galaxy Black PLA", color_hex="112233")
        self.fil_b = Filament.objects.create(name="Signal Red PETG", color_hex="ff0000")
        self.part_a = Part.objects.create(
            project=self.project,
            quantity=1,
            name="PA",
            material="PLA",
            color="black",
            spoolman_filament_id=1,
            filament=self.fil_a,
        )
        self.part_b = Part.objects.create(
            project=self.project,
            quantity=1,
            name="PB",
            material="PETG",
            color="red",
            spoolman_filament_id=2,
            filament=self.fil_b,
        )
        self.part_none = Part.objects.create(
            project=self.project, quantity=1, name="PN", material="ABS", color="#abcdef"
        )
        self.job_a = PrintJob.objects.create(name="JobA")
        self.job_b = PrintJob.objects.create(name="JobB")
        self.job_mixed = PrintJob.objects.create(name="JobMixed")
        self.job_none = PrintJob.objects.create(name="JobNone")
        PrintJobPart.objects.create(print_job=self.job_a, part=self.part_a)
        PrintJobPart.objects.create(print_job=self.job_b, part=self.part_b)
        PrintJobPart.objects.create(print_job=self.job_mixed, part=self.part_a)
        PrintJobPart.objects.create(print_job=self.job_mixed, part=self.part_b)
        PrintJobPart.objects.create(print_job=self.job_none, part=self.part_none)

    def _jobs(self, **params):
        resp = self.client.get(self.url, params)
        self.assertEqual(resp.status_code, 200)
        return list(resp.context["print_jobs"])

    def test_column_renders_name_and_color(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, "Galaxy Black PLA")
        self.assertContains(resp, "Signal Red PETG")
        self.assertContains(resp, "--swatch: #112233")
        self.assertContains(resp, "--swatch: #FF0000")

    def test_multiple_filaments_multiple_badges(self):
        job = next(j for j in self._jobs() if j.pk == self.job_mixed.pk)
        self.assertEqual([b["label"] for b in job.filament_badges], ["Galaxy Black PLA", "Signal Red PETG"])

    def test_duplicate_filament_in_job_shown_once(self):
        other = Part.objects.create(
            project=self.project, quantity=1, name="PA2", material="PLA", spoolman_filament_id=1, filament=self.fil_a
        )
        PrintJobPart.objects.create(print_job=self.job_a, part=other)
        job = next(j for j in self._jobs() if j.pk == self.job_a.pk)
        self.assertEqual(len(job.filament_badges), 1)

    def test_part_without_filament_has_no_badge(self):
        job = next(j for j in self._jobs() if j.pk == self.job_none.pk)
        self.assertEqual(job.filament_badges, [])

    def test_badges_sorted_by_label_regardless_of_part_order(self):
        job = PrintJob.objects.create(name="Reverse")
        PrintJobPart.objects.create(print_job=job, part=self.part_b)
        PrintJobPart.objects.create(print_job=job, part=self.part_a)
        found = next(j for j in self._jobs() if j.pk == job.pk)
        self.assertEqual([b["label"] for b in found.filament_badges], ["Galaxy Black PLA", "Signal Red PETG"])

    def test_invalid_hex_not_rendered(self):
        Filament.objects.filter(pk=self.fil_a.pk).update(color_hex="red;background:url(x)")
        resp = self.client.get(self.url)
        self.assertNotContains(resp, "background:url")
        self.assertNotContains(resp, "--swatch: red")
        self.assertContains(resp, "Galaxy Black PLA")

    def test_filter_single(self):
        self.assertEqual({j.pk for j in self._jobs(filament="1")}, {self.job_a.pk, self.job_mixed.pk})

    def test_filter_multiple_is_or(self):
        pks = {j.pk for j in self._jobs(filament=["1", "2"])}
        self.assertEqual(pks, {self.job_a.pk, self.job_b.pk, self.job_mixed.pk})

    def test_filter_none_option(self):
        self.assertEqual([j.pk for j in self._jobs(filament="none")], [self.job_none.pk])

    def test_filter_none_excludes_jobs_without_parts(self):
        PrintJob.objects.create(name="EmptyDraft")
        self.assertEqual([j.pk for j in self._jobs(filament="none")], [self.job_none.pk])
        pks = {j.pk for j in self._jobs(filament=["none", "1"])}
        self.assertEqual(pks, {self.job_none.pk, self.job_a.pk, self.job_mixed.pk})

    def test_filter_combined_with_status(self):
        self.job_a.status = PrintJob.STATUS_SLICED
        self.job_a.save()
        complete_plate(PrintJobPlate.objects.create(print_job=self.job_a, plate_number=1), self.printer)
        self.assertEqual([j.pk for j in self._jobs(filament="1", status="completed")], [self.job_a.pk])

    def test_invalid_filament_ignored(self):
        resp = self.client.get(self.url, {"filament": ["abc", "9" * 30, "-1"]})
        self.assertEqual(len(resp.context["print_jobs"]), 4)
        self.assertFalse(resp.context["filters_active"])

    def test_options_only_filaments_in_jobs(self):
        SpoolmanFilamentMapping.objects.create(spoolman_filament_id=3, spoolman_filament_name="Unused")
        resp = self.client.get(self.url)
        values = [o["value"] for o in resp.context["filament_options"]]
        self.assertEqual(values, ["1", "2", "none"])
        self.assertNotContains(resp, "Unused")

    def test_filter_persisted_and_reset(self):
        self.client.get(self.url, {"filament": "2"})
        resp = self.client.get(self.url)
        self.assertRedirects(resp, f"{self.url}?filament=2", fetch_redirect_response=False)
        self.client.get(self.url, {"reset": "1"})
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_saved_filament_no_longer_in_jobs_discarded(self):
        self.client.get(self.url, {"filament": ["1", "2"]})
        PrintJobPart.objects.filter(part=self.part_b).delete()
        resp = self.client.get(self.url)
        self.assertRedirects(resp, f"{self.url}?filament=1", fetch_redirect_response=False)

    def test_pagination_keeps_filament(self):
        for i in range(30):
            job = PrintJob.objects.create(name=f"Bulk{i}")
            PrintJobPart.objects.create(print_job=job, part=self.part_a)
        resp = self.client.get(self.url, {"filament": "1"})
        self.assertContains(resp, "page=2&amp;filament=1")

    def test_query_count_constant(self):
        with CaptureQueriesContext(connection) as small:
            self.client.get(self.url)
        for i in range(10):
            job = PrintJob.objects.create(name=f"Extra {i}")
            PrintJobPart.objects.create(print_job=job, part=self.part_a)
            PrintJobPart.objects.create(print_job=job, part=self.part_b)
        with CaptureQueriesContext(connection) as large:
            self.client.get(self.url)
        self.assertEqual(len(small), len(large))
