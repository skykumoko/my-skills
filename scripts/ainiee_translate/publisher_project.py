"""Create a reproducible, non-destructive per-book publishing project."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .epub_audit import inspect_epub

SKILL_VERSION = "2.0.0"
UPSTREAM_COMMIT = "11f58b050ff4019a5dc8d58e64fbdc181afa004a"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def initialize(source: str | Path, root: str | Path) -> dict:
    src = Path(source).expanduser().resolve()
    project = Path(root).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(src)
    project.mkdir(parents=True, exist_ok=True)
    for name in ("source", "work", "out", "reports", "review"):
        (project / name).mkdir(exist_ok=True)

    dst = project / "source" / src.name
    if dst.exists():
        if _sha256(dst) != _sha256(src):
            raise FileExistsError(f"Different source already exists: {dst}")
    else:
        shutil.copy2(src, dst)

    audit = inspect_epub(dst)
    (project / "reports" / "preflight.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "skill": "translate-book-skill",
        "skill_version": SKILL_VERSION,
        "upstream_commit": UPSTREAM_COMMIT,
        "source_original_path": str(src),
        "source_copy": str(dst),
        "source_sha256": _sha256(dst),
        "source_bytes": dst.stat().st_size,
        "status": "preflight_failed" if audit["errors"] else "initialized",
    }
    manifest_path = project / "manifest.json"
    if not manifest_path.exists():
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Initialize a bilingual EPUB publishing project")
    ap.add_argument("--source", required=True)
    ap.add_argument("--root", required=True)
    args = ap.parse_args(argv)
    manifest = initialize(args.source, args.root)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 1 if manifest["status"] == "preflight_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
