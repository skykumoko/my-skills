import json
import os
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

import pytest

from ainiee_translate import batch, cache_io, epubcheck, helpers, io_dispatch
from ainiee_translate.epub_audit import inspect_epub
from ainiee_translate.epub_compare import compare_epubs
from ainiee_translate.epub_markup import validate_markup
from ainiee_translate.export import readiness_issues
from ainiee_translate.publisher_qa import audit_translation
from ainiee_translate.migrate_cache import migrate
from ainiee_translate.scan import _apply_scan_waivers
from ainiee_translate.verify import main as verify_main
from ainiee_translate._vendor.ModuleFolders.Domain.FileReader.BaseReader import InputConfig
from ainiee_translate._vendor.ModuleFolders.Domain.FileReader.EpubReader import EpubReader
from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheFile import CacheFile
from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheItem import CacheItem, TranslationStatus
from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheProject import CacheProject


CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">fixture</dc:identifier><dc:title>Complex Book</dc:title><dc:language>en</dc:language></metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>
    <item id="c1" href="chapter.xhtml" media-type="application/xhtml+xml"/>
    <item id="img" href="image.png" media-type="image/png"/>
  </manifest>
  <spine><itemref idref="cover" linear="no"/><itemref idref="c1"/></spine>
</package>"""
NAV = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol><li><a href="chapter.xhtml#start">Chapter 1</a></li></ol></nav></body></html>"""
CHAPTER = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en"><body><h1 id="start">Chapter 1</h1><p>Hello <em>brave</em> world and <a href="#note">linked text</a>.</p><p id="note">A note with an image <img src="image.png" alt="dot"/>.</p></body></html>"""
COVER = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en"><body><img src="image.png" alt="Cover"/></body></html>"""


def make_epub(path: Path, *, broken=False, image_bytes=b"not-a-real-image"):
    chapter = CHAPTER.replace('href="#note"', 'href="#missing"') if broken else CHAPTER
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("EPUB/content.opf", OPF)
        zf.writestr("EPUB/nav.xhtml", NAV)
        zf.writestr("EPUB/cover.xhtml", COVER)
        zf.writestr("EPUB/chapter.xhtml", chapter)
        zf.writestr("EPUB/image.png", image_bytes)


def make_project():
    project = CacheProject()
    project.project_id = uuid.uuid4().hex
    rows = [
        CacheItem(text_index=1, source_text="Heading", extra={"item_id": "chapter_1", "tag_type": "h1"}),
        CacheItem(text_index=2, source_text="First paragraph", extra={"item_id": "chapter_1", "tag_type": "p"}),
        CacheItem(text_index=3, source_text="Second paragraph", extra={"item_id": "chapter_1", "tag_type": "p"}),
        CacheItem(text_index=4, source_text="Other chapter", extra={"item_id": "chapter_2", "tag_type": "h1"}),
    ]
    project.add_file(CacheFile(storage_path="book.epub", file_project_type="Epub", items=rows))
    return project


def test_exclusive_file_lock_serializes_another_process(tmp_path):
    cache = tmp_path / "路径 with spaces" / "cache 数据.json"
    cache.parent.mkdir()
    marker = tmp_path / "child-acquired"
    scripts = str(Path(__file__).resolve().parents[1])
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from ainiee_translate.helpers import exclusive_file_lock\n"
        "with exclusive_file_lock(sys.argv[1]):\n"
        "    Path(sys.argv[2]).write_text('locked', encoding='utf-8')\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = scripts
    with helpers.exclusive_file_lock(str(cache)):
        child = subprocess.Popen([sys.executable, "-c", script, str(cache), str(marker)], env=env)
        time.sleep(0.4)
        assert child.poll() is None
        assert not marker.exists()
    assert child.wait(timeout=10) == 0
    assert marker.read_text(encoding="utf-8") == "locked"


def test_epubcheck_discovers_platform_local_java(tmp_path, monkeypatch):
    root = tmp_path / "translate-book-skill"
    executable = "java.exe" if os.name == "nt" else "java"
    java = root / "java" / "jdk" / "bin" / executable
    jar = root / "epubcheck-5.3.0" / "epubcheck.jar"
    java.parent.mkdir(parents=True)
    jar.parent.mkdir(parents=True)
    java.write_bytes(b"")
    jar.write_bytes(b"")
    monkeypatch.setattr(epubcheck, "local_root", lambda: root)
    monkeypatch.setattr(epubcheck.shutil, "which", lambda name: None)
    monkeypatch.delenv("EPUBCHECK_JAR", raising=False)
    assert epubcheck.command_for("book.epub") == [str(java), "-jar", str(jar), "book.epub"]


