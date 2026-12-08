"""Report resumable translation progress by EPUB chapter/item."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from . import cache_io
from ._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus

STATUS_NAMES = {
    TranslationStatus.UNTRANSLATED: "untranslated",
    TranslationStatus.TRANSLATED: "translated",
    TranslationStatus.POLISHED: "polished",
    TranslationStatus.EXCLUDED: "excluded",
}


def build_status(cache_path: str) -> dict:
    project = cache_io.load_cache(cache_path)
    chapters = []
    totals = Counter()
    for storage_path, cache_file in project.files.items():
        grouped = {}
        for item in cache_file.items:
            if not (item.source_text or "").strip():
                continue
            item_id = str(item.get_extra("item_id") or storage_path)
            grouped.setdefault(item_id, []).append(item)
        for item_id, items in grouped.items():
            counts = Counter(STATUS_NAMES.get(item.translation_status, f"unknown_{item.translation_status}") for item in items)
            totals.update(counts)
            heading = next(
                (item.source_text for item in items if str(item.get_extra("tag_type") or "").startswith("h")),
                items[0].source_text if items else "",
            )
            chapters.append({
                "storage_path": storage_path,
                "item_id": item_id,
                "heading": heading,
                "counts": dict(counts),
                "source_characters": sum(len(item.source_text or "") for item in items),
            })
    return {
        "cache": cache_path,
        "project_fingerprint": cache_io.project_fingerprint(project),
        "totals": dict(totals),
        "chapters": chapters,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Show translation progress by EPUB chapter")
    ap.add_argument("cache")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    payload = json.dumps(build_status(args.cache), ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
