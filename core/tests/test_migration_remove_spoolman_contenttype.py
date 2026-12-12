"""Tests for the stale-content-type cleanup (``0051_remove_spoolman_contenttype``)."""

from __future__ import annotations

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("core", "0050_remove_spoolman")]
AFTER = [("core", "0051_remove_spoolman_contenttype")]


class RemoveSpoolmanContentTypeTests(TransactionTestCase):
    """The leftover content type, its permissions and group links vanish at ``0051``."""

    def setUp(self) -> None:
        super().setUp()
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        self.apps = executor.loader.project_state(BEFORE).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def _run(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(AFTER)

    def test_stale_contenttype_permission_and_group_link_are_removed(self) -> None:
        """Deleting the content type cascades to its permission and the group links."""
        ContentType = self.apps.get_model("contenttypes", "ContentType")
        Permission = self.apps.get_model("auth", "Permission")
        Group = self.apps.get_model("auth", "Group")
        stale = ContentType.objects.create(app_label="core", model="spoolmanfilamentmapping")
        perm = Permission.objects.create(
            content_type=stale, codename="can_manage_filament_mappings", name="Can manage filament mappings"
        )
        group = Group.objects.create(name="Legacy Operator")
        group.permissions.add(perm)
        keep = ContentType.objects.create(app_label="core", model="unrelatedkeep")

        self._run()

        self.assertFalse(ContentType.objects.filter(app_label="core", model="spoolmanfilamentmapping").exists())
        self.assertFalse(Permission.objects.filter(codename="can_manage_filament_mappings").exists())
        self.assertEqual(group.permissions.count(), 0)
        self.assertTrue(ContentType.objects.filter(pk=keep.pk).exists())

    def test_runs_cleanly_without_stale_contenttype(self) -> None:
        """A database that never had the content type migrates without error."""
        self._run()
