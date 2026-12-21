"""Read/write our own cache.json (a CacheProject serialized with msgspec), and
iterate / mutate items by translation status. The CacheProject / CacheItem types
are vendored from AiNiee under _vendor/ — no external AiNiee repo required."""
import json
import os
import tempfile
import types
import hashlib
import msgspec
from . import helpers
from .epub_markup import source_digest
from ._vendor.ModuleFolders.Service.Cache.CacheProject import CacheProject, CacheProjectStatistics
from ._vendor.ModuleFolders.Service.Cache.CacheItem import CacheItem, TranslationStatus


def _m():
    """Back-compat shim: callers used to get these types from ainiee_lib.load()."""
    return types.SimpleNamespace(
        CacheProject=CacheProject, CacheItem=CacheItem,
        CacheProjectStatistics=CacheProjectStatistics, TranslationStatus=TranslationStatus)


def save_cache(project, path: str) -> None:
    # Ensure stats_data is never null (its field type is non-Optional in msgspec eyes)
    if project.stats_data is None:
        project.stats_data = CacheProjectStatistics()
    encoded = msgspec.json.encode(project)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=os.path.basename(path) + ".tmp.", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def load_cache(path: str):
    with open(path, "rb") as r:
        content_bytes = r.read()
    try:
        return msgspec.json.decode(content_bytes, type=CacheProject)
    except msgspec.ValidationError:
        # CacheItem has nullable-but-non-Optional fields (text_to_detect, translated_text);
        # fall back to CacheProject.from_dict exactly as AiNiee's CacheManager does.
        content = json.loads(content_bytes.decode("utf-8"))
        return CacheProject.from_dict(content)


def iter_items(project):
    for cache_file in project.files.values():
        for item in cache_file.items:
            yield item


def _iter_by_status(project, status):
    for item in iter_items(project):
        if item.translation_status == status and (item.source_text or "").strip():
            yield item


def iter_untranslated(project):
    return _iter_by_status(project, TranslationStatus.UNTRANSLATED)


def iter_translated_unpolished(project):
    """Items eligible for a polish pass (and resume): status == TRANSLATED."""
    return _iter_by_status(project, TranslationStatus.TRANSLATED)


def _set(project, text_index: int, text: str, status, batch_id: str = "") -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    for item in iter_items(project):
        if item.text_index == text_index:
            if status == TranslationStatus.TRANSLATED and item.translation_status == TranslationStatus.POLISHED:
                return False
            previous_text = item.translated_text or ""
            item.translated_text = text
            item.translation_status = status
            if status == TranslationStatus.TRANSLATED:
                item.initial_translation_text = text
                item.polished_text = ""
                item.translation_batch_id = batch_id
            elif status == TranslationStatus.POLISHED:
                if not item.initial_translation_text:
                    item.initial_translation_text = previous_text
                item.polished_text = text
                item.polish_batch_id = batch_id
            return True
    return False


def set_translation(project, text_index: int, translated_text: str, batch_id: str = "") -> bool:
    return _set(project, text_index, translated_text, TranslationStatus.TRANSLATED, batch_id)


def set_polish(project, text_index: int, polished_text: str, batch_id: str = "") -> bool:
    """Overwrite translated_text with the polished text and mark POLISHED
    (mirrors AiNiee's PolisherTask; export reads final_text == translated_text)."""
    return _set(project, text_index, polished_text, TranslationStatus.POLISHED, batch_id)


def apply_writeback(cache_path: str, items: list[dict], setter, get_text) -> int:
    """Backup, load, apply `setter(project, text_index, get_text(item))` for each
    item, save. Shared by the translate (batch) and polish write paths."""
    with helpers.exclusive_file_lock(cache_path):
        helpers.backup_file(cache_path)
        project = load_cache(cache_path)
        applied = 0
        for it in items:
            if setter(project, int(it["text_index"]), get_text(it)):
                applied += 1
        save_cache(project, cache_path)
        return applied


def item_source_digest(item) -> str:
    return source_digest(
        text_index=item.text_index,
        item_id=str(item.get_extra("item_id") or ""),
        source_text=item.source_text or "",
        source_markup=str(item.get_extra("source_markup") or ""),
    )


def file_sha256(path: str | os.PathLike) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_manifest(project) -> dict[str, str]:
    return {
        str(storage_path): str(cache_file.get_extra("source_sha256") or "")
        for storage_path, cache_file in project.files.items()
    }


def editorial_manifest(paths: dict[str, str] | None) -> dict[str, dict[str, str]]:
    """Bind a batch to the exact glossary/style/decision files it was created with."""
    result = {}
    for label, raw_path in sorted((paths or {}).items()):
        if not raw_path:
            continue
        path = os.path.abspath(os.fspath(raw_path))
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        result[str(label)] = {"path": path, "sha256": file_sha256(path)}
    return result


