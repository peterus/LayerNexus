"""Data migration granting the filament catalog permissions to the role groups."""

from django.apps import apps as global_apps
from django.db import migrations

MANAGE_CODENAMES = [
    "can_manage_filaments",
    "add_filament",
    "change_filament",
    "delete_filament",
    "view_filament",
]


def grant_filament_permissions(apps, schema_editor):
    """Give Admin and Operator full filament rights and Designer read access."""
    from django.contrib.auth.management import create_permissions

    # Permissions are normally created by post_migrate, which has not fired yet.
    create_permissions(global_apps.get_app_config("core"), apps=apps, verbosity=0)

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")

    def perms(codenames):
        return Permission.objects.filter(content_type__app_label="core", codename__in=codenames)

    for name, codenames in (
        ("Admin", MANAGE_CODENAMES),
        ("Operator", MANAGE_CODENAMES),
        ("Designer", ["view_filament"]),
    ):
        group = Group.objects.filter(name=name).first()
        if group is not None:
            group.permissions.add(*perms(codenames))


class Migration(migrations.Migration):
    """Grant filament permissions to the role groups."""

    dependencies = [
        ("core", "0047_filament_catalog"),
    ]

    operations = [
        migrations.RunPython(grant_filament_permissions, migrations.RunPython.noop),
    ]
