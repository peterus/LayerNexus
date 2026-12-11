# Bambu Lab P2S über die Bambu Cloud — Design

Stand: 2026-12-11 · Spike-Ergebnisse: Projekt-Memory `feature/bambu-p2s/brainstorm`

## Absicht und Warum

Der Klipper-Drucker ist weg, die Farm besteht jetzt aus einem **Bambu Lab P2S** („Plastik-Pepi“,
Modell `N7-V2`, eine Düse, AMS mit 4 Slots). LayerNexus soll damit wieder den ganzen Ablauf tragen:
**slicen → an den Drucker schicken → starten → Fortschritt verfolgen → Review**, inklusive
Warteschlange und geplantem Start.

Der Drucker bleibt im **normalen Cloud-Modus**: Bambu Handy, Bambu Studio und Fernzugriff sollen
weiter funktionieren. Developer Mode / reiner LAN-Betrieb kommt **nicht** in Frage.

## Ziele

- Neuer Druckertyp „Bambu Lab (Cloud)“ neben Klipper/Moonraker.
- **Beobachten:** Live-Status, Fortschritt, Schicht, Restzeit, Temperaturen, Ende → Review,
  ausgelassene Objekte (`s_obj`) → `PrintAttemptExclusion`, Übernahme von extern gestarteten Drucken.
- **Starten aus LayerNexus** über die Bambu Cloud (Upload der `.gcode.3mf` + Druckauftrag),
  inklusive **automatischer AMS-Zuordnung** (Filament des Jobs → AMS-Slot).
- AMS-Belegung im Drucker-Detail und auf dem Farm-Dashboard anzeigen.
- **Spoolman-Anbindung entfernen** (User-Entscheidung 2026-12-11: mit Bambu schwer zu nutzen) und
  durch einen **Filament-Katalog in LayerNexus** ersetzen (Name, Farbe, Orca-Filamentprofil).
  Teile verweisen auf einen Katalog-Eintrag; bestehende Zuordnungen werden automatisch übernommen.
- Bambu-Login (E-Mail + Code / 2FA) in der LayerNexus-Oberfläche, Token wird gespeichert und bei
  Ablauf zur Neuanmeldung aufgefordert.

## Nicht-Ziele

- Developer Mode / LAN-only, lokales MQTT/FTPS.
- **Mehrfarbige Platten** (verschiedene Filamente auf einer Platte). Ein Job hat heute genau ein
  Filament (`slicing_worker`: Filament des ersten Teils); das bleibt so. AMS-Mapping hat daher
  genau einen Eintrag.
- Kamera / Livestream, Drucker-Steuerung jenseits Start/Abbrechen (Licht, Lüfter, Temperaturen).
- Verbrauchs-/Bestandsverfolgung von Spulen (weder über das AMS — `remain` ist bei Nicht-RFID-Spulen
  `-1` — noch über Spoolman, das entfällt). Die Gramm-Schätzungen pro Teil/Job bleiben.
- Operator-Dialoge auf dem Drucker-Display (KlipperScreen-Feature) — gibt es am P2S nicht.
- Klipper-Code entfernen. Er bleibt; der P2S ist ein zusätzlicher Typ.

## Anti-Ziele (wäre ein Fehlschlag, selbst wenn es technisch läuft)

- LayerNexus startet einen Druck mit **falschem Filament** (falsches Material im gewählten Slot).
- Ein Bambu-Ausfall / eine Bambu-Änderung legt LayerNexus lahm (Web oder Worker crasht, Queue
  hängt). Bricht der Cloud-Start, muss der Weg „Datei herunterladen, über die App starten,
  LayerNexus übernimmt den Druck“ weiter funktionieren.
- Bambu-Zugangsdaten landen im Klartext in Logs, Fehlermeldungen oder der API.

## Rahmenbedingungen

- **Bambu-Autorisierungs-Firmware:** Fremdsoftware darf im Cloud-Modus offiziell nur **lesen**.
  Der Cloud-Start nutzt die **inoffizielle** Bambu-Cloud-REST-API (so wie Bambu Studio intern).
  Das kann jederzeit brechen und verstößt vermutlich gegen Bambus Nutzungsbedingungen — vom User
  bewusst akzeptiert (2026-12-11). Deshalb ist der Cloud-Start **pro Drucker abschaltbar**.
