"""Run an already-installed EPUBCheck without downloading or executing a shell."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path


def local_root() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "translate-book-skill"
    return Path.home() / ".local" / "share" / "translate-book-skill"


def java_candidates(root: Path) -> list[Path]:
    java_dir = root / "java"
    if not java_dir.exists():
        return []
    names = {"java.exe"} if os.name == "nt" else {"java"}
    return sorted(path for path in java_dir.glob("**/bin/*") if path.name in names and path.is_file())


def command_for(epub: str) -> list[str] | None:
    local = local_root()
    binary = shutil.which("epubcheck")
    if binary:
        return [binary, epub]
    jar = os.environ.get("EPUBCHECK_JAR")
    java = shutil.which("java")
    if jar and java and Path(jar).is_file():
        return [java, "-jar", jar, epub]
    local_jar = local / "epubcheck-5.3.0" / "epubcheck.jar"
    java_paths = java_candidates(local)
    if local_jar.is_file() and java_paths:
        return [str(java_paths[0]), "-jar", str(local_jar), epub]
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run locally installed EPUBCheck")
    ap.add_argument("epub")
    ap.add_argument("--report", required=True)
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args(argv)
    command = command_for(args.epub)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if not command:
        payload = {
            "status": "not_run",
            "reason": "Install epubcheck or set EPUBCHECK_JAR to a local epubcheck jar.",
        }
        report_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload))
        return 2
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=args.timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        payload = {"status": "failed", "reason": "timeout", "timeout": args.timeout, "command": command}
        report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload))
        return 1
    payload = {
        "status": "passed" if completed.returncode == 0 else "failed",
        "returncode": completed.returncode,
        "command": command,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": payload["status"], "returncode": completed.returncode}))
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
