# BAC Audio Control – 0.4.0 beta.1

Lokale Web-Anwendung zur Steuerung kompatibler Arylic-/Linkplay-Player. Neues responsives Dashboard, BAC-Logo, manuelle IP-Einrichtung, SSDP/UPnP-Gerätesuche, gerätebezogene Steuerung und lokale Senderfavoriten.

**Beta:** Geräteerkennung und UPnP-Steuerung sind noch nicht an realer Hardware geprüft. Kein Login; ausschließlich in vertrauenswürdigen, per Firewall geschützten Heimnetzen betreiben. Nicht öffentlich über Router/Zoraxy freigeben. Andere UPnP-Geräte werden nicht automatisch als kompatibel angenommen; die Erkennung prüft die Arylic-/Linkplay-Statusschnittstelle. Die Verfügbarkeit einzelner UPnP-Befehle hängt von Gerät und Firmware ab.

## Installation auf UGREEN/Linux

Repository klonen oder ZIP entpacken und den Projektordner als `/volume1/docker/benicke-audio` ablegen. Bei bestehender Installation zunächst Container stoppen und `.env` und `data/` sichern. Nicht mit einem frischen Klon über vorhandene Nutzerdaten schreiben.

```sh
cd /volume1/docker/benicke-audio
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

- Player auswählen: Status, Lautstärke, Stumm, Wiedergabe und Gerätespeicher werden auf das ausgewählte Gerät bezogen. Beim Wechsel wird die Wiedergabe des bisherigen Geräts nicht geändert.
- **Geräte**: suchen, hinzufügen, umbenennen oder entfernen. Die zuletzt benutzte Auswahl wird im jeweiligen Browser gespeichert.
- **Gerätespeicher**: Import liest die vorhandenen Presets und aktualisiert nur die lokale Kopie. Kein Schreiben auf den Player.
- **Meine Favoriten**: eigene HTTP(S)-Stream-Adressen und optionales Logo speichern, bearbeiten und löschen; getrennt je Player. Logo-URLs werden vom Browser direkt geladen.
- Ein Import löscht keine eigenen Favoriten. Entfernen eines Players löscht dessen lokale Favoriten und Preset-Kopie; nicht die Gerätespeicher auf der Hardware.
- Erster Test an echter Hardware: geringe Lautstärke wählen und vermeintlichen Player anhand seines Namens/IP überprüfen.

## Entwicklertests

```sh
python3 -m pip install -r requirements.txt -r requirements-dev.txt
PYTHONPATH=app python3 -m unittest discover -s tests -v
node --check app/static/dashboard.js
```

Tests simulieren Player; sie ersetzen keine LAN-, Docker- oder Firmware-Tests. Die API hat jetzt explizite Geräte-IDs statt einer globalen Zieladresse. Die bisherige 0.1-API ist nicht kompatibel.

## Projektplan

[Roadmap und Backlog](ROADMAP.md). Apple Music, Spotify, Equalizer, synchronisiertes Multiroom, Authentik, PWA und Smart-Home-Integrationen folgen später. Apple Music und Spotify sind in dieser Beta **nicht integriert**.

## Backup / Deinstallation

Container mit der passenden Compose-Datei stoppen. Den Ordner `data` und `.env` sichern. Eine alte SQLite-Tabelle `stations` wird bei der Migration nicht gelöscht; alte Versionen können neue Favoriten nicht lesen. Bei Rollback vollständiges Backup von vor dem Upgrade wiederherstellen.

## Portainer Git-Stack

Für einen Git-basierten Stack `compose.yaml` aus dem Branch `main` verwenden. `BAC_DATA_DIR` als absoluten Host-Pfad außerhalb des Git-Checkouts setzen, damit Daten bei Redeployments erhalten bleiben. `BAC_CONTAINER_NAME` kann für einen getrennten Teststack geändert werden; dann auch einen freien `PORT` und einen separaten Datenordner verwenden. Bei Übernahme einer bestehenden Datenbank vorher ein Backup anlegen und die alte Instanz stoppen, bevor die neue dieselbe Datenbank öffnet. Vorhandene `ARYLIC_IP` für die Migration und `UPNP_PORT` aus der alten Konfiguration übernehmen. Nicht öffentlich freigeben.
