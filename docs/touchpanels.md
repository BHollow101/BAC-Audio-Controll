# BAC Touchpanels – Nextion (Entwicklungsstand 1)

Die Seite `/touchpanels` verwaltet eigenständige Panels im bestehenden BAC-Container.
Keine zusätzliche Datenbank oder Installation nötig. Die Zuordnungen liegen in der
vorhandenen SQLite-Tabelle `settings`. Ein Panel wählt einen registrierten Linkplay-
Player; Pioneer wird in dieser ersten Ausbaustufe nicht unterstützt.

## Konfiguration

1. In BAC den Player registrieren und im Gerätespeicher die Presets einlesen.
2. Unter Touchpanels eine eindeutige ID (z. B. `bac-kuche`), Namen und Player wählen.
3. Optional für jeden Sender die Bild-IDs aus dem Nextion Editor hinterlegen.
   Große Logos (z. B. 75 × 75) und kleine Logos (z. B. 40 × 40) sind getrennt.
   Der Sendername muss exakt übereinstimmen (Groß-/Kleinschreibung und äußere
   Leerzeichen werden ignoriert). Unbekannte Logos ergeben `null`.
4. Speichern und mit der Vorschau den Player testen. Die Tasten der Vorschau
   steuern den echten Player.

Die sechs Tasten verwenden die realen Gerätespeicherplätze 1–6, nicht die
alphabetisch sortierte BAC-Favoritenliste. Änderungen am Gerätespeicher müssen in
BAC sichtbar sein. Unbekannte oder nicht eingelesene Plätze sind deaktiviert.
Das Panel erhält automatisch die zuletzt in BAC gespeicherten Zuordnungen.

## API-Vertrag

- `GET /api/touchpanels`: Konfigurationen auflisten.
- `PUT /api/touchpanels/{id}`: Konfiguration speichern.
- `DELETE /api/touchpanels/{id}`: Konfiguration entfernen (JSON-Body `{}`).
- `GET /api/touchpanels/{id}/state`: Status, Lautstärke, Sender und sechs Presets.
- `POST /api/touchpanels/{id}/action`: Befehl ausführen (JSON).

Beispiele für Action-Bodies: `{"action":"toggle"}`, `{"action":"volume_up"}`,
`{"action":"volume_down"}`, `{"action":"preset","slot":1}`. Play und Pause
und Stop sind ebenfalls separat verfügbar (`{"action":"stop"}`). Lautstärkeschritte sind 2 Prozentpunkte,
begrenzt durch die existierende BAC-Lautstärkesteuerung auf 0–100.

Der Client muss bei fehlender Verbindung einen Offline-Zustand anzeigen und
Befehle nicht unkontrolliert wiederholen. Bild-IDs dürfen nur verwendet werden,
wenn das lokale TFT zum konfigurierten `logo_profile` passt. Bei `null` muss
der Client das Standardlogo bzw. die Textkachel darstellen.

## Noch offen

- ESPHome-Client für Statuspolling und Touch-Ereignisse; Test am physischen Panel.
- TFT-Layout mit sechs dynamischen Logo-Komponenten und Highlight.
- TFT-Dateiverwaltung/OTA inklusive erfolgreichem Recovery-Test.
- Panel-Heartbeat und Helligkeit/Standby-Einstellungen.

Die Verwaltungsseite ist noch kein Ersatz für die Authentifizierung: Es gelten
die bestehenden BAC-Zugriffsregeln. Den Container nur im vertrauenswürdigen LAN
oder hinter einem geeigneten authentifizierenden Reverse Proxy betreiben.
Es werden keine Zugangsdaten oder individuellen Netzadressen mitgeliefert.
