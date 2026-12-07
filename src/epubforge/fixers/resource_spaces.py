"""Opcjonalna naprawa spacji w nazwach zasobów EPUB (profil ``kindle-pl-kfx``).

Kindle Previewer / KFX Output potrafią zgubić zasób, którego ścieżka zawiera spację
(``Images/my pic.jpg`` albo ``my%20pic.jpg`` w odwołaniu). Naprawa:

* zmienia nazwy wpisów ZIP (bez ``mimetype``, ``META-INF/`` i samego OPF; katalog OPF
  zostaje bez zmian) — spacja → ``_``;
* jest **bezkolizyjna**: gdy nazwa docelowa już istnieje (bez względu na wielkość
  liter), dokłada sufiks ``-2``, ``-3``… przed rozszerzeniem;
* przepisuje odwołania w OPF (manifest, guide, ``link``), XHTML/SVG (``href``, ``src``,
  ``xlink:href``, ``poster``, ``data``, atrybut i element ``style``), CSS (``url()``,
  ``@import``) i NCX (``content/@src``);
* **zachowuje** względne URI (zmieniane są tylko segmenty, które faktycznie się
  zmieniły), fragmenty i query (np. ``#sec%201`` zostaje dosłownie) oraz odwołania
  zewnętrzne i same-document (``#id``).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from urllib.parse import quote, unquote, urlsplit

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
_URL_RE = re.compile(r"""url\(\s*(?P<q>['"]?)(?P<u>[^'")]*?)(?P=q)\s*\)""", re.IGNORECASE)
_IMPORT_RE = re.compile(r"""@import\s+(?P<q>['"])(?P<u>[^'"]*)(?P=q)""", re.IGNORECASE)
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
    """Przepisuje ``url()`` i ``@import`` w tekście CSS, zachowując cudzysłowy."""

    def replace(match: re.Match[str]) -> str:
        new_url = rewriter(match.group("u"))
        if new_url is None:
            return match.group(0)
        start, end = match.span("u")
        offset = match.start()
        whole = match.group(0)
        return whole[: start - offset] + new_url + whole[end - offset :]

    return _IMPORT_RE.sub(replace, _URL_RE.sub(replace, css))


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
