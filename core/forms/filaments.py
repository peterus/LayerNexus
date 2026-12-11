"""Filament catalog forms."""

from django import forms

from core.models import Filament

__all__ = ["FilamentForm"]


class FilamentForm(forms.ModelForm):
    """Form for creating or editing a :class:`Filament` catalog entry.

    ``color_hex`` also accepts a leading ``#``; it is stored as upper-case ``RRGGBB``.
    """

    color_hex = forms.CharField(
        max_length=7,
        required=False,
        label="Color",
        help_text="6-digit hex color, e.g. F72323 or #F72323.",
    )

    class Meta:
        model = Filament
        fields = ["name", "color_hex", "orca_filament_profile", "is_active"]

    def clean_color_hex(self) -> str:
        """Strip an optional leading ``#`` and upper-case the value."""
        value = self.cleaned_data.get("color_hex", "").strip()
        return value.removeprefix("#").upper()
