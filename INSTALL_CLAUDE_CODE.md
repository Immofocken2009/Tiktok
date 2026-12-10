# Übergabe an Claude Code: TikTok-Bot auf dem Server installieren

Stand: 10. Dezember 2026, Code-Stand `b7f2865` (Branch `main`).
Repository: https://github.com/Immofocken2009/Tiktok.git (**öffentlich**, nie Zugangsdaten committen).

## Dein Auftrag

Installiere den Bot auf diesem Server, prüfe ihn Schritt für Schritt und aktiviere den täglichen
Timer erst, wenn ein echter Durchlauf im Modus `review` funktioniert hat. Antworte auf Deutsch.

### Regeln

- Prüfe zuerst, wo du bist (Distribution, Kerne, RAM, Plattenplatz, vorhandenes `/opt/tiktok`
  oder Benutzer `tiktok`). Nichts Vorhandenes überschreiben, ohne zu fragen.
- **Zugangsdaten trägt der Mensch selbst ein.** Nicht erfragen, nicht ausgeben, nicht mit `cat .env`
  anzeigen. Zum Prüfen reicht, ob eine Variable gesetzt ist.
- `mode: review` bleibt. Nichts posten (`approve`) ohne ausdrückliches Ja zum konkreten Video.
- Keinen `ANTHROPIC_API_KEY` setzen: Der Bot nutzt das Claude-Abo.
- Änderungen am Code nur, wenn die Installation sonst scheitert. Dann erklären, `pytest` laufen
  lassen und vor einem Push fragen.

## Was der Bot tut

Einmal täglich: Zahlen holen → Format, Länge, Stil wählen → mit Claude und Websuche recherchieren →
Skript → zweite Claude-Prüfung → Video rendern → Claude sieht sich Standbilder an → im Modus
`review` auf Freigabe warten → Upload über Upload-Post → später Zahlen auswerten.

| Datei | Inhalt |
| --- | --- |
| `config.yaml` | alle Einstellungen |
| `tiktok_bot/pipeline.py` | Ablauf, Freigabe, Upload |
| `tiktok_bot/llm.py` | Aufrufe von `claude -p`, Prompts, JSON-Schemas |
| `tiktok_bot/render.py` | Stimme, Schnitt, Untertitel, Zahlenkarten, Beat und Effekte |
| `tiktok_bot/backgrounds.py` | eigene Clips, Pexels, Pixabay, NASA, Blender-Bibliothek |
| `tiktok_bot/blender_scene.py` | vier Blender-Szenen |
| `tiktok_bot/formats.py` | Auswahl nach bisherigen Zahlen |
| `tiktok_bot/uploadpost.py`, `notify.py`, `db.py` | Upload, Discord, SQLite |
| `deploy/` | systemd-Service und Timer |
| `tests/test_bot.py` | 15 Tests |

Aktuelle Einstellungen: Thema "überraschende Technik-Fakten", Modell `sonnet`, Stimme
`de_DE-thorsten-high` (CC0), Tempo 1.25, `style: hektisch`, `length: test` (vergleicht 20–40 s
mit über 1 Minute), Beat an, Bildquellen `clips, pexels, pixabay, nasa, blender`.

## Voraussetzungen

Debian oder Ubuntu (z. B. LXC), Internetzugang, `sudo`. Empfohlen sind mindestens 2 Kerne, 4 GB RAM
und 20 GB frei (Schätzung, nicht gemessen). Keine GPU nötig.

## Installation

```bash
sudo apt update
sudo apt install -y git curl ffmpeg blender python3-venv fonts-dejavu-core
sudo timedatectl set-timezone Europe/Berlin   # Timer läuft in Serverzeit; vorher fragen
sudo useradd --system --create-home --shell /usr/sbin/nologin tiktok
sudo git clone https://github.com/Immofocken2009/Tiktok.git /opt/tiktok
sudo chown -R tiktok: /opt/tiktok
cd /opt/tiktok
sudo -u tiktok python3 -m venv .venv
sudo -u tiktok .venv/bin/pip install -r requirements.txt
sudo -u tiktok .venv/bin/python -m piper.download_voices de_DE-thorsten-high --data-dir voices
sudo -u tiktok cp .env.example .env
sudo chmod 600 .env
sudo -u tiktok .venv/bin/python -m pytest -q
sudo -u tiktok -H .venv/bin/python -m tiktok_bot demo
ffprobe -v error -show_entries stream=codec_name,width,height -show_entries format=duration data/demo.mp4
```

Erwartet: alle Tests grün, `data/demo.mp4` mit 1080x1920, H.264 und AAC. Lass den Menschen das
Video ansehen und anhören.

Claude Code für den Benutzer `tiktok`:

```bash
sudo -u tiktok -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
```

