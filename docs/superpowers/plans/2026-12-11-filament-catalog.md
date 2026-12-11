# Filament-Katalog statt Spoolman (Bambu-P2S Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Spoolman-Anbindung vollständig entfernen und durch ein LayerNexus-eigenes Modell `Filament` (Name, Farbe, Orca-Filamentprofil) ersetzen, auf das Teile per FK verweisen — bestehende Zuordnungen werden per Datenmigration übernommen.

**Architecture:** Drei Migrationen in Reihe: (1) Schema anlegen (`Filament`, `Part.filament`, Permission + Gruppen), (2) Daten übernehmen (Mappings + freie Material/Farbe-Paare → `Filament`), (3) Altlasten droppen (`Part.spoolman_filament_id`, `Part.color`, `Part.material`, `SpoolmanFilamentMapping`). Dazwischen werden alle Leser von `spoolman_filament_id` auf `part.filament` umgestellt. `Filament` ist die einzige Wahrheit für Material + Farbe eines Teils.

**Tech Stack:** Django 6.1, DRF (`/api/v1/`), SQLite, Bootstrap 5.3, Django-Testrunner, uv.

**Spec:** `docs/superpowers/specs/2026-12-11-bambu-p2s-design.md` (Abschnitt „Filament-Katalog statt Spoolman“, Phase 1)

## Global Constraints

- Alle Regeln aus `CLAUDE.md`: doppelte Anführungszeichen, f-Strings, Type-Hints, Google-Docstrings, CBVs, ORM, explizite `related_name`, `__str__`, `Meta.ordering`.
- RBAC: jede schreibende View braucht einen Rollen-Mixin aus `core/mixins.py` (`raise_exception = True`).
- Migrationen nur via `uv run python manage.py makemigrations core --name <name>` (Datenmigration: `--empty --name …`, dann `RunPython` ergänzen); nie generierte Operationen von Hand ändern.
- Tests: `export DEBUG=1`, `uv run python manage.py test core`; Coverage-Gate ≥ 55 %; `uv run ruff check . && uv run ruff format --check .`; `makemigrations --check --dry-run` muss am Ende sauber sein.
- Ein PR für die ganze Phase, Titel: `feat(filaments)!: replace Spoolman with a built-in filament catalog` (Breaking: API-Feld `spoolman_filament_id` → `filament`, Endpoint `spoolman-filaments` → `filaments`). Squash-Commit-Body muss `BREAKING CHANGE: …` enthalten.
- Katalog wird **geteilt**, nie kopiert: `deep_copy()`/`_create_copy()` übernehmen nur die FK-Referenz.
- Letzte bestehende Migration: `0046_printjob_closed`.

## Review Focus

- **Spoolman-Mapping ohne Namen** (`spoolman_filament_name=""`): Migration erzeugt trotzdem einen benennbaren Eintrag (`f"Filament #{spoolman_filament_id}"`), kein leerer Name. → Test in Task 2.
- **Teile mit Spoolman-ID ohne Mapping**: bekommen `filament=None`, Migration loggt die Part-PKs, bricht nicht ab. → Test in Task 2.
- **Freie Farbe ist kein Hex** (`part.color="red"`): `color_hex` bleibt leer, Farbe landet im Namen; ungültiger Hex darf nie in ein `style=` gelangen. → Test in Task 2 + `safe_hex`-Test in Task 3.
- **Filament löschen, das Teile verwenden**: wird verweigert (`PROTECT`) mit verständlicher Meldung statt 500; Weg ist „deaktivieren“. → Test in Task 5.
- **Inaktives Filament an bestehendem Teil**: Teil-Formular zeigt es weiterhin als aktuelle Auswahl (sonst geht die Zuordnung beim Speichern verloren), bietet es aber neuen Teilen nicht an. → Test in Task 4.

---

## File Structure

