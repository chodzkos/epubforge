# Eksport KFX przez Calibre KFX Output (profile `standard` i `kindle-pl-kfx`)

Każdy eksport KFX w EpubForge — CLI `epubforge kfx`, API `to_kfx` /
`to_kfx_streaming`, receptury i GUI — idzie **jednym transakcyjnym potokiem**
bezpośrednio przez wtyczkę Calibre **KFX Output** i tworzy **KFX jako dokument
osobisty (PDOC)**. Profile różnią się tylko przygotowaniem tymczasowej kopii EPUB-a:

| Profil | Przygotowanie kopii |
|---|---|
| `standard` (domyślny) | opcjonalnie CSS fixer, czyszczenie niewidocznych znaków, naprawa spacji w nazwach zasobów |
| `kindle-pl-kfx` | jak wyżej **plus** dzielenie wyrazów Pyphen i obejście językowe Kindle dla polskiej książki |

Źródłowy EPUB nigdy nie jest modyfikowany.

> Receptura `kindle-pl` **pozostaje bez zmian** i nadal eksportuje do **MOBI**
> (`epubforge mobi` też działa jak dotąd).

Implementacja jest własna (MIT) — nie zawiera kodu z epubQTools, KFX Output ani
innych projektów na licencji AGPL. Z wtyczki KFX Output 2.23.0 przejęto wyłącznie
**dosłowne treści komunikatów** do rozpoznawania błędów (patrz niżej).

## Zgodność wsteczna

Dawne ścieżki eksportu KFX (`ebook-convert … .kfx` i bezpośrednie wywołanie Kindle
Previewera jako „silnika zapasowego”) **usunięto** — dawały fałszywe sukcesy i nie
dało się ich zweryfikować. Stare argumenty są przyjmowane jako **aliasy**:

| Dawniej | Teraz |
|---|---|
| `--engine auto` / `calibre` / `kindle-previewer` | ta sama ścieżka `calibre-debug -r "KFX Output"`; wtyczka sama uruchamia Kindle Previewer |
| `KfxOptions(engine=...)` w API / recepturach | jw. — wartość jest walidowana (`KFX_ENGINE_ALIASES`), ale nie zmienia potoku |
| brak `--profile` | `standard` |

Nieznana wartość `engine` w API kończy się `ValueError`, w CLI — błędem argparse.

## Wymagania i wykrywanie

| Narzędzie | Rola | Jak wykrywane |
|---|---|---|
| `calibre-debug` | uruchamia wtyczkę | nadpisanie `overrides.calibre_debug` z konfiguracji, w przeciwnym razie `PATH` / standardowe lokalizacje; `--version` |
| wtyczka **KFX Output** | właściwa konwersja | zapytanie rejestru wtyczek **tej samej** instalacji (patrz niżej) |
| Kindle Previewer | używany *wewnętrznie* przez KFX Output | **nieznany do czasu eksportu** — wtyczka sama go szuka |

`doctor` i eksport wybierają `calibre-debug` tą samą funkcją
(`select_calibre_debug`), więc pytają rejestr dokładnie tej instalacji, która
potem konwertuje.

### Zapytanie rejestru wtyczek

EpubForge uruchamia (bez powłoki, krótki limit czasu 30 s):

```
<wybrany calibre-debug> -c "<stały kod>"
```

Stały kod to `from calibre.customize.ui import find_plugin, is_disabled`,
`p = find_plugin('KFX Output')`, a następnie wypisanie jednej linii-znacznika
`EPUBFORGE_KFX_PLUGIN_STATE=<stan>;<wersja>`. Kod jest stałą w
`epubforge.core.kfx_detection.PROBE_CODE` — nic z wejścia użytkownika nie trafia
do skryptu. Odpowiedź jest ważna tylko przy kodzie wyjścia `0` i **dokładnie
jednej** linii-znaczniku.

| Stan | Znaczenie | Przyczyna błędu eksportu |
|---|---|---|
| `active` | wtyczka zarejestrowana i włączona | — |
| `disabled` | zarejestrowana, ale `is_disabled(p)` | `kfx_output_disabled` |
| `missing` | `find_plugin` zwrócił `None` | `kfx_output_missing` |
| `probe-failed` | brak znacznika, kilka znaczników, kod ≠ 0, błąd uruchomienia | `kfx_output_probe_failed` |
| `probe-timeout` | brak odpowiedzi w limicie czasu | `kfx_output_probe_timeout` |
| `no-calibre-debug` | nie znaleziono `calibre-debug` | `calibre_debug_missing` |

