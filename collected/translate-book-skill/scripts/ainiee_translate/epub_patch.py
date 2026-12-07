"""Apply explicit, reviewable text replacements inside a derived EPUB.

Use this only for documented source-conversion repairs such as flattened tables.
The input EPUB is never modified in place, and every replacement must match
exactly once.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from .epub_audit import inspect_epub


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def apply_patches(input_epub: str, output_epub: str, patch_file: str) -> dict:
    source = Path(input_epub).resolve()
    output = Path(output_epub).resolve()
    if source == output:
        raise ValueError("Refusing to patch an EPUB in place")
    patches = json.loads(Path(patch_file).read_text(encoding="utf-8"))
    by_member: dict[str, list[dict]] = {}
    for patch in patches:
        member = patch["member"]
        if member.startswith("/") or ".." in Path(member).parts:
            raise ValueError(f"Unsafe member path: {member}")
        by_member.setdefault(member, []).append(patch)

    output.parent.mkdir(parents=True, exist_ok=True)
    applied = []
    with zipfile.ZipFile(source, "r") as zin, zipfile.ZipFile(output, "w") as zout:
        names = set(zin.namelist())
        missing = sorted(set(by_member) - names)
        if missing:
            raise KeyError(f"Members not found: {missing}")
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in by_member:
                text = data.decode("utf-8")
                for patch in by_member[info.filename]:
                    old = patch["find"]
                    count = text.count(old)
                    if count != 1:
                        raise ValueError(
                            f"Patch {patch.get('id', '<unnamed>')} matched {count} times in {info.filename}"
                        )
                    text = text.replace(old, patch["replace"], 1)
                    applied.append(patch.get("id", "<unnamed>"))
                data = text.encode("utf-8")
            zout.writestr(info, data)

    audit = inspect_epub(output)
    if audit["errors"]:
        raise ValueError(f"Patched EPUB failed structural audit: {audit['errors']}")
    return {
        "input": str(source),
        "input_sha256": _sha256(source),
        "output": str(output),
        "output_sha256": _sha256(output),
        "patches": applied,
        "structural_warnings": audit["warnings"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Apply documented exact replacements to a derived EPUB")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--patches", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args(argv)
    result = apply_patches(args.input, args.output, args.patches)
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
