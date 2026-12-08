# Próba odbiorowa KFX przez USB

Materiał: `tests/fixtures/Próba Kindle PL.epub` (tekst i okładka na potrzeby projektu, język publikacji `pl`, oznaczenia `pl-PL` na akapitach, niemieckie `blockquote` z dwoma akapitami). EPUBCheck 5.4.0: 0 błędów i 0 ostrzeżeń. To EPUB wejściowy, nie wzorcowy ani uprzednio przetestowany na urządzeniu KFX.

```sh
epubforge doctor --json
epubforge kfx 'tests/fixtures/Próba Kindle PL.epub' --profile kindle-pl-kfx --output-dir './wyniki' --json
```

1. Po sukcesie skopiuj wskazany **KFX** do `documents/` przez USB, bez Send to Kindle i bez ponownej konwersji. Bezpiecznie odłącz czytnik, poczekaj na zaindeksowanie. Zapisz model, firmware, wersje calibre, KFX Output i Previewera.
2. Otwórz *Próba Kindle PL*. Powiększ czcionkę lub zmień marginesy, by długie słowa wypadały na końcu wiersza. Porównaj zaobserwowane podziały z punktami polskiego słownika: `od-po-wie-dzial-ność`, `nie-pod-le-głość`, `rze-czy-wi-stość`. Łącznika nie powinno być w środku wiersza. Nie każde dozwolone miejsce musi zostać wykorzystane.
3. Przy zainstalowanym polskim słowniku przytrzymaj „odpowiedzialność”. Sprawdź **automatycznie wybrany język słownika** i czy odszukano całe słowo. Nie przełączaj na polski ręcznie przed próbą. Obejście `lang="en"` wpływa na układ tekstu; zachowanie firmware i słownika należy sprawdzić, nie zakładać.
4. W cytacie „Die Wirklichkeit kennt keine Sprachgrenzen” oraz w następnym akapicie sprawdź, czy nie ma polskich podziałów. Jeśli jest dostępny niemiecki słownik, sprawdź zaznaczenie „Verantwortung”. Po cytacie wróć do polskiego akapitu i powtórz próbę słownika.
5. Sprawdź osobno: miniaturę w bibliotece i okładkę po otwarciu z menu czytnika. Oczekiwany obraz to czarna ramka i napis **KINDLE / PL / DE** na białym tle. Odnotuj ewentualne różnice dla dokumentu osobistego (PDOC); sama obecność JPEG-a w EPUB-ie nie dowodzi, że Kindle pokaże miniaturę.

## Wynik próby integracyjnej (Linux)

EPUBCheck 5.4.0 zaakceptował zarówno źródłową próbkę, jak i kopię przygotowaną dla KFX: **0 błędów i 0 ostrzeżeń**. W izolowanej instalacji calibre 9.20 z KFX Output 2.23.0, po wyłączeniu wtyczki jej `--help` nadal kończył się kodem 0; `epubforge doctor --json` poprawnie zwrócił `kfx.kfx_output.state = "disabled"`. Po włączeniu wtyczki doctor zwrócił `active` i `kfx.kindle_previewer.status = "unknown"`. Eksport dotarł do wyszukania Previewera i zakończył się kodem 2 z `error.cause = "kindle_previewer_missing"`. Nie powstał nowy KFX, źródło i poprzedni plik wynikowy pozostały nietknięte. Była to osobna próba negatywna.

**Próba pozytywna:** [gotowy plik KFX](acceptance/kindle-pl-kfx/Próba%20Kindle%20PL.kfx) · [wynik `kfx --json` ze ścieżkami względem katalogu repozytorium](acceptance/kindle-pl-kfx/kfx.json). Natywne calibre 9.20, KFX Output 2.23.0, Kindle Previewer 4.0.6 przez Wine Staging 11.23 (WoW64, izolowany prefiks; bez Podmana). Publiczne CLI zwróciło `succeeded` i kod 0. SHA-256 pliku: `044a9197f0251dbc88e5f02a1b87a33442fe2a9bcb1043613d47eefe12116ea8`. Odczyt gotowego kontenera potwierdził PDOC, język `pl`, tytuł „Próba Kindle PL” oraz 25 i 14 miękkich łączników w polskich akapitach przed i po cytacie, po 0 w obu niemieckich akapitach. Wtyczka sygnalizowała na stderr nierozpoznane metadane wersji Previewera, ale nie błąd konwersji.

**Karta odbioru USB** — fizyczny czytnik nie był dostępny. Wgraj powyższy KFX bez rekonwersji, zgodnie z punktami 1–5.

Model / firmware: … · zainstalowane słowniki: … · rozmiar czcionki / marginesy: …

| Obserwacja | Wynik do wpisania |
|---|---|
| Polskie słowo i miejsce faktycznego podziału na końcu wiersza | … |
| Automatyczny słownik przed cytatem i po nim; rozpoznanie całego słowa | … |
| Niemiecki cytat: podziały i automatyczny słownik dla „Verantwortung” | … |
| Miniatura w bibliotece po USB | … |
| Okładka po otwarciu książki | … |
