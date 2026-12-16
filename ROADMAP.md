# BAC Audio Control – Roadmap und Backlog

Stand: 16.12.2026. Versionsnummern sind Planungsziele, keine zugesagten Termine. 0.4.0-beta.1 bündelt die erste Implementierung der Schritte 0.2–0.4. Hardware- und Browserabnahme stehen noch aus.

## Release-Plan

| Version | Schwerpunkt | Status |
| --- | --- | --- |
| 0.1.0 | Lokaler Single-Player-Prototyp (Arylic, UPnP, Radio, Gerätespeicher) | Importiert; Hardwaretest offen |
| 0.2.0 | Ersteinrichtung, manuelle IP-Eingabe, automatische Gerätesuche, Mehrgeräteverwaltung, Player-Auswahl | Beta implementiert; Hardwaretest offen |
| 0.3.0 | Modernes responsives Dashboard inkl. BAC-Logo und Player-Auswahl | Beta implementiert; Browserabnahme offen |
| 0.4.0 | Senderverwaltung, gerätebezogene lokale Favoriten und Stream-Verwaltung | Beta implementiert; Hardwaretest offen |
| 0.5.0 | Apple Music (MusicKit) und Spotify; Machbarkeit der Wiedergabe auf Netzwerkplayern | Geplant, technische Validierung erforderlich |
| 0.6.0 | Equalizer, Quellenwahl und weitere geräteabhängige Steuerungsfunktionen | Geplant |
| 0.7.0 | Multiroom (Gruppen und synchronisierte Wiedergabe, sofern unterstützt) | Geplant |
| 0.8.0 | Authentik SSO und Benutzerverwaltung | Geplant |
| 0.9.0 | Home Assistant, Homarr und PWA-Installation | Geplant |
| 1.0.0 | Stabile Version, reproduzierbares Docker-Deployment, Dokumentation und Tests | Geplant |

## Priorität 1 – allgemeine Geräteverwaltung (v0.2.0)

- [ ] [#1 Geräte einrichten und entdecken](https://github.com/BHollow101/BAC-Audio-Controll/issues/1): Einrichtungsdialog, manuelle IP-Eingabe und Verbindungstest, SSDP/UPnP, ggf. mDNS, begrenzte lokale Suche als Fallback, kompatible Geräte erkennen, auswählen und speichern.
- [ ] [#2 Mehrere Player verwalten und wechseln](https://github.com/BHollow101/BAC-Audio-Controll/issues/2): Geräteliste, frei vergebbare Namen, Online-Status, stabile IDs, gerätespezifische API und Datenbank, Player-Auswahl im Header.
- [ ] Vorhandene Einzelgeräte-Konfiguration migrieren, ohne Nutzerdaten zu verlieren.
- [ ] Bei Gerätewechsel darf kein Befehl versehentlich den zuvor ausgewählten Player erreichen; dessen Wiedergabe bleibt unbeeinflusst.
- [ ] Docker-Netzwerk, Multicast und VLANs prüfen; manuelle Eingabe bleibt verfügbar. Keine unkontrollierten Netzscans.
- [ ] Kompatibilitätsmatrix für Arylic/Linkplay und weitere nachweislich unterstützte Player aufbauen; Funktionen pro Gerät prüfen.

## Priorität 2 – Benutzeroberfläche (v0.3.0)

- [ ] Modernes BAC-Design mit Logo, Licht-/Dunkelmodus und responsiver Darstellung.
- [ ] Gerätewechsel permanent zugänglich und aktuelles Ziel eindeutig sichtbar.
- [ ] Wiedergabe, Lautstärke, Stummschaltung, Sender und Status des ausgewählten Gerätes.

## Apple Music (v0.5.0)

- [ ] [#3 Apple Music: MusicKit und Ausgabepfade prüfen](https://github.com/BHollow101/BAC-Audio-Controll/issues/3).
- [ ] Apple Music optional verbinden und trennen; Katalog, Mediathek, Playlists, Alben, Titel, Künstler und Cover einbinden.
- [ ] Wiedergabesteuerung und Zielgerät klar kennzeichnen.
- [ ] MusicKit-Webplayer, AirPlay und ggf. offiziell unterstützte gerätespezifische Wiedergabe getrennt evaluieren. Direkte Wiedergabe auf beliebigen Netzwerkplayern ist nicht zugesichert; Aufnahme in den Release hängt vom Machbarkeitstest ab.
- [ ] Erforderliche Autorisierung und Abonnement prüfen; Schlüssel und Tokens niemals öffentlich speichern.
- Offizielle Referenzen: [MusicKit](https://developer.apple.com/musickit/), [User Authentication for MusicKit](https://developer.apple.com/documentation/applemusicapi/user-authentication-for-musickit).

## Querschnittsthemen

- [ ] Automatisierte API- und UI-Tests; GitHub Actions für CI und versionierte Docker-Images.
- [ ] Updates und Datenbankmigrationen mit Backup und Rollback dokumentieren.
- [ ] Datenschutz, lokale Konfiguration, Zugriffsschutz; keine Veröffentlichung der unauthentifizierten Schnittstelle im Internet.
- [ ] Gerätekompatibilität und neue Funktionen erst als implementiert markieren, wenn die zugehörigen Akzeptanzkriterien erfüllt sind.

## Status 0.4.0-beta.1\n\n- Geräteverwaltung, SSDP/UPnP-Suche mit manueller Alternative, Player-IDs, Auswahl, lokale Migration, BAC-Logo, Dashboard und gerätebezogene Favoriten implementiert.\n- Automatisierte API-Tests mit simulierten Geräten bestanden. Browserabnahme und realer SSDP-/Docker-/UPnP-Test stehen noch aus.\n- Die Issues bleiben bis zur Hardwareabnahme offen. mDNS, bereichsbasierte Suche, weitere Geräteprofile und Lichtmodus sind nicht Bestandteil dieser Beta.\n- [#4 Spotify](https://github.com/BHollow101/BAC-Audio-Controll/issues/4) zusätzlich nachgelagert eingeplant; direkte Wiedergabe erst nach Machbarkeitsprüfung.


## Status 0.4.0-beta.3

- Lautstärke mit ±5-Prozentpunkte-Tasten (inkl. Grenzwerte und Live-Abfrage am ausgewählten Gerät).
- Bass/Höhen als vorgezogener Teil von 0.6: dokumentierte TCP-Funktion, Erkennung und Rückleseprüfung; realer Gerätetest offen. Mehrband-EQ bleibt abhängig vom Modell.
- Internetradio-Verzeichnis über Radio Browser, Suche und direkte Wiedergabe bzw. lokale Favoriten. Externer Dienst; Live-Netzwerk- und Hardwaretest offen.
- Sieben automatisierte API-Testgruppen lokal bestanden; CI und Registry übernehmen Veröffentlichung.
