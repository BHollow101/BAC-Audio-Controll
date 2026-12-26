# BAC Audio Control – 0.5.0 beta.13

Lokale Web-Anwendung zur Steuerung kompatibler Arylic-/Linkplay-Player und Pioneer AV-Receiver. Neues responsives Dashboard, BAC-Logo, manuelle IP-Einrichtung, SSDP/UPnP-Gerätesuche, gerätebezogene Steuerung und lokale Senderfavoriten.

**Beta:** Geräteerkennung und UPnP-Steuerung sind noch nicht an realer Hardware geprüft. Kein Login; ausschließlich in vertrauenswürdigen, per Firewall geschützten Heimnetzen betreiben. Nicht öffentlich über Router/Zoraxy freigeben. Andere UPnP-Geräte werden nicht automatisch als kompatibel angenommen; die Erkennung prüft die Arylic-/Linkplay-Statusschnittstelle. Die Verfügbarkeit einzelner UPnP-Befehle hängt von Gerät und Firmware ab.

## Touchpanels: Stop (beta.13 – DEV-Test)

Die Panel-Steuer-API unterstützt jetzt auch `stop` und die Vorschau bietet eine separate Stop-Taste. Das Nextion-Layout und der ESPHome-Client müssen diese Taste noch zuordnen.

## Touchpanels (beta.12 – DEV-Test)

Die neue Seite **Touchpanels** verwaltet Nextion-Bedienpanels, Player-Zuordnungen und Logo-Bild-IDs zentral. Eine Status- und Steuer-API bietet sechs Gerätespeicherplätze, Play/Pause und 2-Prozentpunkte-Lautstärkeschritte. Der ESPHome-Client sowie die dynamische TFT-Oberfläche sind noch separat anzubinden. Siehe [Touchpanel-Dokumentation](docs/touchpanels.md). Für PROD den bisherigen festen Image-Tag beibehalten.

## Geräteauswahl (beta.11)

Das Dropdown in der Kopfzeile enthält gespeicherte Arylic-/Linkplay-Player und den konfigurierten Pioneer. Über **Geräte** lässt sich der Pioneer benennen, konfigurieren, auswählen und aus BAC entfernen; vorhandene IP-/Port-Einstellungen bleiben erhalten. Die bisherige Unterstützung eines Pioneer-Hauptzonen-Receivers bleibt bestehen. Der Gerätespeicher ist standardmäßig eingeklappt. Die Lautstärke-Tasten für Linkplay ändern die Lautstärke um zwei Prozentpunkte; die Pioneer-Regelung bleibt in dB. Die alte API für 5-Prozentpunkte-Schritte bleibt kompatibel.

## DEV / PROD (beta.10)

Mit `BAC_ENV=dev` wird die Testinstanz orange dargestellt und im Kopfbereich sowie im Browser-Tab als SANDBOX gekennzeichnet. `BAC_ENV=prod` (Standard) behält das türkisfarbene Layout. Beide Instanzen können dasselbe Image verwenden; unterschiedliche Image-Tags, Containernamen, Ports und Datenverzeichnisse bleiben unabhängig. Bei eigenen Compose-Dateien `BAC_ENV: ${BAC_ENV:-prod}` unter `environment:` an den Container übergeben. Die Markierung ist rein visuell und ändert weder Gerätezugriff noch Datenbank.

Homarr: Das eigenständige Sandbox-Icon ist unter `/static/bac-logo-dev.webp` bzw. `/static/bac-icon-dev.png` verfügbar, das PROD-Icon weiterhin unter `/static/bac-logo.webp`.

## BAC-Icon (beta.9)

Das überarbeitete BAC-Logo mit Receiver, Soundwaves und Schriftzug Audio Control hat einen transparenten Außenbereich für helle und dunkle Hintergründe. Es wird in der Kopfzeile, der Einrichtung, als Standard-Cover und als Browser-Favicon verwendet. Für iOS ist zusätzlich ein Touch-Icon verfügbar.

Für Homarr oder andere Dashboards steht das Logo weiterhin unter `http://<NAS-IP>:8095/static/bac-logo.webp` zur Verfügung. Bei einem zwischengespeicherten älteren Logo die Adresse um `?v=0.5.0-beta.9` ergänzen.

## Installation auf UGREEN/Linux

Repository klonen oder ZIP entpacken und den Projektordner als `/volume1/docker/bac-audio-controll` ablegen. Bei bestehender Installation zunächst Container stoppen und `.env` und `data/` sichern. Nicht mit einem frischen Klon über vorhandene Nutzerdaten schreiben.

```sh
cd /volume1/docker/bac-audio-controll
cp -n .env.example .env
nano .env
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=80
```

