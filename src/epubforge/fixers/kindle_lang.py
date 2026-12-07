"""Obejście językowe Kindle dla polskich książek (profil ``kindle-pl-kfx``).

Kindle (KFX) nie dzieli wyrazów w treści oznaczonej jako polska — ręczne miękkie
łączniki (U+00AD) respektuje dopiero w treści o języku obsługiwanym przez czytnik.
Obejście, stosowane WYŁĄCZNIE na tymczasowej kopii EPUB-a przed eksportem:

* ``body`` dostaje ``lang="en"`` i ``xml:lang="en"`` (``html`` też, jeśli był polski);
* powtarzane polskie znaczniki (``pl``/``pl-PL``/…) są normalizowane — zbędne
  usuwane, a wewnątrz obcego fragmentu jawnie zamieniane na ``en``;
* fragmenty obcojęzyczne (np. ``<div lang="de">`` z zagnieżdżonymi ``<p>``)
  zachowują atrybuty i są dzielone WŁASNYM słownikiem Pyphen; ogony (``tail``)
  wracają do języka rodzica;
* istniejące miękkie łączniki zostają (słowo z U+00AD nie jest dzielone ponownie);
* efektywne ``hyphens: manual`` (styl osadzony jako ostatni w ``head``) zastępuje
  wcześniejszą regułę ``hyphens: auto`` dodaną przez fixer EpubForge;
* ``dc:language`` w OPF NIE jest zmieniany (sklep/słownik nadal widzą polski).

Każdy element, któremu nadaliśmy ``en`` zamiast polskiego, dostaje znacznik
:data:`LANG_MARKER_ATTR` z językiem źródłowym — ponowne przetworzenie odczytuje z
niego prawdziwy język, więc operacja jest idempotentna i nie myli naszego ``en``
z prawdziwym angielskim fragmentem.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast
from urllib.parse import urldefrag

import pyphen
from lxml import etree

from epubforge.core import Epub, ManifestItem
from epubforge.core._xml_safe import parse_untrusted, parse_untrusted_document, serialize_document
from epubforge.core.publication_href import read_publication_member, resolve_publication_member
from epubforge.fixers.hyphenator import CSS_HYPHENATION_RULE, SOFT_HYPHEN

logger = logging.getLogger(__name__)

LANG_MARKER_ATTR = "data-epubforge-lang"
HYPHENS_STYLE_ID = "epubforge-kindle-pl-hyphens"
KINDLE_LANG = "en"
MANUAL_HYPHENS_CSS = (
    "html, body, body * { -webkit-hyphens: manual !important; "
    "-moz-hyphens: manual !important; -epub-hyphens: manual !important; "
    "hyphens: manual !important; }"
)

_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_HTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html"}
_CSS_MEDIA_TYPES = {"text/css"}
_WORD_RE = re.compile(r"(?:[^\W\d_]|­)+", re.UNICODE)
_DEFAULT_SKIP_TAGS = frozenset({"code", "pre", "kbd", "samp", "var", "tt"})
_ALWAYS_SKIP_TAGS = frozenset({"head", "title", "style", "script"})
_HEADER_TAGS = frozenset({"h1", "h2", "h3"})


@dataclass
class KindleLangOptions:
    """Opcje obejścia językowego.

    Attributes:
        hyphenate: ``False`` wyłącza CAŁE obejście (bez dzielenia ``en`` nic nie daje).
        min_word_length: minimalna długość słowa do dzielenia.
        skip_headers: pomijaj ``h1``, ``h2`` i ``h3`` przy dzieleniu.
        skip_tags: tagi, których tekstu nie dzielimy.
    """

    hyphenate: bool = True
    min_word_length: int = 5
    skip_headers: bool = True
    skip_tags: frozenset[str] = _DEFAULT_SKIP_TAGS


@dataclass
class KindleLangReport:
    """Raport obejścia: zmienione dokumenty, użyte i brakujące słowniki."""

    documents_changed: int = 0
    css_rules_removed: int = 0
    languages: set[str] = field(default_factory=set)
    missing_dictionaries: set[str] = field(default_factory=set)


def is_polish(lang: str | None) -> bool:
    """Czy kod języka oznacza polski (``pl``, ``pl-PL``, ``pl_PL`` — bez względu na wielkość)."""
    if not lang:
        return False
    normalized = lang.strip().lower().replace("_", "-")
    return normalized == "pl" or normalized.startswith("pl-")


def book_language(epub: Epub) -> str:
    """Zwraca pierwszy ``dc:language`` z OPF (pusty łańcuch, gdy brak)."""
    root = parse_untrusted(epub.read_file(epub.opf_path))
    for element in root.iter(f"{{{_DC_NS}}}language"):
        text = (element.text or "").strip()
        if text:
            return text
    return ""


class _Dictionaries:
    """Leniwy cache słowników Pyphen per język (z rejestrem braków)."""

    def __init__(self, report: KindleLangReport) -> None:
        self._cache: dict[str, pyphen.Pyphen | None] = {}
        self._report = report

    def get(self, lang: str) -> pyphen.Pyphen | None:
        key = lang.strip().lower().replace("_", "-")
        if key not in self._cache:
            self._cache[key] = self._load(key)
        return self._cache[key]

    def _load(self, key: str) -> pyphen.Pyphen | None:
        candidates = [key.replace("-", "_"), key.split("-")[0]]
        for candidate in candidates:
            fallback = pyphen.language_fallback(candidate)
            if fallback:
                self._report.languages.add(key)
                return pyphen.Pyphen(lang=fallback)
        self._report.missing_dictionaries.add(key)
        return None


@dataclass
class _Context:
    """Stan przejścia jednego dokumentu."""

    options: KindleLangOptions
    dictionaries: _Dictionaries


def apply_kindle_pl_workaround(epub: Epub, options: KindleLangOptions) -> KindleLangReport:
    """Stosuje obejście językowe Kindle do dokumentów XHTML i arkuszy CSS otwartego EPUB-a.

    Wołający odpowiada za warunek „książka jest polska" (patrz :func:`book_language`).
    Zmiany trafiają do bufora :class:`Epub` — utrwalenie należy do wywołującego.
    """
    report = KindleLangReport()
    if not options.hyphenate:
        return report
    default_lang = book_language(epub) or "pl"
    context = _Context(options, _Dictionaries(report))
    for item in _items(epub, _HTML_MEDIA_TYPES, {".xhtml", ".html", ".htm"}):
        path = _member_path(epub, item)
        original = read_publication_member(epub, path)
        updated = process_document(original, default_lang, context)
        if updated is not None and updated != original:
            epub.write_file(path, updated)
            report.documents_changed += 1
    for item in _items(epub, _CSS_MEDIA_TYPES, {".css"}):
        path = _member_path(epub, item)
        original = read_publication_member(epub, path)
        updated_css, removed = strip_epubforge_auto_rule(original)
        if removed:
            epub.write_file(path, updated_css)
            report.css_rules_removed += removed
    return report


def process_document(data: bytes, default_lang: str, context: _Context) -> bytes | None:
    """Przetwarza jeden dokument XHTML; ``None``, gdy nie da się go sparsować."""
    try:
        root, doctype = parse_untrusted_document(data)
    except (ValueError, etree.XMLSyntaxError):
        logger.warning("Pominięto nieparsowalny dokument przy obejściu językowym Kindle")
        return None
    _walk(root, default_lang, None, False, context)
    _ensure_manual_hyphens_style(root)
    return serialize_document(root, doctype)


def strip_epubforge_auto_rule(css: bytes) -> tuple[bytes, int]:
    """Usuwa z arkusza dokładną regułę ``hyphens: auto`` dodaną przez fixer EpubForge."""
    text = css.decode("utf-8", errors="replace")
    count = text.count(CSS_HYPHENATION_RULE)
    if not count:
        return css, 0
    cleaned = re.sub(r"\n{3,}", "\n\n", text.replace(CSS_HYPHENATION_RULE, ""))
    return cleaned.rstrip("\n").encode("utf-8") + b"\n", count


# ── Przejście po drzewie ─────────────────────────────────────────────────────────


def _walk(
    element: etree._Element,
    src_parent: str,
    out_parent: str | None,
    blocked: bool,
    context: _Context,
) -> None:
    """Rekurencyjnie normalizuje języki i dzieli tekst/ogony właściwym słownikiem."""
    tag = _local_name(element)
    own = _own_source_lang(element)
    src = own or src_parent
    out = _normalize_lang(element, tag, own, src, src_parent, out_parent)

    blocked_here = blocked or tag in _ALWAYS_SKIP_TAGS or tag in context.options.skip_tags
    if context.options.skip_headers and tag in _HEADER_TAGS:
        blocked_here = True
    dictionary = None if blocked_here else context.dictionaries.get(src)

    if element.text and dictionary is not None:
        element.text = _hyphenate_text(element.text, dictionary, context.options.min_word_length)
    for child in element:
        if isinstance(child.tag, str):
            _walk(child, src, out, blocked_here, context)
        if child.tail and dictionary is not None:
            child.tail = _hyphenate_text(child.tail, dictionary, context.options.min_word_length)


def _own_source_lang(element: etree._Element) -> str | None:
    """Język źródłowy elementu: znacznik EpubForge > ``xml:lang`` > ``lang``."""
    for attr in (LANG_MARKER_ATTR, _XML_LANG, "lang"):
        value = element.get(attr)
        if value is not None and value.strip():
            return value.strip()
    return None


def _normalize_lang(
    element: etree._Element,
    tag: str,
    own: str | None,
    src: str,
    src_parent: str,
    out_parent: str | None,
) -> str | None:
    """Ustawia atrybuty języka wyjściowego; zwraca efektywny język wyjściowy elementu."""
    if tag == "body" and is_polish(src):
        _set_kindle_lang(element, own or src)
        return KINDLE_LANG
    if own is None:
        return out_parent
    if not is_polish(own):
        return own
    if out_parent == KINDLE_LANG and is_polish(src_parent):
        # Redundantny polski znacznik pod polskim (już ``en``) rodzicem — usuń.
        for attr in (LANG_MARKER_ATTR, _XML_LANG, "lang"):
            if attr in element.attrib:
                del element.attrib[attr]
        return KINDLE_LANG
    _set_kindle_lang(element, own)
    return KINDLE_LANG


def _set_kindle_lang(element: etree._Element, source_lang: str) -> None:
    """Nadaje ``lang``/``xml:lang`` = ``en`` i zapamiętuje język źródłowy w znaczniku."""
    element.set("lang", KINDLE_LANG)
    element.set(_XML_LANG, KINDLE_LANG)
    element.set(LANG_MARKER_ATTR, source_lang)


def _hyphenate_text(text: str, dictionary: pyphen.Pyphen, min_word_length: int) -> str:
    """Dzieli słowa; słowa z istniejącym U+00AD zostają bez zmian (idempotencja)."""

    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        if SOFT_HYPHEN in word or len(word) < min_word_length:
            return word
        return cast(str, dictionary.inserted(word, hyphen=SOFT_HYPHEN))

    return _WORD_RE.sub(replace, text)


def _ensure_manual_hyphens_style(root: etree._Element) -> None:
    """Usuwa osadzoną regułę ``hyphens: auto`` EpubForge i dokłada nasz styl NA KOŃCU ``head``."""
    head = next(
        (el for el in root.iter() if isinstance(el.tag, str) and _local_name(el) == "head"), None
    )
    if head is None:
        return
    for style in [el for el in head if isinstance(el.tag, str) and _local_name(el) == "style"]:
        text = (style.text or "").strip()
        if style.get("id") == HYPHENS_STYLE_ID or text == CSS_HYPHENATION_RULE:
            _remove_preserving_tail(style)
    namespace = etree.QName(head.tag).namespace
    tag = f"{{{namespace}}}style" if namespace else "style"
    style = etree.SubElement(head, tag)
    style.set("id", HYPHENS_STYLE_ID)
    style.set("type", "text/css")
    style.text = MANUAL_HYPHENS_CSS


def _remove_preserving_tail(element: etree._Element) -> None:
    """Usuwa element, doklejając jego ``tail`` do poprzednika (bez gubienia tekstu)."""
    parent = element.getparent()
    if parent is None:
        return
    tail = element.tail or ""
    previous = element.getprevious()
    if tail.strip():
        if previous is not None:
            previous.tail = (previous.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(element)


# ── Manifest ───────────────────────────────────────────────────────────────────


def _items(epub: Epub, media_types: set[str], suffixes: set[str]) -> list[ManifestItem]:
    """Wpisy manifestu o podanych typach MIME lub rozszerzeniach."""
    return [
        item
        for item in epub.manifest
        if item.media_type in media_types
        or Path(urldefrag(item.href)[0]).suffix.lower() in suffixes
    ]


def _member_path(epub: Epub, item: ManifestItem) -> str:
    """Rozwiązuje ``href`` manifestu względem OPF."""
    return resolve_publication_member(epub.opf_path, item.href)


def _local_name(element: etree._Element) -> str:
    """Lokalna nazwa tagu, małymi literami."""
    return etree.QName(element.tag).localname.lower()


__all__ = [
    "HYPHENS_STYLE_ID",
    "KINDLE_LANG",
    "LANG_MARKER_ATTR",
    "MANUAL_HYPHENS_CSS",
    "KindleLangOptions",
    "KindleLangReport",
    "apply_kindle_pl_workaround",
    "book_language",
    "is_polish",
    "process_document",
    "strip_epubforge_auto_rule",
]
