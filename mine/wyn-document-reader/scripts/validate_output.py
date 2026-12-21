#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
validate_output -- doc-to-md quality validator.

Compares source document with converted markdown to assess
text/table/image retention rates. Generates HTML quality report.

Usage:
    python validate_output.py source.pdf output.md
    python validate_output.py source.pdf output.md --report quality.html
    python validate_output.py source.pdf output.md --json
"""

import argparse
import html
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ValidationMetrics:
    source_char_count: int = 0
    output_char_count: int = 0
    text_retention: float = 0.0
    source_table_count: int = 0
    output_table_count: int = 0
    table_retention: float = 0.0
    source_image_count: int = 0
    output_image_count: int = 0
    image_retention: float = 0.0
    heading_count: int = 0
    list_count: int = 0
    code_block_count: int = 0
    overall_score: float = 0.0
    status: str = "unknown"
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)


def _extract_from_pdf(pdf_path: Path) -> tuple:
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        text_parts, table_count, image_count = [], 0, 0
        for page in doc:
            text_parts.append(page.get_text())
            image_count += len(page.get_images())
            page_text = page.get_text()
            if re.search(r'(\t.*){2,}', page_text) or '|' in page_text:
                table_count += 1
        doc.close()
        return '\n'.join(text_parts), table_count, image_count
    except ImportError:
        try:
            result = subprocess.run(
                ['pdftotext', '-layout', str(pdf_path), '-'],
                capture_output=True, text=True, timeout=60,
            )
            return result.stdout, 0, 0
        except Exception:
            return "", 0, 0


def _extract_from_docx(docx_path: Path) -> tuple:
    try:
        import zipfile
        from xml.etree import ElementTree as ET
        ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        ns_uri = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        with zipfile.ZipFile(docx_path, 'r') as z:
            if 'word/document.xml' not in z.namelist():
                return "", 0, 0
            with z.open('word/document.xml') as f:
                tree = ET.parse(f)
                root = tree.getroot()
                text_parts = []
                for t in root.iter(f'{ns_uri}t'):
                    if t.text:
                        text_parts.append(t.text)
                tables = root.findall('.//w:tbl', ns)
                table_count = len(tables)
            image_count = sum(1 for n in z.namelist() if n.startswith('word/media/'))
            return ' '.join(text_parts), table_count, image_count
    except Exception:
        return "", 0, 0


def _analyze_markdown(md_path: Path) -> dict:
    content = md_path.read_text(encoding='utf-8')
    table_count = 0
    in_table = False
    for line in content.split('\n'):
        if re.match(r'^\s*\|.*\|', line):
            if not in_table:
                table_count += 1
                in_table = True
        else:
            in_table = False
    images = re.findall(r'!\[.*?\]\(.*?\)', content)
    headings = re.findall(r'^#{1,6}\s+.+$', content, re.MULTILINE)
    list_items = re.findall(r'^[\s]*[-*+]\s+', content, re.MULTILINE)
    list_items += re.findall(r'^[\s]*\d+\.\s+', content, re.MULTILINE)
    code_blocks = re.findall(r'```', content)
    clean = content
    clean = re.sub(r'```.*?```', '', clean, flags=re.DOTALL)
    clean = re.sub(r'!\[.*?\]\(.*?\)', '', clean)
    clean = re.sub(r'\[.*?\]\(.*?\)', '', clean)
    clean = re.sub(r'[#*_`|>-]', '', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return {
        'char_count': len(clean),
        'table_count': table_count,
        'image_count': len(images),
        'heading_count': len(headings),
        'list_count': len(list_items),
        'code_block_count': len(code_blocks) // 2,
    }


def validate(source_path: Path, output_path: Path) -> ValidationMetrics:
    m = ValidationMetrics()
    md = _analyze_markdown(output_path)
    m.output_char_count = md['char_count']
    m.output_table_count = md['table_count']
    m.output_image_count = md['image_count']
    m.heading_count = md['heading_count']
    m.list_count = md['list_count']
    m.code_block_count = md['code_block_count']
    ext = source_path.suffix.lower()
    if ext == '.pdf':
        src_text, src_tables, src_images = _extract_from_pdf(source_path)
    elif ext in ('.docx', '.doc'):
        src_text, src_tables, src_images = _extract_from_docx(source_path)
    else:
        src_text, src_tables, src_images = "", 0, 0
        m.warnings.append(f"Source format not supported for validation: {ext}")
    m.source_char_count = len(src_text.replace(' ', '').replace('\n', ''))
    m.source_table_count = src_tables
    m.source_image_count = src_images
    if m.source_char_count > 0:
        m.text_retention = min(m.output_char_count / m.source_char_count, 1.0)
    else:
        m.text_retention = 1.0 if m.output_char_count > 0 else 0.0
    m.table_retention = (
        min(m.output_table_count / m.source_table_count, 1.0)
        if m.source_table_count > 0 else 1.0
    )
    m.image_retention = (
        min(m.output_image_count / m.source_image_count, 1.0)
        if m.source_image_count > 0 else 1.0
    )
    if m.text_retention < 0.85:
        m.errors.append(f"Low text retention: {m.text_retention:.0%}")
    elif m.text_retention < 0.95:
        m.warnings.append(f"Text retention below optimal: {m.text_retention:.0%}")
    if m.source_table_count > 0 and m.table_retention < 0.9:
        m.errors.append(f"Tables missing: {m.table_retention:.0%} retained")
    elif m.source_table_count > 0 and m.table_retention < 1.0:
        m.warnings.append(f"Some tables incomplete: {m.table_retention:.0%}")
    if m.source_image_count > 0 and m.image_retention < 0.8:
        m.errors.append(f"Images missing: {m.image_retention:.0%} retained")
    elif m.source_image_count > 0 and m.image_retention < 1.0:
        m.warnings.append(f"Some images missing: {m.image_retention:.0%}")
    m.overall_score = (
        m.text_retention * 50 + m.table_retention * 25 + m.image_retention * 25
    ) * 100
    if m.errors:
        m.status = "fail"
    elif m.warnings:
        m.status = "warn"
    else:
        m.status = "pass"
    return m


def generate_html_report(metrics, source_path, output_path):
    COLORS = {"pass": "#28a745", "warn": "#ffc107", "fail": "#dc3545"}
    color = COLORS.get(metrics.status, "#6c757d")
    def bar(value, thresholds):
        pct = int(value * 100)
        if value >= thresholds[0]:
            c = "#28a745"
        elif value >= thresholds[1]:
            c = "#ffc107"
        else:
            c = "#dc3545"
        return (
            '<div style="background:#e9ecef;border-radius:4px;overflow:hidden;height:20px">'
            f'<div style="background:{c};width:{pct}%;height:100%"></div>'
            f'</div><span style="font-size:14px;color:#666">{pct}%</span>'
        )
    issues_html = ""
    if metrics.errors or metrics.warnings:
        parts = ['<h2>Issues</h2><div class="issues">']
        for e in metrics.errors:
            parts.append(f'<div class="error">ERROR: {html.escape(e)}</div>')
        for w in metrics.warnings:
            parts.append(f'<div class="warning">WARN: {html.escape(w)}</div>')
        parts.append('</div>')
        issues_html = ''.join(parts)
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>Conversion Quality Report</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 40px; background: #f5f5f5; }}
        .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        h1 {{ color: #333; border-bottom: 2px solid #eee; padding-bottom: 15px; }}
        .status {{ display: inline-block; padding: 8px 16px; border-radius: 4px; color: white; font-weight: bold; }}
        .metric {{ margin: 20px 0; padding: 15px; background: #f8f9fa; border-radius: 4px; }}
        .metric-label {{ font-weight: bold; color: #333; margin-bottom: 8px; }}
        .issues {{ margin-top: 20px; }}
        .error {{ background: #f8d7da; color: #721c24; padding: 10px; margin: 5px 0; border-radius: 4px; }}
        .warning {{ background: #fff3cd; color: #856404; padding: 10px; margin: 5px 0; border-radius: 4px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 15px 0; }}
        th, td {{ padding: 10px; text-align: left; border-bottom: 1px solid #eee; }}
        th {{ background: #f8f9fa; }}
        .score {{ font-size: 48px; font-weight: bold; color: {color}; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Conversion Quality Report</h1>
        <div style="text-align:center;margin:30px 0">
            <div class="score">{metrics.overall_score:.0f}</div>
            <div style="color:#666">Overall Score</div>
            <div class="status" style="background:{color};margin-top:10px">{metrics.status.upper()}</div>
        </div>
        <h2>File Information</h2>
        <table>
            <tr><th>Source</th><td>{html.escape(str(source_path))}</td></tr>
            <tr><th>Output</th><td>{html.escape(str(output_path))}</td></tr>
        </table>
        <h2>Retention Metrics</h2>
        <div class="metric">
            <div class="metric-label">Text Retention (target &gt; 95%)</div>
            {bar(metrics.text_retention, (0.95, 0.85))}
            <div style="font-size:12px;color:#666;margin-top:5px">
                Source: ~{metrics.source_char_count:,} chars | Output: {metrics.output_char_count:,} chars
            </div>
        </div>
        <div class="metric">
            <div class="metric-label">Table Retention (target 100%)</div>
            {bar(metrics.table_retention, (1.0, 0.9))}
            <div style="font-size:12px;color:#666;margin-top:5px">
                Source: {metrics.source_table_count} tables | Output: {metrics.output_table_count} tables
            </div>
        </div>
        <div class="metric">
            <div class="metric-label">Image Retention (target 100%)</div>
            {bar(metrics.image_retention, (1.0, 0.8))}
            <div style="font-size:12px;color:#666;margin-top:5px">
                Source: {metrics.source_image_count} images | Output: {metrics.output_image_count} images
            </div>
        </div>
        <h2>Structure Analysis</h2>
        <table>
            <tr><th>Headings</th><td>{metrics.heading_count}</td></tr>
            <tr><th>List Items</th><td>{metrics.list_count}</td></tr>
            <tr><th>Code Blocks</th><td>{metrics.code_block_count}</td></tr>
        </table>
        {issues_html}
        <div style="margin-top:30px;padding-top:20px;border-top:1px solid #eee;color:#666;font-size:12px">
            wyn-document-reader / validate_output.py
        </div>
    </div>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Validate document-to-markdown conversion quality")
    parser.add_argument("source", type=Path, help="Original document (PDF/DOCX)")
    parser.add_argument("output", type=Path, help="Converted markdown file")
    parser.add_argument("--report", type=Path, help="Generate HTML quality report")
    parser.add_argument("--json", action="store_true", help="Output metrics as JSON")
    args = parser.parse_args()
    if not args.source.exists():
        print(f"[AI_ERROR] Source not found: {args.source}", file=sys.stderr)
        sys.exit(1)
    if not args.output.exists():
        print(f"[AI_ERROR] Output not found: {args.output}", file=sys.stderr)
        sys.exit(1)
    metrics = validate(args.source, args.output)
    if args.json:
        print(json.dumps({
            'text_retention': metrics.text_retention,
            'table_retention': metrics.table_retention,
            'image_retention': metrics.image_retention,
            'overall_score': metrics.overall_score,
            'status': metrics.status,
            'warnings': metrics.warnings,
            'errors': metrics.errors,
        }, indent=2, ensure_ascii=False))
    else:
        emoji = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}.get(metrics.status, "??")
        print(f"\n{emoji} Conversion Quality: {metrics.status.upper()}")
        print(f"   Overall Score: {metrics.overall_score:.0f}/100")
        print(f"\n   Text Retention:  {metrics.text_retention:.1%}")
        print(f"   Table Retention: {metrics.table_retention:.1%}")
        print(f"   Image Retention: {metrics.image_retention:.1%}")
        if metrics.errors:
            print("\n   Errors:")
            for e in metrics.errors:
                print(f"     - {e}")
        if metrics.warnings:
            print("\n   Warnings:")
            for w in metrics.warnings:
                print(f"     - {w}")
    if args.report:
        html_content = generate_html_report(metrics, args.source, args.output)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(html_content, encoding='utf-8')
        print(f"\nHTML report: {args.report}")
        if metrics.status == "fail":
            print("\n[AI_ALERT] Conversion quality is poor. Try --heavy mode or manual review.",
                  file=sys.stderr)
    sys.exit(1 if metrics.status == "fail" else 0)


if __name__ == "__main__":
    main()
