"""Wspólne helpery testów profilu ``kindle-pl-kfx``.

* :func:`build_epub` — minimalny EPUB z dowolnymi dokumentami (bez sieci, bez fixtur binarnych);
* :func:`install_fake_kfx_env` — atrapa ``calibre-debug`` (skrypt Pythona w ``PATH``).

Atrapa NIE uruchamia Calibre ani Kindle Previewer — zachowanie eksportu wybiera zmienna
``FAKE_KFX_MODE`` (``ok``, ``noout``, ``empty``, ``error-with-output``, ``fail``,
``previewer``, ``sleep``), a odpowiedź na pytanie o rejestr wtyczek
(``calibre-debug -c ...``) — ``FAKE_KFX_PLUGIN`` (``active``, ``disabled``,
``not-registered``, ``crash``). Argumenty wywołania atrapa zapisuje do ``FAKE_KFX_ARGV``
(JSON), a kopię wejściowego EPUB-a do ``FAKE_KFX_KEEP`` — testy sprawdzają dokładny
argv i treść przygotowanego tymczasowego EPUB-a.
"""

from __future__ import annotations

import os
import stat
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

XHTML_NS = "http://www.w3.org/1999/xhtml"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def xhtml(body: str, *, html_attrs: str = "", head: str = "", body_attrs: str = "") -> str:
    """Składa dokument XHTML z podanym ``body``."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<html xmlns="{XHTML_NS}" xmlns:epub="http://www.idpf.org/2007/ops"{html_attrs}>\n'
        f"<head><title>Test</title>{head}</head>\n"
        f"<body{body_attrs}>{body}</body>\n</html>\n"
    )


def build_epub(
    path: Path,
    documents: dict[str, str | bytes],
    *,
    language: str | None = "pl",
    manifest: list[tuple[str, str, str]] | None = None,
    spine: list[str] | None = None,
    extra_opf: str = "",
) -> Path:
    """Buduje EPUB. ``documents`` to ścieżki względem ``OEBPS/`` → treść.

    ``manifest`` to lista ``(id, href, media-type)``; domyślnie każdy ``.xhtml`` z
    ``documents`` trafia do manifestu i spine, ``.css`` do manifestu.
    """
    if manifest is None:
        manifest = []
        for index, name in enumerate(documents):
            if name.endswith(".xhtml"):
                manifest.append((f"doc{index}", name, "application/xhtml+xml"))
            elif name.endswith(".css"):
                manifest.append((f"css{index}", name, "text/css"))
    if spine is None:
        spine = [item_id for item_id, _href, media in manifest if media == "application/xhtml+xml"]
    items = "\n".join(
        f'    <item id="{item_id}" href="{href}" media-type="{media}"/>'
        for item_id, href, media in manifest
    )
    refs = "\n".join(f'    <itemref idref="{idref}"/>' for idref in spine)
    lang_xml = f"<dc:language>{language}</dc:language>" if language is not None else ""
    opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">urn:uuid:12345678-1234-1234-1234-123456789abc</dc:identifier>
    <dc:title>Książka testowa</dc:title>
    {lang_xml}
  </metadata>
  <manifest>
{items}
  </manifest>
  <spine>
{refs}
  </spine>
  {extra_opf}
</package>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", b"application/epub+zip", zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER_XML, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        for name, data in documents.items():
            payload = data.encode("utf-8") if isinstance(data, str) else data
            zf.writestr(f"OEBPS/{name}", payload, zipfile.ZIP_DEFLATED)
    return path


def read_member(epub_path: Path, member: str) -> str:
    """Czyta wpis ZIP jako tekst UTF-8."""
    with zipfile.ZipFile(epub_path) as zf:
        return zf.read(member).decode("utf-8")


def member_names(epub_path: Path) -> list[str]:
    """Lista wpisów ZIP."""
    with zipfile.ZipFile(epub_path) as zf:
        return zf.namelist()


_FAKE_SCRIPT = r"""
import json, os, shutil, sys, time