- **Lesen ist verifiziert** (Spike 2026-12-11, P2S, Firmware mit Autorisierung, Cloud-Modus):
  - Login `POST api.bambulab.com/v1/user-service/user/login` (Passwort → ggf. `loginType=verifyCode`
    per E-Mail-Code, oder `tfa`). Cloudflare: Requests brauchen Browser-Fingerprint
    (`curl_cffi` mit `impersonate="chrome"`).
  - `uid` aus `/v1/design-user-service/my/preference`, Geräte aus `/v1/iot-service/api/user/bind`.
  - MQTT `us.mqtt.bambulab.com:8883` (TLS), User `u_<uid>`, Passwort = Token,
    Topic `device/<serial>/report`; `pushall` auf `device/<serial>/request` liefert den Vollstand.
    Danach Deltas ≈ 1/s (Felder fehlen, wenn unverändert → zusammenführen).
  - Felder: `gcode_state` (IDLE/PREPARE/RUNNING/PAUSE/FINISH/FAILED), `mc_percent`,
    `mc_remaining_time` (min), `layer_num`/`total_layer_num`, `subtask_name` (= Projektname aus der
    3MF, **Zuordnungsschlüssel**), `task_id` (eindeutig pro Druck), `print_type`, `s_obj`,
    `mapping` (Job-Filament-Index → AMS-Slot), `ams.ams[].tray[]` (`tray_type`, `tray_color`
    RRGGBBAA, `tray_info_idx`, `remain`), `ams.tray_now`, `vir_slot` (externe Spule, id 255).
    `gcode_file` ist immer `/data/Metadata/plate_N.gcode` → **nicht** zur Zuordnung nutzbar.
- **Starten ist NICHT verifiziert.** Der P2S könnte Cloud-Aufträge ohne Bambu-Connect-Signatur
  ablehnen. Phase 0 klärt das, bevor gebaut wird.
- **Slicer:** Der OrcaSlicer-Sidecar läuft mit Orca 2.3.1; das neueste verfügbare Sidecar-Image ist
  `orca-slicer-api` mit Orca **2.4.2**. Ob 2.4.2 ein P2S-Systemprofil mitbringt, ist offen (sicher
  ab 2.5.x). Der P2S druckt nur **`.gcode.3mf`** (geslicte 3MF mit G-Code + Metadaten), kein
  reines G-Code. `OrcaSlicerClient.slice(..., export_type="3mf")` existiert bereits.
- Code-Stil, RBAC, Migrations-, Test- und Release-Regeln aus `CLAUDE.md` gelten unverändert.

## Ansätze

| Ansatz | Was | Abwägung |
|---|---|---|
| **A** Beobachten, Start per App | LayerNexus slict, User startet über Bambu-App, Worker ordnet zu | robust, keine Grauzone beim Starten; Queue läuft nicht von allein |
| **B** A + Start über die Cloud (**gewählt**) | wie A, plus Upload + Druckauftrag über inoffizielle Cloud-API, AMS-Mapping durch LayerNexus | volle Automatik inkl. geplantem Start; inoffiziell, kann brechen, ToS-Risiko |
| C Developer Mode / LAN | MQTT + FTPS lokal, voll steuerbar | **verworfen**: kein Cloud/App-Zugriff mehr |
| D Root-Handy-Schlüssel (beambam) | Signatur-Schlüssel aus Bambu Handy auslesen | **verworfen**: Umgehung der Absicherung, gerootetes Handy, fragil |

User hat **B** gewählt (2026-12-11). A ist in B enthalten und dient als Rückfallweg.

## Entschiedenes Wie

### Phase 0 — Machbarkeit (Wegwerf, vor jedem Produktcode)

Erweiterung des Spike-Skripts (`~/bambu-probe/`) um einen **Cloud-Start eines kleinen Testdrucks**,
wenn der Drucker frei ist: `.gcode.3mf` (in Bambu Studio/Orca für den P2S geslict) über die
Cloud-API hochladen, Druckauftrag mit AMS-Mapping anlegen, per MQTT beobachten. Dazu prüfen, ob der
Orca-2.4.2-Sidecar eine P2S-taugliche `.gcode.3mf` erzeugt, die der P2S annimmt.
**Teilerfolg** (Cloud-Start klappt mit einer in Bambu Studio geslicten Datei, aber nicht mit der
vom Sidecar): *Entscheidung (Claude):* erst P2S-Maschinen-/Filament-/Prozessprofile über den
bestehenden Profil-Import aus Bambu Studio/Orca-Desktop einspielen; reicht das nicht, ein eigenes
Sidecar-Image mit neuerem Orca (≥ 2.5) bauen. Slicen außerhalb von LayerNexus ist kein Ziel.
**Ausgang:** Start klappt → Phasen 1–4 wie unten. Start klappt nicht → Phase 4 entfällt, „Starten“
wird zu „Datei herunterladen“ (Ansatz A), User entscheidet neu.

