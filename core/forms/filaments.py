"""Filament catalog forms."""

from django import forms
from django.db import models

from core.models import Filament, OrcaFilamentProfile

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

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Restrict the Orca profile choices to ones usable for slicing.

        Usable means resolved and instantiable; the instance's current profile always stays
        selectable so that editing never silently drops it.
        """
        super().__init__(*args, **kwargs)
        usable = models.Q(state=OrcaFilamentProfile.STATE_RESOLVED, instantiation=True)
        current_pk = self.instance.orca_filament_profile_id if self.instance else None
        if current_pk is not None:
            usable |= models.Q(pk=current_pk)
        self.fields["orca_filament_profile"].queryset = OrcaFilamentProfile.objects.filter(usable)

    def clean_color_hex(self) -> str:
        """Strip an optional leading ``#`` and upper-case the value."""
        value = self.cleaned_data.get("color_hex", "").strip()
        return value.removeprefix("#").upper()

    def clean_name(self) -> str:
        """Reject a name that equals another filament's name ignoring case.

        An unchanged name is not re-checked, so legacy case-variant duplicates stay editable.
        """
        name = self.cleaned_data["name"]
        if self.instance.pk and name.casefold() == self.instance.name.casefold():
            return name
        if Filament.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A filament with this name already exists.")
        return name