| Datei | Verantwortung |
|---|---|
| `core/models/filaments.py` (neu) | `Filament`-Modell (+ QuerySet `active()`) |
| `core/models/parts.py` | `Part.filament` FK; Spoolman/color/material-Felder fallen in Task 7 weg |
| `core/migrations/0047_filament_catalog.py` | Schema (generiert) |
| `core/migrations/0048_filament_permissions.py` | Gruppenrechte für `can_manage_filaments` (RunPython) |
| `core/migrations/0049_migrate_spoolman_filaments.py` | Datenübernahme (RunPython) |
| `core/migrations/0050_remove_spoolman.py` | Altfelder/Modell droppen (generiert) |
| `core/services/filament_display.py` | Label/Hex/Badges — neu auf `Filament` |
| `core/views/filaments.py` (neu), `core/urls/filaments.py` (neu), `core/forms/filaments.py` (neu), Templates `filament_list.html`, `filament_form.html`, `filament_confirm_delete.html` | Katalog-CRUD |
| `core/mixins.py` | `FilamentMappingManageMixin` → `FilamentManageMixin` |
| gelöscht in Task 7 | `core/models/spoolman.py`, `core/services/spoolman.py`, `core/views/materials.py`, `core/urls/materials.py`, Spoolman-Routen in `core/urls/services.py`, `materialprofile_list.html`, `test_services_spoolman.py`, `docs/integrations/spoolman.md` |

---

### Task 1: `Filament`-Modell, `Part.filament`, Permission

**Files:**
- Create: `core/models/filaments.py`, `core/tests/test_models_filament.py`
- Modify: `core/models/__init__.py`, `core/models/parts.py` (Feld neben `spoolman_filament_id`, ~Z. 120), `core/admin.py`, `core/mixins.py:58`
- Create (generiert): `core/migrations/0047_filament_catalog.py`, `core/migrations/0048_filament_permissions.py`

**Interfaces:**
- Produces:
  - `Filament(name: CharField(255, unique), color_hex: CharField(6, blank, RegexValidator r"^[0-9A-Fa-f]{6}$"), orca_filament_profile: FK OrcaFilamentProfile SET_NULL null blank related_name="filaments", is_active: BooleanField(default=True), created_at, updated_at)`; `Meta.ordering = ["name"]`; `Meta.permissions = [("can_manage_filaments", "Can create, edit, and delete filaments")]`; `__str__` → `name`.
  - `Filament.objects.active() -> QuerySet[Filament]`.
  - `Filament.material -> str` (Property): `orca_filament_profile.first_filament_type or ""`.
  - `Filament.css_hex -> str` (Property): `f"#{color_hex.upper()}"` oder `""`.
  - `Part.filament: FK Filament, on_delete=PROTECT, null=True, blank=True, related_name="parts"`.
  - `FilamentManageMixin` in `core/mixins.py` mit `permission_required = "core.can_manage_filaments"` (ersetzt `FilamentMappingManageMixin`; der alte Name bleibt bis Task 7 als Alias, damit `SaveFilamentMappingView` weiterläuft).

- [ ] **Step 1: Tests schreiben** (`core/tests/test_models_filament.py`)
  - `test_str_returns_name`
  - `test_ordering_by_name`: `["b", "A"]` angelegt → `list(Filament.objects.values_list("name", flat=True)) == ["A", "b"]` (SQLite-Default-Collation: Großbuchstaben zuerst)
  - `test_color_hex_rejects_invalid`: `Filament(name="x", color_hex="red").full_clean()` → `ValidationError` auf `color_hex`; `"F72323"` ok
  - `test_css_hex`: `color_hex="f72323"` → `"#F72323"`; leer → `""`
  - `test_material_from_profile`: Profil mit `settings={"filament_type": ["PETG"]}` → `"PETG"`; ohne Profil → `""`
  - `test_active_queryset_excludes_inactive`
  - `test_part_filament_protect`: Teil verweist auf Filament → `filament.delete()` wirft `ProtectedError`
  - `test_operator_and_admin_get_manage_permission_designer_does_not`: Gruppen aus `0002_create_role_groups` + `0048` → `Group("Operator").permissions` enthält `can_manage_filaments` und `add/change/delete/view_filament`; `Designer` nur `view_filament`.
