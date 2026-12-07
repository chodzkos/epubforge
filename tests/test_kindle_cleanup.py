"""Testy opcjonalnych napraw profilu ``kindle-pl-kfx``.

* czyszczenie serii (≥ 3) wybranych niewidocznych znaków — pojedyncze U+00AD i emoji zostają;
* naprawa spacji w nazwach zasobów — bezkolizyjna, z zachowaniem względnych URI,
  ``%20``, fragmentów oraz odwołań z OPF, XHTML, CSS i NCX.
"""

from __future__ import annotations

from pathlib import Path

from epubforge.core import Epub
from epubforge.fixers.invisible_chars import INVISIBLE_CHARS, clean_invisible, clean_invisible_runs
from epubforge.fixers.resource_spaces import repair_resource_spaces
from tests._kindle_pl import build_epub, member_names, read_member, xhtml

SHY = "­"
ZWSP = "​"
ZWJ = "‍"
WJ = "⁠"
BOM = "﻿"


def test_selected_set_contains_expected_characters() -> None:
    assert {ZWSP, ZWJ, WJ, BOM} <= INVISIBLE_CHARS
    assert SHY not in INVISIBLE_CHARS
    # Selektory wariantu (emoji) i znaki kierunku NIE są czyszczone.
    assert "️" not in INVISIBLE_CHARS
    assert "‎" not in INVISIBLE_CHARS


def test_runs_of_three_or_more_are_removed() -> None:
    text, count = clean_invisible_runs(f"ab{ZWSP}{ZWSP}{ZWSP}cd{SHY}{WJ}{BOM}{ZWSP}ef")
    assert text == f"abcd{SHY}ef"
    assert count == 2


def test_short_runs_single_shy_and_emoji_are_kept() -> None:
    family = "\U0001f468‍\U0001f469‍\U0001f467"
    heart_fire = "❤️‍\U0001f525"
    source = f"nie{SHY}zwy{SHY}kły {ZWSP}{ZWSP}x {family} {heart_fire}"
    text, count = clean_invisible_runs(source)
    assert text == source
    assert count == 0


def test_typo_opt_in_preserves_soft_hyphen(tmp_path: Path) -> None:
    from epubforge.cli.main import main

    junk = ZWSP * 3
    path = build_epub(tmp_path / "b.epub", {"c.xhtml": xhtml(f"<p>nie{SHY}{junk}zwykły</p>")})
    assert main(["typo", str(path), "--clean-invisible"]) == 0
    chapter = read_member(path, "OEBPS/c.xhtml")
    assert f"nie{SHY}zwykły" in chapter


def test_run_between_emoji_keeps_single_joiner() -> None:
    text, count = clean_invisible_runs(f"\U0001f468{ZWJ}{ZWJ}{ZWSP}\U0001f469")
    assert text == f"\U0001f468{ZWJ}\U0001f469"
    assert count == 1


def test_clean_invisible_on_epub_skips_style_and_attributes(tmp_path: Path) -> None:
    junk = ZWSP * 4
    body = f'<p title="a{junk}b">te{junk}kst</p>'
    head = f"<style>p {{ content: '{junk}' }}</style>"
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml(body, head=head)})
    with Epub(path) as epub:
        removed = clean_invisible(epub)
        epub.save()
    data = read_member(path, "OEBPS/text/ch1.xhtml")
    assert removed == 1
    assert ">tekst</p>" in data
    assert f'title="a{junk}b"' in data
    assert f"content: '{junk}'" in data


def _spaced_epub(tmp_path: Path) -> Path:
    chapter = xhtml(
        '<p><a href="Chapter%20Two.xhtml#sec%201">dalej</a> '
        '<a href="../Text%20Files/Chapter%20Two.xhtml">katalog</a> '
        '<a href="http://example.com/a%20b">www</a> '
        '<a href="#local">lokalny</a></p>'
        '<img src="../Images/my%20pic.jpg" alt="x"/>'
        '<img src="../Images/my pic.png" alt="y"/>',
        head='<link rel="stylesheet" href="../Styles/main%20style.css"/>',
    )
    chapter_two = xhtml('<p id="sec 1">druga</p><img src="../Images/my_pic.jpg" alt="z"/>')
    css = (
        '@import "extra%20rules.css";\n'
        "body { background: url('../Images/my%20pic.jpg') }\n"
        "p { background: url(../Images/my_pic.jpg) }\n"
    )
    ncx = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/><docTitle><text>T</text></docTitle>
  <navMap>
    <navPoint id="n1" playOrder="1"><navLabel><text>1</text></navLabel>
      <content src="Text%20Files/Chapter%20One.xhtml"/></navPoint>
    <navPoint id="n2" playOrder="2"><navLabel><text>2</text></navLabel>
      <content src="Text%20Files/Chapter%20Two.xhtml#sec%201"/></navPoint>
  </navMap>
