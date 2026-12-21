#!/usr/bin/env python3
"""End-to-end smoke test for the bundled EPUB publishing pipeline."""
from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from ainiee_translate import cache_io, io_dispatch  # noqa: E402
from ainiee_translate.epub_audit import inspect_epub  # noqa: E402
from ainiee_translate.publisher_qa import audit_translation  # noqa: E402
from ainiee_translate.sample import select_sample  # noqa: E402
from ainiee_translate.verify import check_items  # noqa: E402
from ainiee_translate._vendor.ModuleFolders.Domain.FileOutputer.BaseWriter import (  # noqa: E402
    BilingualOrder,
    OutputConfig,
)
from ainiee_translate._vendor.ModuleFolders.Domain.FileOutputer.EpubWriter import EpubWriter  # noqa: E402


def make_epub(path: Path) -> None:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">selftest</dc:identifier><dc:title>Self Test</dc:title><dc:language>en</dc:language></metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="c1" href="chapter.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c1"/></spine>
</package>"""
    nav = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol><li><a href="chapter.xhtml">Chapter 1</a></li></ol></nav></body></html>"""
    chapter = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Chapter 1</h1><p>In 2026, <em>careful translation</em> preserves every fact and <a href="#note">this note</a>.</p><p id="note">A second paragraph checks bilingual order.</p></body></html>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/nav.xhtml", nav)
        zf.writestr("OEBPS/chapter.xhtml", chapter)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="bilingual-epub-selftest-") as td:
        root = Path(td)
        source = root / "source.epub"
        make_epub(source)
        audit = inspect_epub(source)
        assert not audit["errors"], audit

        project = io_dispatch.parse_input(str(source), "Epub")
        assert project.count_items() >= 3
        sample = select_sample(project, min_chars=1, max_chars=5000)
        assert sample["items"]
        for item in cache_io.iter_items(project):
            if (item.source_text or "").strip():
                markup = item.get_extra("source_markup") or item.source_text
                translated = "中文：" + markup
                assert cache_io.set_translation(project, item.text_index, translated, "selftest-translation")
                assert cache_io.set_polish(project, item.text_index, translated, "selftest-polish")
        cache_path = root / "cache.json"
        cache_io.save_cache(project, str(cache_path))

        report = audit_translation(str(cache_path))
        assert report["counts"].get("error", 0) == 0, json.dumps(report, ensure_ascii=False)

        out = root / "out"
        io_dispatch.export_project(project, str(out), str(source), {
            "bilingual_order": "source_first",
            "source_language": "en",
            "target_language": "zh-CN",
        })
        bilingual = out / "bilingual_epub" / "source_bilingual.epub"
        assert bilingual.is_file()
        assert not inspect_epub(bilingual, require_bilingual_languages=True)["errors"]
        with zipfile.ZipFile(bilingual) as zf:
            body = zf.read("OEBPS/chapter.xhtml").decode("utf-8")
        assert body.index("In 2026") < body.index("中文：In 2026"), body
        assert "中文：In 2026, <em>careful translation</em>" in body, body
        assert "&lt;em&gt;" not in body, body
        assert 'href="#note"' in body, body

        writer = EpubWriter(OutputConfig(bilingual_order=BilingualOrder.SOURCE_FIRST))
        plain = writer._rebuild_bilingual_tag("plain source", "纯文本译文")
        assert plain.index("plain source") < plain.index("纯文本译文")

        rendered = check_items(
            [{"text_index": 1, "source_text": "Lord Kelvin", "translated_text": "开尔文勋爵", "translation_status": 2}],
            {"characters": [{"canonical": "Lord Kelvin", "render": "开尔文勋爵", "aliases": ["Kelvin"]}]},
        )
        assert rendered == []

    print("translate-book-skill selftest: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
