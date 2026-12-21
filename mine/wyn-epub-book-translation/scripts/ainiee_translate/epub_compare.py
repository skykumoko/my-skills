"""Compare an exported EPUB with its immutable source for resource loss."""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


DOCUMENT_SUFFIXES = (".xhtml", ".html", ".htm", ".ncx", ".opf")
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".avif")


def _member_digest(zf: zipfile.ZipFile, name: str) -> str:
    digest = hashlib.sha256()
    with zf.open(name) as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compare_epubs(source: str | Path, output: str | Path) -> dict:
    source_path = Path(source)
    output_path = Path(output)
    result = {"source": str(source_path), "output": str(output_path), "errors": [], "stats": {}}
    with zipfile.ZipFile(source_path) as source_zip, zipfile.ZipFile(output_path) as output_zip:
        source_names = set(source_zip.namelist())
        output_names = set(output_zip.namelist())
        missing = sorted(source_names - output_names)
        if missing:
            result["errors"].append(f"source_archive_members_missing:{missing[:30]}")
        source_resources = {name for name in source_names if not name.lower().endswith(DOCUMENT_SUFFIXES)}
        output_resources = {name for name in output_names if not name.lower().endswith(DOCUMENT_SUFFIXES)}
        missing_resources = sorted(source_resources - output_resources)
        if missing_resources:
            result["errors"].append(f"source_resources_missing:{missing_resources[:30]}")
        changed_resources = sorted(
            name
            for name in source_resources & output_resources
            if _member_digest(source_zip, name) != _member_digest(output_zip, name)
        )
        if changed_resources:
            result["errors"].append(f"source_resources_changed:{changed_resources[:30]}")
        source_images = {name for name in source_names if name.lower().endswith(IMAGE_SUFFIXES)}
        output_images = {name for name in output_names if name.lower().endswith(IMAGE_SUFFIXES)}
        missing_images = sorted(source_images - output_images)
        if missing_images:
            result["errors"].append(f"source_images_missing:{missing_images[:30]}")
    result["stats"] = {
        "source_members": len(source_names),
        "output_members": len(output_names),
        "source_resources": len(source_resources),
        "output_resources": len(output_resources),
        "source_images": len(source_images),
        "output_images": len(output_images),
        "changed_resources": len(changed_resources),
    }
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compare source and exported EPUB resources")
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--report")
    args = ap.parse_args(argv)
    result = compare_epubs(args.source, args.output)
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        report = Path(args.report)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
