"""Filament catalog views for the LayerNexus application."""

import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, QuerySet
from django.db.models.deletion import ProtectedError
from django.forms import Form
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from core.forms import FilamentForm
from core.mixins import FilamentManageMixin
from core.models import Filament
from core.views.helpers import _trigger_part_estimation

logger = logging.getLogger(__name__)

__all__ = [
    "FilamentListView",
    "FilamentCreateView",
    "FilamentUpdateView",
    "FilamentDeleteView",
]


class FilamentListView(LoginRequiredMixin, ListView):
    """Read-only list of all catalog filaments with their usage count."""

    model = Filament
    template_name = "core/filament_list.html"
    context_object_name = "filaments"

    def get_queryset(self) -> QuerySet[Filament]:
        """Return filaments annotated with the number of parts using them."""
        return Filament.objects.select_related("orca_filament_profile").annotate(part_count=Count("parts"))


class FilamentCreateView(FilamentManageMixin, CreateView):
    """Create a catalog filament."""

    model = Filament
    form_class = FilamentForm
    template_name = "core/filament_form.html"
    success_url = reverse_lazy("core:filament_list")

    def form_valid(self, form: FilamentForm) -> HttpResponse:
        """Save and show a success message."""
        response = super().form_valid(form)
        messages.success(self.request, f"Filament '{self.object.name}' created.")
        return response

    def get_context_data(self, **kwargs) -> dict:
        """Add mode flag for the template."""
        context = super().get_context_data(**kwargs)
        context["is_edit"] = False
        return context


class FilamentUpdateView(FilamentManageMixin, UpdateView):
    """Edit a catalog filament."""

    model = Filament
    form_class = FilamentForm
    template_name = "core/filament_form.html"
    success_url = reverse_lazy("core:filament_list")

    def form_valid(self, form: FilamentForm) -> HttpResponse:
        """Save, re-queue estimates if the Orca profile changed, and show a success message."""
        response = super().form_valid(form)
        if "orca_filament_profile" in form.changed_data:
            # Same rule as a part's filament change: re-queue, or clear when not estimable.
            for part in self.object.parts.select_related("project"):
                if not _trigger_part_estimation(part):
                    part.clear_estimate()
        messages.success(self.request, f"Filament '{self.object.name}' updated.")
        return response

    def get_context_data(self, **kwargs) -> dict:
        """Add mode flag for the template."""
        context = super().get_context_data(**kwargs)
        context["is_edit"] = True
        return context


class FilamentDeleteView(FilamentManageMixin, DeleteView):
    """Delete a catalog filament unless parts still use it."""

    model = Filament
    template_name = "core/filament_confirm_delete.html"
    context_object_name = "filament"
    success_url = reverse_lazy("core:filament_list")

    def get_context_data(self, **kwargs) -> dict:
        """Add the number of parts using the filament."""
        context = super().get_context_data(**kwargs)
        context["used_in_count"] = self.object.parts.count()
        return context

    def form_valid(self, form: Form) -> HttpResponse:
        """Delete the filament, or report an error if parts still use it.

        ``Part.filament`` is ``PROTECT``, so the database enforces the guard and the
        check stays race-safe (a part may be assigned between page load and POST).
        """
        name = self.object.name
        try:
            response = super().form_valid(form)
        except ProtectedError:
            used_count = self.object.parts.count()
            messages.error(
                self.request,
                f"Cannot delete '{name}': it is used by {used_count} part{'s' if used_count != 1 else ''} "
                "— deactivate it instead of deleting.",
            )
            return redirect(self.success_url)
        messages.success(self.request, f"Filament '{name}' deleted.")
        return response
