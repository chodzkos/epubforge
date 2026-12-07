"""Tożsamość dwóch rozdziałów o kolidujących nazwach po naprawie spacji."""

from pathlib import Path

from lxml import etree

from epubforge.core import Epub
from epubforge.core.publication_href import resolve_publication_member
from epubforge.fixers.resource_spaces import repair_resource_spaces
from tests._kindle_pl import build_epub, xhtml


def test_collision_preserves_href_targets_after_reopen(tmp_path: Path) -> None:
    source = build_epub(
        tmp_path / "Kolizja nazw.epub",
        {
            "Text/CZ 1.xhtml": xhtml('<p id="p">pierwszy</p>'),
            "Text/CZ_1.xhtml": xhtml('<p id="p">drugi</p>'),
            "nav/map.xhtml": xhtml(
                '<a href="../Text/CZ%201.xhtml#p">A</a><a href="../Text/CZ_1.xhtml#p">B</a>'
            ),
        },
    )

    def targets(path: Path) -> list[tuple[str, bytes]]:
        with Epub(path) as book:
            nav = "OEBPS/nav/map.xhtml"
            links = etree.fromstring(book.read_file(nav)).xpath('//*[local-name()="a"]/@href')
            return [
                (link.partition("#")[2], book.read_file(resolve_publication_member(nav, link)))
                for link in links
            ]

    before = targets(source)
    assert before[0][1] != before[1][1]
    result = tmp_path / "wynik.epub"
    with Epub(source) as book:
        repair_resource_spaces(book)
        book.save(result)
    assert targets(result) == before
