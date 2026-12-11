"""Hand untranslated source segments to the agent, and write its translations back.
The agent fills `translated_text` between read_batch() and write_back()."""
import argparse
import json
import uuid
from pathlib import Path
from . import cache_io
from ._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus


def read_batch(project, size: int = 100) -> list[dict]:
    out = []
    for item in cache_io.iter_untranslated(project):
        out.append({"text_index": item.text_index, "source_text": item.source_text})
        if len(out) >= size:
            break
    return out


def read_translated_batch(project, size: int = 100) -> list[dict]:
    """Next batch of TRANSLATED-not-yet-polished items, for the polish pass."""
    out = []
    for item in cache_io.iter_translated_unpolished(project):
        out.append({"text_index": item.text_index, "source_text": item.source_text,
                    "translated_text": item.translated_text or ""})
        if len(out) >= size:
            break
    return out


def _groups(project):
    for storage_path, cache_file in project.files.items():
        order = []
        grouped = {}
        for item in cache_file.items:
            if not (item.source_text or "").strip():
                continue
            item_id = str(item.get_extra("item_id") or storage_path)
            if item_id not in grouped:
                grouped[item_id] = []
                order.append(item_id)
            grouped[item_id].append(item)
        for item_id in order:
            yield storage_path, item_id, grouped[item_id]


def create_batch(
    project,
    *,
    mode: str,
    size: int = 60,
    max_chars: int = 12000,
    context: int = 2,
    item_id: str | None = None,
    after_index: int | None = None,
    editorial_paths: dict[str, str] | None = None,
) -> dict:
    if mode not in {"translation", "polish"}:
        raise ValueError(f"unsupported batch mode: {mode}")
    if after_index is not None and (mode != "polish" or not item_id):
        raise ValueError("after_index requires a polish batch for one item_id")
    project_id = str(getattr(project, "project_id", "") or "").strip()
    if not project_id:
        raise ValueError("cache has no project_id; reparse or migrate it before creating batches")
    manifest = cache_io.source_manifest(project)
    editorial = cache_io.editorial_manifest(editorial_paths)
    required = TranslationStatus.UNTRANSLATED if mode == "translation" else TranslationStatus.TRANSLATED
    chosen = None
    for storage_path, group_item_id, chapter_items in _groups(project):
        if item_id is not None and group_item_id != item_id:
            continue
        eligible_positions = [
            i for i, item in enumerate(chapter_items)
            if item.translation_status == required
            and (after_index is None or int(item.text_index) > after_index)
        ]
        if eligible_positions:
            chosen = (storage_path, group_item_id, chapter_items, eligible_positions)
            break
    batch_id = uuid.uuid4().hex
    if chosen is None:
        result = {
            "schema_version": 2,
            "batch_id": batch_id,
            "mode": mode,
            "project_id": project_id,
            "project_fingerprint": cache_io.project_fingerprint(project),
            "source_manifest": manifest,
            "editorial_manifest": editorial,
            "expected_indices": [],
            "chapter": None,
            "context_before": [],
            "context_after": [],
            "items": [],
        }
        result["batch_digest"] = cache_io.batch_envelope_digest(result)
        return result

    storage_path, item_id, chapter_items, eligible_positions = chosen
    first = eligible_positions[0]
    selected = []
    selected_positions = []
    total_chars = 0
    for position in eligible_positions:
        item = chapter_items[position]
        text = item.source_text or ""
        if selected and (len(selected) >= size or total_chars + len(text) > max_chars):
            break
        selected.append(item)
        selected_positions.append(position)
        total_chars += len(text)

    def context_row(item):
        return {
            "text_index": int(item.text_index),
            "source_text": item.source_text or "",
            "translated_text": item.translated_text or "",
        }

    rows = []
    for item in selected:
        source_markup = str(item.get_extra("source_markup") or item.source_text or "")
        row = {
            "text_index": int(item.text_index),
            "source_sha256": cache_io.item_source_digest(item),
            "source_text": item.source_text or "",
            "source_markup": source_markup,
            "tag_type": str(item.get_extra("tag_type") or ""),
        }
        if mode == "polish":
            row["translated_text"] = item.translated_text or ""
        rows.append(row)

    heading = next(
        (item.source_text for item in chapter_items if str(item.get_extra("tag_type") or "").startswith("h")),
        chapter_items[0].source_text if chapter_items else "",
    )
    last = selected_positions[-1]
    result = {
        "schema_version": 2,
        "batch_id": batch_id,
        "mode": mode,
        "project_id": project_id,
        "project_fingerprint": cache_io.project_fingerprint(project),
        "source_manifest": manifest,
        "editorial_manifest": editorial,
        "expected_indices": [int(item.text_index) for item in selected],
        "chapter": {"storage_path": storage_path, "item_id": item_id, "heading": heading},
        "context_before": [context_row(item) for item in chapter_items[max(0, first - context):first]],
        "context_after": [context_row(item) for item in chapter_items[last + 1:last + 1 + context]],
        "items": rows,
    }
    result["batch_digest"] = cache_io.batch_envelope_digest(result)
    return result