In `.env` die tatsächliche NAS-IP als `BIND_IP` eintragen, wenn Zugriff von anderen LAN-Geräten gewünscht ist. Standard ist 127.0.0.1. `PORT` ist standardmäßig 8095. `ARYLIC_IP` ist bei einer neuen Installation optional; bei einer bestehenden Installation beibehalten, damit BAC die alten Gerätespeicher einem Player zuordnet. `ALLOWED_NETWORKS` kann auf das eigene private Subnetz eingeschränkt werden. Nur private IPv4-Netze sind zulässig.

Öffnen: http://<NAS-IP>:8095. Über **Geräte** suchen oder IP und UPnP-Port eingeben, Verbindung testen und speichern. Die Suche prüft SSDP-Antworten auf die kompatible Player-Status-API; kein vollständiger IP-Scan. Der manuelle Weg bleibt jederzeit möglich.

### SSDP im Docker-Hostnetz

Docker-Bridge und VLANs können Multicast-Erkennung verhindern. Wenn der manuelle IP-Test erfolgreich ist, aber SSDP nichts findet, kann auf Linux alternativ Host-Netzwerk getestet werden. Die Host-Variante ist separat, nicht zusätzlich zu starten. Zuerst Portbelegung prüfen und vorhandenen Container stoppen:

```sh
sudo docker compose down
sudo docker compose -f compose.host.yaml up -d --build
sudo docker compose -f compose.host.yaml ps
```

Das Host-Netzwerk verwendet die konfigurierte Bind-Adresse und den gleichen `data/`-Ordner. Optional `DISCOVERY_INTERFACE` auf die IPv4-Adresse der tatsächlichen LAN-Schnittstelle setzen. Die Host-Variante nach Nutzung auch mit `-f compose.host.yaml` verwalten. Keine erweiterten Container-Privilegien notwendig.

## Bedienung

- Player auswählen: Status, Lautstärke (Regler und −/+ in 5-Prozentpunkte-Schritten), Stumm, Wiedergabe und Gerätespeicher werden auf das ausgewählte Gerät bezogen. Beim Wechsel wird die Wiedergabe des bisherigen Geräts nicht geändert.
- **Geräte**: suchen, hinzufügen, umbenennen oder entfernen. Die zuletzt benutzte Auswahl wird im jeweiligen Browser gespeichert.
- **Gerätespeicher**: Import liest die vorhandenen Presets und aktualisiert nur die lokale Kopie. Kein Schreiben auf den Player.
- **Meine Favoriten**: eigene HTTP(S)-Stream-Adressen und optionales Logo speichern, bearbeiten und löschen; getrennt je Player. Logo-URLs werden vom Browser direkt geladen.
- Ein Import löscht keine eigenen Favoriten. Entfernen eines Players löscht dessen lokale Favoriten und Preset-Kopie; nicht die Gerätespeicher auf der Hardware.
- Erster Test an echter Hardware: geringe Lautstärke wählen und vermeintlichen Player anhand seines Namens/IP überprüfen.

## Bass und Höhen, Internetradio-Verzeichnis

Equalizer und Internetradio werden über die beiden Schaltflächen unter der Wiedergabesteuerung als Dialog geöffnet. Auf dem Desktop stehen Favoriten direkt neben dem Player, auf Mobilgeräten direkt darunter. Die eigene Stream-Adresse befindet sich im Internetradio-Fenster unter einer aufklappbaren Eingabe; Geräteinformationen einschließlich UPnP-Port und Verbindungsstatus stehen im Geräte-Dialog. Die Radiobibliothek schließt sich nach einem bestätigten Startbefehl.