- [ ] **Step 2:** `uv run python manage.py test core.tests.test_models_filament` → FAIL (ImportError).
- [ ] **Step 3:** Modell + Re-Export + `Part.filament` + Admin (`FilamentAdmin`: list_display name/color_hex/orca_filament_profile/is_active, list_filter is_active, search name) + Mixin. Dann `makemigrations core --name filament_catalog`; dann `makemigrations core --empty --name filament_permissions` und `RunPython` ergänzen, das den Gruppen Admin/Operator `can_manage_filaments` + `add/change/delete/view_filament` und Designer `view_filament` gibt (Muster: `0002_create_role_groups.py`; vorher `create_permissions(apps.get_app_config("core"))`-Äquivalent über `django.contrib.auth.management.create_permissions` aufrufen, da Permissions erst post_migrate entstehen). Reverse: `RunPython.noop`.
- [ ] **Step 4:** Test-Modul → PASS; `makemigrations --check --dry-run` → „No changes detected“.
- [ ] **Step 5:** Commit `feat(filaments): add Filament catalog model and Part.filament`.

---

### Task 2: Datenübernahme Spoolman → Filament

**Files:**
- Create (via `--empty`): `core/migrations/0049_migrate_spoolman_filaments.py`
- Create: `core/tests/test_migration_spoolman_filaments.py` (Muster: `core/tests/test_migration_object_ids.py`, `TransactionTestCase` + `MigrationExecutor`, BEFORE = `0048_filament_permissions`, AFTER = `0049_migrate_spoolman_filaments`)

**Interfaces:**
- Consumes: Task-1-Modelle (über `apps.get_model`, nie direkte Imports).
- Produces: `migrate_forward(apps, schema_editor) -> None` im Migrationsmodul; Reverse `RunPython.noop`.

Regeln (in dieser Reihenfolge, deterministisch nach `pk`):
1. Jede `SpoolmanFilamentMapping` → `Filament(name=spoolman_filament_name or f"Filament #{spoolman_filament_id}", color_hex=<spoolman_color_hex ohne "#", nur wenn 6 Hex-Zeichen, sonst "">, orca_filament_profile=<übernommen>)`. Namenskollision → Suffix `f" ({spoolman_filament_id})"`.
2. Teile mit `spoolman_filament_id`, zu dem ein Mapping existiert → `filament` = dessen Eintrag.
3. Teile mit `spoolman_filament_id` ohne Mapping → `filament=None`; Part-PKs via `logging.getLogger(__name__).warning` ausgeben.
4. Teile ohne `spoolman_filament_id`, aber mit `material` oder `color` → je distinktem `(material.strip(), color.strip())` ein `Filament`: `name = " ".join(v for v in (material, color) if v)`, `color_hex` = `color` falls 6-stelliges Hex (optional mit `#`), sonst `""`; kein Profil. Namenskollision mit Regel 1 → vorhandenen Eintrag nur wiederverwenden, wenn `color_hex` gleich ist, sonst Suffix `" (2)"`, `" (3)"`, ….
5. Teile ohne alles → `filament=None`.

- [ ] **Step 1: Tests schreiben** — je ein Test pro Regel 1–5, plus:
  - `test_mapping_without_name_gets_placeholder_name` → `"Filament #42"`
  - `test_non_hex_free_color_goes_into_name_not_hex`: `material="PLA", color="red"` → `name="PLA red"`, `color_hex=""`
  - `test_hash_prefixed_hex_is_normalized`: `color="#ff0000"` → `color_hex="ff0000"`
  - `test_two_parts_same_material_color_share_one_filament`
- [ ] **Step 2:** Test-Modul → FAIL.
- [ ] **Step 3:** `makemigrations core --empty --name migrate_spoolman_filaments`, `migrate_forward` implementieren.
- [ ] **Step 4:** Test-Modul → PASS; Gesamtsuite läuft weiter grün (Altfelder existieren noch).
- [ ] **Step 5:** Commit `feat(filaments): migrate Spoolman mappings and free part colors into the catalog`.

---

### Task 3: Leser im Backend umstellen (Slicing, Anforderungen, Anzeige-Service)

**Files:**
- Modify: `core/services/filament_display.py`, `core/services/slicing_worker.py:330-341, 491-500`, `core/models/projects.py:761-…` (`filament_requirements`), `core/models/parts.py:~410` (`_create_copy`), `core/views/dashboard.py:275` (Material-Statistik)
- Test: `core/tests/test_services.py`, `core/tests/test_estimation.py` (oder wo `_estimate_part_in_background` getestet wird), `core/tests/test_api_requirements.py`, `core/tests/test_deep_copy.py`, `core/tests/test_views_dashboard.py`, `core/tests/test_printjob_list_filament.py` (Service-Teil)

