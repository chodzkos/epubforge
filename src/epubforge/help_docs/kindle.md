# Eksport Kindle

Wsadowy eksport EPUB do formatów Kindle: **KFX / MOBI / AZW3**. Opcjonalnie napraw
EPUB przed konwersją. Pasek postępu i przycisk **Anuluj** działają jak w Konwerterze
(anulowanie kończy proces silnika).

## Silnik KFX

- **Calibre + wtyczka KFX Output** — **ZALECANE**
- **Kindle Previewer 3** — eksperymentalny, wrażliwy na nieidealny EPUB

## Profil KFX: kindle-pl-kfx

Dla polskich książek wybierz profil **kindle-pl-kfx**. Na tymczasowej kopii EPUB-a
wstawia miękkie łączniki (Pyphen) i obchodzi ignorowanie ich przez Kindle w tekście
polskim (`lang="en"` w treści; fragmenty obcojęzyczne i `dc:language` zostają).
Konwersja: `calibre-debug -r "KFX Output"` → dokument osobisty (PDOC). Wymaga
aktywnej wtyczki KFX Output; Kindle Previewer jest sprawdzany dopiero przy eksporcie.
Istniejący KFX jest podmieniany dopiero po udanej konwersji. Opcjonalnie: usuwanie
ciągów niewidocznych znaków i naprawa spacji w nazwach zasobów.
Profil **kindle-pl** (MOBI) działa jak dotąd.

## Silnik MOBI / AZW3

- **Calibre `ebook-convert`** — ZALECANE (nowoczesny, rozwijany)
- **kindlegen** — generator MOBI Amazona, **oficjalnie wycofany** (2018); działa, ale
  przestarzały — preferuj Calibre

> Czy Calibre (+ wtyczka KFX), Kindle Previewer 3 lub kindlegen są dostępne —
> zobaczysz w dolnym pasku statusu. Odpowiedniki CLI: `epubforge kfx`, `epubforge mobi`
> (zakładka **Wiersz poleceń**). Pełny opis: `docs/user-guide.md`.
