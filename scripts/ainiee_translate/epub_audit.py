"""Read-only EPUB safety and structural audit.

The audit never extracts archive members. It rejects traversal paths, encrypted
entries, extreme compression ratios, missing package files, and malformed
XHTML before an EPUB is sent through the translation pipeline.
"""
from __future__ import annotations

import argparse
import json
import posixpath
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from lxml import etree


def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(name) and not path.is_absolute() and ".." not in path.parts and "\\" not in name


def _resolve(base: str, href: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), href))


def inspect_epub(
    path: str | Path,
    *,
    max_uncompressed_mb: int = 750,
    max_entry_mb: int = 100,
    max_ratio: float = 200.0,
    require_bilingual_languages: bool = False,
    source_language: str = "en",
    target_language: str = "zh-CN",
    bilingual_order: str = "source_first",
) -> dict:
    epub = Path(path)
    result = {
        "path": str(epub),
        "errors": [],
        "warnings": [],
        "stats": {},
        "package_files": [],
    }
    errors: list[str] = result["errors"]
    warnings: list[str] = result["warnings"]

    if not epub.is_file():
        errors.append("input_not_found")
        return result
    if not zipfile.is_zipfile(epub):
        errors.append("not_a_zip_epub")
        return result

    try:
        with zipfile.ZipFile(epub) as zf:
            infos = zf.infolist()
            names = [i.filename for i in infos]
            result["stats"]["archive_entries"] = len(infos)
            result["stats"]["compressed_bytes"] = sum(i.compress_size for i in infos)
            result["stats"]["uncompressed_bytes"] = sum(i.file_size for i in infos)

            duplicates = sorted({name for name in names if names.count(name) > 1})
            if duplicates:
                errors.append(f"duplicate_archive_members:{duplicates[:10]}")

            unsafe = [name for name in names if not _safe_member(name)]
            if unsafe:
                errors.append(f"unsafe_archive_paths:{unsafe[:10]}")

            encrypted = [i.filename for i in infos if i.flag_bits & 0x1]
            if encrypted:
                errors.append(f"encrypted_members:{encrypted[:10]}")

            max_total = max_uncompressed_mb * 1024 * 1024
            max_entry = max_entry_mb * 1024 * 1024
            if result["stats"]["uncompressed_bytes"] > max_total:
                errors.append(f"uncompressed_size_limit_exceeded:{max_uncompressed_mb}MB")
            oversized = [i.filename for i in infos if i.file_size > max_entry]
            if oversized:
                errors.append(f"oversized_members:{oversized[:10]}")
            suspicious_ratio = [
                i.filename
                for i in infos
                if i.file_size > 1_000_000 and i.file_size / max(i.compress_size, 1) > max_ratio
            ]
            if suspicious_ratio:
                errors.append(f"suspicious_compression_ratio:{suspicious_ratio[:10]}")

            if not infos or infos[0].filename != "mimetype":
                warnings.append("mimetype_not_first_entry")
            if "mimetype" not in names:
                errors.append("missing_mimetype")
            else:
                mime = zf.read("mimetype")
                if mime != b"application/epub+zip":
                    errors.append("invalid_mimetype_content")
                mime_info = zf.getinfo("mimetype")
                if mime_info.compress_type != zipfile.ZIP_STORED:
                    warnings.append("mimetype_should_be_uncompressed")

            container_name = "META-INF/container.xml"
            if container_name not in names:
                errors.append("missing_container_xml")
                return result
            try:
                container = ET.fromstring(zf.read(container_name))
            except ET.ParseError as exc:
                errors.append(f"malformed_container_xml:{exc}")
                return result

            rootfiles = [
                node.attrib.get("full-path", "")
                for node in container.iter()
                if node.tag.rsplit("}", 1)[-1] == "rootfile"
            ]
            rootfiles = [name for name in rootfiles if name]
            result["package_files"] = rootfiles
            if not rootfiles:
                errors.append("container_has_no_package_file")

            xhtml_files: set[str] = set()
            spine_items = 0
            nav_files: set[str] = set()
            package_languages: set[str] = set()
            for opf_name in rootfiles:
                if not _safe_member(opf_name) or opf_name not in names:
                    errors.append(f"missing_or_unsafe_package_file:{opf_name}")
                    continue
                try:
                    opf_root = ET.fromstring(zf.read(opf_name))
                except ET.ParseError as exc:
                    errors.append(f"malformed_package_file:{opf_name}:{exc}")
                    continue
                manifest: dict[str, str] = {}
                for node in opf_root.iter():
                    local = node.tag.rsplit("}", 1)[-1]
                    if local == "language" and (node.text or "").strip():
                        package_languages.add((node.text or "").strip())
                    if local == "item":
                        item_id = node.attrib.get("id", "")
                        href = node.attrib.get("href", "")
                        media = node.attrib.get("media-type", "")
                        target = _resolve(opf_name, href)
                        if item_id:
                            manifest[item_id] = target
                        if href and target not in names:
                            errors.append(f"manifest_target_missing:{target}")
                        if media == "application/xhtml+xml":
                            xhtml_files.add(target)
                            if "nav" in (node.attrib.get("properties", "") or "").split():
                                nav_files.add(target)
                    elif local == "itemref":
                        spine_items += 1
                        idref = node.attrib.get("idref", "")
                        if idref and idref not in manifest:
                            errors.append(f"spine_idref_missing_from_manifest:{idref}")

            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False, huge_tree=False)
            malformed_xhtml: list[str] = []
            documents = {}
            for name in sorted(xhtml_files):
                if name not in names:
                    continue
                try:
                    documents[name] = etree.fromstring(zf.read(name), parser=parser)
                except (etree.XMLSyntaxError, ValueError) as exc:
                    malformed_xhtml.append(f"{name}:{exc}")
            if malformed_xhtml:
                errors.append(f"malformed_xhtml:{malformed_xhtml[:10]}")

            broken_references = []
            broken_fragments = []
            missing_alt = []
            language_errors = []
            pair_errors = []
            duplicate_ids = []
            ids_by_document = {}
            for name, root in documents.items():
                ids = [node.get("id") for node in root.iter() if node.get("id")]
                ids_by_document[name] = set(ids)
                repeated = sorted(key for key, count in Counter(ids).items() if count > 1)
                if repeated:
                    duplicate_ids.append(f"{name}:{repeated[:20]}")
            for name, root in documents.items():
                has_en = False
                has_zh = False
                has_bilingual_blocks = False
                for node in root.iter():
                    local = etree.QName(node).localname
                    language = node.get("lang") or node.get("{http://www.w3.org/XML/1998/namespace}lang") or ""
                    has_en = has_en or language.lower().startswith(source_language.lower().split("-", 1)[0])
                    has_zh = has_zh or language.lower().startswith(target_language.lower().split("-", 1)[0])
                    classes = (node.get("class") or "").split()
                    has_bilingual_blocks = has_bilingual_blocks or "tb-source" in classes or "tb-translation" in classes
                    if local == "img" and "alt" not in node.attrib:
                        missing_alt.append(f"{name}:{node.get('src', '')}")
                    for attribute in ("href", "src"):
                        value = node.get(attribute)
                        if not value:
                            continue
                        parsed = urlsplit(value)
                        if parsed.scheme or value.startswith("//"):
                            continue
                        target_path = unquote(parsed.path)
                        target = name if not target_path else _resolve(name, target_path)
                        if target not in names:
                            broken_references.append(f"{name}:{attribute}={value}->{target}")
                            continue
                        if parsed.fragment and target in ids_by_document:
                            if unquote(parsed.fragment) not in ids_by_document[target]:
                                broken_fragments.append(f"{name}:{value}")
                if require_bilingual_languages and has_bilingual_blocks:
                    sources = [node for node in root.iter() if "tb-source" in (node.get("class") or "").split()]
                    targets = [node for node in root.iter() if "tb-translation" in (node.get("class") or "").split()]
                    used_targets = set()
                    for source in sources:
                        candidate = source.getnext() if bilingual_order == "source_first" else source.getprevious()
                        while candidate is not None and not isinstance(candidate.tag, str):
                            candidate = candidate.getnext() if bilingual_order == "source_first" else candidate.getprevious()
                        if candidate is None or "tb-translation" not in (candidate.get("class") or "").split():
                            pair_errors.append(f"{name}:source_without_adjacent_target")
                            continue
                        used_targets.add(candidate)
                        if source.getparent() is not candidate.getparent():
                            pair_errors.append(f"{name}:pair_parent_mismatch")
                        if etree.QName(source).localname != etree.QName(candidate).localname:
                            pair_errors.append(f"{name}:pair_tag_mismatch")
                        src_lang = source.get("lang") or source.get("{http://www.w3.org/XML/1998/namespace}lang") or ""
                        dst_lang = candidate.get("lang") or candidate.get("{http://www.w3.org/XML/1998/namespace}lang") or ""
                        if not src_lang.lower().startswith(source_language.lower().split("-", 1)[0]):
                            pair_errors.append(f"{name}:source_language={src_lang!r}")
                        if not dst_lang.lower().startswith(target_language.lower().split("-", 1)[0]):
                            pair_errors.append(f"{name}:target_language={dst_lang!r}")
                    for target in targets:
                        if target not in used_targets:
                            pair_errors.append(f"{name}:orphan_target")
                if require_bilingual_languages and has_bilingual_blocks and not (has_en and has_zh):
                    language_errors.append(f"{name}:en={has_en},zh={has_zh}")
            if broken_references:
                errors.append(f"broken_internal_references:{broken_references[:20]}")
            if broken_fragments:
                errors.append(f"broken_internal_fragments:{broken_fragments[:20]}")
            if missing_alt:
                warnings.append(f"images_missing_alt:{missing_alt[:20]}")
            if duplicate_ids:
                errors.append(f"duplicate_document_ids:{duplicate_ids[:20]}")
            if require_bilingual_languages and language_errors:
                errors.append(f"bilingual_language_tags_missing:{language_errors[:20]}")
            if require_bilingual_languages and pair_errors:
                errors.append(f"bilingual_pair_errors:{pair_errors[:30]}")
            if require_bilingual_languages:
                wanted = {source_language.lower().split("-", 1)[0], target_language.lower().split("-", 1)[0]}
                actual = {lang.lower().split("-", 1)[0] for lang in package_languages}
                if not wanted.issubset(actual):
                    errors.append(f"package_bilingual_languages_missing:wanted={sorted(wanted)} actual={sorted(actual)}")
            if not nav_files:
                warnings.append("package_has_no_epub3_nav")

            result["stats"]["xhtml_files"] = len(xhtml_files)
            result["stats"]["spine_items"] = spine_items
            result["stats"]["nav_files"] = len(nav_files)
            if not xhtml_files:
                errors.append("no_xhtml_content")
            if not spine_items:
                warnings.append("package_has_no_spine_items")
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        errors.append(f"archive_read_error:{exc}")

    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read-only EPUB safety and structure audit")
    ap.add_argument("epub")
    ap.add_argument("--json-out")
    ap.add_argument("--max-uncompressed-mb", type=int, default=750)
    ap.add_argument("--require-bilingual-pairs", action="store_true")
    ap.add_argument("--source-language", default="en")
    ap.add_argument("--target-language", default="zh-CN")
    ap.add_argument("--bilingual-order", choices=("source_first", "translation_first"), default="source_first")
    args = ap.parse_args(argv)
    result = inspect_epub(
        args.epub,
        max_uncompressed_mb=args.max_uncompressed_mb,
        require_bilingual_languages=args.require_bilingual_pairs,
        source_language=args.source_language,
        target_language=args.target_language,
        bilingual_order=args.bilingual_order,
    )
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