- **Klang & Equalizer**: über „Klang prüfen“ die Unterstützung des ausgewählten Players abfragen. Die beiden Regler nutzen den dokumentierten Arylic-TCP-Befehl für Bass und Treble (Port 8899, ±10 dB in 2-dB-Schritten). Einstellungen werden nur nach bestätigter Geräteantwort angezeigt. Kein generischer Mehrband-EQ; Unterstützung hängt von Modell, Firmware und Netzfreigabe ab. Keine externe Freigabe des TCP-Ports.
- **Internetradio-Bibliothek**: Radio Browser bietet eine externe, öffentliche Sendersuche nach Name, Land und Genre. Auf einen Treffer tippen, um dessen Stream am aktiven Player abzuspielen, oder als lokalen Favoriten speichern. Eine stabile Internetverbindung ist erforderlich. Verzeichniseinträge und Senderlogos werden von externen Anbietern gepflegt, die Verfügbarkeit einzelner Streams kann variieren.
- Quellen: [Arylic TCP API](https://developer.arylic.com/tcpapi/) und [Radio Browser API](https://docs.radio-browser.info/).

## Aktuelle Wiedergabe

- Für ausgewählte Radio-Favoriten, Katalogsender und importierte Presets erscheinen Sendername und verfügbares Senderlogo anstelle des BAC-Logos. Die Zuordnung wird je Gerät gespeichert und bei erkennbaren Quellen-/URL-Wechseln verworfen. Meldet eine Firmware keine eindeutige Stream-URL, bleibt die zuletzt über BAC gewählte Station als Anzeigekontext erhalten; unbekannte Sender oder fehlende Logos nutzen das BAC-Logo als Rückfall.
- Die Welle animiert nur bei gemeldeter Wiedergabe. Sie zeigt den Wiedergabestatus, keine gemessenen Audiopegel. Die Einstellung zur Bewegungsreduktion des Browsers wird respektiert.

## Entwicklertests

```sh
python3 -m pip install -r requirements.txt -r requirements-dev.txt
PYTHONPATH=app python3 -m unittest discover -s tests -v
node --check app/static/dashboard.js
node --test tests/*.cjs
```

Tests simulieren Player; sie ersetzen keine LAN-, Docker- oder Firmware-Tests. Die API hat jetzt explizite Geräte-IDs statt einer globalen Zieladresse. Die bisherige 0.1-API ist nicht kompatibel.

## Projektplan

[Roadmap und Backlog](ROADMAP.md). Apple Music, Spotify, erweiterter Mehrband-Equalizer, synchronisiertes Multiroom, Authentik, PWA und Smart-Home-Integrationen folgen später. Apple Music und Spotify sind in dieser Beta **nicht integriert**.

## Backup / Deinstallation

Container mit der passenden Compose-Datei stoppen. Den Ordner `data` und `.env` sichern. Eine alte SQLite-Tabelle `stations` wird bei der Migration nicht gelöscht; alte Versionen können neue Favoriten nicht lesen. Bei Rollback vollständiges Backup von vor dem Upgrade wiederherstellen.

## Portainer Git-Stack (empfohlen)

**Migration bestehender Installationen:** Der Compose-Service und der Standard-Containername heißen jetzt `bac-audio-controll`. Vor dem ersten Update den alten Stack stoppen und den bisherigen Container (bzw. alte verwaiste Container) entfernen, ohne Datenverzeichnisse oder Volumes zu löschen. Die bestehenden Werte für `BAC_DATA_DIR`, `BIND_IP`, `PORT` und weitere Einstellungen übernehmen; ein selbst gesetzter `BAC_CONTAINER_NAME` bleibt gültig. Der Datenordner muss nicht umbenannt werden. Danach den aktualisierten Stack neu bereitstellen.

- Repository: `https://github.com/BHollow101/BAC-Audio-Controll`, Branch `main`, Compose-Pfad `compose.portainer.yaml`.
- GitHub Actions baut und testet das Image automatisch bei Änderungen an der Anwendung; veröffentlicht werden `ghcr.io/bhollow101/bac-audio-controll:beta`, ein lesbarer Versions-Tag `:v<Anwendungsversion>` (z. B. `:v0.5.0-beta.3`) und zusätzlich `:sha-<12 Zeichen des Commit-SHA>` zur exakten Zuordnung zum Build. Der Versions-Tag wird automatisch aus `app/main.py` abgeleitet.
- GHCR-Paket nach dem ersten erfolgreichen Publish prüfen: öffentliche Container-Images können anonym geladen werden. Solange es privat ist, benötigt Portainer einen berechtigten Registry-Zugang. Niemals Tokens in Compose oder Git speichern.
- `BAC_DATA_DIR` als absoluten Host-Pfad außerhalb des Git-Checkouts setzen. `BAC_CONTAINER_NAME` für den Containernamen und `BAC_IMAGE_TAG` für die Version nutzen (Standard: `beta`). Vorhandene `ARYLIC_IP` und `UPNP_PORT` für die Datenmigration übernehmen. Weitere Werte siehe `.env.example`.
- Vor Übernahme einer bestehenden Datenbank ein Backup anlegen und die alte Instanz stoppen. Für einen parallelen Test einen eigenen Containernamen, Datenpfad und freien Port nutzen.
- In Portainer beim Update das Image neu beziehen und redeployen; bei gezieltem Upgrade oder Rollback den gewünschten Versions-Tag in `BAC_IMAGE_TAG` auswählen (für einen exakt reproduzierbaren Build den SHA-Tag nutzen) und gegebenenfalls das passende Datenbank-Backup wiederherstellen.
- Keine öffentliche Freigabe der nicht authentifizierten App. Bei SSDP-Problemen bleibt die manuelle IP-Eingabe verfügbar.

### Wiedergabequellen

Der Button **Quellen** zeigt Netzwerk, Internetradio und vom Player über `getStatusEx.plm_support` gemeldete externe Eingänge. Der Wechsel wird erst nach Rückmeldung des Players als aktiv angezeigt. Apple Music via AirPlay und Spotify Connect werden vorerst über die jeweilige externe App gestartet; BAC erkennt die laufende Quelle, bietet aber keine eigene Dienstanmeldung oder Musiksuche. Bei fehlender Eingangsmaske werden keine nicht bestätigten Hardware-Eingänge angeboten.

Favoriten-Kacheln zeigen nur Senderlogo und -name; über **⋮**, langes Drücken oder Rechtsklick erreicht man Bearbeiten/Umbenennen und Löschen. Ein kurzer Klick startet die Wiedergabe.

### Gerätespeicher (10 Presets)

Über **Einlesen** die aktuelle Belegung aus dem Gerät abrufen. Eine freie Kachel oder ⋮ auf einem belegten Platz öffnet die Auswahl eines Favoriten oder die Eingabe einer eigenen HTTP(S)-Stream-Adresse. BAC versucht zunächst den HTTP-Streamstart und nutzt bei fehlender Bestätigung den normalen UPnP-Streamstart. Die Wiedergabe wird über HTTP-/UPnP-Status und Stream-URI geprüft. Erst danach wird der Arylic-TCP-Befehl MCU+PRE+nnn für den ausgewählten Platz gesendet (auch bei belegten Plätzen). BAC wartet bis zu zehn Abfragen auf die aktualisierte Gerätespeicher-Belegung und meldet Erfolg nur bei identischer Stream-Adresse; andere Plätze werden nicht aktiv beschrieben. Unterstützung eigener Streams und Fernbedienungsabruf sind modell-/firmwareabhängig und müssen real getestet werden. Kein lokaler Ersatz für echte Gerätespeicherung. Das vollständige Preset-XML wird nicht zurückgeschrieben. Ein nativer Löschbefehl ist nicht verifiziert; Plätze können neu belegt werden. Seit beta.5 zeigt BAC bei nicht bestätigtem Schreiben den TCP-Preset-Antwortcode und den Zustand des Zielplatzes an. Für Modelle mit Personal Radio in der Hersteller-Weboberfläche führt ein Link direkt dorthin. Ein echter Gerätespeicher-Erfolg bei eigenen Stream-URLs bleibt firmwareabhängig; BAC speichert keine lokale Ersatzbelegung als native Bestätigung.


### Pioneer AV-Receiver (beta.8)

- Eigene Seite, getrennt vom Audio-Player. IP und TCP-Port (Standard 8102) einmal lokal in BAC konfigurieren; die lokale SQLite-Konfiguration bleibt beim Update erhalten.
- Ein Power-Button zeigt den bestätigten Zustand ON/OFF und schaltet beim Tippen in den jeweils anderen Zustand. Bei unbekanntem Status sendet er ausdrücklich den Einschaltbefehl (kein blindes Umschalten). Network Standby im Receiver einschalten.
- Hauptzone: Lautstärke in 0,5-dB-Schritten, Stummschaltung, direkte Eingangswahl, Hörmodus und Klangregelung (Bass/Höhen ±6 dB). In BAC ist eine Lautstärkeerhöhung über 0 dB gesperrt; oberhalb von 0 dB ist eine Verringerung weiterhin möglich.
- Netzwerkstatus wird bei sichtbarer Pioneer-Seite regelmäßig über eine gemeinsame, getaktete TCP-Verbindung abgefragt. Wiederholte Einschaltversuche bei fehlender Rückmeldung und Wiederverbindung nach Socket-Fehlern. Statusabfragen sperren die Bedienung nicht dauerhaft; nicht gemeldete Werte werden ausdrücklich angezeigt. Nicht gemeldete Funktionen bleiben deaktiviert. Eingänge und Hörmodi sind modell-, quellen- und firmwareabhängig. Keine unbestätigten Einstellungen als Erfolg anzeigen.
- Die acht Statusabfragen wurden vom NAS an einem eingeschalteten VSX-921 erfolgreich getestet. Beta.8 verwendet das getestete Befehlsende CR (\\r), eine Sekunde Wartezeit nach Verbindungsaufbau und mindestens 0,5 Sekunden Abstand nach Antworten. Im Standby war der Receiver per TCP nicht erreichbar; BAC unterscheidet Netzwerkfehler von einer fehlenden Power-Antwort und stellt keinen unbestätigten OFF-Zustand dar. Einschalten setzt erreichbares Network Standby voraus. Das Schreiben der neuen Einstellungen und die aktualisierte BAC-Version müssen noch am Gerät getestet werden.
- Audio-Player: Power-Tasten bleiben entfernt, da ein ausgeschalteter Arylic A50+ weder über HTTP/TCP noch per Wake-on-LAN erreichbar wurde. Alle bestehenden Audio-Player-Funktionen bleiben unverändert.
