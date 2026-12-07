"""Deterministic translation and EPUB quality gates.

This module catches omissions, placeholder/number drift, locked-term drift,
suspicious length ratios, and structural EPUB errors. It complements rather
than replaces a separate semantic editorial pass by the agent.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from . import cache_io
from .epub_audit import inspect_epub
from .epub_compare import compare_epubs
from .epub_markup import markup_text, validate_markup
from ._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus

PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}|%\([^)]+\)[sdif]|%[sdif]|\\[nrt]|https?://\S+")
NUMBER_RE = re.compile(r"(?<![\w])[-+]?\d[\d,.]*(?:%|[A-Za-z]+)?")
CJK_RE = re.compile(r"[\u3400-\u9fff]")


def _tokens(pattern: re.Pattern, text: str) -> Counter:
    return Counter(pattern.findall(text or ""))


def _numbers(text: str) -> Counter:
    return Counter(token.replace(",", "") for token in NUMBER_RE.findall(text or ""))


def _load_glossary(path: str | None) -> dict:
    if not path:
        return {"characters": [], "terms": [], "non_translate": []}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _scope_indices(path: str | None) -> set[int] | None:
    if not path:
        return None
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = payload.get("items", payload) if isinstance(payload, dict) else payload
    return {int(row["text_index"]) for row in rows}


def _load_waivers(path: str | None) -> list[dict]:
    if not path:
        return []
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = payload.get("waivers", []) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("waivers must be a list or an object containing a waivers list")
    for row in rows:
        if not isinstance(row, dict) or not row.get("kind") or not str(row.get("reason") or "").strip():
            raise ValueError("every waiver requires kind and a non-empty reason")
    return rows


def _apply_waivers(issues: list[dict], waivers: list[dict]) -> tuple[list[dict], list[dict]]:
    kept, waived = [], []
    for issue in issues:
        match = None
        if issue.get("severity") == "review":
            for waiver in waivers:
                if waiver["kind"] != issue.get("kind"):
                    continue
                if "text_index" in waiver and int(waiver["text_index"]) != int(issue["text_index"]):
                    continue
                if waiver.get("detail_contains") and waiver["detail_contains"] not in issue.get("detail", ""):
                    continue
                match = waiver
                break
        if match:
            copy = dict(issue)
            copy["waiver_reason"] = str(match["reason"])
            waived.append(copy)
        else:
            kept.append(issue)
    return kept, waived


def _issue(kind: str, severity: str, item, detail: str) -> dict:
    return {
        "kind": kind,
        "severity": severity,
        "text_index": int(item.text_index),
        "detail": detail,
        "source": (item.source_text or "")[:500],
        "translation": (item.translated_text or "")[:500],
    }


def audit_translation(
    cache_path: str,
    glossary_path: str | None = None,
    scope_path: str | None = None,
    *,
    require_polished: bool = True,
    waiver_path: str | None = None,
) -> dict:
    project = cache_io.load_cache(cache_path)
    glossary = _load_glossary(glossary_path)
    scope = _scope_indices(scope_path)
    issues: list[dict] = []
    checked = 0
    polished = 0
    excluded = 0

    terms = []
    for row in glossary.get("terms", []):
        src = str(row.get("src", "")).strip()
        expected = src if row.get("keep_source") else str(row.get("dst", "")).strip()
        if src and expected:
            terms.append((src, expected))
    for row in glossary.get("characters", []):
        src = str(row.get("canonical", "")).strip()
        expected = str(row.get("render", src)).strip()
        if src and expected:
            terms.append((src, expected))

    for item in cache_io.iter_items(project):
        source = item.source_text or ""
        if not source.strip() or (scope is not None and int(item.text_index) not in scope):
            continue
        if item.translation_status == TranslationStatus.EXCLUDED:
            excluded += 1
            continue
        checked += 1
        translated = item.translated_text or ""
        status = item.translation_status
        if status not in (TranslationStatus.TRANSLATED, TranslationStatus.POLISHED):
            issues.append(_issue("untranslated", "error", item, f"status={status}"))
            continue
        if not translated.strip():
            issues.append(_issue("empty_translation", "error", item, "translated text is empty"))
            continue
        if status == TranslationStatus.POLISHED:
            polished += 1
        elif require_polished:
            issues.append(_issue("not_polished", "error", item, f"status={status}"))

        source_markup = str(item.get_extra("source_markup") or source)
        markup_errors = validate_markup(source_markup, translated)
        for detail in markup_errors:
            issues.append(_issue("inline_markup_drift", "error", item, detail))

        translated_visible = markup_text(translated)
        src_placeholders = _tokens(PLACEHOLDER_RE, source)
        dst_placeholders = _tokens(PLACEHOLDER_RE, translated_visible)
        if src_placeholders != dst_placeholders:
            issues.append(_issue(
                "placeholder_drift", "error", item,
                f"source={dict(src_placeholders)} target={dict(dst_placeholders)}",
            ))

        src_numbers = _numbers(source)
        dst_numbers = _numbers(translated_visible)
        if src_numbers != dst_numbers:
            issues.append(_issue(
                "number_drift", "review", item,
                f"source={dict(src_numbers)} target={dict(dst_numbers)}",
            ))

        ratio = len(translated_visible) / max(len(source.strip()), 1)
        if ratio < 0.18 or ratio > 2.5:
            issues.append(_issue("length_ratio", "review", item, f"target/source={ratio:.2f}"))

        if len(source) > 80:
            cjk_ratio = len(CJK_RE.findall(translated_visible)) / max(len(translated_visible), 1)
            if cjk_ratio < 0.08:
                issues.append(_issue("low_chinese_ratio", "review", item, f"cjk_ratio={cjk_ratio:.3f}"))

        source_lower = source.casefold()
        translation_lower = translated_visible.casefold()
        for src, expected in terms:
            if src.casefold() in source_lower and expected.casefold() not in translation_lower:
                issues.append(_issue("locked_term_missing", "error", item, f"{src} -> {expected}"))

    issues, waived = _apply_waivers(issues, _load_waivers(waiver_path))
    return {
        "cache": str(cache_path),
        "checked_segments": checked,
        "polished_segments": polished,
        "excluded_segments": excluded,
        "issues": issues,
        "waived_issues": waived,
        "counts": dict(Counter(issue["severity"] for issue in issues)),
    }


def _markdown(report: dict) -> str:
    counts = report.get("counts", {})
    lines = [
        "# 双语 EPUB 质量报告",
        "",
        f"- 检查段落：{report.get('checked_segments', 0)}",
        f"- 已润色段落：{report.get('polished_segments', 0)}",
        f"- 已排除段落：{report.get('excluded_segments', 0)}",
        f"- 错误：{counts.get('error', 0)}",
        f"- 待复核：{counts.get('review', 0)}",
        f"- 已有理由豁免：{len(report.get('waived_issues', []))}",
    ]
    epub = report.get("epub")
    if epub:
        lines.extend([
            f"- EPUB 结构错误：{len(epub.get('errors', []))}",
            f"- EPUB 结构警告：{len(epub.get('warnings', []))}",
        ])
    comparison = report.get("source_comparison")
    if comparison:
        lines.append(f"- 源文件资源比较错误：{len(comparison.get('errors', []))}")
    lines.extend(["", "## 问题明细", ""])
    if not report.get("issues"):
        lines.append("未发现机械性翻译问题。仍需完成语义审校与人工抽检。")
    for issue in report.get("issues", []):
        lines.extend([
            f"### [{issue['severity']}] {issue['kind']} · #{issue['text_index']}",
            "",
            issue["detail"],
            "",
            f"- 原文：{issue['source']}",
            f"- 译文：{issue['translation']}",
            "",
        ])
    if epub and (epub.get("errors") or epub.get("warnings")):
        lines.extend(["## EPUB 结构问题", ""])
        lines.extend(f"- ERROR: {item}" for item in epub.get("errors", []))
        lines.extend(f"- WARNING: {item}" for item in epub.get("warnings", []))
    if comparison and comparison.get("errors"):
        lines.extend(["", "## 源文件资源比较", ""])
        lines.extend(f"- ERROR: {item}" for item in comparison.get("errors", []))
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mechanical QA for translated cache and bilingual EPUB")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--glossary")
    ap.add_argument("--scope", help="Sample JSON; only listed text_index values are checked")
    ap.add_argument("--epub")
    ap.add_argument("--source-epub")
    ap.add_argument("--allow-unpolished", action="store_true")
    ap.add_argument("--waivers", help="JSON waivers; applies only to review findings and requires a reason")
    ap.add_argument("--source-language", default="en")
    ap.add_argument("--target-language", default="zh-CN")
    ap.add_argument("--bilingual-order", choices=("source_first", "translation_first"), default="source_first")
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--md-out", required=True)
    args = ap.parse_args(argv)
    report = audit_translation(
        args.cache,
        args.glossary,
        args.scope,
        require_polished=not args.allow_unpolished,
        waiver_path=args.waivers,
    )
    if args.epub:
        report["epub"] = inspect_epub(
            args.epub,
            require_bilingual_languages=args.scope is None,
            source_language=args.source_language,
            target_language=args.target_language,
            bilingual_order=args.bilingual_order,
        )
        if args.source_epub:
            report["source_comparison"] = compare_epubs(args.source_epub, args.epub)
    report["counts"] = dict(Counter(issue["severity"] for issue in report["issues"]))
    json_out = Path(args.json_out)
    md_out = Path(args.md_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_out.write_text(_markdown(report), encoding="utf-8")
    print(json.dumps({"checked": report["checked_segments"], "counts": report["counts"]}, ensure_ascii=False))
    structural_errors = len(report.get("epub", {}).get("errors", []))
    structural_errors += len(report.get("source_comparison", {}).get("errors", []))
    if report["counts"].get("error", 0) or structural_errors:
        return 1
    return 2 if report["counts"].get("review", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