Każdy stan inny niż `active` ma w raporcie **wskazówkę naprawczą** (`hint`), np.
dla `disabled`: `calibre-customize --enable-plugin "KFX Output"`.

EpubForge **nie** czyta `customize.py.json`, nie wnioskuje ze obecności pliku ZIP
wtyczki ani z udanego `calibre-debug -r "KFX Output" -- --help` (ten kończy się
kodem 0 także dla **wyłączonej** wtyczki — sprawdzone na calibre 9.20 + KFX
Output 2.23.0). Niczego też nie instaluje ani nie zmienia w konfiguracji Calibre.

## Potok

1. Walidacja źródła (`source_not_found`, `invalid_epub`).
2. Sprawdzenie zależności: wybrany `calibre-debug` i stan wtyczki `active`
   (inaczej błąd wspólnej zależności, kod `2`).
3. Ukryty katalog roboczy `.epubforge-kfx-*` **w katalogu docelowym** (ten sam
   system plików — atomowe `os.replace`).
4. Przygotowanie `input.epub` w katalogu roboczym:
   1. CSS fixer (jeśli `fix_epub_first`, domyślnie tak; `--no-fix` wyłącza),
   2. opcjonalnie reguła typografii `clean_invisible` (to samo co
      `epubforge typo --clean-invisible`),
   3. opcjonalnie naprawa spacji w nazwach zasobów,
   4. tylko `kindle-pl-kfx`: obejście językowe + dzielenie, gdy książka jest
      polska (pierwszy `dc:language` w OPF) i dzielenie jest włączone.
5. Konwersja — dokładnie ten argv (bez powłoki):

   ```
   calibre-debug -r "KFX Output" -- <katalog_roboczy>/input.epub <katalog_roboczy>/output.kfx
   ```

   Domyślny typ dokumentu KFX Output to **PDOC**; EpubForge nie używa `--book`
   (EBOK).
6. Każda linia logu jest analizowana **w trakcie strumieniowania** (zapamiętany
   log może być przycięty do 2 MB, ale wykrycie `ERROR:` i komunikatów zależności
   nie zależy od przycięcia). Weryfikacja w kolejności: limit czasu → brak
   konfiguracji Wine → brak Previewera → kod wyjścia ≠ 0 → linie `ERROR:` → brak
   lub pusty plik wynikowy.
7. Sprawdzenie anulowania **bezpośrednio przed** `os.replace(output.kfx,
   <output-dir>/<nazwa źródła>.kfx)`.
8. Katalog roboczy zawsze usuwany (`finally`).

Błąd, przekroczenie czasu i anulowanie (Ctrl+C / przycisk **Anuluj**) zabijają
całe drzewo procesów i **nie dotykają** ani źródła, ani istniejącego, dobrego KFX
w katalogu docelowym.

### Komunikaty rozpoznawane w logu

Dosłowne treści z KFX Output 2.23.0, a nie heurystyki:

| Komunikat | Przyczyna | Rodzaj |
|---|---|---|
| `Amazon Kindle Previewer was not found` | `kindle_previewer_missing` | wspólna zależność |
| `Wine registry file … not found`, `Failed to locate wine within …` | `wine_setup_missing` | wspólna zależność |
| linia zawierająca `ERROR:` | `conversion_error_reported` | ten plik |

## Dzielenie wyrazów i obejście języka (`kindle-pl-kfx`)

Kindle ignoruje miękkie łączniki w tekście oznaczonym jako polski. Profil:

- wstawia `U+00AD` (SHY) **polskim** słownikiem Pyphen (`pl_PL`), tą samą funkcją
  co fixer dzielenia wyrazów (`hyphenator.hyphenate_text`); słowa, które **już**
  mają SHY, zostają nietknięte;
- dopisuje na końcu `<head>` styl `#epubforge-kindle-pl-hyphens` z
  `hyphens: manual !important` (oraz prefiksy `-webkit-`, `-moz-`, `-epub-`),
  usuwając wcześniejszą regułę `hyphens: auto` dodaną przez epubforge;
- ustawia `lang` i `xml:lang` na `en` na `<body>`, a powtórzone polskie oznaczenia
  (`pl`, `pl-PL`) wewnątrz usuwa lub przepisuje na `en`; oryginalny język
  zapamiętuje atrybut `data-epubforge-lang`;