### Filament-Katalog statt Spoolman

- Neues Modell `Filament` (`core/models/filaments.py`): `name`, `color_hex` (6-stellig),
  `orca_filament_profile` (FK, `PROTECT` oder `SET_NULL` — Builder), `is_active`, Meta/`__str__`
  nach Konvention. CRUD-Views mit `FilamentMappingManageMixin` (bestehende Rolle wiederverwenden,
  ggf. umbenennen).
- `Part.filament` (FK, nullable) ersetzt `Part.spoolman_filament_id`.
- **Datenmigration:** jede `SpoolmanFilamentMapping` → ein `Filament` (Name =
  `spoolman_filament_name`, Farbe = `spoolman_color_hex`, Profil übernommen); `Part.filament` über
  `spoolman_filament_id` setzen. Teile mit Spoolman-ID ohne Mapping → `filament` leer, werden
  geloggt. Danach Spoolman-Felder, `SpoolmanFilamentMapping`, `services/spoolman.py`, Views/URLs/
  API-Felder/Templates, `SPOOLMAN_URL`, Spoolman-Service in `docker-compose.yml` und
  `.env.example` entfernen. API: `spoolman_filament_id` → `filament` (Breaking für API-Clients →
  PR-Titel mit `!`).
- Slicing (`slicing_worker`: Schätzung + Job) nimmt das Profil aus `part.filament`.
- `deep_copy()` übernimmt die Filament-Referenz (Katalog wird geteilt, nicht kopiert).

### Datenmodell (Drucker)

- `PrinterProfile.printer_type`: `klipper` (Default, Bestand) | `bambu_cloud`.
- Bambu-Felder am Drucker: `bambu_serial`, `bambu_cloud_start_enabled` (Bool, Default an).
- Bambu-Konto separat (ein Konto, mehrere Drucker möglich): Modell `BambuCloudAccount` mit
  E-Mail, `uid`, Token (verschlüsselt oder zumindest nie in Admin/API/Logs sichtbar),
  Ablaufzeit/Status. `PrinterProfile.bambu_account` FK.
- Formular-Validierung: `klipper` braucht `moonraker_url`; `bambu_cloud` braucht Konto + Serial
  (Serial-Auswahl aus der Geräteliste des Kontos).

### Backend-Abstraktion

- `get_printer_backend()` dispatcht auf `printer_type`. Neues `BambuCloudBackend` implementiert
  `PrinterBackend` (`get_printer_status`, `upload_gcode` → Cloud-Upload der `.gcode.3mf`,
  `start_print` → Cloud-Druckauftrag mit AMS-Mapping, `get_job_status` → `NormalizedJobStatus`,
  `cancel_print`). Fehler → `PrinterError`-Unterklasse (`BambuCloudError`, `BambuAuthError` für
  abgelaufenen Token).
- Mapping `gcode_state` → `NormalizedJobStatus`: RUNNING/PREPARE/PAUSE → printing, FINISH →
  complete, FAILED → error, IDLE → idle.

### Slicing

- Ein Job wird gegen ein Maschinenprofil geslict, der Drucker steht erst beim Einreihen fest.
  *Entscheidung (Claude):* Der Slicing-Worker exportiert **bei jedem Job-Slice** pro Platte
  zusätzlich eine **`.gcode.3mf`** (G-Code bleibt für Vorschau, Metadaten, Thumbnail,
  Objekt-Zuordnung). Kostet nur Speicher, vermeidet „falsch geslict für den Drucker“. Bereits
  geslicte Jobs ohne `.gcode.3mf` können auf Bambu-Druckern nicht gestartet werden: ohne
  Versuche → neu slicen (Button/Hinweis), mit Versuchen → Hinweis, Job neu anlegen.
- Der Projektname in der 3MF (→ `subtask_name`) ist **eindeutig und wiedererkennbar**, z. B.
  `LN-<job_pk>-p<plate>-<kurzname>`; Zuordnung im Worker darüber.
- Sidecar-Upgrade auf `latest-orca2.4.2` (bzw. neuer, sobald verfügbar); P2S-Profile notfalls
  per bestehendem Profil-Import aus Bambu Studio/Orca-Desktop.

### Worker

- `moonraker_worker` startet pro aktivem Drucker je nach Typ einen Moonraker-WS-Task oder einen
  **Bambu-Cloud-MQTT-Task** (eine MQTT-Verbindung pro Konto genügt, Topics pro Serial).
