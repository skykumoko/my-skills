"""Safely carry reviewed work from a legacy cache into a freshly parsed cache."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from . import cache_io, io_dispatch
from ._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus


def migrate(legacy_cache: str, source: str, output: str, *, report_path: str | None = None) -> dict:
    old = cache_io.load_cache(legacy_cache)
    fresh = io_dispatch.parse_input(source, "Epub")
    if getattr(old, "project_id", ""):
        fresh.project_id = old.project_id

    old_groups = defaultdict(list)
    new_groups = defaultdict(list)
    for item in cache_io.iter_items(old):
        if item.translation_status != TranslationStatus.UNTRANSLATED:
            key = (str(item.get_extra("item_id") or ""), item.source_text or "")
            old_groups[key].append(item)
    for item in cache_io.iter_items(fresh):
        key = (str(item.get_extra("item_id") or ""), item.source_text or "")
        new_groups[key].append(item)

    migrated = []
    unmatched = []
    for key, old_items in old_groups.items():
        new_items = new_groups.get(key, [])
        if len(old_items) != len(new_items):
            unmatched.extend({
                "legacy_text_index": int(item.text_index),
                "item_id": key[0],
                "source": key[1][:300],
                "legacy_occurrences": len(old_items),
                "fresh_occurrences": len(new_items),
            } for item in old_items)
            continue
        for old_item, new_item in zip(old_items, new_items):
            new_item.translation_status = old_item.translation_status
            new_item.translated_text = old_item.translated_text or ""
            new_item.initial_translation_text = old_item.initial_translation_text or ""
            new_item.polished_text = old_item.polished_text or ""
            new_item.translation_batch_id = old_item.translation_batch_id or ""
            new_item.polish_batch_id = old_item.polish_batch_id or ""
            migrated.append({
                "legacy_text_index": int(old_item.text_index),
                "new_text_index": int(new_item.text_index),
                "status": int(new_item.translation_status),
            })

    report = {
        "legacy_cache": str(Path(legacy_cache).resolve()),
        "source": str(Path(source).resolve()),
        "output": str(Path(output).resolve()),
        "legacy_non_untranslated": sum(len(rows) for rows in old_groups.values()),
        "migrated": len(migrated),
        "unmatched": unmatched,
        "mapping": migrated,
        "safe_to_continue": not unmatched,
    }
    output_path = Path(output)
    if output_path.exists():
        raise FileExistsError(f"migration output already exists: {output_path}")
    cache_io.save_cache(fresh, str(output_path))
    if report_path:
        destination = Path(report_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Migrate reviewed legacy translations into a fresh DOM cache")
    ap.add_argument("--legacy-cache", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args(argv)
    try:
        report = migrate(args.legacy_cache, args.source, args.out, report_path=args.report)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    print(json.dumps({
        "migrated": report["migrated"],
        "unmatched": len(report["unmatched"]),
        "safe_to_continue": report["safe_to_continue"],
    }, ensure_ascii=False))
    return 0 if report["safe_to_continue"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
