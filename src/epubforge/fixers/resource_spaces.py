"""Opcjonalna naprawa spacji w nazwach zasobów EPUB (profil ``kindle-pl-kfx``).

Kindle Previewer / KFX Output potrafią zgubić zasób, którego ścieżka zawiera spację
(``Images/my pic.jpg`` albo ``my%20pic.jpg`` w odwołaniu). Naprawa:

* zmienia nazwy wpisów ZIP (bez ``mimetype``, ``META-INF/`` i samego OPF; katalog OPF
  zostaje bez zmian) — spacja → ``_``;
* jest **bezkolizyjna**: gdy nazwa docelowa już istnieje (bez względu na wielkość
  liter), dokłada sufiks ``-2``, ``-3``… przed rozszerzeniem;
* przepisuje odwołania w OPF (manifest, guide, ``link``), XHTML/SVG (``href``, ``src``,
  ``xlink:href``, ``poster``, ``data``, atrybut i element ``style``), CSS (``url()``,
  ``@import`` — tokenizer tinycss2, bez regexów) i NCX (``content/@src``);
* **zachowuje** względne URI (zmieniane są tylko segmenty, które faktycznie się
  zmieniły), fragmenty i query (np. ``#sec%201`` zostaje dosłownie) oraz odwołania
  zewnętrzne i same-document (``#id``).
"""

from __future__ import annotations

import posixpath
from collections.abc import Callable
from typing import Any, cast
from urllib.parse import quote, unquote, urlsplit

import tinycss2
from lxml import etree

from epubforge.core import Epub
from epubforge.core._xml_safe import parse_untrusted, parse_untrusted_document, serialize_document
from epubforge.core.exceptions import EpubError
from epubforge.core.publication_href import resolve_publication_member

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_REF_ATTRS = ("href", "src", _XLINK_HREF, "poster", "data")
_DOC_MEDIA = {"application/xhtml+xml", "text/html", "image/svg+xml"}
_CSS_MEDIA = {"text/css"}
_NCX_MEDIA = {"application/x-dtbncx+xml"}
_URL_NEEDS_QUOTES = frozenset(" \t\n\"'()\\")
_SAFE = "!$&'()*+,;=:@-._~"

Rewriter = Callable[[str], str | None]


def repair_resource_spaces(epub: Epub) -> dict[str, str]:
    """Zmienia nazwy zasobów ze spacjami i przepisuje odwołania; zwraca mapę ``stara → nowa``."""
    mapping = _plan_renames(epub)
    if not mapping:
        return {}
    rewritten = _rewrite_documents(epub, mapping)
    for path, data in rewritten.items():
        if path not in mapping:
            epub.write_file(path, data)
    for old, new in mapping.items():
        payload = rewritten[old] if old in rewritten else epub.read_file(old)
        epub.delete_file(old)
        epub.write_file(new, payload)
    return mapping


# ── Plan zmian nazw ─────────────────────────────────────────────────────────────


def _plan_renames(epub: Epub) -> dict[str, str]:
    """Wylicza deterministyczną, bezkolizyjną mapę zmian nazw."""
    opf = epub.opf_path
    members = epub.list_files()
    opf_dir = posixpath.dirname(opf)
    prefix = f"{opf_dir}/" if opf_dir else ""
    candidates = sorted(
        name
        for name in members
        if " " in name.removeprefix(prefix)
        and name not in {"mimetype", opf}
        and not name.startswith("META-INF/")
        and not name.endswith("/")
    )
    taken = {name.lower() for name in members if name not in candidates}
    mapping: dict[str, str] = {}
    for old in candidates:
        if old.startswith(prefix):
            fixed = prefix + old[len(prefix) :].replace(" ", "_")
        else:
            fixed = old.replace(" ", "_")
        new = _unique(fixed, taken)
        taken.add(new.lower())
        mapping[old] = new
    return mapping


def _unique(candidate: str, taken: set[str]) -> str:
    """Dokłada sufiks ``-N`` przed rozszerzeniem, aż nazwa będzie wolna."""
    if candidate.lower() not in taken:
        return candidate
    directory, name = posixpath.split(candidate)
    stem, ext = posixpath.splitext(name)
    index = 2
    while True:
        attempt = posixpath.join(directory, f"{stem}-{index}{ext}")
        if attempt.lower() not in taken:
            return attempt
        index += 1


# ── Przepisywanie odwołań ───────────────────────────────────────────────────────


