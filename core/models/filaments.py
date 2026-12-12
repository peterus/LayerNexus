"""Filament catalog model for the LayerNexus application."""

from __future__ import annotations

from django.core.validators import RegexValidator
from django.db import models


class FilamentQuerySet(models.QuerySet["Filament"]):
    """Custom queryset for :class:`Filament`."""

    def active(self) -> FilamentQuerySet:
        """Return only filaments that are still in use (``is_active``)."""
        return self.filter(is_active=True)


class Filament(models.Model):
    """A filament in the built-in catalog.

    Links a named filament and its display color to an OrcaSlicer filament
    profile, which is used when slicing parts that use this filament.
    """

    name = models.CharField(max_length=255, unique=True, help_text="Unique display name of the filament.")
    color_hex = models.CharField(
        max_length=6,
        blank=True,
        validators=[RegexValidator(r"^[0-9A-Fa-f]{6}$", "Enter a 6-digit hex color without '#'.")],
        help_text="Display color as 6-digit hex without '#' (e.g. F72323).",
    )
    orca_filament_profile = models.ForeignKey(
        "OrcaFilamentProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="filaments",
        help_text="OrcaSlicer filament profile used when slicing with this filament.",
    )
    is_active = models.BooleanField(default=True, help_text="Inactive filaments are hidden from selection lists.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = FilamentQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        permissions = [("can_manage_filaments", "Can create, edit, and delete filaments")]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        """Normalise ``color_hex`` to upper-case so admin and every ModelForm store the same form."""
        super().clean()
        self.color_hex = self.color_hex.upper()

    @property
    def material(self) -> str:
        """Material type (e.g. PETG) taken from the linked Orca profile, or an empty string."""
        if self.orca_filament_profile is None:
            return ""
        return self.orca_filament_profile.first_filament_type or ""

    @property
    def css_hex(self) -> str:
        """Color as CSS hex string (e.g. ``#F72323``), or an empty string."""
        return f"#{self.color_hex.upper()}" if self.color_hex else ""
