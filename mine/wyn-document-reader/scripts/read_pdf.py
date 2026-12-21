#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
read_pdf —— PDF → markdown

快速模式：pymupdf4llm（表格检测强，输出结构好）
高质量模式：pymupdf4llm + markitdown 合并（更稳）
兜底：markitdown（当 pymupdf4llm 不支持时）
"""

from pathlib import Path


def pdf_to_md(path: Path, heavy: bool = False) -> str:
    """主入口：转 PDF 为 markdown。"""
    if heavy:
        return _pdf_to_md_heavy(path)
    return _pdf_to_md_quick(path)


def _pdf_to_md_quick(path: Path) -> str:
    try:
        from pymupdf4llm import to_markdown

        text = to_markdown(str(path), show_progress=False, table_strategy="lines_strict")
        return f"# 来源：{path.name}\n\n{text}"
    except ImportError:
        # 降级到 markitdown
        return _fallback_markitdown(path)


def _pdf_to_md_heavy(path: Path) -> str:
    """用 pymupdf4llm + markitdown 各跑一次，取质量更好的。"""
    t1 = _try_pymupdf4llm(path)
    t2 = _fallback_markitdown(path)

    if t1 is None and t2 is None:
        return f"# 来源：{path.name}\n\n（PDF 转换失败：没有可用的转换工具）"
    if t1 is None:
        return f"# 来源：{path.name}\n\n（快速模式用 markitdown）\n\n{t2}"
    if t2 is None:
        return f"# 来源：{path.name}\n\n{t1}"

    # 都有结果 → 按段择优合并
    merged = _merge_pdf_outputs(t1, t2, path.name)
    return merged


def _try_pymupdf4llm(path: Path) -> str | None:
    try:
        from pymupdf4llm import to_markdown

        return to_markdown(str(path), show_progress=False, table_strategy="lines_strict")
    except Exception:
        return None


def _fallback_markitdown(path: Path) -> str | None:
    try:
        from markitdown import MarkItDown

        result = MarkItDown().convert(str(path))
        return result.text_content
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 简单合并：按段落比较，取质量更好的版本
# --------------------------------------------------------------------------- #
def _score_md(text: str) -> float:
    lines = text.split("\n")
    score = 0.0
    score += min(len(text) / 5000, 3.0)           # 长度
    score += min(text.count("|---|") * 0.5, 2.0)  # 表格
    score += min(text.count("\n# ") * 0.3, 1.0)    # 一级标题
    score += min(text.count("\n## ") * 0.2, 1.0)   # 二级标题
    score += min(sum(1 for l in lines if l.strip().startswith(("- ", "* "))) * 0.05, 0.5)
    # 非空行比例（太稀疏说明丢了内容）
    non_empty = sum(1 for l in lines if l.strip()) / max(len(lines), 1)
    score += min(non_empty * 0.5, 1.0)
    return score


def _merge_pdf_outputs(t1: str, t2: str, fname: str) -> str:
    """按段对比，每段选质量更好的版本。"""
    # 按标题拆块
    def chunk(text: str):
        import re
        chunks = []
        current = []
        for line in text.split("\n"):
            if re.match(r"^#{1,4}\s", line):
                if current:
                    chunks.append("\n".join(current))
                current = [line]
            else:
                current.append(line)
        if current:
            chunks.append("\n".join(current))
        return chunks

    c1, c2 = chunk(t1), chunk(t2)

    # 简单策略：哪个块多/信息多就用哪个的整体框架，但保留主标题
    s1, s2 = _score_md(t1), _score_md(t2)
    best = t1 if s1 >= s2 else t2

    # 但如果某个版本明显少了大量段落，取合并
    if len(c1) > 0 and len(c2) > 0:
        ratio = min(len(c1), len(c2)) / max(len(c1), len(c2))
        if ratio < 0.6:
            # 段落数差太多 → 取多的版本，但把另一个版本的表格补充进去
            main = t1 if len(c1) >= len(c2) else t2
            supplement = t2 if len(c1) >= len(c2) else t1
            return _supplement_tables(main, supplement, fname)

    return f"# 来源：{fname}\n\n（高质量模式：择优合并）\n\n{best}"


def _supplement_tables(main: str, supplement: str, fname: str) -> str:
    """以 main 为主，把 supplement 里出现的表格补进去（如果 main 里没有）。"""
    import re
    # 表格特征：至少 2 行含 | 分隔符的连续行
    def extract_tables(text: str) -> list[str]:
        tables, current = [], []
        in_table = False
        for line in text.split("\n"):
            if "|" in line and re.match(r"^\s*\|.*\|\s*$", line):
                current.append(line)
                in_table = True
            else:
                if in_table and len(current) >= 2:
                    tables.append("\n".join(current))
                current = []
                in_table = False
        if in_table and len(current) >= 2:
            tables.append("\n".join(current))
        return tables

    main_tables = extract_tables(main)
    supp_tables = extract_tables(supplement)

    new_tables = []
    for st in supp_tables:
        # 如果 main 里没有相似表格，追加
        header = st.split("\n")[0] if st else ""
        if header and not any(header in mt for mt in main_tables):
            new_tables.append(st)

    if new_tables:
        extra = "\n\n（以下表格来自补充工具）\n\n" + "\n\n".join(new_tables)
        return f"# 来源：{fname}\n\n（高质量模式：主工具 + 补充表格）\n\n{main}{extra}"
    return f"# 来源：{fname}\n\n（高质量模式）\n\n{main}"