def _rewrite_documents(epub: Epub, mapping: dict[str, str]) -> dict[str, bytes]:
    """Zwraca nowe treści dokumentów (klucz = STARA ścieżka), tylko zmienione."""
    result: dict[str, bytes] = {}
    opf = epub.opf_path
    opf_data = _rewrite_xml(epub.read_file(opf), _ref_rewriter(opf, opf, mapping), document=False)
    if opf_data is not None:
        result[opf] = opf_data
    for item in epub.manifest:
        try:
            path = resolve_publication_member(opf, item.href)
            original = epub.read_file(path)
        except (EpubError, KeyError):
            continue
        rewriter = _ref_rewriter(path, mapping.get(path, path), mapping)
        updated: bytes | None = None
        if item.media_type in _DOC_MEDIA:
            updated = _rewrite_xml(original, rewriter, document=True)
        elif item.media_type in _NCX_MEDIA:
            updated = _rewrite_xml(original, rewriter, document=False)
        elif item.media_type in _CSS_MEDIA:
            text = original.decode("utf-8", errors="replace")
            new_text = rewrite_css(text, rewriter)
            updated = new_text.encode("utf-8") if new_text != text else None
        if updated is not None:
            result[path] = updated
    return result


def _rewrite_xml(data: bytes, rewriter: Rewriter, *, document: bool) -> bytes | None:
    """Przepisuje atrybuty odwołań (i CSS w ``style``) w dokumencie XML."""
    try:
        if document:
            root, doctype = parse_untrusted_document(data)
        else:
            root, doctype = parse_untrusted(data), ""
    except (ValueError, etree.XMLSyntaxError):
        return None
    changed = False
    for element in root.iter():
        # Komentarze/PI lxml mają ``tag`` wywoływalny — pomijamy je.
        if isinstance(element.tag, str) and _rewrite_element(element, rewriter):
            changed = True
    if not changed:
        return None
    return serialize_document(root, doctype)


def _rewrite_element(element: etree._Element, rewriter: Rewriter) -> bool:
    """Przepisuje odwołania jednego elementu; zwraca, czy cokolwiek zmieniono."""
    changed = False
    for attr in _REF_ATTRS:
        value = element.get(attr)
        new_value = rewriter(value) if value is not None else None
        if new_value is not None and new_value != value:
            element.set(attr, new_value)
            changed = True
    style = element.get("style")
    if style:
        new_style = rewrite_css(style, rewriter)
        if new_style != style:
            element.set("style", new_style)
            changed = True
    if etree.QName(element.tag).localname == "style" and element.text:
        new_css = rewrite_css(element.text, rewriter)
        if new_css != element.text:
            element.text = new_css
            changed = True
    return changed


def rewrite_css(css: str, rewriter: Rewriter) -> str:
    """Przepisuje odwołania ``url()`` i ``@import`` w CSS (tokenizer tinycss2).

    Zmieniane są WYŁĄCZNIE tokeny, które tinycss2 rozpoznał jako adres: ``url(...)``
    bez cudzysłowu, łańcuch w funkcji ``url("...")`` oraz łańcuch po ``@import``.
    Komentarze i zwykłe łańcuchy (np. ``content: "url(x)"``) zostają nietknięte;
    escape'y CSS i nawiasy w cudzysłowie (``url('pic (1).jpg')``) są obsługiwane.
    Reszta tekstu jest kopiowana dosłownie. Bez zmian zwracamy ``css`` bez kopii.
    """
    # Te same normalizacje co tokenizer tinycss2 — pozycje tokenów odnoszą się do nich.
    text = css.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    line_starts = [0] + [index + 1 for index, char in enumerate(text) if char == "\n"]
    edits: list[tuple[int, int, str]] = []

    def offset(token: Any) -> int:
        return cast(int, line_starts[token.source_line - 1] + token.source_column - 1)

    def visit(tokens: list[Any]) -> None:
        previous_at_import = False
        for token in tokens:
            if token.type in {"whitespace", "comment"}:
                continue
            if token.type == "url":
                _edit_url_token(text, offset(token), rewriter(token.value), edits)
            elif token.type == "string" and previous_at_import:
                _edit_string(text, offset(token), rewriter(token.value), edits)
            elif token.type == "function" and token.lower_name == "url":
                argument = next((a for a in token.arguments if a.type != "whitespace"), None)
                if argument is not None and argument.type == "string":
                    _edit_string(text, offset(argument), rewriter(argument.value), edits)
            elif token.type == "function":
                visit(token.arguments)
            elif token.type in {"() block", "[] block", "{} block"}:
                visit(token.content)
            previous_at_import = token.type == "at-keyword" and token.lower_value == "import"

    visit(cast(list[Any], tinycss2.parse_component_value_list(text, skip_comments=False)))
    if not edits:
        return css
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def _edit_string(
    text: str, start: int, new_value: str | None, edits: list[tuple[int, int, str]]
) -> None:
    """Podmienia łańcuch CSS zaczynający się w ``start`` (zachowuje rodzaj cudzysłowu)."""
    if new_value is None:
        return
    quote = text[start]
    index = start + 1
    while index < len(text) and text[index] not in {quote, "\n"}:
        index += 2 if text[index] == "\\" else 1
    end = min(index + 1, len(text)) if index < len(text) and text[index] == quote else index
    edits.append((start, end, _css_string(new_value, quote)))


