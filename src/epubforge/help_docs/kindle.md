# Eksport Kindle

Wsadowy eksport EPUB do formatów Kindle: **KFX / MOBI / AZW3**. Opcjonalnie napraw
EPUB przed konwersją. Pasek postępu i przycisk **Anuluj** działają jak w Konwerterze
(anulowanie kończy proces silnika).

## KFX: calibre-debug + wtyczka KFX Output

Każdy eksport KFX idzie jedną drogą: `calibre-debug -r "KFX Output"` → dokument
osobisty (PDOC). Wtyczka sama uruchamia Kindle Previewer (na Linuksie przez Wine),
dlatego nie ma osobnego wyboru silnika KFX. Wymagana jest **aktywna** wtyczka w tej
instalacji calibre — stan (aktywna / wyłączona / brak) i wskazówkę naprawy pokazuje
`epubforge doctor`. Kindle Previewer potwierdza dopiero eksport. Istniejący KFX jest
podmieniany dopiero po udanej konwersji.

## Profil KFX

- **Standardowy** — bez zmian w tekście.
- **kindle-pl-kfx** — dla polskich książek: na tymczasowej kopii EPUB-a wstawia
  miękkie łączniki (Pyphen, tylko w tekście polskim) i obchodzi ignorowanie ich
  przez Kindle (`lang="en"` w treści; fragmenty obcojęzyczne i `dc:language`
  zostają nietknięte).

W obu profilach opcjonalnie: usuwanie serii niewidocznych znaków (miękkie łączniki
zostają) i naprawa spacji w nazwach zasobów. Brak wspólnej zależności (calibre,
wtyczka, Previewer, Wine) przerywa wsad; błąd jednej książki — nie. calibre-debug
i wtyczka są sprawdzane raz na wsad, a nie przed każdą książką.
Receptura **kindle-pl** (MOBI) działa jak dotąd.

## Silnik MOBI / AZW3

- **Calibre `ebook-convert`** — ZALECANE (nowoczesny, rozwijany)
- **kindlegen** — generator MOBI Amazona, **oficjalnie wycofany** (2018); działa, ale
  przestarzały — preferuj Calibre

> Czy Calibre lub kindlegen są dostępne — zobaczysz w dolnym pasku statusu;
> stan wtyczki KFX Output pokazuje `epubforge doctor`. Odpowiedniki CLI: `epubforge kfx`, `epubforge mobi`
> (zakładka **Wiersz poleceń**). Pełny opis: `docs/user-guide.md`.
