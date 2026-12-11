"""Filament catalog URL patterns."""

from django.urls import path

from core.views import FilamentCreateView, FilamentDeleteView, FilamentListView, FilamentUpdateView

urlpatterns = [
    path("filaments/", FilamentListView.as_view(), name="filament_list"),
    path("filaments/new/", FilamentCreateView.as_view(), name="filament_create"),
    path("filaments/<int:pk>/edit/", FilamentUpdateView.as_view(), name="filament_update"),
    path("filaments/<int:pk>/delete/", FilamentDeleteView.as_view(), name="filament_delete"),
]
