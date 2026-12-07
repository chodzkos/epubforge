# Profil `kindle-pl-kfx` — polski KFX przez Calibre KFX Output

Profil eksportuje polską książkę EPUB do **KFX jako dokumentu osobistego (PDOC)**
bezpośrednio przez wtyczkę Calibre **KFX Output**. Przed konwersją tworzy
**tymczasową kopię** EPUB-a z ręcznym dzieleniem wyrazów (Pyphen) i obejściem
języka, dzięki któremu czytnik Kindle respektuje polskie miękkie łączniki.
Źródłowy EPUB nigdy nie jest modyfikowany.

> Profil `kindle-pl` (receptura) **pozostaje bez zmian** i nadal eksportuje do MOBI.
> `kindle-pl-kfx` to osobny, nowy profil.

Implementacja jest własna (MIT) — nie zawiera kodu z epubQTools ani innych
projektów na licencji AGPL.

## Wymagania

| Narzędzie | Rola | Jak wykrywane |
|---|---|---|
| `calibre-debug` (Calibre) | uruchamia wtyczkę | `find_tool` + `probe_tool` (`--version`) |
| wtyczka **KFX Output** | właściwa konwersja | zapytanie rejestru wtyczek przez `calibre-debug -c` — `find_plugin("KFX Output")` + `is_disabled` |
| Kindle Previewer 3 | używany *wewnętrznie* przez KFX Output | **nieznany do czasu eksportu** — wtyczka sama go szuka |

Stan wtyczki to jeden z: `active`, `disabled`, `not-registered`, `query-failed`,
`no-calibre-debug`. Sama obecność pliku ZIP wtyczki **nie** wystarcza — liczy się
rejestracja w działającym Calibre. EpubForge nie czyta ani nie zmienia konfiguracji
Calibre użytkownika.

Kindle Previewer jest raportowany uczciwie: `doctor` pokazuje tylko wskazówkę
ścieżki i status `unknown`. Brak Previewera wychodzi dopiero z logu eksportu
(przyczyna `kindle_previewer_missing`). Profil **nie** robi zastępczej konwersji
samym Kindle Previewerem — połączenie `--profile kindle-pl-kfx` z
`--engine kindle-previewer` jest odrzucane.

## Pipeline

1. Walidacja źródła (`source_not_found`, `invalid_epub`).
2. Sprawdzenie zależności: `calibre-debug` i aktywna wtyczka. Nieudane zapytanie
   (`query-failed`) daje ostrzeżenie `plugin_state_unknown`, ale eksport jest
   próbowany.
3. Ukryty katalog roboczy `.epubforge-kfx-*` **w katalogu docelowym** (ten sam
   system plików — gwarancja atomowego `os.replace`).
4. Przygotowanie `input.epub` w katalogu roboczym:
   1. CSS fixer (jeśli `fix_epub_first`),
   2. opcjonalnie: czyszczenie niewidocznych znaków,
   3. opcjonalnie: naprawa spacji w nazwach zasobów,
   4. obejście językowe + dzielenie — tylko gdy książka jest polska
      (pierwszy `dc:language` w OPF) i dzielenie jest włączone.
5. Konwersja — dokładnie ten argv (bez powłoki):

   ```
   calibre-debug -r "KFX Output" -- <katalog_roboczy>/input.epub <katalog_roboczy>/output.kfx
   ```

   Domyślny typ dokumentu KFX Output to **PDOC** (dokument osobisty).
6. Weryfikacja: brak przekroczenia czasu, `returncode == 0`, **żadnej** linii z
   `ERROR:` w logu, plik wynikowy istnieje i nie jest pusty.
7. `os.replace(output.kfx, <output-dir>/<nazwa źródła>.kfx)` — atomowa podmiana.
8. Katalog roboczy zawsze usuwany (`finally`).

Błąd, przekroczenie czasu i anulowanie (Ctrl+C / przycisk **Anuluj**) zabijają
całe drzewo procesów i **nie dotykają** ani źródła, ani istniejącego, dobrego KFX
w katalogu docelowym.

Tryb synchroniczny (`to_kfx`) i strumieniowy (`to_kfx_streaming`, GUI/CLI z
postępem) używają tego samego pipeline'u; dotychczasowe wywołania profilu
`standard` działają jak wcześniej.

## Dzielenie wyrazów i obejście języka

Kindle ignoruje miękkie łączniki w tekście oznaczonym jako polski. Profil:

- wstawia `U+00AD` (SHY) słownikiem Pyphen; słowa, które **już** mają SHY, zostają
  nietknięte (istniejące podziały mają pierwszeństwo);
- dopisuje na końcu `<head>` styl `#epubforge-kindle-pl-hyphens` z
  `hyphens: manual !important` (oraz prefiksy `-webkit-`, `-moz-`, `-epub-`),
  usuwając wcześniejszą regułę `hyphens: auto` dodaną przez epubforge;
