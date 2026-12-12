"""Delete the stale content type of the removed ``SpoolmanFilamentMapping`` model.

Dropping the model in ``0050`` leaves its ``ContentType`` behind, together with its
permissions (including ``can_manage_filament_mappings``) and their group links. Deleting
the content type cascades to all of them. Reverse is a no-op.
"""

from django.db import migrations


def remove_stale_contenttype(apps, schema_editor) -> None:
    """Delete the ``core.spoolmanfilamentmapping`` content type if present."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    ContentType.objects.filter(app_label="core", model="spoolmanfilamentmapping").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0050_remove_spoolman"),
    ]

    operations = [
        migrations.RunPython(remove_stale_contenttype, migrations.RunPython.noop),
    ]
