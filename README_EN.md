# ESP32 Fairy Curtain

[Česky](README.md) | **English**

Clock, nearby aircraft, weather forecast and precipitation radar on a **"Hello Fairy" Christmas LED curtain**
(20 strings × 20 RGB LEDs, 2 × 2 m, e.g. *Smart LED curtain lights* from Action).
The ESP32-S3 is **not wired** to the curtain: it talks to the original controller over Bluetooth LE,
just like the Hello Fairy app, and sends it complete 20 × 20 pictures.
Data sources (adsb.fi, ČHMÚ, Open-Meteo), WiFi setup and the web interface come from
the [LED_Matrix_Panel](https://github.com/petus/LED_Matrix_Panel) project.

![Screen preview](docs/preview.png)

## What it shows

| Screen | On the curtain |
|--------|----------------|
| Clock | HH:MM in large digits, date below (optional), selectable colours |
| Aircraft | plane icon rotated to its heading (north up), colour by altitude: red < 1 km, orange, yellow, green, cyan > 9 km |
| Weather | icon (sun, moon, clouds, rain, snow, thunderstorm, fog) and temperature coloured by value |
| Radar | 20 × 20 crop around your location (about 120 × 120 km) in ČHMÚ colours, white dot = you, pink = Czech border |
| Motif | Christmas motif from the library (tree, star, comet, snowflake, snowman, bell, advent wreath, gift, candy cane, bauble, gingerbread man, holly, Santa hat, carp, PF with year) or your own from the editor; one fixed, or all in turn |
| Setup | blue WiFi + "AP" (setup network), yellow (connecting), green + "OK" (connected) |

![Christmas library](docs/motifs.png)

**Motif editor** (Motifs tab): draw with finger or mouse on a 20 × 20 grid, 9 colours + off + custom hue,
flood fill, colour picker, "Show on the curtain" (60 s) and live preview. Up to 16 custom motifs can be saved
(flash, NVS), edited or deleted. Any Christmas motif can be used as a template ("Edit a copy").

Screen modes (automatic / rotation / fixed screen), night mode, viewing direction for aircraft
and the remaining settings work the same as in LED_Matrix_Panel.

**Curtain limitations:** each point can only show a colour (hue), white or off; brightness applies to the whole picture.
Uploading one picture over Bluetooth takes about 3 s. That's why there are no seconds, animations or scrolling text,
and the radar shows only the latest frame.

## Raspberry Pi Zero 2 W

On Raspberry Pi OS Bookworm or newer, run the Linux station from the repository root:

```sh
python3 -m venv .venv
.venv/bin/pip install -r raspberry_pi/requirements.txt
.venv/bin/python raspberry_pi/editor.py
```

Open `http://<Pi-address>:8080/` and set your location. The station uses the same web dashboard, editor,
artwork and fonts as the firmware, so keep both source directories. Custom motifs and settings live in
`~/fairy-motifs.sqlite3` (override with `--db`). Disconnect other controllers before use; `--address MAC`
selects a specific curtain. Wi-Fi setup, system time and software updates are managed by Linux.
For automatic startup see the [systemd instructions](README.md#stanice-na-raspberry-pi-zero-2-w).

## First start

1. The ESP32 creates an open WiFi network **`ESP32-Fairy-Curtain-XXXX`**, the curtain shows a blue WiFi icon and "AP"
   (the curtain must be plugged in and switched on, a phone with the Hello Fairy app must be **disconnected**).
2. Connect with your phone, the page opens by itself (or go to `http://192.168.4.1`), choose your home network on the **WiFi** tab.
3. The curtain shows a green WiFi icon, the page is then at `http://esp32-fairy-curtain.local/`.
4. On the **Curtain** tab run the **Test picture**: a white row at the top and bottom, colours from left
   red → violet. If the picture is rotated or mirrored, fix it in the **Mounting** section.

The first curtain found with the name "Hello Fairy-…" is remembered (the address can be changed or forgotten).
The curtain accepts only one Bluetooth connection: to use the app, turn off
**Control the curtain** and the ESP32 releases the connection.

## Bluetooth and error handling

The connection runs in its own task (`fairy_ble.cpp`); the web server and data downloads never wait for the curtain.

| Situation | What the firmware does |
|-----------|------------------------|
| curtain not found (switched off, phone connected) | new scan after 2, 4, 8 … 60 s |
| connection lost (disconnect, power cut, interference) | detected by disconnect, write error or 3 unanswered status requests (every 20 s); reconnects and resends the **whole** picture |
| picture interrupted halfway | not treated as shown, sent again in full after reconnect |
| small MTU (picture does not fit into packets) | "MTU" error, nothing is sent, retry |
| different model (not 400 LEDs / 20 × 20) | warning on the web page, keeps sending |
| curtain switched to another effect with the remote | picture is resent after a set time (default 15 min, 0 = never) |
| night "off" | power-off command, in the morning power on and send the picture |
| brightness change | only a short command, the picture is not resent |

The **Curtain** tab shows state, address, signal strength, curtain firmware, picture counters and the last error.
Detailed log on the Serial Monitor (115200 Bd, keys `h` help, `t` test, `c` reconnect, `i` info).

WiFi must have power saving (modem sleep) enabled: WiFi and Bluetooth share one radio and ESP-IDF
crashes with sleep disabled and Bluetooth on. That's why `wifi_setup.cpp` calls `WiFi.setSleep(true)`.

## Software

1. Arduino IDE 2.x + **esp32 by Espressif Systems**, version **3.3.10**
2. Library Manager:
   - **NimBLE-Arduino** (h2zero, latest 2.x)
   - **ArduinoJson** (Benoit Blanchon, latest 7.x)
   - PNGdec is bundled in `src/PNGdec`
3. Board **ESP32S3 Dev Module**, *Tools*: PSRAM according to the module, Flash 16MB,
   **Partition Scheme: 16M Flash (3MB APP/9.9MB FATFS)** (for 4/8 MB modules *Minimal SPIFFS (1.9MB APP with OTA)*)

Later updates over the web: *Sketch → Export Compiled Binary*, then *System → Firmware update*.

## Custom motifs

Saved motifs live in NVS (namespace `fcmotifs`, keys `m0` to `m15`), each as a blob
with a name (max. 23 bytes UTF-8) and 400 colour bytes row by row. They take about 7 kB.
They survive a restart and a firmware update over the web (`.bin`). Flashing `.merged.bin` from address 0x0 or erasing flash deletes them together with the settings.

Web API (picture = 800 hex characters, 400 colour bytes row by row):

| Method | Path | What it does |
|--------|------|--------------|
| GET  | `/api/motifs` | list: `builtin`, `user`, `userMax`, `chosen`, `cycle` |
| GET  | `/api/motif?id=N` | one motif: `id`, `name`, `user`, `px` |
| POST | `/api/motif/save` | `{id?, name, px}`; without `id` creates a new motif, returns `id` |
| POST | `/api/motif/delete` | `{id}`, custom motifs only |
| POST | `/api/motif/show` | `{id}`, switches to the Motif screen |
| POST | `/api/motif/preview` | `{px}`, shows the picture for 60 s (editor preview) |

Ids 0 to 14 are Christmas motifs (14 = PF with year), ids 100 to 115 are custom.

## Protocol

Packet `AA cmd length data… checksum`. Picture = `D0(03) D0(00)`, 6× `DA` (79 points of
`indexH indexL colour`, index = x · 20 + y), 1.2 s pause, `D0(04) D0(01)`. Colour 0–180 = hue / 2,
254 off, 255 white. The protocol was reverse-engineered by
[nzrutman/hello_fairy_ble](https://github.com/nzrutman/hello_fairy_ble) (PROTOCOL.md); the timing is taken
from a capture of the official app and is not shortened.

## Project structure

```
ESP32_Fairy_Curtain.ino   setup() / loop()
config.h            curtain size, colours, Bluetooth timing, defaults
fairy_ble.h/.cpp    Bluetooth connection to the curtain (own task, reconnect, keep-alive)
frame.h/.cpp        20×20 picture, colours, 3×5 and 3×7 fonts, rotation/mirroring
screens.h/.cpp      clock, aircraft, weather, radar, setup and test pictures
motifs.h/.cpp       Christmas library (pixel art) and custom motifs in NVS
station.h/.cpp      which screen, night mode, brightness, curtain power
settings, wifi_setup, web, web_page, fetcher, net, time_sync, sun, adsb,
forecast, chmu, rainviewer, png_stream, radar_*  taken from LED_Matrix_Panel
```

Author: [chiptron.cz](https://chiptron.cz)