- **nie zmienia fragmentów obcojęzycznych** (np. `<blockquote xml:lang="de">` z
  zagnieżdżonymi `<p>`) — nie dostają żadnych SHY ani zmian atrybutów; tekst *po*
  takim elemencie (tail) wraca do języka rodzica i jest dzielony tylko, gdy rodzic
  jest polski. To bezpieczniejsze i nie wymaga dużych słowników obcych języków;
- nie dzieli `head`, `title`, `style`, `script`, kodu ani nagłówków `h1`–`h3`;
- **nie zmienia** `dc:language` w OPF — metadane książki pozostają polskie.

Operacja jest idempotentna — ponowne przetworzenie wyniku nie dokłada łączników
ani stylów.

Wyłączenie dzielenia (`--no-hyphenate`, `hyphenate = false`) pomija **całe**
obejście. Książka niepolska dostaje ostrzeżenie `not_polish_book` i również nie
jest zmieniana.

## Opcjonalne porządki (oba profile)

- `--clean-invisible` — uruchamia regułę typografii `clean_invisible`
  (identyczną jak `epubforge typo --clean-invisible`): usuwa serie **co najmniej
  3** znaków niewidocznych (ZWSP, ZWNJ, ZWJ, WJ, U+2061–U+2064, BOM, U+180E).
  **Miękki łącznik U+00AD nigdy nie należy do serii i nigdy nie jest usuwany**;
  poprawne sekwencje emoji (ZWJ między emoji, `U+FE0F`) zostają.
- `--repair-spaces` — zmienia spacje w nazwach zasobów na `_` (bez kolizji, także
  case-insensitive: `nazwa-2.jpg`). Aktualizuje odwołania w OPF (manifest, guide),
  XHTML/SVG (`href`, `src`, `xlink:href`, `poster`, `data`, `style`), NCX
  (`content/@src`) i CSS. CSS jest parsowany **tinycss2** (bez regexów): zmieniane
  są tylko tokeny `url(...)` i ciągi w `@import`, z obsługą cudzysłowów i escape'ów
  (np. `url('Images/pic (1).jpg')`); komentarze i napisy wyglądające jak URL zostają
  nietknięte. Zachowuje względne ścieżki, `%20` → `_`, fragmenty `#id` i
  zapytania; linki zewnętrzne pomija. Ostrzeżenie `resources_renamed`.

## CLI

```sh
epubforge kfx ksiazka.epub --output-dir ./wyniki --json                  # standard
epubforge kfx ksiazka.epub --profile kindle-pl-kfx --output-dir ./wyniki --json
epubforge kfx ksiazka.epub --profile kindle-pl-kfx --no-hyphenate
epubforge kfx ksiazka.epub --clean-invisible --repair-spaces --timeout 900
epubforge run kindle-pl-kfx ksiazki/*.epub                                # receptura wsadowa
```

Logi narzędzi idą na **stderr**. Z `--json` na **stdout** trafia **dokładnie
jeden** obiekt JSON — także przy obsłużonym błędzie, w tym przy błędnym
`--timeout` (przyczyna `invalid_arguments`, kod `2`). Błędy samego argparse
(nieznana opcja) zachowują standardowy komunikat tekstowy i kod `2`.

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

Wyłączona wtyczka (kod `2`, komunikat zawiera wskazówkę naprawczą):