argv = sys.argv[1:]
mode = os.environ.get("FAKE_KFX_MODE", "ok")
if argv[:1] == ["--version"]:
    print("calibre-debug (calibre 7.99)")
    sys.exit(0)
if argv[:1] == ["-c"]:
    plugin = os.environ.get("FAKE_KFX_PLUGIN", "active")
    if plugin == "crash":
        print("Traceback: ImportError")
        sys.exit(1)
    assert "find_plugin('KFX Output')" in argv[1] and "is_disabled" in argv[1]
    print("calibre startup noise")
    path = None if plugin == "not-registered" else "/cfg/plugins/KFX Output.zip"
    print("EPUBFORGE-KFX-PLUGIN " + json.dumps({"state": plugin, "path": path, "version": "2.17.1"}))
    sys.exit(0)
# Zapisujemy argv TYLKO wywołania eksportu (sondy --version / -c pomijamy).
record = os.environ.get("FAKE_KFX_ARGV")
if record:
    with open(record, "w", encoding="utf-8") as handle:
        json.dump(argv, handle)
if os.environ.get("FAKE_KFX_PLUGIN") == "not-registered":
    print("No plugin named KFX Output found")
    sys.exit(1)
src, out = argv[-2], argv[-1]
keep = os.environ.get("FAKE_KFX_KEEP")
if keep:
    shutil.copyfile(src, keep)
print("KFX Output: converting", flush=True)
print(" 50% Converting", flush=True)
if mode == "ok":
    open(out, "wb").write(b"KFX-CONTENT")
    print("100% done")
elif mode == "noout":
    print("finished without output")
elif mode == "empty":
    open(out, "wb").close()
elif mode == "error-with-output":
    open(out, "wb").write(b"KFX-PARTIAL")
    print("ERROR: Conversion of the book reported problems")
elif mode == "fail":
    print("Traceback: something exploded")
    sys.exit(3)
elif mode == "previewer":
    print("ERROR: Kindle Previewer 3 is not installed or could not be found")
    sys.exit(1)
elif mode == "sleep":
    open(out + ".partial", "wb").write(b"x")
    time.sleep(30)
    open(out, "wb").write(b"LATE")
sys.exit(0)
"""


@dataclass(frozen=True)
class FakeKfxEnv:
    """Ścieżki atrapy środowiska KFX."""

    bin_dir: Path
    calibre_debug: Path
    argv_file: Path
    keep_file: Path

    def env(self, mode: str = "ok", plugin: str = "active") -> dict[str, str]:
        """Środowisko dla subprocessu CLI (PATH z atrapą + zmienne sterujące)."""
        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["FAKE_KFX_MODE"] = mode
        env["FAKE_KFX_PLUGIN"] = plugin
        env["FAKE_KFX_ARGV"] = str(self.argv_file)
        env["FAKE_KFX_KEEP"] = str(self.keep_file)
        env["PYTHONIOENCODING"] = "utf-8"
        return env


def install_fake_kfx_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch | None = None
) -> FakeKfxEnv:
    """Instaluje atrapę ``calibre-debug`` (domyślnie: wtyczka aktywna, eksport OK).

    Z ``monkeypatch`` ustawia też zmienne środowiska bieżącego procesu (testy in-process).
    """
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = bin_dir / "calibre-debug"
    script.write_text(f"#!{sys.executable}\n{_FAKE_SCRIPT}", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    fake = FakeKfxEnv(
        bin_dir=bin_dir,
        calibre_debug=script,
        argv_file=tmp_path / "fake-argv.json",
        keep_file=tmp_path / "fake-input-copy.epub",
    )
    if monkeypatch is not None:
        for key, value in fake.env().items():
            if key.startswith("FAKE_KFX") or key == "PATH":
                monkeypatch.setenv(key, value)
    return fake


posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="atrapa calibre-debug to skrypt z shebangiem (POSIX)"
)