- Die Bambu-Meldungen werden zu einem vollständigen Zustand zusammengeführt und auf dieselben
  Übergänge abgebildet wie bei Moonraker (`printer_status_sync`): Fortschritt (gedrosselt), Ende →
  `awaiting_review`, `s_obj` → `record_excluded_objects()` (Objekt-ID-Zuordnung analog
  `gcode_objects` — Format der IDs im Spike nicht gesehen, im Plan klären), externe Drucke über
  `subtask_name`/`task_id` an wartende Versuche (`adopt_external_print`).
- Token abgelaufen → Verbindung pausieren, Drucker als „Bambu-Anmeldung nötig“ markieren, kein
  Crash-Loop.

### AMS-Zuordnung beim Start

- *Entscheidung (Claude):* „Nicht eindeutig“ umfasst auch: Teile des Jobs mit **unterschiedlichen
  Filamenten** (Job-Seite zeigt eine Warnung; keine automatische Zuordnung), Teil **ohne Filament**
  oder Katalog-Eintrag **ohne Orca-Profil** (Material unbekannt). In all diesen Fällen: manuelle
  Slot-Auswahl, nie automatisch. Mehrfarbige Platten bleiben Nicht-Ziel.
- Filament des Jobs = `Filament` des ersten Teils (wie heute) → Material
  (`orca_filament_profile.first_filament_type`) + `color_hex`.
- Kandidaten: belegte AMS-Slots + externe Spule. **Material muss passen** (`tray_type`), Farbe muss
  innerhalb einer Toleranz liegen (AMS-Farben werden in der App aus einer Palette gesetzt, sind also
  selten exakt gleich).
- **Automatisch, Abfrage nur wenn nicht eindeutig** (User-Entscheidung 2026-12-11):
  - **Beim Einreihen** auf einen Bambu-Drucker liest LayerNexus die aktuelle AMS-Belegung (letzter
    Stand des Workers). Genau ein passender Slot → wird als Zuordnung am Versuch gespeichert, ohne
    Rückfrage. Kein oder mehrere passende Slots → das Einreihen-Formular zeigt die AMS-Slots und der
    User wählt (oder reiht ohne Zuordnung ein, dann wird beim Start erneut gefragt).
  - **Kurz vor dem Start** (manuell, Warteschlange, geplanter Start) wird die gespeicherte
    Zuordnung gegen die aktuelle Belegung geprüft. Slot hält noch passendes Filament → Start.
    Sonst **kein Start**: Versuch bleibt wartend, Hinweis im UI mit Slot-Auswahl. Nie raten.
- Gespeicherte Zuordnung am `PrintQueue`-Versuch (z. B. `ams_slot`, Fakten-Feld); `mapping` aus
  den Meldungen wird nach dem Start protokolliert/verglichen.

### UI

- Drucker-Formular: Typ-Auswahl, Bambu-Felder bzw. Moonraker-Felder je nach Typ.
- Bambu-Konto verbinden: E-Mail + Passwort → ggf. Code-Eingabe → Token speichern; Passwort wird
  nie gespeichert. Admin-only (`AdminRequiredMixin`).
- Drucker-Detail / Farm: AMS-Slots (Material, Farbe), Bambu-Status; „Starten“-Knopf für
  `bambu_cloud` nur wenn `bambu_cloud_start_enabled`, sonst „`.gcode.3mf` herunterladen“.

### Phasen / PRs

0. Machbarkeit (Spike, s. o.) — kein PR.
1. Filament-Katalog + Datenmigration + Spoolman-Ausbau (unabhängig vom Drucker, auch ohne
   Phase-0-Ergebnis sinnvoll).
2. Drucker-Modell + Konto-Login + Beobachten (Worker, Status, Ende → Review, Übernahme extern gestarteter
   Drucke, AMS-Anzeige) + `.gcode.3mf`-Export + Download. *= Ansatz A, schon allein nützlich.*
3. Ausgelassene Objekte (`s_obj`).
4. Cloud-Start inkl. AMS-Zuordnung, Abschalter, geplanter Start.

## Dem Builder überlassen

- Wahl der Bibliothek (eigener schlanker Client mit `paho-mqtt` + `curl_cffi` wie im Spike vs.
  `bambu-lab-cloud-api`) — Vorgabe: Clients wie die bestehenden Services (Klasse + eigene
  Exception, `logging.getLogger(__name__)`, in Tests gemockt).
- Token-Speicherung (Feld-Verschlüsselung vs. nur ausgeblendet), Throttling-Werte,
  Farbabstand-Metrik, genaue Templates.
- Wie `.gcode.3mf` und G-Code am `PrintJobPlate` abgelegt werden.