def test_dom_reader_preserves_spaces_and_inline_markup():
    reader = EpubReader(InputConfig(input_root=Path(".")))
    rows = reader._read_xhtml_content("c1", CHAPTER)
    paragraph = next(row for row in rows if "brave" in row.source_text)
    assert paragraph.source_text == "Hello brave world and linked text."
    assert '<em>brave</em>' in paragraph.get_extra("source_markup")
    assert 'href="#note"' in paragraph.get_extra("source_markup")
    assert isinstance(paragraph.get_extra("element_path"), list)


def test_dom_reader_preserves_parent_text_around_nested_blocks():
    reader = EpubReader(InputConfig(input_root=Path(".")))
    html = '<html xmlns="http://www.w3.org/1999/xhtml"><body>Lead <em>text</em><ul><li>Outer<ul><li>Inner</li></ul> tail</li></ul></body></html>'
    rows = reader._read_xhtml_content("c1", html)
    assert [row.source_text for row in rows] == ["Lead text", "Outer", "Inner", "tail"]
    assert all(row.get_extra("mixed_child_positions") for row in (rows[0], rows[1], rows[3]))


def test_qa_catches_empty_and_unpolished(tmp_path):
    project = make_project()
    project.files["book.epub"].items[0].translation_status = TranslationStatus.TRANSLATED
    project.files["book.epub"].items[0].translated_text = ""
    project.files["book.epub"].items[1].translation_status = TranslationStatus.TRANSLATED
    project.files["book.epub"].items[1].translated_text = "译文"
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    report = audit_translation(str(cache))
    kinds = {issue["kind"] for issue in report["issues"]}
    assert "empty_translation" in kinds
    assert "not_polished" in kinds


def test_qa_counts_excluded_without_reporting_untranslated(tmp_path):
    project = make_project()
    first = project.files["book.epub"].items[0]
    first.translation_status = TranslationStatus.EXCLUDED
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    report = audit_translation(str(cache))
    assert report["excluded_segments"] == 1
    assert not any(issue["text_index"] == first.text_index for issue in report["issues"])


def test_markup_validator_rejects_added_target_attributes():
    errors = validate_markup('<a href="#note">text</a>', '<a href="#note" onclick="bad()">译文</a>')
    assert any("attribute_drift" in error for error in errors)


def test_qa_ignores_numbers_inside_preserved_link_attributes(tmp_path):
    project = make_project()
    first = project.files["book.epub"].items[0]
    first.source_text = "Read this link"
    first.set_extra("source_markup", 'Read <a class="note" href="#note-123">this link</a>')
    first.translation_status = TranslationStatus.POLISHED
    first.translated_text = '请阅读<a class="note" href="#note-123">此链接</a>'
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    report = audit_translation(str(cache), require_polished=True)
    first_issues = [issue for issue in report["issues"] if issue["text_index"] == first.text_index]
    assert not any(issue["kind"] in {"number_drift", "inline_markup_drift"} for issue in first_issues)


def test_verify_returns_failure_for_empty_translation(tmp_path):
    project = make_project()
    first = project.files["book.epub"].items[0]
    first.translation_status = TranslationStatus.TRANSLATED
    first.translated_text = ""
    cache = tmp_path / "cache.json"
    glossary = tmp_path / "glossary.json"
    cache_io.save_cache(project, str(cache))
    glossary.write_text('{"characters": []}', encoding="utf-8")
    assert verify_main([str(cache), str(glossary)]) == 1


def test_chapter_batch_has_context_and_rejects_stale_hash(tmp_path):
    project = make_project()
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    payload = batch.create_batch(project, mode="translation", size=2, context=1)
    assert payload["chapter"]["item_id"] == "chapter_1"
    assert payload["expected_indices"] == [1, 2]
    assert [row["text_index"] for row in payload["context_after"]] == [3]
    for row in payload["items"]:
        row["translated_text"] = "译文"
    payload["items"][0]["source_sha256"] = "stale"
    payload["batch_digest"] = cache_io.batch_envelope_digest(payload)
    with pytest.raises(ValueError, match="source hash mismatch"):
        batch.write_back(str(cache), payload)