def validate_editorial_manifest(manifest: dict | None) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("editorial_manifest is required; recreate the batch")
    for label, row in manifest.items():
        if not isinstance(row, dict) or not row.get("path") or not row.get("sha256"):
            raise ValueError(f"invalid editorial manifest entry: {label}")
        path = str(row["path"])
        if not os.path.isfile(path):
            raise ValueError(f"editorial source missing: {label}={path}")
        if file_sha256(path) != row["sha256"]:
            raise ValueError(f"editorial source changed: {label}={path}; recreate the batch")


def project_fingerprint(project) -> str:
    project_id = str(getattr(project, "project_id", "") or "").strip()
    if not project_id:
        raise ValueError("cache has no project_id; reparse or migrate it before creating batches")
    digest = hashlib.sha256()
    digest.update(project_id.encode("utf-8"))
    for storage_path, cache_file in project.files.items():
        digest.update(str(storage_path).encode("utf-8"))
        digest.update(str(cache_file.get_extra("source_sha256") or "").encode("ascii"))
        for item in cache_file.items:
            if (item.source_text or "").strip():
                digest.update(item_source_digest(item).encode("ascii"))
    return digest.hexdigest()


def batch_envelope_digest(payload: dict) -> str:
    immutable = {
        "schema_version": payload.get("schema_version"),
        "batch_id": payload.get("batch_id"),
        "mode": payload.get("mode"),
        "project_id": payload.get("project_id"),
        "project_fingerprint": payload.get("project_fingerprint"),
        "source_manifest": payload.get("source_manifest"),
        "editorial_manifest": payload.get("editorial_manifest"),
        "expected_indices": payload.get("expected_indices"),
        "chapter": payload.get("chapter"),
        "sources": [
            {
                "text_index": row.get("text_index"),
                "source_sha256": row.get("source_sha256"),
                "source_text": row.get("source_text"),
                "source_markup": row.get("source_markup"),
                "tag_type": row.get("tag_type"),
                "translated_text": row.get("translated_text") if payload.get("mode") == "polish" else None,
            }
            for row in payload.get("items", [])
        ],
    }
    encoded = json.dumps(immutable, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def apply_strict_writeback(cache_path: str, payload: dict, *, mode: str) -> int:
    """Validate a v2 batch envelope before changing the cache."""
    if not isinstance(payload, dict) or payload.get("schema_version") != 2:
        raise ValueError("A schema_version=2 batch envelope is required")
    batch_id = str(payload.get("batch_id") or "").strip()
    rows = payload.get("items")
    expected = payload.get("expected_indices")
    if not batch_id or not isinstance(rows, list) or not isinstance(expected, list):
        raise ValueError("batch_id, expected_indices, and items are required")
    if payload.get("mode") != mode:
        raise ValueError(f"batch mode mismatch: expected={mode} actual={payload.get('mode')}")
    if payload.get("batch_digest") != batch_envelope_digest(payload):
        raise ValueError("batch envelope digest mismatch")
    validate_editorial_manifest(payload.get("editorial_manifest"))
    indices = [int(row["text_index"]) for row in rows]
    if len(indices) != len(set(indices)):
        raise ValueError("duplicate text_index in writeback")
    if indices != [int(value) for value in expected]:
        raise ValueError("writeback indices do not exactly match expected_indices")

    with helpers.exclusive_file_lock(cache_path):
        project = load_cache(cache_path)
        if payload.get("project_id") != project.project_id:
            raise ValueError("project_id mismatch; batch belongs to another project")
        if payload.get("source_manifest") != source_manifest(project):
            raise ValueError("source manifest mismatch; cache source files changed")
        if payload.get("project_fingerprint") != project_fingerprint(project):
            raise ValueError("project fingerprint mismatch; batch belongs to another or changed cache")
        by_index = {int(item.text_index): item for item in iter_items(project)}
        for row in rows:
            index = int(row["text_index"])
            item = by_index.get(index)
            if item is None:
                raise ValueError(f"unknown text_index: {index}")
            if row.get("source_sha256") != item_source_digest(item):
                raise ValueError(f"source hash mismatch at text_index={index}")
            expected_markup = str(item.get_extra("source_markup") or item.source_text or "")
            if row.get("source_text") != (item.source_text or "") or row.get("source_markup") != expected_markup:
                raise ValueError(f"source fields changed at text_index={index}")
            if mode == "polish" and row.get("translated_text") != (item.translated_text or ""):
                raise ValueError(f"initial translation changed at text_index={index}")
            field = "translated_text" if mode == "translation" else "polished_text"
            value = row.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"empty {field} at text_index={index}")
            required_status = (
                TranslationStatus.UNTRANSLATED if mode == "translation" else TranslationStatus.TRANSLATED
            )
            if item.translation_status != required_status:
                raise ValueError(
                    f"unexpected status at text_index={index}: "
                    f"expected={required_status} actual={item.translation_status}"
                )

        helpers.backup_file(cache_path)
        for row in rows:
            index = int(row["text_index"])
            if mode == "translation":
                ok = set_translation(project, index, row["translated_text"], batch_id)
            else:
                value = row["polished_text"]
                ok = set_polish(project, index, value, batch_id)
            if not ok:
                raise ValueError(f"writeback refused at text_index={index}")
        save_cache(project, cache_path)
    return len(rows)