**Interfaces:**
- Consumes: `Filament`, `Part.filament`, `Filament.material`, `Filament.css_hex`.
- Produces (`core/services/filament_display.py`):
  - `safe_hex(value: str) -> str` (unverändert: striktes `#RRGGBB` oder `""`)
  - `filament_label(filament: Filament | None) -> str` → `filament.name` oder `""`
  - `filament_badges(parts: Iterable[Part]) -> list[dict[str, str]]` → distinkte `{"label": name, "hex": css_hex}` nach `filament_id`, sortiert nach Label; Teile ohne Filament werden ausgelassen. (`mapping_lookup` entfällt; Aufrufer müssen `select_related("filament")` nutzen.)
  - `Project.filament_requirements()` gruppiert nach `filament_id`; Einträge behalten ihre bisherigen Schlüssel (`name`, `color`, `material`, Gramm/Meter-Summen), `name`/`color`/`material` kommen aus `Filament` (`color` = `css_hex` ohne `#`, wie bisher im Template genutzt), Gruppe „ohne Filament“ mit `name="—"`.
  - Slicing: Profil = `part.filament.orca_filament_profile` (Schätzung) bzw. vom ersten Job-Teil (Job-Slice); `select_related("part__filament__orca_filament_profile")`.
  - Dashboard: `material_breakdown` gruppiert nach `filament__orca_filament_profile` → Material; Teile ohne Filament als „—“.

- [ ] **Step 1:** Bestehende Tests der genannten Module von `spoolman_filament_id`/`SpoolmanFilamentMapping` auf `Filament`-Fixtures umschreiben; neu: `test_filament_badges_skips_parts_without_filament`, `test_requirements_group_by_filament`, `test_estimate_uses_part_filament_profile`, `test_job_slice_uses_first_part_filament_profile`, `test_copy_keeps_filament_reference` (Kopie zeigt auf **dasselbe** `Filament`, `Filament.objects.count()` unverändert), `test_safe_hex_rejects_non_hex`.
- [ ] **Step 2:** Diese Module → FAIL.
- [ ] **Step 3:** Umstellen wie oben.
- [ ] **Step 4:** Module → PASS.
- [ ] **Step 5:** Commit `refactor(filaments): resolve filament data from the catalog in services and models`.

---

### Task 4: Teil-Formular und Teil-/Projekt-/Job-Views umstellen

**Files:**
- Modify: `core/forms/parts.py:31-39`, `core/views/parts.py` (`_SpoolmanFilamentMixin` 45-110 entfernen, `PartCreateView`, `PartUpdateView`, `PartDetailView` 135-167), `core/views/projects.py:88-120`, `core/views/print_jobs.py` (210-248, 397-406, 646, 740-807), Templates `part_form.html:34-57`, `part_detail.html:107-122`, `project_detail.html:163-197, 329-339`, `printjob_detail.html:251-262`, `printjob_list.html:67-70, 129`
- Test: `core/tests/test_views_parts.py`, `core/tests/test_views_jobs.py`, `core/tests/test_printjob_list_filament.py`, `core/tests/test_views_projects.py` (bzw. wo `ProjectDetailView` getestet wird)

**Interfaces:**
- Consumes: Task 3 (`filament_badges`, `filament_label`, `filament_requirements`).
- Produces:
  - `PartForm.filament`: `ModelChoiceField`, Queryset = `Filament.objects.active()` **plus** das aktuell zugeordnete Filament der Instanz (auch wenn inaktiv), `required=False`, Label „Filament“. Felder `color`, `material`, `spoolman_filament_id` raus aus `Meta.fields`.
  - Filament-Wechsel beim Update löst weiterhin die Neuschätzung aus (bisher Z. 252, jetzt Vergleich `filament_id`).
  - Job-Filter `?filament=<id>|none` und alle Gruppierungen (`AddPartToJobView`, `CreateJobsFromProjectView`: Schlüssel `(preset, filament_id)`, Jobname enthält `filament.name`) laufen über `filament_id`.
  - Farb-Swatches in Templates nur über `css_hex` bzw. `safe_hex` (nie Rohwerte in `style=`); kein Inline-JS mehr in `part_form.html` (Swatch-JS entfällt).