def test_batch_rejects_changed_editorial_sources(tmp_path):
    project = make_project()
    cache = tmp_path / "cache.json"
    glossary = tmp_path / "glossary.json"
    cache_io.save_cache(project, str(cache))
    glossary.write_text('{"terms": []}', encoding="utf-8")
    payload = batch.create_batch(
        project, mode="translation", size=1, editorial_paths={"glossary": str(glossary)},
    )
    payload["items"][0]["translated_text"] = "译文"
    glossary.write_text('{"terms": [{"src": "A", "dst": "甲"}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="editorial source changed"):
        batch.write_back(str(cache), payload)


def test_batch_rejects_same_source_from_another_project(tmp_path):
    source_project = make_project()
    destination_project = make_project()
    cache = tmp_path / "cache.json"
    cache_io.save_cache(destination_project, str(cache))
    payload = batch.create_batch(source_project, mode="translation", size=1)
    payload["items"][0]["translated_text"] = "译文"
    with pytest.raises(ValueError, match="project_id mismatch"):
        batch.write_back(str(cache), payload)


def test_polish_batch_rejects_changed_initial_translation(tmp_path):
    project = make_project()
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    translation = batch.create_batch(project, mode="translation", size=2, context=1)
    for row in translation["items"]:
        row["translated_text"] = f"译文 {row['text_index']}"
    assert batch.write_back(str(cache), translation) == 2

    updated = cache_io.load_cache(str(cache))
    polishing = batch.create_batch(updated, mode="polish", size=2, context=1)
    for row in polishing["items"]:
        row["polished_text"] = row["translated_text"] + "（润色）"
    polishing["items"][0]["translated_text"] = "被篡改的初译"
    polishing["batch_digest"] = cache_io.batch_envelope_digest(polishing)
    with pytest.raises(ValueError, match="initial translation changed"):
        cache_io.apply_strict_writeback(str(cache), polishing, mode="polish")


def test_polish_can_stage_adjacent_batches_before_audit_writeback(tmp_path, capsys):
    project = make_project()
    cache = tmp_path / "cache.json"
    cache_io.save_cache(project, str(cache))
    for item_id in ("chapter_1", "chapter_2"):
        translation = batch.create_batch(project, mode="translation", item_id=item_id)
        for row in translation["items"]:
            row["translated_text"] = f"译文 {row['text_index']}"
        batch.write_back(str(cache), translation)

    def read_polish(*options):
        batch.main(["read-translated", str(cache), "--item-id", "chapter_1", "--size", "2", *options])
        return json.loads(capsys.readouterr().out)

    first = read_polish()
    second = read_polish("--after-index", "2")
    assert first["expected_indices"] == [1, 2]
    assert second["expected_indices"] == [3]
    assert read_polish("--after-index", "3")["items"] == []
    assert read_polish()["expected_indices"] == [1, 2]

    for envelope in (first, second):
        for row in envelope["items"]:
            row["polished_text"] = row["translated_text"] + "（已审）"
        assert cache_io.apply_strict_writeback(str(cache), envelope, mode="polish") == len(envelope["items"])
    assert read_polish()["items"] == []


def test_export_readiness_requires_polish():
    project = make_project()
    first = project.files["book.epub"].items[0]
    first.translation_status = TranslationStatus.TRANSLATED
    first.translated_text = "译文"
    assert any("not_polished" in issue for issue in readiness_issues(project, allow_partial=True))


def test_complex_epub_roundtrip_metadata_links_and_resources(tmp_path):
    source = tmp_path / "complex.epub"
    make_epub(source)
    project = io_dispatch.parse_input(str(source), "Epub")
    for item in cache_io.iter_items(project):
        markup = item.get_extra("source_markup") or item.source_text
        translated = "中：" + markup
        assert cache_io.set_translation(project, item.text_index, translated, "t")
        assert cache_io.set_polish(project, item.text_index, translated, "p")
    out = tmp_path / "out"
    io_dispatch.export_project(project, str(out), str(source), {
        "bilingual_order": "source_first",
        "source_language": "en",
        "target_language": "zh-CN",
    })
    bilingual = out / "bilingual_epub" / "complex_bilingual.epub"
    audit = inspect_epub(bilingual, require_bilingual_languages=True)
    assert audit["errors"] == []
    assert compare_epubs(source, bilingual)["errors"] == []
    with zipfile.ZipFile(bilingual) as zf:
        body = zf.read("EPUB/chapter.xhtml").decode("utf-8")
        nav = zf.read("EPUB/nav.xhtml").decode("utf-8")
        opf = zf.read("EPUB/content.opf").decode("utf-8")
    assert "tb-source" in body and "tb-translation" in body
    assert '<em>brave</em>' in body and '&lt;em&gt;' not in body
    assert 'href="#note"' in body
    assert "zh-CN" in body and "<dc:language>en</dc:language>" in opf and "<dc:language>zh-CN</dc:language>" in opf
    assert "英中双语版" in opf
    assert 'epub:type="cover"' in nav and 'href="cover.xhtml"' in nav
    assert body.count("<img") == 1
    assert body.count('id="note"') == 1


def test_bilingual_nested_runs_roundtrip_without_duplicate_text(tmp_path):
    source = tmp_path / "nested.epub"
    nested = '<html xmlns="http://www.w3.org/1999/xhtml"><body><ul><li>Outer<ul><li>Inner</li></ul> tail</li></ul></body></html>'
    with zipfile.ZipFile(source, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("EPUB/content.opf", OPF)
        zf.writestr("EPUB/nav.xhtml", NAV)
        zf.writestr("EPUB/cover.xhtml", COVER)
        zf.writestr("EPUB/chapter.xhtml", nested)
        zf.writestr("EPUB/image.png", b"image")
    project = io_dispatch.parse_input(str(source), "Epub")
    for item in cache_io.iter_items(project):
        markup = item.get_extra("source_markup") or item.source_text
        cache_io.set_translation(project, item.text_index, "中" + markup, "t")
        cache_io.set_polish(project, item.text_index, "中" + markup, "p")
    out = tmp_path / "out"
    io_dispatch.export_project(project, str(out), str(source), {
        "bilingual_order": "source_first", "source_language": "en", "target_language": "zh-CN",
    })
    with zipfile.ZipFile(out / "bilingual_epub" / "nested_bilingual.epub") as zf:
        body = zf.read("EPUB/chapter.xhtml").decode("utf-8")
    assert body.count("Outer") == 2
    assert body.count("Inner") == 2
    assert body.count("tail") == 2


def test_export_rejects_changed_source_file(tmp_path):
    source = tmp_path / "complex.epub"
    make_epub(source, image_bytes=b"original")
    project = io_dispatch.parse_input(str(source), "Epub")
    make_epub(source, image_bytes=b"changed")
    with pytest.raises(ValueError, match="source file hash mismatch"):
        io_dispatch.export_project(project, str(tmp_path / "out"), str(source))


def test_export_rejects_dom_change_even_if_manifest_hash_is_rebound(tmp_path):
    source = tmp_path / "complex.epub"
    make_epub(source)
    project = io_dispatch.parse_input(str(source), "Epub")
    first = next(
        item for item in cache_io.iter_items(project)
        if item.source_text == "Chapter 1" and item.get_extra("item_id") == "c1"
    )
    cache_io.set_translation(project, first.text_index, first.get_extra("source_markup"), "t")
    cache_io.set_polish(project, first.text_index, first.get_extra("source_markup"), "p")
    changed = CHAPTER.replace("Chapter 1", "Changed heading", 1)
    with zipfile.ZipFile(source, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("EPUB/content.opf", OPF)
        zf.writestr("EPUB/nav.xhtml", NAV)
        zf.writestr("EPUB/cover.xhtml", COVER)
        zf.writestr("EPUB/chapter.xhtml", changed)
        zf.writestr("EPUB/image.png", b"not-a-real-image")
    cache_file = next(iter(project.files.values()))
    cache_file.set_extra("source_sha256", cache_io.file_sha256(source))
    with pytest.raises(ValueError, match="source DOM mismatch"):
        io_dispatch.export_project(project, str(tmp_path / "out"), str(source))


def test_export_rejects_unconsumed_translated_cache_item(tmp_path):
    source = tmp_path / "complex.epub"
    make_epub(source)
    project = io_dispatch.parse_input(str(source), "Epub")
    cache_file = next(iter(project.files.values()))
    cache_file.items.append(CacheItem(
        text_index=999,
        source_text="Ghost paragraph",
        translated_text="幽灵译文",
        translation_status=TranslationStatus.POLISHED,
        extra={
            "item_id": "missing-manifest-item",
            "source_markup": "Ghost paragraph",
            "tag_type": "p",
            "element_path": [0],
        },
    ))
    with pytest.raises(ValueError, match="did not consume translated cache items"):
        io_dispatch.export_project(project, str(tmp_path / "out"), str(source))


def test_legacy_cache_migration_preserves_reviewed_work(tmp_path):
    source = tmp_path / "complex.epub"
    make_epub(source)
    legacy = io_dispatch.parse_input(str(source), "Epub")
    item = next(row for row in cache_io.iter_items(legacy) if row.source_text == "Hello brave world and linked text.")
    cache_io.set_translation(legacy, item.text_index, item.get_extra("source_markup"), "old-t")
    cache_io.set_polish(legacy, item.text_index, item.get_extra("source_markup"), "old-p")
    for row in cache_io.iter_items(legacy):
        row.extra.pop("element_path", None)
        row.extra.pop("source_markup", None)
    legacy_path = tmp_path / "legacy.json"
    migrated_path = tmp_path / "migrated.json"
    cache_io.save_cache(legacy, str(legacy_path))
    report = migrate(str(legacy_path), str(source), str(migrated_path))
    assert report["safe_to_continue"] is True and report["migrated"] == 1
    migrated = cache_io.load_cache(str(migrated_path))
    restored = next(row for row in cache_io.iter_items(migrated) if row.source_text == item.source_text)
    assert restored.translation_status == TranslationStatus.POLISHED
    assert restored.get_extra("element_path") is not None
    assert next(iter(migrated.files.values())).get_extra("source_sha256")


def test_review_waiver_requires_reason_and_cannot_hide_errors(tmp_path):
    project = make_project()
    first = project.files["book.epub"].items[0]
    first.source_text = "There are 2 examples."
    first.translation_status = TranslationStatus.POLISHED
    first.translated_text = "这里有三个例子。"
    cache = tmp_path / "cache.json"
    waivers = tmp_path / "waivers.json"
    cache_io.save_cache(project, str(cache))
    waivers.write_text(json.dumps({"waivers": [
        {"kind": "number_drift", "text_index": 1, "reason": "Chinese wording intentionally spells out the number"},
        {"kind": "untranslated", "text_index": 2, "reason": "must not suppress errors"},
    ]}), encoding="utf-8")
    report = audit_translation(str(cache), waiver_path=str(waivers))
    assert any(row["kind"] == "number_drift" for row in report["waived_issues"])
    assert any(row["kind"] == "untranslated" and row["text_index"] == 2 for row in report["issues"])


def test_scan_waiver_is_reasoned_and_remains_visible(tmp_path):
    result = {"stray_latin": [{"token": "NASA", "count": 1, "segments": [3]}]}
    path = tmp_path / "waivers.json"
    path.write_text(json.dumps({"scan_waivers": [
        {"kind": "stray_latin", "token": "NASA", "reason": "Approved organization name"},
    ]}), encoding="utf-8")
    waived = _apply_scan_waivers(result, str(path))
    assert result["stray_latin"] == []
    assert waived[0]["waiver_reason"] == "Approved organization name"


def test_audit_rejects_broken_internal_fragment(tmp_path):
    epub = tmp_path / "broken.epub"
    make_epub(epub, broken=True)
    assert any("broken_internal_fragments" in error for error in inspect_epub(epub)["errors"])


def test_resource_comparison_rejects_same_name_changed_bytes(tmp_path):
    source = tmp_path / "source.epub"
    output = tmp_path / "output.epub"
    make_epub(source, image_bytes=b"source-image")
    make_epub(output, image_bytes=b"damaged-image")
    report = compare_epubs(source, output)
    assert report["stats"]["changed_resources"] == 1
    assert any("source_resources_changed" in error for error in report["errors"])


def test_audit_rejects_orphan_or_misordered_bilingual_pair(tmp_path):
    epub = tmp_path / "bad-pair.epub"
    chapter = CHAPTER.replace(
        '<h1 id="start">Chapter 1</h1>',
        '<h1 id="start" class="tb-source" lang="en" xml:lang="en">Chapter 1</h1>'
        '<p>separator</p><h1 class="tb-translation" lang="zh-CN" xml:lang="zh-CN">第一章</h1>',
    )
    opf = OPF.replace("<dc:language>en</dc:language>", "<dc:language>en</dc:language><dc:language>zh-CN</dc:language>")
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("EPUB/content.opf", opf)
        zf.writestr("EPUB/nav.xhtml", NAV)
        zf.writestr("EPUB/cover.xhtml", COVER)
        zf.writestr("EPUB/chapter.xhtml", chapter)
        zf.writestr("EPUB/image.png", b"image")
    errors = inspect_epub(epub, require_bilingual_languages=True)["errors"]
    assert any("bilingual_pair_errors" in error for error in errors)