## Das macht der Mensch selbst

1. In einem eigenen Terminal: `sudo -u tiktok -H /home/tiktok/.local/bin/claude setup-token`
   (Anmeldung im Browser, braucht Claude Pro oder Max).
2. Bei upload-post.com ein Konto mit passendem Tarif anlegen (TikTok braucht einen bezahlten),
   Profil erstellen, TikTok verbinden.
3. `sudo -u tiktok nano /opt/tiktok/.env` ausfüllen:

| Variable | Nötig? |
| --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | ja, gilt ein Jahr |
| `UPLOAD_POST_API_KEY`, `UPLOAD_POST_USER` | ja, zum Posten |
| `PEXELS_API_KEY` | optional, kostenlos |
| `PIXABAY_API_KEY` | optional, kostenlos (Key ist schon vorhanden) |
| `DISCORD_WEBHOOK_URL` | optional, Meldungen |

NASA braucht keinen Key.

## Blender-Bibliothek (einmalig, dauert Stunden)

```bash
sudo -u tiktok -H tmux new -d -s blender '.venv/bin/python -m tiktok_bot backgrounds'
```

(`tmux` ggf. installieren; in `/opt/tiktok` starten.) Abbrechen und neu starten ist möglich. Erst nur
eine Szene testen: `... backgrounds --scene tunnel`. Getestet nur mit Blender 4.0.2. Schlägt es mit
einer anderen Version fehl, läuft der Bot trotzdem mit dem 2D-Hintergrund.

## Erster echter Lauf

```bash
cd /opt/tiktok
sudo -u tiktok -H env PATH=/home/tiktok/.local/bin:$PATH .venv/bin/python -m tiktok_bot run
sudo -u tiktok -H .venv/bin/python -m tiktok_bot list
```

Prüfen:

- [ ] `claude -p` läuft mit dem Token, Skript hat Überschrift und Quellen.
- [ ] Video liegt in `data/videos/`, Bild und Ton vom Menschen geprüft.
- [ ] Mit Pexels/Pixabay-Key liegen Clips in `data/cache/`, im Log keine Warnung "nicht nutzbar".
- [ ] Nach ausdrücklichem Ja: `approve <ID>`. **Kontrollieren, ob das Video auf TikTok wirklich
      öffentlich ist** und als KI-generiert markiert ist.
- [ ] Nach zwei Tagen: `stats` liefert Views.

Erst danach:

```bash
sudo cp deploy/tiktok-bot.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tiktok-bot.timer
systemctl list-timers tiktok-bot.timer
```

Fehler stehen in `journalctl -u tiktok-bot.service`.

## Noch nie getestet

Bisher liefen nur Tests mit nachgestellten Antworten und Demo-Videos ohne Zugangsdaten.
**Ungetestet:** echtes `claude -p` mit Abo, Pexels, Pixabay, NASA, Upload-Post (Upload, Status,
Zahlen), Sichtprüfung, kompletter Durchlauf, lange Videos, Installation auf einem Server,
systemd-Timer. Rechne dort mit Fehlern. Die API-Anbindungen sind nach Dokumentation geschrieben.

## Bekannte Risiken

- Zählt TikTok die Videos als wenig originell (Stockclips, Computerstimme, Untertitel), werden sie
  nicht empfohlen oder nicht vergütet.
- Creator Rewards: Video über 1 Minute, persönliches Konto, 10.000 Follower, 100.000 Views in 30 Tagen.
- Impressum im Profil und Werbekennzeichnung muss der Betreiber selbst klären (keine Rechtsberatung).
- `data/cache/` und `data/videos/` wachsen ohne automatisches Aufräumen.
- Läufe verbrauchen die Limits des Claude-Abos.
- Ein abgebrochener Upload wird absichtlich nie automatisch wiederholt.

## Wünsche des Auftraggebers

Vollautomatisch, möglichst viele Klicks, Format darf sich nach Erfolg ändern. Videos schnell,
hektisch, unregelmäßig und animiert wie typische TikToks. Eine Recherche spricht eher für mittleres
Tempo; deshalb gibt es `style: ruhig` zum Vergleichen, Standard bleibt auf Wunsch `hektisch`.

## Mögliche nächste Schritte (nicht gebaut)

1. Echte Wortzeiten für Untertitel statt Schätzung nach Wortlänge.
2. Ziffern im Untertitel, ausgeschriebene Zahlen nur für die Stimme.
3. Mehr Kennzahlen speichern (Sehdauer, Favoriten, Follower), Formate erst ab 5–8 Videos bewerten.
4. Eigene Balken-, Vergleichs- und Ablaufgrafiken zusätzlich zu den Zahlenkarten.
5. Themenliste aus TikToks Creator Search Insights.
6. Aufräumen alter Dateien in `data/`.
