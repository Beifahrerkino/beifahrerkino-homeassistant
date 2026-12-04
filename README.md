# Beifahrer-Kino für Home Assistant (Beta)

Schaltet ausgewählte Geräte aus Home Assistant im Tesla-Browser über [Beifahrer-Kino](https://beifahrerkino.de).

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Beifahrerkino&repository=beifahrerkino-homeassistant&category=integration)

Nach dem Herunterladen und Neustart:

[![Integration einrichten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=beifahrerkino)

## Was geht

- **Schalten:** Schalter, Licht (mit Dimmen), Lüfter (Stufe), Rollos, Tore und Garagen (auf/zu/stopp, Position), Heizung und Klima (Temperatur), Schlösser, Knöpfe, Szenen, Skripte.
- **Anzeigen:** Sensoren und Fenster-/Türkontakte, nach Räumen sortiert.
- **Kamera:** Standbild, im Auto alle 10 Sekunden neu.
- **Heimkommen:** Mit einem Auto oder einer Person für „In der Nähe“ fragt das Auto beim Ankommen „Tor öffnen?“.
- **Favoriten** mit eigener Reihenfolge, auch auf dem Handy (beifahrerkino.de → Fernbedienung → Zuhause).

## Sicherheit

- Home Assistant baut die Verbindung selbst nach draußen auf. Bei dir zu Hause muss nichts aus dem Internet erreichbar sein, kein Port, keine Freigabe.
- Beifahrer-Kino bekommt **keinen** Zugang zu Home Assistant: kein Token, kein Passwort, keine Liste deiner Geräte. Es sieht nur die Geräte, die du hier unter „Konfigurieren“ auswählst (per Label oder einzeln).
- Ausgeführt wird nur eine feste, kurze Liste von Aktionen (an/aus, auf/zu/stopp, abschließen, Knopf drücken, Szene/Skript starten) und nur für die angekreuzten Geräte. Diese Prüfung passiert hier in Home Assistant, nicht auf dem Server.
- Höchstens 30 Befehle pro Minute.
- Optional: Tore, Garagen und Schlösser nur in der Nähe von zu Hause. Dabei verlässt nur „in der Nähe: ja/nein“ und eine gerundete Entfernung Home Assistant, nie ein Standort.
- Jede Aktion steht auf Wunsch im Logbuch von Home Assistant.
- Gekoppelt wird nur, wenn du es mit deinem angemeldeten Handy oder im Auto bestätigst.

## Installation über HACS

Am einfachsten mit dem Knopf oben. Oder von Hand:

1. HACS → oben rechts ⋮ → **Benutzerdefinierte Repositories**.
2. Adresse dieses Repos einfügen, Typ **Integration**, hinzufügen.
3. „Beifahrer-Kino“ in HACS suchen, herunterladen, Home Assistant neu starten.

## Einrichtung

1. Einstellungen → Geräte & Dienste → **Integration hinzufügen** → „Beifahrer-Kino“.
2. Den angezeigten QR-Code mit dem Handy scannen (dort bei Beifahrer-Kino angemeldet) und **„Ja, verbinden“** tippen.
3. In Home Assistant auf **Absenden**.
4. Bei der Integration auf **Konfigurieren**: ein oder mehrere **Labels** wählen (z. B. ein Label „Auto“, das du an Tor und Lichter hängst) und/oder einzelne Geräte ankreuzen. Neue Geräte mit dem Label erscheinen automatisch im Auto.