```json
{"schema": "epubforge.kfx/1", "success": false, "status": "failed", "exit_code": 2,
 "profile": "standard", "source": "/home/ja/ksiazka.epub",
 "output_path": null, "engine": null, "warnings": [],
 "error": {"cause": "kfx_output_disabled", "message": "... calibre-customize --enable-plugin \"KFX Output\" ..."}}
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
| `2` | brak lub błąd wspólnej zależności albo błędne argumenty |
| `130` | anulowano (SIGINT), przyczyna `cancelled` |

### Przyczyny błędów (`error.cause`)

Wspólne zależności (kod `2`, wsad jest przerywany):
`calibre_debug_missing`, `kfx_output_missing`, `kfx_output_disabled`,
`kfx_output_probe_failed`, `kfx_output_probe_timeout`, `kindle_previewer_missing`,
`wine_setup_missing`.

Pojedynczy plik (kod `1`, wsad kontynuuje): `source_not_found`, `invalid_epub`,
`conversion_failed`, `conversion_error_reported`, `no_output`, `timeout`,
`output_write_failed`.

Inne: `invalid_arguments` (kod `2`), `cancelled` (kod `130`).

### Ostrzeżenia (`warnings[].code`)

`not_polish_book`, `resources_renamed`.

## Wsad (receptura, CLI `run` i GUI)

`epubforge run <receptura z krokiem to_kfx> …` sprawdza **wspólne zależności raz**
(`calibre-debug` + stan wtyczki), przed pierwszym plikiem — dla każdego profilu.
Gdy ich brak — kod `2`, komunikat „Błąd wspólnej zależności [przyczyna]” i żaden
plik nie jest przetwarzany.

Wynik tej jednej sondy (niezmienny, serializowalny `KfxConverterContext`: ścieżka
`calibre-debug` + wersja wtyczki) jest przekazywany do każdej książki wsadu — także
do procesów roboczych `--jobs N` (również przy starcie `spawn`). Wsad N książek
uruchamia więc `calibre-debug` dokładnie **1×** `--version`, **1×** sondę rejestru
(`-c`) i **N×** eksport (`-r "KFX Output"`), zamiast sondować przed każdą książką.
Kontekst żyje tylko w obrębie jednego wsadu: każdy kolejny wsad i każde pojedyncze
`epubforge kfx` sondują od nowa (brak globalnego cache i stanu w środowisku).
Biblioteka: `resolve_kfx_context()` + `to_kfx(..., context=...)` /
`run_recipe(..., kfx_context=...)`; bez kontekstu eksport sonduje sam.

Zależności widoczne dopiero w trakcie eksportu (`kindle_previewer_missing`,
`wine_setup_missing`) są oznaczone `(wspólna zależność)` i **przerywają** wsad:
pozostałe pliki są pomijane, a na stderr trafia „Przerwano wsad — pominięto
plików: N” (kod `2`). Przy `--jobs > 1` oczekujące zadania są anulowane. Błąd
pojedynczej książki jest oznaczony `[przyczyna] (ten plik)` i **nie** przerywa
pozostałych.

To samo zachowanie ma GUI: zakładka **Eksport Kindle** (format KFX, wybór profilu
`Standardowy` / `kindle-pl-kfx`) oraz uruchamianie receptur w zakładce **Napraw**.
Log idzie do LogView; błąd wspólnej zależności kończy wsad z informacją, ile plików
pominięto. GUI sonduje zależności raz na wsad (przy pierwszej książce) i używa tego
samego kontekstu dla pozostałych. Wyboru „silnika KFX” w GUI już nie ma.

## `doctor`

```sh
epubforge doctor            # tabela „Eksport KFX (calibre-debug + KFX Output)”
epubforge doctor --json     # schemat epubforge.doctor/1
```

Fragment `kfx` z `doctor --json` (wtyczka wyłączona):

```json
"kfx": {
  "calibre_debug": {"available": true, "path": "/opt/calibre/calibre-debug", "version": "9.20"},
  "kfx_output": {"state": "disabled", "active": false, "version": "2.23.0", "detail": "",
                 "hint": "Enable the plugin in this calibre installation: calibre-customize --enable-plugin \"KFX Output\" (or Preferences > Plugins)."},
  "kindle_previewer": {"status": "unknown", "hint_path": null,
                       "environment": {"KP4_PATH": null, "WINEPREFIX": null},
                       "note": "verified only during export (KFX Output locates Kindle Previewer itself)"},
  "prerequisites_met": false,
  "export_ready": false
}
```

- `prerequisites_met` — `calibre-debug` istnieje i wtyczka jest `active`.
- `export_ready` — `"unknown"`, gdy warunki wstępne są spełnione (Previewer i Wine
  potwierdza dopiero eksport), albo `false`, gdy nie są. Doctor **nigdy** nie
  zgłasza pełnej gotowości `true`; dawny klucz `ready` usunięto.
- `kindle_previewer.environment` pokazuje wartości `KP4_PATH` i `WINEPREFIX`
  dziedziczone przez `calibre-debug`; `hint_path` to tylko informacyjna ścieżka
  znalezionego Previewera.

## Linux: natywny calibre, Wine i Previewer

Na Linuksie używaj **natywnego calibre**. To KFX Output odpowiada za uruchomienie
windowsowego Kindle Previewera przez Wine. EpubForge:

- przekazuje `calibre-debug` **odziedziczone środowisko** bez zmian — `PATH`,
  `KP4_PATH`, `WINEPREFIX` — i działa jako użytkownik uruchamiający CLI/GUI;
- nie zmienia ustawień (tweaków) wtyczki w natywnym calibre, np.
  `kfx_output_previewer_path` czy `kfx_output_wineprefix` — wtyczka czyta je
  sama;
- nie instaluje Wine, Previewera ani obrazów kontenerów.

Przed konfiguracją EpubForge sprawdź to samo
`calibre-debug -r "KFX Output" -- input.epub output.kfx` w tej samej sesji. Brak
prefiksu Wine (`Wine registry file … not found`) lub binarki Wine
(`Failed to locate wine within …`) daje przyczynę `wine_setup_missing`, a brak
Previewera — `kindle_previewer_missing`.

Własny wrapper `calibre-debug` musi obsługiwać `--version`, `-c` i `-r`,
przekazywać argumenty (także ze spacjami) bez zmian oraz udostępniać procesowi
**cały katalog wynikowy** z prywatnym podkatalogiem roboczym. Wrapper, który nie
przepuszcza `-c`, da stan `probe-failed` zamiast fałszywego `active`.

Późniejszy wrapper Podman z epubQTools (dodany **po tagu v1.3**) **nie jest
automatycznie przygotowywany** przez EpubForge — nie budujemy obrazu ani nie
szukamy jego prywatnego znacznika gotowości. Jeżeli taki wrapper udostępnia
zgodny `calibre-debug`, można go wskazać nadpisaniem `overrides.calibre_debug`.
[Dokumentacja autora KFX Output](https://www.mobileread.com/forums/showthread.php?t=272407)
opisuje obsługiwane konfiguracje oraz różnicę między **PDOC** a `--book` (**EBOK**).

## Stan weryfikacji (zmierzony)

Materiał testowy: [`tests/fixtures/Próba Kindle PL.epub`](../tests/fixtures/Próba%20Kindle%20PL.epub).

| Sprawdzenie | Wynik |
|---|---|
| EPUBCheck 5.4.0 — źródło i kopia przygotowana przez `kindle-pl-kfx` | **0 błędów, 0 ostrzeżeń** |
| Izolowany calibre 9.20 + KFX Output 2.23.0, wtyczka wyłączona | `--help` wtyczki nadal kod 0; `doctor --json` → `disabled` |
| Ta sama instalacja, wtyczka włączona | `doctor --json` → `active`, Previewer `unknown`; eksport dotarł do wyszukania Previewera i zakończył się `kindle_previewer_missing` (kod 2); **nie powstał żaden KFX**, źródło i poprzedni wynik nietknięte |
| Pełna konwersja z działającym Previewerem | **przeszła** na Linuksie (Previewer 4.0.6 / Wine Staging 11.23); [KFX i zapis CLI](kindle-usb-test.md#wynik-próby-integracyjnej-linux) |
| Kindle przez USB: podziały wyrazów, słownik, niemiecki cytat, okładka/miniatura | **oczekuje** — procedura: [`docs/kindle-usb-test.md`](kindle-usb-test.md) |

Testy regresji:

- `tests/test_kfx_live_registry.py::test_doctor_queries_disabled_plugin_in_export_installation`
  — z prawdziwym calibre i ZIP-em KFX Output, w izolowanej konfiguracji calibre;
  sprawdza `doctor --json` **i** eksport (`kfx_output_disabled`). Pomijany bez
  zmiennych środowiskowych:

  ```sh
  EPUBFORGE_TEST_CALIBRE_BIN=$TMPDIR/kfx-integration/calibre \
  EPUBFORGE_TEST_KFX_ZIP="$TMPDIR/KFX Output.zip" \
  .venv/bin/pytest tests/test_kfx_live_registry.py
  ```

- `test_ci_disabled_plugin_with_working_help` (ten sam plik) — zwykły test CI z
  fałszywym `calibre-debug`, którego `--help` kończy się sukcesem, a rejestr
  zgłasza wyłączoną wtyczkę.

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

Błędy: `KfxDependencyError` (podklasa `ConverterNotFoundError`, wspólna
zależność) i `KfxExportError` (podklasa `ConversionError`, ten plik) — oba mają
atrybuty `.cause` i `.log`. Stan środowiska bez eksportu:
`epubforge.core.kfx_detection.probe_kfx_environment()`.
