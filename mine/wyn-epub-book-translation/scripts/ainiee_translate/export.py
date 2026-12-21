"""Export a translated CacheProject to output files.

Self-contained by default (vendored writers via io_dispatch). For formats not
shipped natively (e.g. PDF / Office), set AINIEE_REPO to fall back to AiNiee."""
import argparse
import os
from pathlib import Path
from . import cache_io, io_dispatch
from .epub_markup import validate_markup
from ._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus

DEFAULT_CONFIG = {
    "translated_suffix": "_translated",
    "bilingual_suffix": "_bilingual",
    "bilingual_order": "source_first",
    "translated_enabled": True,
    "bilingual_enabled": True,
    "source_language": "en",
    "target_language": "zh-CN",
}


def readiness_issues(project, *, allow_partial: bool = False) -> list[str]:
    issues = []
    for item in cache_io.iter_items(project):
        if not (item.source_text or "").strip() or item.translation_status == TranslationStatus.EXCLUDED:
            continue
        if item.translation_status == TranslationStatus.UNTRANSLATED:
            if not allow_partial:
                issues.append(f"untranslated text_index={item.text_index}")
            continue
        if item.translation_status != TranslationStatus.POLISHED:
            issues.append(f"not_polished text_index={item.text_index} status={item.translation_status}")
            continue
        translated = item.translated_text or ""
        if not translated.strip():
            issues.append(f"empty_translation text_index={item.text_index}")
            continue
        source_markup = str(item.get_extra("source_markup") or item.source_text or "")
        for detail in validate_markup(source_markup, translated):
            issues.append(f"inline_markup_drift text_index={item.text_index}: {detail}")
    return issues


def export_project(project, output_path: str, input_path: str, config: dict | None = None) -> None:
    config = config or DEFAULT_CONFIG
    exts = {Path(sp).suffix.lstrip(".").lower() for sp in project.files}
    if not exts <= set(io_dispatch.EXT_CANDIDATES) and os.environ.get("AINIEE_REPO"):
        _export_via_ainiee(project, output_path, input_path, config)   # PDF/Office/etc.
    else:
        io_dispatch.export_project(project, output_path, input_path, config)


def _export_via_ainiee(project, output_path, input_path, config) -> None:
    """Fallback for formats not shipped natively (requires AINIEE_REPO)."""
    import sys
    from .ainiee_lib import load, repo_path
    repo = repo_path()
    if repo not in sys.path:
        sys.path.insert(0, repo)
    try:
        from ModuleFolders.Domain.FileOutputer import WriterUtil
        cfg = WriterUtil.get_ainiee_config()
        if getattr(cfg, "keep_original_encoding", None) is None:
            cfg.keep_original_encoding = False
    except Exception:
        pass
    load().FileOutputer().output_translated_content(project, output_path, input_path, config)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Export cache.json -> output files")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument(
        "--bilingual-order",
        choices=("source_first", "translation_first"),
        default="source_first",
        help="Paragraph order in the bilingual edition (default: source_first).",
    )
    ap.add_argument("--no-translated", action="store_true", help="Skip the translated-only edition.")
    ap.add_argument("--no-bilingual", action="store_true", help="Skip the bilingual edition.")
    ap.add_argument("--allow-partial", action="store_true", help="Allow untranslated rows for an approval sample.")
    ap.add_argument("--source-language", default="en")
    ap.add_argument("--target-language", default="zh-CN")
    ap.add_argument("--title")
    ap.add_argument("--description")
    ap.add_argument("--creator")
    a = ap.parse_args(argv)
    proj = cache_io.load_cache(a.cache)
    issues = readiness_issues(proj, allow_partial=a.allow_partial)
    if issues:
        for issue in issues[:50]:
            print(issue)
        print(f"export blocked: {len(issues)} readiness issue(s)")
        return 1
    config = {
        **DEFAULT_CONFIG,
        "bilingual_order": a.bilingual_order,
        "translated_enabled": not a.no_translated,
        "bilingual_enabled": not a.no_bilingual,
        "source_language": a.source_language,
        "target_language": a.target_language,
        "title": a.title,
        "description": a.description,
        "creator": a.creator,
    }
    export_project(proj, a.output, a.input, config)
    print(f"exported -> {a.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
