"""Select the first substantive EPUB content document as an approval sample."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import cache_io


def select_sample(project, *, min_chars: int = 1200, max_chars: int = 0) -> dict:
    candidates = []
    for storage_path, cache_file in project.files.items():
        groups: dict[str, list] = {}
        for item in cache_file.items:
            if not (item.source_text or "").strip():
                continue
            item_id = str(item.get_extra("item_id") or storage_path)
            groups.setdefault(item_id, []).append(item)
        for item_id, items in groups.items():
            chars = sum(len(item.source_text or "") for item in items)
            opening = " ".join((item.source_text or "") for item in items[:4])
            label = f"{storage_path} {item_id} {opening}".lower()
            excluded_markers = (
                "front matter", "copyright", "contents", "table of contents",
                "acknowledgment", "acknowledgement", "sources and further reading",
                "bibliography", "index", "toc", "nav", "ncx", "cover",
            )
            penalty = 1 if any(word in label for word in excluded_markers) else 0
            if item_id.lower() in {"chapter_0", "chapter-0", "chapter0"}:
                penalty = 1
            candidates.append((penalty, len(candidates), storage_path, item_id, chars, items))

    if not candidates:
        raise ValueError("cache_has_no_translatable_items")
    substantive = [row for row in candidates if row[4] >= min_chars]
    chosen = sorted(substantive or candidates, key=lambda row: (row[0], row[1]))[0]
    _, _, storage_path, item_id, _, items = chosen
    selected = []
    total = 0
    for item in items:
        text = item.source_text or ""
        if max_chars > 0 and selected and total + len(text) > max_chars:
            break
        selected.append({"text_index": item.text_index, "source_text": text})
        total += len(text)
    return {
        "storage_path": storage_path,
        "item_id": item_id,
        "paragraphs": len(selected),
        "characters": total,
        "truncated": len(selected) < len(items),
        "items": selected,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Select a first-chapter approval sample from cache.json")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-chars", type=int, default=1200)
    ap.add_argument("--max-chars", type=int, default=0, help="0 keeps the complete chapter")
    args = ap.parse_args(argv)
    result = select_sample(
        cache_io.load_cache(args.cache), min_chars=args.min_chars, max_chars=args.max_chars
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "items"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
