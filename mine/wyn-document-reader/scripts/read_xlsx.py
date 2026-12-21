#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
read_xlsx —— Excel → markdown（合并单元格填充 + 每格坐标标注）

这是我们自己的定制逻辑，不用 markitdown，因为需要：
- 合并单元格向下/向右填充（保证多层表头能对齐）
- 每格带坐标（行号 + 列字母），方便后续引用
"""

from pathlib import Path


def col_letter(idx: int) -> str:
    """1 -> A, 2 -> B, 27 -> AA"""
    s = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def xlsx_list_sheets(path: Path) -> str:
    """只列出 sheet 名称和行列数，不读取数据"""
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    lines = [f"# 来源：{path.name}", ""]
    for ws in wb.worksheets:
        lines.append(f"- {ws.title}（{ws.max_row} 行 × {ws.max_column} 列）")
    return "\n".join(lines)


def xlsx_to_md(path: Path, only_sheet: str = None) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), data_only=True)
    lines = [f"# 来源：{path.name}", ""]

    if only_sheet is not None and only_sheet not in [ws.title for ws in wb.worksheets]:
        raise ValueError(f"工作表「{only_sheet}」不存在，请先用 --list-sheets 核对名称。")
    for ws in wb.worksheets:
        if only_sheet and ws.title != only_sheet:
            continue
        if ws.max_row == 0 or ws.max_column == 0:
            continue

        # 取值矩阵
        grid = [[ws.cell(row=r, column=c).value
                 for c in range(1, ws.max_column + 1)]
                for r in range(1, ws.max_row + 1)]

        # 合并单元格：把左上角的值填充到整个区域
        for mc in ws.merged_cells.ranges:
            val = ws.cell(row=mc.min_row, column=mc.min_col).value
            for r in range(mc.min_row, mc.max_row + 1):
                for c in range(mc.min_col, mc.max_col + 1):
                    grid[r - 1][c - 1] = val

        # 过滤隐藏行，保留原始行号
        total_rows = len(grid)
        rows = [(r + 1, row) for r, row in enumerate(grid)
                if not ws.row_dimensions[r + 1].hidden]
        hidden_count = total_rows - len(rows)

        # 裁掉完全空白的尾部行 / 列
        def row_empty(row):
            return all(v is None or str(v).strip() == "" for v in row)

        while rows and row_empty(rows[-1][1]):
            rows.pop()
        if not rows:
            continue
        ncol = len(grid[0]) if grid else 0
        while ncol > 0 and all(
            (row[ncol - 1] is None or str(row[ncol - 1]).strip() == "")
            for _, row in rows
        ):
            ncol -= 1
        if ncol == 0:
            continue

        hidden_note = f"，{hidden_count} 行已隐藏" if hidden_count else ""
        lines.append(f"## Sheet：{ws.title}（{len(rows)} 行 × {ncol} 列{hidden_note}）")
        lines.append("")
        # 表头：行号占位 + 列字母
        header = ["行\\列"] + [col_letter(c + 1) for c in range(ncol)]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * (ncol + 1)) + " |")
        for ri, row in rows:
            cells = []
            for ci in range(ncol):
                v = row[ci]
                if v is None:
                    cells.append("")
                else:
                    cells.append(str(v).replace("\n", " ").replace("|", "/"))
            lines.append("| " + str(ri) + " | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)