- [ ] **Step 1:** Tests umschreiben/ergänzen: `test_part_form_offers_only_active_filaments`, `test_part_form_keeps_inactive_current_filament` (Review Focus), `test_filament_change_triggers_reestimate`, `test_add_part_with_other_filament_is_blocked`, `test_create_jobs_groups_by_filament`, `test_job_list_filter_by_filament_and_none`, `test_project_detail_shows_filament_swatch`.
- [ ] **Step 2:** → FAIL.
- [ ] **Step 3:** Umstellen.
- [ ] **Step 4:** → PASS; `grep -rn "spoolman" core/views core/forms core/templates/core/part_* core/templates/core/project_detail.html core/templates/core/printjob_*` → leer.
- [ ] **Step 5:** Commit `refactor(filaments): pick filaments from the catalog in part, project and job views`.

---

### Task 5: Katalog-Oberfläche (CRUD)

**Files:**
- Create: `core/forms/filaments.py` (`FilamentForm`), `core/views/filaments.py`, `core/urls/filaments.py` (`app_name` analog bestehender URL-Module), Templates `core/templates/core/filament_list.html`, `filament_form.html`, `filament_confirm_delete.html`, `core/tests/test_views_filaments.py`
- Modify: `core/urls/__init__.py` bzw. `layernexus/urls.py` (Einbindung wie andere Domänen), `core/views/__init__.py`, `core/templates/core/base.html:69` (Nav „Materials (Spoolman)“ → „Filaments“), `core/templates/core/orcafilamentprofile_confirm_delete.html:13` (Text: „…von Filamenten im Katalog verwendet“)

**Interfaces:**
- Consumes: `Filament`, `FilamentManageMixin`.
- Produces: URL-Namen `filament_list` (LoginRequired, read-only), `filament_create`, `filament_update`, `filament_delete` (alle `FilamentManageMixin`). Liste zeigt Swatch, Name, Material, Profil-Link, Anzahl Teile (`annotate(Count("parts"))`), Aktiv-Status; Buttons nur bei `perms.core.can_manage_filaments`. `FilamentForm`: Felder `name, color_hex, orca_filament_profile, is_active`; `color_hex` akzeptiert auch `#RRGGBB` (in `clean_color_hex` normalisiert, Upper-Case gespeichert). Löschen eines verwendeten Filaments → `ProtectedError` abfangen, `messages.error` („wird von N Teilen verwendet — deaktivieren statt löschen“), Redirect auf Liste.

- [ ] **Step 1:** Tests: `test_list_visible_to_designer_without_edit_buttons`, `test_designer_cannot_create_403`, `test_operator_can_create_update`, `test_color_hex_with_hash_is_normalized`, `test_delete_unused_filament`, `test_delete_used_filament_shows_error_and_keeps_it` (Review Focus), `test_nav_links_filaments`.
- [ ] **Step 2:** → FAIL.
- [ ] **Step 3:** Implementieren (Bootstrap 5.3, `base.html` erweitern, kein Inline-CSS/JS — Swatch über bestehende CSS-Klasse oder eine neue in `static/css/`, Farbe per `style="background:{{ f.css_hex }}"` ist im Projekt etabliert und bleibt erlaubt, aber nur mit validiertem `css_hex`).
- [ ] **Step 4:** → PASS.
- [ ] **Step 5:** Commit `feat(filaments): add filament catalog pages`.

---

### Task 6: REST-API umstellen

**Files:**
- Modify: `core/api/serializers.py:112-114, 199`, `core/api/views.py:307-371, 384, 586`, `core/api/urls.py:34`
- Test: `core/tests/test_api_lookups.py`, `core/tests/test_api_requirements.py`, API-Teil-Tests (wo `PartSerializer` getestet wird)

**Interfaces:**
- Produces:
  - `PartSerializer`: Feld `filament` (`PrimaryKeyRelatedField`, `queryset=Filament.objects.all()`, `allow_null=True`, `required=False`); `color`, `material`, `spoolman_filament_id` entfernt.
  - `FilamentSerializer`: `id, name, color_hex, material (read-only), orca_filament_profile, is_active`.
  - `FilamentViewSet(ReadOnlyModelViewSet)`, Permission `ReadOrProjectManage` (wie bisher), registriert als `filaments`; `spoolman-filaments` entfällt.
  - `ProjectViewSet.validate`: Meldung „Missing filament.“ statt „Missing Spoolman filament id.“
  - `PartViewSet.search_fields`: `["name", "filament__name"]`.

