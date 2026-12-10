# TikTok-Bot

Läuft einmal täglich: Zahlen holen → Format wählen → Trends und Fakten recherchieren (Claude mit
Websuche) → Skript → zweite Claude-Prüfung → Video rendern (Piper + ffmpeg) → posten (Upload-Post).

## Installation (Debian/Ubuntu, z. B. LXC)

```bash
sudo apt install -y git curl ffmpeg blender python3-venv fonts-dejavu-core
sudo useradd --system --create-home --shell /usr/sbin/nologin tiktok
sudo git clone https://github.com/Immofocken2009/Tiktok.git /opt/tiktok
sudo chown -R tiktok: /opt/tiktok
cd /opt/tiktok
sudo -u tiktok python3 -m venv .venv
sudo -u tiktok .venv/bin/pip install -r requirements.txt
sudo -u tiktok .venv/bin/python -m piper.download_voices de_DE-thorsten-high --data-dir voices
sudo -u tiktok cp .env.example .env && sudo chmod 600 .env
sudo -u tiktok .venv/bin/python -m tiktok_bot demo   # Testvideo: data/demo.mp4
```

Claude Code für den Benutzer `tiktok` installieren und mit dem Abo anmelden:

```bash
sudo -u tiktok -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
sudo -u tiktok -H /home/tiktok/.local/bin/claude setup-token
```

Der zweite Befehl zeigt eine URL zum Anmelden und danach den Token.

Dann `.env` ausfüllen:

1. **CLAUDE_CODE_OAUTH_TOKEN:** der Token aus `claude setup-token`. Kein API-Key nötig.
2. **Upload-Post:** Konto anlegen, Profil erstellen, TikTok verbinden, Key und Profilname eintragen.
3. Optional ein **Discord-Webhook** für Meldungen.

## Benutzen

Befehle in `/opt/tiktok`, jeweils mit
`sudo -u tiktok -H env PATH=/home/tiktok/.local/bin:$PATH .venv/bin/python -m tiktok_bot …`

| Befehl | Wirkung |
| --- | --- |
| `run` | ein Durchgang (`--force` für ein weiteres Video) |
| `list` | letzte Videos mit Status und Views |
| `approve 3` | Video 3 posten |
| `reject 3` | Video 3 verwerfen |
| `stats` | Zahlen neu holen |

Täglich automatisch:

```bash
sudo cp deploy/tiktok-bot.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tiktok-bot.timer
```

## Bildquellen

Pro Satz nimmt der Bot die erste Quelle aus `visuals`, die etwas Passendes hat:

1. **Eigene Clips** in `assets/clips/`. Der Dateiname sind englische Stichwörter, z. B. `server-rack.mp4`.
2. **Pexels-Stockvideos**, wenn `PEXELS_API_KEY` gesetzt ist. Die Urheber werden in der Beschreibung genannt.
   Dazu **Pixabay** (`PIXABAY_API_KEY`) und für Weltraumthemen das **NASA-Archiv** (ohne Key).
3. **Blender-Szenen** (tunnel, cubes, network, waves in vier Farben).
4. Sonst der animierte 2D-Hintergrund.

Die Blender-Szenen einmal vorrendern. Auf der CPU dauert das mehrere Stunden, abbrechen und neu starten ist möglich:

```bash
sudo -u tiktok -H .venv/bin/python -m tiktok_bot backgrounds
```

MP3-Dateien in `assets/music/` laufen leise als Hintergrundmusik. Nur Musik verwenden, deren Lizenz
das erlaubt.

Vor der Freigabe sieht sich Claude sechs Standbilder an. Fallen sie durch, wird ohne fremdes
Material neu gerendert; bleibt ein Problem, wird nie automatisch gepostet.

## Vollautomatik

Standard ist `mode: review`. Wenn die Videos etwa zwei Wochen lang gut waren, in `config.yaml`
auf `mode: auto` stellen.

## Grenzen

- "Trends" kommen aus der Websuche von Claude, nicht aus einer offiziellen TikTok-Trendliste.
- Die automatische Prüfung kann Fehler übersehen. Verantwortlich bleibt der Account-Inhaber.
- Videos werden als KI-generiert gekennzeichnet (`is_aigc`).
- Das Format-Lernen braucht pro Format mindestens zwei Videos, die älter als zwei Tage sind.
- Die Läufe verbrauchen die Nutzungslimits deines Claude-Abos, zusammen mit deinem Chatten.
- Der Token läuft nach einem Jahr ab.
- Ein abgebrochener Upload wird nie automatisch wiederholt, damit nichts doppelt erscheint.

## Länge, Stil und Tests

- `length`: `kurz`, `lang` (61 bis 95 s, Voraussetzung für Creator Rewards) oder `test`.
- `style`: `hektisch`, `ruhig` oder `test`.
- Bei `test` probiert der Bot beide Varianten und bevorzugt nach genug Zahlen die bessere. `list` zeigt sie an.

## Vor der Veröffentlichung selbst klären

Impressum im Profil, Kennzeichnung von Werbung und KI-Inhalten. `mode: review` lässt dich jedes Video vorher prüfen.