- ustawia `lang` i `xml:lang` na `en` na `<body>`, a powtórzone polskie oznaczenia
  (`pl`, `pl-PL`) wewnątrz usuwa lub przepisuje na `en`; oryginalny język
  zapamiętuje atrybut `data-epubforge-lang`;
- **zachowuje fragmenty obcojęzyczne** (np. `<blockquote xml:lang="de">` z
  zagnieżdżonymi `<p>`) — dzieli je słownikiem ich języka, a tekst *po* takim
  elemencie (tail) — językiem rodzica;
- nie dzieli `head`, `title`, `style`, `script`, kodu ani nagłówków `h1`–`h3`;
- **nie zmienia** `dc:language` w OPF — metadane książki pozostają polskie.

Operacja jest idempotentna — ponowne przetworzenie wyniku nie dokłada łączników
ani stylów.

Wyłączenie dzielenia (`--no-hyphenate`, `hyphenate = false`) pomija **całe**
obejście — tekst trafia do KFX Output z oryginalnymi atrybutami języka. Książka
niepolska dostaje ostrzeżenie `not_polish_book` i również nie jest zmieniana.

## Opcjonalne porządki

- `--clean-invisible` — usuwa ciągi **co najmniej 3** wybranych znaków
  niewidocznych (SHY, ZWSP, ZWNJ, ZWJ, WJ, U+2061–U+2064, BOM, U+180E).
  Pojedyncze SHY zostają; sekwencje emoji (ZWJ między emoji, `U+FE0F`) nie są
  psute. Nie dotyka `style`, `script` ani atrybutów.
- `--repair-spaces` — zmienia spacje w nazwach zasobów na `_` (bez kolizji, także
  case-insensitive: `nazwa-2.jpg`). Aktualizuje odwołania w OPF (manifest, guide),
  XHTML/SVG (`href`, `src`, `xlink:href`, `poster`, `data`, `style`), NCX
  (`content/@src`) i CSS (`url()`, `@import`). Zachowuje względne ścieżki,
  kodowanie `%20` → `_`, fragmenty `#id` i zapytania; linki zewnętrzne pomija.
  Ostrzeżenie `resources_renamed`.

## CLI

```sh
epubforge kfx ksiazka.epub --profile kindle-pl-kfx --output-dir ./wyniki --json
epubforge kfx ksiazka.epub --profile kindle-pl-kfx --no-hyphenate
epubforge kfx ksiazka.epub --profile kindle-pl-kfx --clean-invisible --repair-spaces --timeout 900
epubforge run kindle-pl-kfx ksiazki/*.epub          # receptura wsadowa
```

Logi narzędzi idą na **stderr**. Z `--json` na **stdout** trafia **dokładnie
jeden** obiekt JSON — także przy obsłużonym błędzie.

### Wywołanie jako subprocess

```python
import json
import subprocess

argv = [
    "epubforge",
    "kfx",
    "ksiazka.epub",
    "--profile",
    "kindle-pl-kfx",
    "--output-dir",
    "wyniki",
    "--json",
]
proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=1800)
report = json.loads(proc.stdout)  # zawsze jeden obiekt
assert report["exit_code"] == proc.returncode
if report["success"]:
    print(report["output_path"])
else:
    print(report["error"]["cause"], report["error"]["message"])
```

### Schemat `epubforge.kfx/1`

Sukces (kod wyjścia `0`):

```json
{"schema": "epubforge.kfx/1", "success": true, "status": "succeeded", "exit_code": 0,
 "profile": "kindle-pl-kfx", "source": "/home/ja/ksiazka.epub",
 "output_path": "/home/ja/wyniki/ksiazka.kfx", "engine": "calibre-debug",
 "warnings": [], "error": null}
```

Brak Kindle Previewera (kod `2`):

```json
{"schema": "epubforge.kfx/1", "success": false, "status": "failed", "exit_code": 2,
 "profile": "kindle-pl-kfx", "source": "/home/ja/ksiazka.epub",
 "output_path": null, "engine": null, "warnings": [],
 "error": {"cause": "kindle_previewer_missing", "message": "..."}}
```

`ERROR:` w logu mimo powstałego pliku (kod `1`, istniejący KFX nietknięty):

```json
{"schema": "epubforge.kfx/1", "success": false, "status": "failed", "exit_code": 1,
 "profile": "kindle-pl-kfx", "source": "/home/ja/ksiazka.epub",
 "output_path": null, "engine": null, "warnings": [],
 "error": {"cause": "conversion_error_reported", "message": "..."}}
```

Ścieżki `source` i `output_path` są bezwzględne. `output_path` jest ustawione
tylko przy sukcesie i wskazuje faktycznie zapisany plik.

### Kody wyjścia

| Kod | Znaczenie |
|---|---|
| `0` | sukces |
| `1` | błąd konwersji / pliku |
| `2` | brak zależności (`calibre_debug_missing`, `kfx_output_missing`, `kfx_output_disabled`, `kindle_previewer_missing`) lub błędne argumenty |
| `130` | anulowano (SIGINT), przyczyna `cancelled` |

### Przyczyny błędów (`error.cause`)