def write_back(cache_path: str, translations: dict) -> int:
    return cache_io.apply_strict_writeback(cache_path, translations, mode="translation")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Batch read/write for the translation loop")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("read", help="Print next untranslated batch as JSON")
    r.add_argument("cache_path")
    r.add_argument("--size", type=int, default=100)
    r.add_argument("--max-chars", type=int, default=12000)
    r.add_argument("--context", type=int, default=2)
    r.add_argument("--out")
    r.add_argument("--item-id", help="Restrict the batch to one EPUB manifest item/chapter")
    r.add_argument("--glossary")
    r.add_argument("--style-guide")
    r.add_argument("--decision-log")

    rt = sub.add_parser("read-translated", help="Print next translated batch (for polish) as JSON")
    rt.add_argument("cache_path")
    rt.add_argument("--size", type=int, default=100)
    rt.add_argument("--max-chars", type=int, default=12000)
    rt.add_argument("--context", type=int, default=2)
    rt.add_argument("--out")
    rt.add_argument("--item-id", help="Restrict the batch to one EPUB manifest item/chapter")
    rt.add_argument("--after-index", type=int, help="Read after the last saved polish draft index; requires --item-id")
    rt.add_argument("--glossary")
    rt.add_argument("--style-guide")
    rt.add_argument("--decision-log")

    w = sub.add_parser("write", help="Write translations back from a JSON file")
    w.add_argument("cache_path")
    w.add_argument("translations_json_path")

    a = ap.parse_args(argv)
    if a.cmd == "read":
        project = cache_io.load_cache(a.cache_path)
        batch = create_batch(
            project,
            mode="translation",
            size=a.size,
            max_chars=a.max_chars,
            context=a.context,
            item_id=a.item_id,
            editorial_paths={"glossary": a.glossary, "style_guide": a.style_guide, "decision_log": a.decision_log},
        )
        payload = json.dumps(batch, ensure_ascii=False, indent=2) + "\n"
        if a.out:
            out = Path(a.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(payload, encoding="utf-8")
        print(payload, end="")
    elif a.cmd == "read-translated":
        if a.after_index is not None and not a.item_id:
            ap.error("--after-index requires --item-id")
        project = cache_io.load_cache(a.cache_path)
        batch = create_batch(
            project,
            mode="polish",
            size=a.size,
            max_chars=a.max_chars,
            context=a.context,
            item_id=a.item_id,
            after_index=a.after_index,
            editorial_paths={"glossary": a.glossary, "style_guide": a.style_guide, "decision_log": a.decision_log},
        )
        payload = json.dumps(batch, ensure_ascii=False, indent=2) + "\n"
        if a.out:
            out = Path(a.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(payload, encoding="utf-8")
        print(payload, end="")
    elif a.cmd == "write":
        try:
            with open(a.translations_json_path, encoding="utf-8") as f:
                translations = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            ap.error(f"cannot read translations file: {e}")
        try:
            applied = write_back(a.cache_path, translations)
        except (KeyError, TypeError, ValueError) as exc:
            ap.error(str(exc))
        print(f"applied {applied} translation(s)")


if __name__ == "__main__":
    main()
