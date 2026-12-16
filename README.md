# Benicke Audio Control 0.1.0
Lokaler Entwicklungsstand, ohne Authentik. Nicht über Zoraxy oder Router im Internet veröffentlichen. Die Anwendung hat keine Benutzeranmeldung; der Zugriff muss auf vertrauenswürdige Clients im Heimnetz per Netzwerk/Firewall beschränkt bleiben. Keine direkte Freigabe des Arylic. Die IP-Bindung allein ist keine Zugriffskontrolle.

## Installation auf UGREEN
Repository klonen oder ZIP entpacken und den Projektordner als `/volume1/docker/benicke-audio` ablegen. Die Adressen in `.env.example` sind ausschließlich Dokumentationsbeispiele; vor dem Start die tatsächlichen LAN-Adressen in `.env` eintragen. In SSH:

```sh
cd /volume1/docker/benicke-audio
cp -n .env.example .env
# In .env BIND_IP und ARYLIC_IP durch die eigenen LAN-IP-Adressen ersetzen.
nano .env
sudo docker ps --format 'table {{.Names}}\t{{.Ports}}'
ss -lnt
# Bei Portkonflikt: PORT in .env ändern
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=80
```

Öffnen: http://<NAS-IP>:8095 (ggf. geänderten Port verwenden). Auf Importieren tippen. Import liest Gerätespeicher aus und ersetzt ausschließlich die lokale Kopie in SQLite. Keine Firmware-Änderung und keine Änderung der Gerätespeicher. Senderlogos werden vom Browser direkt geladen und können bei nicht erreichbaren Anbietern fehlen.

Erster Test: Lautstärke niedrig einstellen, Speicher 1 starten, Fernbedienung verwenden und Status beobachten. Eigener Stream: http://mp3.stream.tb-group.fm/tb.mp3. UPnP Play/Pause/Stop können je nach Quelle unterschiedlich reagieren. Gerätebefehle wurden nicht aus diesem Container gegen echte Hardware getestet.

Homarr: lokale Anwendungskachel mit obiger URL anlegen. Home Assistant: bestehendes `media_player.radio` unverändert lassen. Native Integration/API-Anbindung und Authentik folgen; keine Tokens erforderlich. Kein externer Zugriff in 0.1.0. Persönliche Favoriten, Sendereditor, PWA-Installation, Equalizer/Quellenwahl und Multiroom folgen ebenfalls.

## Backup / Deinstallation
`sudo docker compose down` stoppt und entfernt den Container. Das Radio bleibt eigenständig bedienbar. Für Backup bei gestopptem Container den Ordner `data` und `.env` sichern. Keine Daten werden bei `down` gelöscht.