def _edit_url_token(
    text: str, start: int, new_value: str | None, edits: list[tuple[int, int, str]]
) -> None:
    """Podmienia token ``url(...)`` bez cudzysłowu (koniec: pierwszy nie-escape'owany ``)``)."""
    if new_value is None:
        return
    index = text.index("(", start) + 1
    while index < len(text) and text[index] != ")":
        index += 2 if text[index] == "\\" else 1
    prefix = text[start : text.index("(", start) + 1]
    if any(char in _URL_NEEDS_QUOTES or not char.isprintable() for char in new_value):
        body = _css_string(new_value, '"')
    else:
        body = new_value
    edits.append((start, min(index + 1, len(text)), f"{prefix}{body})"))


def _css_string(value: str, quote: str) -> str:
    """Serializuje łańcuch CSS w podanym cudzysłowie (escape ``\\``, cudzysłowu, nowej linii)."""
    escaped = value.replace("\\", "\\\\").replace(quote, f"\\{quote}").replace("\n", "\\a ")
    return f"{quote}{escaped}{quote}"


def _ref_rewriter(base_old: str, base_new: str, mapping: dict[str, str]) -> Rewriter:
    """Buduje funkcję przepisującą pojedyncze odwołanie względem dokumentu bazowego."""

    def rewrite(value: str) -> str | None:
        try:
            parts = urlsplit(value)
        except ValueError:
            return None
        if parts.scheme or parts.netloc or not parts.path or value.startswith("/"):
            return None
        try:
            old_target = resolve_publication_member(base_old, value)
        except EpubError:
            return None
        new_target = mapping.get(old_target)
        if new_target is None:
            return None
        new_path = _new_raw_path(parts.path, old_target, new_target, base_new)
        query = f"?{parts.query}" if parts.query else ""
        fragment = f"#{parts.fragment}" if parts.fragment else ""
        return f"{new_path}{query}{fragment}"

    return rewrite


def _new_raw_path(raw: str, old_target: str, new_target: str, base_new: str) -> str:
    """Zmienia tylko zmienione segmenty surowej ścieżki; awaryjnie liczy ścieżkę względną."""
    raw_parts = raw.split("/")
    old_parts = old_target.split("/")
    new_parts = new_target.split("/")
    tail = 0
    for part in reversed(raw_parts):
        if part in {"", ".", ".."}:
            break
        tail += 1
    aligned = (
        0 < tail <= len(old_parts)
        and len(old_parts) == len(new_parts)
        and old_parts[:-tail] == new_parts[:-tail]
        and [unquote(part) for part in raw_parts[-tail:]] == old_parts[-tail:]
    )
    if not aligned:
        base_dir = posixpath.dirname(base_new) or "."
        relative = posixpath.relpath(new_target, base_dir)
        return "/".join(quote(part, safe=_SAFE) for part in relative.split("/"))
    for index in range(len(raw_parts) - tail, len(raw_parts)):
        segment_index = index - len(raw_parts)
        old_segment, new_segment = old_parts[segment_index], new_parts[segment_index]
        if old_segment != new_segment:
            raw_parts[index] = _new_segment(raw_parts[index], new_segment)
    return "/".join(raw_parts)


def _new_segment(raw_segment: str, new_segment: str) -> str:
    """Zamienia segment, zachowując jego oryginalne kodowanie, gdy to możliwe."""
    fixed_raw = raw_segment.replace("%20", "_").replace(" ", "_")
    fixed = unquote(fixed_raw)
    if fixed == new_segment:
        return fixed_raw
    stem, ext = posixpath.splitext(fixed)
    new_stem, new_ext = posixpath.splitext(new_segment)
    raw_stem, raw_ext = posixpath.splitext(fixed_raw)
    if ext == new_ext and new_stem.startswith(stem) and unquote(raw_stem) == stem:
        return raw_stem + quote(new_stem[len(stem) :], safe=_SAFE) + raw_ext
    return quote(new_segment, safe=_SAFE)


__all__ = ["repair_resource_spaces", "rewrite_css"]
