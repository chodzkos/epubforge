"""Testy obejścia językowego Kindle dla polskich książek (profil ``kindle-pl-kfx``).

Kontrakt: XHTML polskiej książki dostaje ``lang``/``xml:lang`` = ``en`` na ``body``
(Kindle stosuje wtedy ręczne miękkie łączniki), polskie znaczniki ``pl``/``pl-PL`` są
normalizowane, fragmenty obcojęzyczne zachowują atrybuty i są dzielone własnym
słownikiem, ``dc:language`` w OPF zostaje nietknięte, a całość jest idempotentna.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pyphen
import pytest
from lxml import etree

from epubforge.core import Epub
from epubforge.fixers.hyphenator import CSS_HYPHENATION_RULE, SOFT_HYPHEN
from epubforge.fixers.kindle_lang import (
    HYPHENS_STYLE_ID,
    LANG_MARKER_ATTR,
    KindleLangOptions,
    apply_kindle_pl_workaround,
    book_language,
    is_polish,
)
from tests._kindle_pl import XHTML_NS, XML_LANG, build_epub, xhtml

CHAPTER = "OEBPS/text/ch1.xhtml"


def _hy(lang: str, word: str) -> str:
    return cast(str, pyphen.Pyphen(lang=lang).inserted(word, hyphen=SOFT_HYPHEN))


def _run(epub_path: Path, options: KindleLangOptions | None = None) -> bytes:
    with Epub(epub_path) as epub:
        apply_kindle_pl_workaround(epub, options or KindleLangOptions())
        epub.save()
        return epub.read_file(CHAPTER)


def _root(data: bytes) -> etree._Element:
    return etree.fromstring(data)


def _find(root: etree._Element, tag: str) -> list[etree._Element]:
    return list(root.iter(f"{{{XHTML_NS}}}{tag}"))


def test_is_polish_accepts_variants() -> None:
    assert is_polish("pl")
    assert is_polish("pl-PL")
    assert is_polish("PL_pl")
    assert not is_polish("plx")
    assert not is_polish("en")
    assert not is_polish(None)
    assert not is_polish("")


def test_book_language_reads_first_dc_language(tmp_path: Path) -> None:
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")}, language="pl-PL")
    with Epub(path) as epub:
        assert book_language(epub) == "pl-PL"
    path2 = build_epub(tmp_path / "c.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")}, language=None)
    with Epub(path2) as epub:
        assert book_language(epub) == ""


def test_body_switched_to_en_and_polish_hyphenated(tmp_path: Path) -> None:
    word = "konstantynopolitańczykowianeczka"
    path = build_epub(
        tmp_path / "b.epub",
        {
            "text/ch1.xhtml": xhtml(
                f"<p>{word} niezwykłość</p>", html_attrs=' lang="pl" xml:lang="pl"'
            )
        },
    )
    data = _run(path)
    root = _root(data)
    body = _find(root, "body")[0]
    assert body.get("lang") == "en"
    assert body.get(XML_LANG) == "en"
    assert root.get("lang") == "en"
    assert root.get(LANG_MARKER_ATTR) == "pl"
    text = "".join(_find(root, "p")[0].itertext())
    assert _hy("pl", word) in text
    assert _hy("pl", "niezwykłość") in text
    # OPF: oryginalny dc:language pozostaje polski.
    with Epub(path) as epub:
        assert book_language(epub) == "pl"


def test_repeated_polish_markup_is_normalized(tmp_path: Path) -> None:
    body = '<p lang="pl">pierwszy akapit</p><p xml:lang="pl-PL">drugi akapit</p><div lang="PL"><p>x</p></div>'
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body)})
    root = _root(_run(path))
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for attr in ("lang", XML_LANG):
            value = element.get(attr)
            assert value is None or not value.lower().startswith("pl"), etree.tostring(element)
    # Akapity dziedziczą ``en`` po body — bez powielonych atrybutów.
    assert all(p.get("lang") is None for p in _find(root, "p"))


def test_foreign_passages_with_nested_p_and_tails(tmp_path: Path) -> None:
    body = (
        '<div lang="de" xml:lang="de">'
        "<p>Donaudampfschifffahrtsgesellschaft</p>"
        '<p lang="pl">zażółcić gęślą jaźń niezwykłość</p>'
        "</div>"
        '<p>Przed <span lang="de">Schifffahrtsgesellschaft</span> niezwykłość po</p>'
    )
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body)})
    root = _root(_run(path))
    div = _find(root, "div")[0]
    assert div.get("lang") == "de"
    assert div.get(XML_LANG) == "de"
    german_p, nested_polish, _mixed = _find(root, "p")
    assert german_p.text == _hy("de", "Donaudampfschifffahrtsgesellschaft")
    # Polski akapit wewnątrz niemieckiego bloku musi jawnie dostać en (nie dziedziczy de).
    assert nested_polish.get("lang") == "en"
    assert nested_polish.get(XML_LANG) == "en"
    assert nested_polish.get(LANG_MARKER_ATTR) == "pl"
    assert _hy("pl", "niezwykłość") in nested_polish.text
    span = _find(root, "span")[0]
    assert span.get("lang") == "de"
    assert span.text == _hy("de", "Schifffahrtsgesellschaft")
    # Ogon po obcym spanie wraca do języka rodzica (polski słownik).
    assert span.tail is not None and _hy("pl", "niezwykłość") in span.tail


def test_existing_soft_hyphens_are_preserved(tmp_path: Path) -> None:
    manual = f"kon{SOFT_HYPHEN}stantynopolitańczykowianeczka"
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(f"<p>{manual}</p>")})
    root = _root(_run(path))
    assert _find(root, "p")[0].text == manual


def test_skips_headers_code_and_head(tmp_path: Path) -> None:
    body = "<h1>niezwykłość</h1><p><code>niezwykłość</code></p>"
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body)})
    data = _run(path)
    root = _root(data)
    assert _find(root, "h1")[0].text == "niezwykłość"
    assert _find(root, "code")[0].text == "niezwykłość"
    assert _find(root, "title")[0].text == "Test"


def test_hyphens_manual_overrides_previous_epubforge_auto(tmp_path: Path) -> None:
    css = f"p {{ margin: 0 }}\n\n{CSS_HYPHENATION_RULE}\n"
    head = '<link rel="stylesheet" type="text/css" href="../styles/main.css"/>'
    head += f"<style>{CSS_HYPHENATION_RULE}</style>"
    path = build_epub(
        tmp_path / "b.epub",
        {"text/ch1.xhtml": xhtml("<p>tekst</p>", head=head), "styles/main.css": css},
    )
    data = _run(path)
    root = _root(data)
    styles = _find(root, "style")
    assert [style.get("id") for style in styles] == [HYPHENS_STYLE_ID]
    assert "hyphens: manual !important" in (styles[0].text or "")
    # Nasz styl jest ostatni w head — wygrywa kaskadę z arkuszami linkowanymi.
    head_el = _find(root, "head")[0]
    assert head_el[-1] is styles[0]
    with Epub(path) as epub:
        new_css = epub.read_file("OEBPS/styles/main.css").decode()
    assert "hyphens: auto" not in new_css
    assert "p { margin: 0 }" in new_css


def test_workaround_is_idempotent(tmp_path: Path) -> None:
    body = (
        '<p lang="pl-PL">zażółcić gęślą jaźń niezwykłość</p>'
        '<div lang="de"><p>Schifffahrtsgesellschaft</p><p lang="pl">niezwykłość</p></div>'
        '<p lang="en">extraordinary hyphenation</p>'
    )
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body)})
    first = _run(path)
    second = _run(path)
    assert first == second
    # Prawdziwy angielski fragment pozostaje angielski (nie myli się z naszym ``en``).
    root = _root(second)
    english = [
        p for p in _find(root, "p") if p.get(LANG_MARKER_ATTR) is None and p.get("lang") == "en"
    ]
    assert len(english) == 1
    assert english[0].text == _hy("en", "extraordinary") + " " + _hy("en", "hyphenation")


def test_disabled_hyphenation_only_switches_nothing(tmp_path: Path) -> None:
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml("<p>niezwykłość</p>")})
    with Epub(path) as epub:
        report = apply_kindle_pl_workaround(epub, KindleLangOptions(hyphenate=False))
        data = epub.read_file(CHAPTER)
    root = _root(data)
    # Bez dzielenia słów nie ma sensu obejście językowe — dokument nietknięty.
    assert SOFT_HYPHEN not in data.decode()
    assert _find(root, "body")[0].get("lang") is None
    assert report.documents_changed == 0


@pytest.mark.parametrize("lang", ["xx", "tlh"])
def test_unknown_foreign_language_is_reported_and_untouched(tmp_path: Path, lang: str) -> None:
    body = f'<p lang="{lang}">niezwykłość</p>'
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body)})
    with Epub(path) as epub:
        report = apply_kindle_pl_workaround(epub, KindleLangOptions())
        data = epub.read_file(CHAPTER)
    assert lang in report.missing_dictionaries
    assert _find(_root(data), "p")[0].text == "niezwykłość"


FIXTURE = Path(__file__).parent / "fixtures" / "Próba Kindle PL.epub"


def test_fixture_polish_book_with_german_blockquote(tmp_path: Path) -> None:
    """Fixtura odbiorowa: ``pl-PL`` na akapitach, niemiecki ``blockquote`` (tylko xml:lang)."""
    from epubforge.converters.kfx_prepare import PrepareOptions, prepare_kindle_pl_epub
    from tests._kindle_pl import read_member

    original = FIXTURE.read_bytes()
    target = tmp_path / "prepared.epub"
    report = prepare_kindle_pl_epub(FIXTURE, target, PrepareOptions())
    assert FIXTURE.read_bytes() == original
    assert report.workaround_applied is True
    assert report.warnings == []

    root = _root(read_member(target, "EPUB/rozdzial.xhtml").encode("utf-8"))
    body = _find(root, "body")[0]
    assert (body.get("lang"), body.get(XML_LANG)) == ("en", "en")
    assert _find(root, "div")[0].get("lang") is None  # pl-PL pod polskim body — usunięte
    blockquote = _find(root, "blockquote")[0]
    assert blockquote.get(XML_LANG) == "de"
    german = "".join(blockquote.itertext())
    assert _hy("de", "Verantwortung") in german
    assert _hy("pl", "Verantwortung") not in german  # bez polskich podziałów w cytacie
    polish_p = _find(root, "p")
    for paragraph in (polish_p[0], polish_p[-1]):
        assert paragraph.get("lang") is None and paragraph.get(XML_LANG) is None
    assert "od­po­wie­dzial­ność" in "".join(polish_p[-1].itertext())
    assert _find(root, "h1")[0].text == "Próba czytnika"  # nagłówki bez dzielenia

    nav = _root(read_member(target, "EPUB/nav.xhtml").encode("utf-8"))
    assert _find(nav, "body")[0].get("lang") == "en"
    opf = read_member(target, "EPUB/book.opf")
    assert "<dc:language>pl</dc:language>" in opf
    assert 'properties="cover-image"' in opf
    with Epub(target) as epub:
        assert epub.read_file("EPUB/cover.jpg") == _member(FIXTURE, "EPUB/cover.jpg")


def _member(path: Path, name: str) -> bytes:
    import zipfile

    with zipfile.ZipFile(path) as zf:
        return zf.read(name)