</ncx>
"""
    documents: dict[str, str | bytes] = {
        "Text Files/Chapter One.xhtml": chapter,
        "Text Files/Chapter Two.xhtml": chapter_two,
        "Styles/main style.css": css,
        "Styles/extra rules.css": "p { margin: 0 }\n",
        "Images/my pic.jpg": b"\xff\xd8JPEG",
        "Images/my_pic.jpg": b"\xff\xd8OTHER",
        "Images/my pic.png": b"\x89PNG",
        "toc.ncx": ncx,
    }
    manifest = [
        ("c1", "Text%20Files/Chapter%20One.xhtml", "application/xhtml+xml"),
        ("c2", "Text Files/Chapter Two.xhtml", "application/xhtml+xml"),
        ("css", "Styles/main%20style.css", "text/css"),
        ("css2", "Styles/extra%20rules.css", "text/css"),
        ("img1", "Images/my%20pic.jpg", "image/jpeg"),
        ("img2", "Images/my_pic.jpg", "image/jpeg"),
        ("img3", "Images/my%20pic.png", "image/png"),
        ("ncx", "toc.ncx", "application/x-dtbncx+xml"),
    ]
    guide = '<guide><reference type="text" href="Text%20Files/Chapter%20One.xhtml#top"/></guide>'
    return build_epub(
        tmp_path / "spaced.epub",
        documents,
        manifest=manifest,
        spine=["c1", "c2"],
        extra_opf=guide,
    )


def test_repair_spaces_renames_collision_safe_and_rewrites_references(tmp_path: Path) -> None:
    path = _spaced_epub(tmp_path)
    with Epub(path) as epub:
        renamed = repair_resource_spaces(epub)
        epub.save()

    # Bezkolizyjnie: istniejący my_pic.jpg zostaje, spacja dostaje sufiks.
    assert renamed["OEBPS/Images/my pic.jpg"] == "OEBPS/Images/my_pic-2.jpg"
    assert renamed["OEBPS/Images/my pic.png"] == "OEBPS/Images/my_pic.png"
    assert renamed["OEBPS/Text Files/Chapter One.xhtml"] == "OEBPS/Text_Files/Chapter_One.xhtml"
    names = member_names(path)
    assert not any(" " in name for name in names)
    assert "OEBPS/Images/my_pic.jpg" in names  # nieruszony
    with Epub(path) as epub:
        assert epub.read_file("OEBPS/Images/my_pic-2.jpg") == b"\xff\xd8JPEG"
        assert epub.read_file("OEBPS/Images/my_pic.jpg") == b"\xff\xd8OTHER"

    opf = read_member(path, "OEBPS/content.opf")
    assert 'href="Text_Files/Chapter_One.xhtml"' in opf
    assert 'href="Text_Files/Chapter_Two.xhtml"' in opf
    assert 'href="Images/my_pic-2.jpg"' in opf
    assert 'href="Images/my_pic.jpg"' in opf
    assert 'href="Text_Files/Chapter_One.xhtml#top"' in opf  # guide z fragmentem

    one = read_member(path, "OEBPS/Text_Files/Chapter_One.xhtml")
    assert 'href="Chapter_Two.xhtml#sec%201"' in one  # fragment zachowany dosłownie
    assert 'href="../Text_Files/Chapter_Two.xhtml"' in one  # względny URI zachowany
    assert 'href="http://example.com/a%20b"' in one  # zewnętrzny nietknięty
    assert 'href="#local"' in one
    assert 'src="../Images/my_pic-2.jpg"' in one
    assert 'src="../Images/my_pic.png"' in one
    assert 'href="../Styles/main_style.css"' in one

    two = read_member(path, "OEBPS/Text_Files/Chapter_Two.xhtml")
    assert 'src="../Images/my_pic.jpg"' in two  # odwołanie do nieruszonego pliku

    css = read_member(path, "OEBPS/Styles/main_style.css")
    assert '@import "extra_rules.css";' in css
    assert "url('../Images/my_pic-2.jpg')" in css
    assert "url(../Images/my_pic.jpg)" in css

    ncx = read_member(path, "OEBPS/toc.ncx")
    assert 'src="Text_Files/Chapter_One.xhtml"' in ncx
    assert 'src="Text_Files/Chapter_Two.xhtml#sec%201"' in ncx


def test_repair_spaces_is_noop_without_spaces(tmp_path: Path) -> None:
    path = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")})
    with Epub(path) as epub:
        assert repair_resource_spaces(epub) == {}
        assert epub.pending_changes().modified == {}
