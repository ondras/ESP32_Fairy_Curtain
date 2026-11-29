# ESP32 Fairy Curtain

Hodiny, letadla v okolí, počasí a srážkový radar na **vánočním LED závěsu „Hello Fairy“**
(20 pramenů × 20 RGB LED, 2 × 2 m, např. *Smart LED curtain lights* z Action).
ESP32-S3 se k závěsu **nepřipojuje dráty**: mluví s jeho původním ovladačem přes Bluetooth LE
stejně jako aplikace Hello Fairy a posílá mu celé obrázky 20 × 20.
Data (adsb.fi, ČHMÚ, Open-Meteo), nastavení WiFi a webové rozhraní jsou převzaté
z projektu [LED_Matrix_Panel](https://github.com/petus/LED_Matrix_Panel).

![Náhled obrazovek](docs/preview.png)

## Co zobrazuje

| Obrazovka | Na závěsu |
|-----------|-----------|
| Hodiny | HH:MM velkými číslicemi, pod nimi datum (volitelně), barvy volitelné |
| Letadlo | ikona letadla natočená podle kurzu (sever nahoře), barva podle výšky: červená < 1 km, oranžová, žlutá, zelená, tyrkysová > 9 km |
| Počasí | ikona (slunce, měsíc, mraky, déšť, sníh, bouřka, mlha) a teplota barvou podle teploty |
| Radar | výřez 20 × 20 bodů kolem polohy (asi 120 × 120 km) v barvách ČHMÚ, bílý bod = poloha, růžová hranice republiky |
| Motiv | vánoční motiv z knihovny (stromeček, hvězda, kometa, vločka, sněhulák, zvonek, adventní věnec, dárek, cukrová hůlka, baňka, perníček, cesmína, Santova čepice, kapr, PF s rokem) nebo vlastní z editoru; jeden vybraný, nebo všechny po řadě |
| Nastavení | modrá WiFi + „AP“ (nastavovací síť), žlutá (připojuji), zelená + „OK“ (připojeno) |

![Vánoční knihovna](docs/motifs.png)

**Editor motivů** (záložka Motivy): kreslení prstem nebo myší do mřížky 20 × 20, 9 barev + zhasnuto + vlastní odstín,
výplň plochy, kapátko, „Ukázat na závěsu“ (60 s) i živý náhled. Uložit jde až 16 vlastních motivů (flash, NVS),
upravit je nebo smazat. Vánoční motiv se dá vzít jako předloha („Upravit kopii“).

Režimy obrazovek (automaticky / střídání / pevná obrazovka), noční režim, směr výhledu pro letadla
a ostatní nastavení fungují stejně jako u LED_Matrix_Panel.

**Omezení závěsu:** každý bod umí jen barvu (odstín), bílou nebo zhasnuto – jas jen pro celý obrázek.
Jeden obrázek se přes Bluetooth nahrává asi 3,5 s. Proto žádné vteřiny, animace ani posuvný text,
radar ukazuje jen nejnovější snímek.

## První spuštění

1. ESP32 vytvoří otevřenou WiFi **`ESP32-Fairy-Curtain-XXXX`**, závěs ukáže modrou WiFi a „AP“
   (závěs musí být zapnutý v zásuvce, telefon s aplikací Hello Fairy **odpojený**).
2. Připojte se telefonem, stránka se otevře sama (nebo `http://192.168.4.1`), na záložce **WiFi** zvolte domácí síť.
3. Závěs ukáže zelenou WiFi, stránka je pak na `http://esp32-fairy-curtain.local/`.
4. Na záložce **Závěs** pusťte **Testovací obrázek**: bílý řádek nahoře i dole, barvy zleva
   červená → fialová. Když je obrázek otočený nebo zrcadlený, opravte to v části **Montáž**.

První nalezený závěs s názvem „Hello Fairy-…“ se zapamatuje (adresa jde změnit nebo zapomenout).
Závěs přijme jen jedno Bluetooth spojení: když chcete použít aplikaci, vypněte
**Ovládat závěs** – ESP32 spojení uvolní.

## Bluetooth a ošetření chyb

Spojení obsluhuje vlastní úloha (`fairy_ble.cpp`), web ani stahování dat nikdy nečekají na závěs.

| Situace | Co firmware udělá |
|---------|-------------------|
| závěs nenalezen (vypnutý, připojený telefon) | nové hledání s prodlevou 2, 4, 8 … 60 s |
| spojení spadne (odpojení, výpadek proudu, rušení) | zjistí se z odpojení, chyby zápisu nebo 3 nezodpovězených dotazů na stav (každých 20 s); znovu se připojí a pošle **celý** obrázek znovu |
| obrázek přerušený v půlce | nepovažuje se za zobrazený, po připojení se pošle celý |
| malé MTU (obrázek se nevejde do paketů) | chyba „MTU“, nic se neposílá, nový pokus |
| jiný model (ne 400 LED / 20 × 20) | varování na webu, posílá dál |
| závěs přepnutý ovladačem na jiný efekt | obrázek se znovu pošle po nastaveném čase (výchozí 15 min, 0 = nikdy) |
| noc „vypnout“ | povel vypnout, ráno zapnout a poslat obrázek |
| změna jasu | jen krátký povel, obrázek se znovu neposílá |

Stav, adresu, sílu signálu, firmware závěsu, počty obrázků a poslední chybu ukazuje záložka **Závěs**,
podrobný log Serial Monitor (115200 Bd, klávesy `h` nápověda, `t` test, `c` znovu připojit, `i` info).

WiFi musí mít zapnutý úsporný režim (modem sleep) – WiFi a Bluetooth sdílejí jedno rádio a ESP-IDF
s vypnutým spánkem a zapnutým Bluetooth spadne. Proto je ve `wifi_setup.cpp` `WiFi.setSleep(true)`.

## Překlad a nahrání jedním souborem (Windows)

`build_upload.bat` ve složce projektu:

```
build_upload.bat               přeložit, nahrát (port vybereš), Serial Monitor
build_upload.bat COM5          přeložit a nahrát na COM5
build_upload.bat compile       jen přeložit
build_upload.bat upload COM5   jen nahrát poslední překlad
build_upload.bat quiet         bez podrobného výpisu příkazů kompilátoru
build_upload.bat c3 COM5       čip rovnou (s3 / esp32 / c3), jinak se BAT zeptá
```

Čip se vybírá při spuštění: **ESP32-S3** (výchozí), **ESP32** nebo **ESP32-C3**. Firmware používá jen WiFi a Bluetooth LE, žádné piny.
Bez PSRAM (ESP32-C3 vždy, ESP32-WROOM, S3 bez „R“ v označení) se vypne jen srážkový radar.
Na ESP32 a C3 se počítá se 4MB flash a oddíly „Minimal SPIFFS (1.9MB APP with OTA)“.

Použije nainstalované `arduino-cli` (PATH, Arduino IDE 2 nebo cesta `CLI_PATH` v BAT souboru, nic nestahuje), nainstaluje jádro esp32 **3.3.10** a nejnovější knihovny, vypíše verze,
zdrojové soubory, celý průběh překladu (i do `build\compile.log`), velikosti `.bin` a výstup esptoolu.
Nastavení desky (PSRAM, flash, oddíly) je nahoře v BAT souboru – výchozí je LaskaKit ESP32-S3-DEVKit (N16R8).
Hotové soubory BAT zkopíruje vedle sebe, s názvem čipu: `ESP32_Fairy_Curtain_ESP32-S3.merged.bin` (první instalace od adresy 0x0, např. přes esp32flasher.chiptron.cz) a `ESP32_Fairy_Curtain_ESP32-S3.bin` (aktualizace přes web), obdobně `_ESP32` a `_ESP32-C3`.

## Software

1. Arduino IDE 2.x + **esp32 by Espressif Systems** – verze **3.3.10**
2. Library Manager:
   - **NimBLE-Arduino** (h2zero, nejnovější 2.x)
   - **ArduinoJson** (Benoit Blanchon, nejnovější 7.x)
   - PNGdec je přibalený ve `src/PNGdec`
3. Deska **ESP32S3 Dev Module**, *Tools*: PSRAM podle modulu, Flash 16MB,
   **Partition Scheme: 16M Flash (3MB APP/9.9MB FATFS)** (u 4/8MB modulu *Minimal SPIFFS (1.9MB APP with OTA)*)

Další aktualizace přes web: *Sketch → Export Compiled Binary*, pak *Systém → Aktualizace firmwaru*.

## Vlastní motivy

Uložené motivy jsou v NVS (namespace `fcmotifs`, klíče `m0` až `m15`), každý jako blob
s názvem (max. 23 bajtů UTF-8) a 400 bajty barev řádek po řádku. Zabírají asi 7 kB.
Přežijí restart i aktualizaci firmwaru přes web (`.bin`). Nahrání `.merged.bin` od adresy 0x0 nebo erase flash je smaže spolu s nastavením.

Webové API (obrázek = 800 hex znaků, 400 bajtů barev řádek po řádku):

| Metoda | Adresa | Co dělá |
|--------|--------|---------|
| GET  | `/api/motifs` | seznam: `builtin`, `user`, `userMax`, `chosen`, `cycle` |
| GET  | `/api/motif?id=N` | jeden motiv: `id`, `name`, `user`, `px` |
| POST | `/api/motif/save` | `{id?, name, px}`; bez `id` nový motiv, vrací `id` |
| POST | `/api/motif/delete` | `{id}`, jen vlastní motivy |
| POST | `/api/motif/show` | `{id}`, přepne na obrazovku Motiv |
| POST | `/api/motif/preview` | `{px}`, obrázek na 60 s (náhled z editoru) |

Id 0 až 14 jsou vánoční motivy (14 = PF s rokem), id 100 až 115 vlastní.

## Protokol

Paket `AA cmd délka data… součet`. Obrázek = `D0(03) D0(00)`, 6× `DA` (79 bodů po
`indexH indexL barva`, index = x · 20 + y), pauza 1,2 s, `D0(04) D0(01)`. Barva 0–180 = odstín / 2,
254 zhasnuto, 255 bílá. Protokol rozluštil projekt
[nzrutman/hello_fairy_ble](https://github.com/nzrutman/hello_fairy_ble) (PROTOCOL.md), časování je převzaté
ze záznamu oficiální aplikace a nezkracuje se.

## Struktura projektu

```
ESP32_Fairy_Curtain.ino   setup() / loop()
config.h            rozměry závěsu, barvy, časování Bluetooth, výchozí hodnoty
fairy_ble.h/.cpp    Bluetooth spojení se závěsem (vlastní úloha, reconnect, keep-alive)
frame.h/.cpp        obrázek 20×20, barvy, písma 3×5 a 3×7, otočení/zrcadlení
screens.h/.cpp      hodiny, letadlo, počasí, radar, obrázky nastavení a test
motifs.h/.cpp       vánoční knihovna (pixel art) a vlastní motivy v NVS
station.h/.cpp      která obrazovka, noční režim, jas, napájení závěsu
settings, wifi_setup, web, web_page, fetcher, net, time_sync, sun, adsb,
forecast, chmu, rainviewer, png_stream, radar_*  převzato z LED_Matrix_Panel
```

Autor: [chiptron.cz](https://chiptron.cz)