- [ ] **Step 1:** Tests umschreiben: `test_part_create_with_filament`, `test_part_filament_invalid_pk_400`, `test_filaments_endpoint_lists_catalog`, `test_spoolman_endpoint_gone_404`, `test_validate_reports_missing_filament`, `test_part_search_by_filament_name`.
- [ ] **Step 2:** → FAIL. **Step 3:** umstellen. **Step 4:** → PASS.
- [ ] **Step 5:** Commit `feat(api)!: expose the filament catalog instead of Spoolman fields`.

---

### Task 7: Spoolman ausbauen

**Files:**
- Modify: `core/models/parts.py` (Felder `spoolman_filament_id`, `color`, `material` entfernen; `_create_copy` bereinigen), `core/models/__init__.py`, `core/admin.py:204-205` (`PartAdmin`: `filament` statt color/material) und `:666` (Mapping-Admin weg), `core/mixins.py` (Alias `FilamentMappingManageMixin` weg), `core/templatetags/core_tags.py:165` (`mapping_profile_id` weg; `dict_get` nur entfernen, wenn unbenutzt), `core/views/__init__.py`, `core/urls/services.py:20-27`, `layernexus/settings.py:263-265`, `Dockerfile:63`, `docker-compose.yml:23, 69-74, 81`, `.env.example:5`, `README.md`, `CLAUDE.md` (Spoolman-Erwähnungen, Mixin-Liste, Env-Liste, Services-Liste, Modell-Struktur `spoolman.py` → `filaments.py`), `mkdocs.yml:70`, Docs unter `docs/` (Spoolman-Abschnitte entfernen/ersetzen; `docs/superpowers/*` bleiben als Historie)
- Delete: `core/models/spoolman.py`, `core/services/spoolman.py`, `core/views/materials.py`, `core/urls/materials.py`, `core/templates/core/materialprofile_list.html`, `core/tests/test_services_spoolman.py`, `docs/integrations/spoolman.md`
- Create (generiert): `core/migrations/0050_remove_spoolman.py`

**Interfaces:**
- Consumes: alle Leser sind seit Task 3–6 umgestellt.
- Produces: kein Code mehr mit `spoolman` außer in Migrationen und `docs/superpowers/`.

- [ ] **Step 1:** Test ergänzen in `core/tests/test_models_filament.py`: `test_spoolman_is_gone` → `apps.is_installed`-unabhängig: `with self.assertRaises(LookupError): apps.get_model("core", "SpoolmanFilamentMapping")` und `"spoolman_filament_id" not in {f.name for f in Part._meta.get_fields()}`.
- [ ] **Step 2:** → FAIL.
- [ ] **Step 3:** Entfernen wie oben, dann `makemigrations core --name remove_spoolman`.
- [ ] **Step 4:** Verifikation:
  - `grep -rni "spoolman" --exclude-dir=migrations --exclude-dir=superpowers --exclude-dir=.venv --exclude-dir=.git . ` → leer
  - `uv run python manage.py makemigrations --check --dry-run` → „No changes detected“
  - `uv run python manage.py check --fail-level WARNING` → keine Probleme
  - `uv run python manage.py test core` → alles grün; `uv run coverage run manage.py test core && uv run coverage report` → ≥ 55 %
  - `uv run ruff check . && uv run ruff format --check .` → sauber
  - `docker compose config` → valide, kein `spoolman`-Service
- [ ] **Step 5:** Commit `feat(filaments)!: remove the Spoolman integration` mit Body `BREAKING CHANGE: The Spoolman integration, SPOOLMAN_URL and the spoolman compose service are removed; parts reference the built-in filament catalog (API field "filament", endpoint /api/v1/filaments/).`

---

## Nach dem Merge (Prod)

DB-Backup vor dem Deploy (Migration 0049 schreibt Daten, 0050 droppt Spalten → Rollback nur über Backup). Nach dem Deploy Filament-Katalog sichten: automatisch erzeugte Einträge ohne Orca-Profil zuordnen, Farben prüfen. Prod (`/root/LayerNexus/docker-compose-server.yml`) hat keinen Spoolman-Container, nutzt aber eine externe Spoolman-Instanz über `SPOOLMAN_URL` in `.env` → Variable dort und in der Server-Compose entfernen.