`source_not_found`, `invalid_epub`, `calibre_debug_missing`, `kfx_output_missing`
(wtyczka niezarejestrowana), `kfx_output_disabled` (zainstalowana, ale wyłączona),
`kindle_previewer_missing`, `conversion_failed`, `conversion_error_reported`,
`no_output`, `timeout`, `output_write_failed`, `cancelled`.

### Ostrzeżenia (`warnings[].code`)

`plugin_state_unknown`, `not_polish_book`, `missing_hyphenation_dictionary`,
`resources_renamed`.

## Wsad (receptura i GUI)

`epubforge run kindle-pl-kfx …` sprawdza **wspólne zależności raz**, przed
pierwszym plikiem. Gdy ich brak — kod `2`, komunikat „Błąd wspólnej zależności
[przyczyna]” i żaden plik nie jest przetwarzany. Błąd pojedynczego pliku jest
oznaczony `[przyczyna] (ten plik)` i nie przerywa pozostałych; brak Previewera
wykryty w trakcie jest oznaczony jako `(wspólna zależność)`.

W GUI (zakładka **Eksport Kindle**, format KFX) wybierz profil **kindle-pl-kfx**;
opcje dzielenia/porządków pojawiają się pod wyborem profilu, a silnik Kindle
Previewer jest wtedy wyłączony. Log idzie do LogView; błąd wspólnej zależności
przerywa wsad z informacją, ile plików pominięto.

## `doctor`

```sh
epubforge doctor            # tabela „Eksport KFX (profil kindle-pl-kfx)”
epubforge doctor --json     # schemat epubforge.doctor/1
```

Fragment `kfx` z `doctor --json`:

```json
"kfx": {
  "calibre_debug": {"available": true, "path": "/usr/bin/calibre-debug", "version": "8.x"},
  "kfx_output": {"state": "active", "active": true,
                 "path": "/home/ja/.config/calibre/plugins/KFX Output.zip",
                 "version": "2.x", "detail": ""},
  "kindle_previewer": {"status": "unknown", "hint_path": null,
                       "note": "verified only during export (KFX Output locates Kindle Previewer itself)"},
  "ready": true
}
```

`ready` oznacza tylko, że `calibre-debug` istnieje, a wtyczka jest aktywna.
Dostępność Previewera potwierdza dopiero udany eksport.

## Linux: Calibre i Kindle Previewer przez Wine lub Podman

Na Linuksie można używać **natywnego calibre**. KFX Output odpowiada za uruchomienie windowsowego Previewera przez Wine. Epubforge nie zmienia konfiguracji wtyczki ani nie nadpisuje `PATH`, `KP4_PATH` czy `WINEPREFIX`; działa jako użytkownik uruchamiający CLI. Zachowane są też ustawienia wtyczki, np. `kfx_output_wineprefix`. Przed konfiguracją epubforge przetestuj to samo `calibre-debug -r "KFX Output" -- input.epub output.kfx` w tej samej sesji.

Jeżeli używasz własnego wrappera `calibre-debug`, musi on obsługiwać `--version`, `-c` i `-r`, przekazywać argumenty ze spacjami bez ich dzielenia oraz udostępniać procesowi **cały katalog wynikowy**, również prywatny podkatalog roboczy. Epubforge nie zakłada, że znalezienie pliku wykonywalnego Previewera w systemie oznacza jego dostępność dla wtyczki.

Automatyczne przygotowanie Previewera przez Wine/Podman dodano do epubQTools **po tagu v1.3**. Epubforge nie instaluje obrazu ani Previewera i nie wykrywa prywatnego znacznika gotowości tamtego skryptu. Środowisko, w którym bezpośrednia komenda calibre działa, nie wymaga osobnego silnika epubforge; pozytywna konwersja w konkretnej konfiguracji Wine/Podman pozostaje testem integracyjnym. [Dokumentacja autora KFX Output](https://www.mobileread.com/forums/showthread.php?t=272407) opisuje obsługiwane konfiguracje i różnicę między domyślnym dokumentem **PDOC** a opcją `--book` (**EBOK**, potencjalnie inne zachowanie m.in. dla X-Ray). Ten profil nie używa `--book`.

## Odbiór na czytniku (USB)

Procedura ręcznej próby na urządzeniu — podziały wyrazów, automatyczny język
słownika, cytat niemiecki, miniatura i okładka PDOC:
[`docs/kindle-usb-test.md`](kindle-usb-test.md).

## API

```python
from pathlib import Path
from epubforge.converters import KfxOptions, to_kfx

result = to_kfx(
    Path("ksiazka.epub"),
    Path("wyniki/"),
    KfxOptions(profile="kindle-pl-kfx", hyphenate=True, timeout=900),
)
print(result.success, result.output_path, [w.code for w in result.warnings])
```

Błędy: `KfxDependencyError` (podklasa `ConverterNotFoundError`) i
`KfxExportError` (podklasa `ConversionError`) — oba mają atrybuty `.cause` i `.log`.
