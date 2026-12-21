#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
read_docx —— Word .docx → markdown

使用 python-docx 直接读取，保留多级标题层级。
快速模式：python-docx 直读
高质量模式：python-docx + pandoc（如有），择优合并
"""

from pathlib import Path
import re


# ---------------------------------------------------------------------------
# 标题样式 → markdown 级别映射
# ---------------------------------------------------------------------------
# Word 内置样式名称的各种写法（中英文）→ 标题级别（1-6）
# 优先精确匹配，其次正则模糊匹配
_HEADING_STYLE_PATTERNS = [
    # 内建英文 Heading N
    (re.compile(r"^Heading (\d)$", re.I), lambda m: int(m.group(1))),
    (re.compile(r"^heading (\d)$", re.I), lambda m: int(m.group(1))),
    # 内建中文 标题 N
    (re.compile(r"^标题 (\d)$"), lambda m: int(m.group(1))),
    (re.compile(r"^\d+\.\s*标题 (\d)$"), lambda m: int(m.group(1))),
    # 自定义中文标题样式：A标题N-xxx / 标题N_xxx / xxx标题N 等
    (re.compile(r"标题\s*(\d)"), lambda m: int(m.group(1))),
    # 英文/法文
    (re.compile(r"^Titre (\d)$", re.I), lambda m: int(m.group(1))),
    # 中文数字章节（第一章/第一节 → h1/h2，仅当 style name 不含标题编号时兜底）
    (re.compile(r"^第[一二三四五六七八九十百]+章"), lambda m: 1),
    (re.compile(r"^第[一二三四五六七八九十百]+节"), lambda m: 2),
]

# 明确排除的样式 — toc / 批注 / 页眉页脚等
_SKIP_STYLE_PATTERNS = [
    re.compile(r"toc", re.I),
    re.compile(r"annotation", re.I),
    re.compile(r"header|footer", re.I),
    re.compile(r"footnote|endnote", re.I),
    re.compile(r"comment", re.I),
    re.compile(r"批注", re.I),
    re.compile(r"页眉|页脚", re.I),
    re.compile(r"目录", re.I),
]

# Word 内置标题样式名（精确匹配）
_HEADING_STYLE_EXACT = {
    "Title": 0, "Subtitle": 0,          # 0 表示不作为 # 标题，直接输出
    "Heading 1": 1, "heading 1": 1,
    "Heading 2": 2, "heading 2": 2,
    "Heading 3": 3, "heading 3": 3,
    "Heading 4": 4, "heading 4": 4,
    "Heading 5": 5, "heading 5": 5,
    "Heading 6": 6, "heading 6": 6,
    "标题 1": 1, "标题 2": 2, "标题 3": 3,
    "标题 4": 4, "标题 5": 5, "标题 6": 6,
    "1. 标题 1": 1, "1. 标题 2": 2, "1. 标题 3": 3,
    "Titre 1": 1, "Titre 2": 2, "Titre 3": 3,
}

# 内容兜底标题检测（样式缺失时根据文本模式判断）
# (正则, 级别)
_CONTENT_HEADING_PATTERNS = [
    (re.compile(r"^第[一二三四五六七八九十百]+章"), 1),            # 第一章xxx
    (re.compile(r"^第[一二三四五六七八九十百]+节"), 2),            # 第一节xxx
    (re.compile(r"^\d+\.\d+\.\d+"), 3),                           # 1.1.1xxx
    (re.compile(r"^\d+\.\d+"), 2),                                 # 1.1xxx
    (re.compile(r"^[一二三四五六七八九十]+[、，]"), 2),             # 一、xxx
    (re.compile(r"^（[一二三四五六七八九十]+）"), 3),               # （一）xxx
]


def _get_heading_level(paragraph):
    """返回段落的标题级别（1-6），None 表示非标题段落。"""
    style_name = (paragraph.style.name or "").strip() if paragraph.style else ""

    # 0) 排除目录、批注等非正文样式
    for pat in _SKIP_STYLE_PATTERNS:
        if pat.search(style_name):
            return None

    # 1) 精确匹配内置样式名
    if style_name in _HEADING_STYLE_EXACT:
        lv = _HEADING_STYLE_EXACT[style_name]
        return lv if lv >= 1 else None  # Title/Subtitle 不作为标题

    # 2) 正则模糊匹配
    for pat, extract in _HEADING_STYLE_PATTERNS:
        m = pat.search(style_name)
        if m:
            lv = extract(m)
            if 1 <= lv <= 6:
                return lv
            return None

    # 3) 利用 paragraph_format.outline_level（0=正文, 1-9=大纲级别）
    try:
        pf = paragraph.paragraph_format
        if pf and pf.outline_level is not None:
            ol = pf.outline_level
            if 1 <= ol <= 6:
                return ol
    except Exception:
        pass

    # 4) 内容兜底：样式缺失时根据文本模式判断
    text = paragraph.text.strip()
    if not text:
        return None
    # 只检测较短的行（标题通常 < 60 字符），避免误判长正文
    if len(text) > 60:
        return None
    # 检查是否有粗体 run
    has_bold = any(run.bold for run in paragraph.runs if run.bold)
    for pat, level in _CONTENT_HEADING_PATTERNS:
        if pat.match(text):
            # "第X章" 模式即使没有粗体/样式也判定为 h1（高置信度）
            if level == 1:
                return level
            # 样式为 Normal/Body Text → 文档未使用标题样式，放宽粗体要求
            if style_name in ("Normal", "Body Text", "Body Text Indent 2"):
                return level
            # 其他情况：需要粗体来区分标题和正文
            if has_bold:
                return level
    return None


# ---------------------------------------------------------------------------
# 内联格式处理
# ---------------------------------------------------------------------------
def _format_runs(paragraph) -> str:
    """提取段落文本，保留粗体/斜体标记。"""
    parts = []
    for run in paragraph.runs:
        text = run.text
        if not text:
            continue
        # 粗体 + 斜体
        if run.bold and run.italic:
            text = f"***{text}***"
        elif run.bold:
            text = f"**{text}**"
        elif run.italic:
            text = f"*{text}*"
        parts.append(text)

    # 兜底：如果 runs 为空或没有内容，用段落全文
    if not parts:
        return paragraph.text.strip()

    return "".join(parts)


# ---------------------------------------------------------------------------
# Markdown 列表前缀检测
# ---------------------------------------------------------------------------
_LIST_PATTERN = re.compile(r"^(\s*)([-\*+]|\d+[.)])\s+")


def _is_list_item(text: str) -> bool:
    return bool(_LIST_PATTERN.match(text))


# ---------------------------------------------------------------------------
# 主转换函数
# ---------------------------------------------------------------------------
def _docx_to_md_direct(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    lines = []

    # 段落列表（包含表格占位符）
    body_items = _iter_body_items(doc)

    for item in body_items:
        if item["type"] == "paragraph":
            para = item["para"]
            text = _format_runs(para).strip()
            if not text:
                # 空行
                lines.append("")
                continue

            level = _get_heading_level(para)
            if level is not None and 1 <= level <= 6:
                prefix = "#" * level
                lines.append(f"\n{prefix} {text}\n")
            else:
                lines.append(text)

        elif item["type"] == "table":
            table = item["table"]
            lines.append("")
            _render_docx_table(table, lines)

    return f"# 来源：{path.name}\n\n" + "\n".join(lines)


def _iter_body_items(doc):
    """按文档顺序迭代段落和表格。"""
    body = doc.element.body
    items = []
    para_index = 0
    table_index = 0

    for child in body:
        tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if tag == "p":
            if para_index < len(doc.paragraphs):
                items.append({"type": "paragraph", "para": doc.paragraphs[para_index]})
                para_index += 1
        elif tag == "tbl":
            if table_index < len(doc.tables):
                items.append({"type": "table", "table": doc.tables[table_index]})
                table_index += 1

    return items


def _render_docx_table(table, lines):
    """python-docx 表格 → markdown（处理合并单元格）。"""
    ncol = max(len(row.cells) for row in table.rows)

    grid = []
    for row in table.rows:
        r = []
        for cell in row.cells:
            text = cell.text.replace("\n", " ").replace("|", "/").strip()
            r.append(text)
        while len(r) < ncol:
            r.append("")
        grid.append(r)

    if not grid:
        return

    # 输出
    header = grid[0]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * ncol) + " |")
    for row in grid[1:]:
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")


# ---------------------------------------------------------------------------
# 高质量模式（与 pandoc 择优）
# ---------------------------------------------------------------------------
def _docx_to_md_heavy(path: Path) -> str:
    t1 = _docx_to_md_direct(path)
    t2 = _try_pandoc(path)
    if t2 is None:
        return t1
    s1 = _score(t1)
    s2 = _score(t2)
    best = t1 if s1 >= s2 else t2
    return f"# 来源：{path.name}\n\n（高质量模式）\n\n{best}"


def _try_pandoc(path: Path) -> str | None:
    import shutil
    import subprocess

    if not shutil.which("pandoc"):
        return None
    try:
        r = subprocess.run(
            ["pandoc", str(path), "-t", "markdown", "--wrap=none"],
            capture_output=True, text=True, timeout=60,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout
    except Exception:
        pass
    return None


def _score(text: str) -> float:
    s = 0.0
    s += min(len(text) / 5000, 3.0)
    s += min(text.count("|---|") * 0.5, 2.0)
    s += min(text.count("\n# ") * 0.3, 1.0)
    s += min(text.count("\n## ") * 0.2, 1.0)
    return s


# ---------------------------------------------------------------------------
# 对外接口（兼容 main.py）
# ---------------------------------------------------------------------------
def docx_to_md(path: Path, heavy: bool = False) -> str:
    if heavy:
        return _docx_to_md_heavy(path)
    return _docx_to_md_direct(path)
