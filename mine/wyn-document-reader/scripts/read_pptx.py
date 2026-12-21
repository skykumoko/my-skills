#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
read_pptx —— PowerPoint .pptx → 结构化 Markdown（版面感知）

利用 shape 坐标（top/left/width/height）和 run 字号/加粗/占位符类型
还原阅读顺序、区分文字层级、过滤图例噪音。

用法：
    python read_pptx.py <path.pptx>              # 输出全部页面
    python read_pptx.py <path.pptx> --slide N     # 只输出第 N 页
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

# ===================================================================
#  可调参数
# ===================================================================

# 行聚类
ROW_TOLERANCE_EMU = 457200       # 0.5 inch  — 同一行的垂直容差
COLUMN_GAP_EMU = 914400          # 1.0 inch  — 水平间距 ≥ 此值视为分栏

# 字号分档（1 pt = 12 700 EMU）
FONT_TITLE_MIN = 228600          # 18 pt — ≥ 此值为标题级
FONT_BODY_MIN = 127000           # 10 pt — ≥ 此值为正文级
PT_TO_EMU = 12700

# 图例 / 标注过滤
LEGEND_MAX_CHARS = 30            # 文字 ≤ 此长度可能是标注
LEGEND_MARGIN_EMU = 914400       # 1 inch  — 距边缘 ≤ 此值判定为边角区域
LEGEND_CORNER_RATIO = 0.15       # 页面四角各 15 % 范围属于角区

# 标签-内容绑定（把窄标签与其右侧更宽内容并成一个逻辑块）
BIND_GAP_EMU = 914400            # 1.0 inch — 标签与内容水平间距上限
BIND_OVERLAP_EMU = 228600        # 0.25 inch — 允许的轻微重叠
BIND_LABEL_MAX_CHARS = 20        # 标签最大字数（超过视作正文，不当标签）
BIND_WIDTH_RATIO = 1.8           # 内容块须比标签块宽 ≥ 此倍数（滤除散落地图注记）
BIND_MIN_OVERLAP = 0.5           # 标签与内容的垂直重叠须 ≥ 较矮块高度的此比例

# 条带分割（把一页切成全宽顺序带与分栏候选带）
FULLWIDTH_RATIO = 0.55           # 块宽 ≥ 页宽此比例的行视为全宽行

# ===================================================================
#  数据结构
# ===================================================================


@dataclass
class ContentBlock:
    """参与版面布局的一个内容块（文字 / 表格 / 图片 / 图表）。"""
    top: float = 0.0
    left: float = 0.0
    width: float = 0.0
    height: float = 0.0
    block_type: str = "text"       # text | table | image | chart
    classification: str = "body"   # title | body | emphasis | legend
    md: str = ""                   # 该块的 markdown 表达
    # --- 仅 text 类型有效 ---
    paragraphs: list = field(default_factory=list)
    placeholder_type: str | None = None
    dominant_font_pt: float = 12.0
    is_bold: bool = False
    full_text: str = ""


# ===================================================================
#  辅助函数
# ===================================================================


def _get_coord(val: object, default: float = 0.0) -> float:
    """从可能为 None 的 Length 对象中安全提取 EMU 数值。"""
    if val is None:
        return default
    return float(int(val))


def _get_placeholder_name(shape) -> str | None:
    """返回占位符类型名称 TITLE / BODY / SUBTITLE / …，或 None。"""
    try:
        pf = shape.placeholder_format
        return pf.type.name
    except (AttributeError, ValueError):
        return None


def _run_font_size_pt(run) -> float | None:
    """返回值：字号 pt，或 None（继承默认）。"""
    sz = run.font.size
    if sz is None:
        return None
    return float(int(sz)) / PT_TO_EMU


def _analyze_font_stats(paragraphs: list) -> tuple[float, bool]:
    """从 python-pptx text_frame.paragraphs 分析字号和加粗。

    参数：python-pptx 的 Paragraph 对象列表（带有 .runs 属性）。
    返回值：（主要字号 pt, 是否加粗占主导）。
    """
    size_chars: dict[float, int] = {}
    bold_chars = 0
    total_chars = 0
    for para in paragraphs:
        if not hasattr(para, "runs"):
            continue  # dict-like 数据直接跳过
        for run in para.runs:
            t = run.text
            if not t:
                continue
            n = len(t)
            total_chars += n
            sz = _run_font_size_pt(run)
            if sz is not None:
                key = round(sz, 1)
                size_chars[key] = size_chars.get(key, 0) + n
            if run.font.bold:
                bold_chars += n
    if not size_chars:
        return 12.0, False
    dominant_sz = max(size_chars, key=size_chars.get)
    return dominant_sz, (bold_chars / max(total_chars, 1) > 0.5)


def _collect_paragraphs(shape) -> list:
    """从 shape.text_frame 提取结构化段落数据。"""
    paras = []
    for para in shape.text_frame.paragraphs:
        runs_data = []
        for run in para.runs:
            sz = run.font.size
            runs_data.append({
                "text": run.text,
                "font_size_emu": int(sz) if sz is not None else None,
                "bold": run.font.bold,
            })
        paras.append({"text": para.text, "runs": runs_data})
    return paras


# ===================================================================
#  内容提取
# ===================================================================


def _group_child_transform(shape, top: float, left: float,
                           width: float, height: float) -> tuple:
    """计算 GROUP 子形状坐标系 → 幻灯片绝对坐标系的仿射变换。

    OOXML 中 group 子形状的坐标位于 chOff/chExt 定义的子坐标空间，
    须映射到 group 自身的 off/ext 区间：
        abs = group_abs_off + (child - chOff) * (group_abs_ext / chExt)
    返回 (off_x, off_y, sx, sy)；读不到 xfrm 时退化为纯偏移。
    """
    from pptx.oxml.ns import qn
    ch_off_x = ch_off_y = 0.0
    sx = sy = 1.0
    try:
        xfrm = shape._element.find(qn("p:grpSpPr") + "/" + qn("a:xfrm"))
        if xfrm is None:  # 兼容不同命名空间层级
            grp_pr = shape._element.find(qn("p:grpSpPr"))
            xfrm = grp_pr.find(qn("a:xfrm")) if grp_pr is not None else None
        if xfrm is not None:
            ch_off = xfrm.find(qn("a:chOff"))
            ch_ext = xfrm.find(qn("a:chExt"))
            if ch_off is not None:
                ch_off_x = float(ch_off.get("x", 0))
                ch_off_y = float(ch_off.get("y", 0))
            if ch_ext is not None:
                ch_w = float(ch_ext.get("cx", 0))
                ch_h = float(ch_ext.get("cy", 0))
                if ch_w > 0:
                    sx = width / ch_w
                if ch_h > 0:
                    sy = height / ch_h
    except Exception:
        pass
    return (left - ch_off_x * sx, top - ch_off_y * sy, sx, sy)


def _extract_content_blocks(
    shapes, xform: tuple = (0.0, 0.0, 1.0, 1.0)
) -> list[ContentBlock]:
    """从 shapes 中提取所有 ContentBlock（递归展开 GROUP）。

    xform=(off_x, off_y, sx, sy)：父级坐标变换，把当前层的原始坐标
    映射为幻灯片绝对坐标。顶层为恒等变换。
    """
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    off_x, off_y, par_sx, par_sy = xform
    blocks: list[ContentBlock] = []

    for shape in shapes:
        top = off_y + _get_coord(shape.top) * par_sy
        left = off_x + _get_coord(shape.left) * par_sx
        width = _get_coord(shape.width) * par_sx
        height = _get_coord(shape.height) * par_sy

        # --- GROUP：递归展开（子形状坐标经 chOff/chExt 换算）---
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            child_xf = _group_child_transform(shape, top, left, width, height)
            sub = _extract_content_blocks(shape.shapes, child_xf)
            blocks.extend(sub)
            continue

        # --- TABLE ---
        if shape.has_table:
            lines: list[str] = []
            _render_table(shape.table, lines)
            blocks.append(ContentBlock(
                top=top, left=left, width=width, height=height,
                block_type="table",
                md="\n".join(lines),
            ))
            continue

        # --- IMAGE ---
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            blk = ContentBlock(
                top=top, left=left, width=width, height=height,
                block_type="image",
                md=_image_md(shape),
            )
            blocks.append(blk)
            continue

        # --- PLACEHOLDER with embedded image ---
        if shape.shape_type == MSO_SHAPE_TYPE.PLACEHOLDER:
            try:
                if shape.image:
                    blocks.append(ContentBlock(
                        top=top, left=left, width=width, height=height,
                        block_type="image",
                        md=_image_md(shape),
                    ))
                    continue
            except Exception:
                pass

        # --- CHART ---
        if shape.has_chart:
            blocks.append(ContentBlock(
                top=top, left=left, width=width, height=height,
                block_type="chart",
                md=_chart_md(shape),
            ))
            continue

        # --- TEXT ---
        if shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if not text:
                continue
            paras = _collect_paragraphs(shape)
            dom_pt, bold = _analyze_font_stats(shape.text_frame.paragraphs)
            placeholder = _get_placeholder_name(shape)
            blocks.append(ContentBlock(
                top=top, left=left, width=width, height=height,
                block_type="text",
                md=text,
                paragraphs=paras,
                placeholder_type=placeholder,
                dominant_font_pt=dom_pt,
                is_bold=bold,
                full_text=text,
            ))

    return blocks


def _image_md(shape) -> str:
    """从图片 shape 生成 markdown 图片引用。"""
    alt = shape.name or "图片"
    try:
        ct = shape.image.content_type
        ext = ct.split("/")[-1] if ct else "png"
    except Exception:
        ext = "png"
    fname = f"{shape.name}.{ext}" if shape.name else f"图片.{ext}"
    return f"\n![{alt}]({fname})\n"


def _fmt_num(v: object) -> str:
    """数值格式化：整数去小数点，浮点保留至多两位。"""
    if v is None:
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f == int(f):
        return str(int(f))
    return f"{round(f, 2):g}"


def _chart_md(shape) -> str:
    """读取图表对象的 categories / series，渲染为列表或小表。

    饼 / 环图输出"类别：数值（百分比）"；其余图表输出"类别 × 各序列"小表。
    任何结构异常都回退到 `*[图表]*` 占位，绝不抛出。
    """
    try:
        chart = shape.chart

        # 类别：取首个含有效标签的 plot
        categories: list = []
        for plot in chart.plots:
            try:
                cats = [str(c) for c in plot.categories]
            except Exception:
                cats = []
            if cats and any(c and c != "None" for c in cats):
                categories = cats
                break

        # 所有序列（跨 plot 收集，兼容组合图）
        series: list = []
        for plot in chart.plots:
            for s in plot.series:
                try:
                    name = s.name
                except Exception:
                    name = None
                try:
                    vals = list(s.values)
                except Exception:
                    vals = []
                series.append((name or "", vals))

        if not series:
            return "\n*[图表]*\n"

        is_pie = False
        try:
            cname = chart.chart_type.name
            is_pie = "PIE" in cname or "DOUGHNUT" in cname
        except Exception:
            is_pie = False

        lines = ["", "*[图表数据]*", ""]

        # 饼 / 环图：单序列，类别：数值（百分比）
        if is_pie and len(series) == 1 and categories:
            _, vals = series[0]
            total = sum(v for v in vals if isinstance(v, (int, float)))
            for i, cat in enumerate(categories):
                v = vals[i] if i < len(vals) else None
                if v is None:
                    lines.append(f"- {cat}")
                elif total:
                    pct = round(v / total * 100)
                    lines.append(f"- {cat}：{_fmt_num(v)}（{pct}%）")
                else:
                    lines.append(f"- {cat}：{_fmt_num(v)}")
            lines.append("")
            return "\n".join(lines)

        # 其它图表：类别 × 各序列小表
        if categories:
            header = ["类别"] + [(s[0] or f"系列{i + 1}")
                                 for i, s in enumerate(series)]
            lines.append("| " + " | ".join(header) + " |")
            lines.append("| " + " | ".join(["---"] * len(header)) + " |")
            for i, cat in enumerate(categories):
                cells = [cat]
                for _, vals in series:
                    cells.append(_fmt_num(vals[i]) if i < len(vals) else "")
                lines.append("| " + " | ".join(cells) + " |")
            lines.append("")
            return "\n".join(lines)

        # 无类别：逐序列列出
        for name, vals in series:
            lines.append(f"- {name}：" + "、".join(_fmt_num(v) for v in vals))
        lines.append("")
        return "\n".join(lines)
    except Exception:
        return "\n*[图表]*\n"


# ===================================================================
#  分类
# ===================================================================


def _classify_blocks(
    blocks: list[ContentBlock], slide_w: float, slide_h: float
) -> None:
    """对 blocks 中的每个 text block 设 classification（原地修改）。"""
    for blk in blocks:
        if blk.block_type != "text":
            continue

        # ---- 1. 占位符标题 ----
        if blk.placeholder_type in ("TITLE", "CENTER_TITLE", "SUBTITLE"):
            blk.classification = "title"
            continue

        # ---- 2. 大字 → 标题 ----
        if blk.dominant_font_pt >= FONT_TITLE_MIN / PT_TO_EMU:
            blk.classification = "title"
            continue

        # ---- 3. 图例 / 标注 ----
        near_edge = (
            blk.top < LEGEND_MARGIN_EMU
            or blk.left < LEGEND_MARGIN_EMU
            or (slide_w - (blk.left + blk.width)) < LEGEND_MARGIN_EMU
            or (slide_h - (blk.top + blk.height)) < LEGEND_MARGIN_EMU
        )
        in_corner = (
            blk.top < slide_h * LEGEND_CORNER_RATIO
            and blk.left < slide_w * LEGEND_CORNER_RATIO
        ) or (
            blk.top < slide_h * LEGEND_CORNER_RATIO
            and (blk.left + blk.width) > slide_w * (1 - LEGEND_CORNER_RATIO)
        ) or (
            (blk.top + blk.height) > slide_h * (1 - LEGEND_CORNER_RATIO)
            and blk.left < slide_w * LEGEND_CORNER_RATIO
        ) or (
            (blk.top + blk.height) > slide_h * (1 - LEGEND_CORNER_RATIO)
            and (blk.left + blk.width) > slide_w * (1 - LEGEND_CORNER_RATIO)
        )
        if (
            blk.dominant_font_pt < FONT_BODY_MIN / PT_TO_EMU
            and len(blk.full_text) <= LEGEND_MAX_CHARS
            and (near_edge or in_corner)
        ):
            blk.classification = "legend"
            continue

        # ---- 4. 加粗 + 正文级字号 → 强调 ----
        if blk.is_bold and blk.dominant_font_pt >= FONT_BODY_MIN / PT_TO_EMU:
            blk.classification = "emphasis"
            continue

        # ---- 5. 其余 → 正文 ----
        blk.classification = "body"


# ===================================================================
#  版面分析
# ===================================================================


def _make_combined(B: ContentBlock, C: ContentBlock) -> ContentBlock:
    """把标签块 B 与其右侧内容块 C 合成一个逻辑块。

    - 纯数字标签（如 "02"）：合成 "02 <标题>"，沿用内容块的分类（标题保持标题）；
    - 文字标签（如 "核心定位"）：合成 "**核心定位**：<内容>"，降为正文，避免整段被当标题。
    """
    label = B.full_text.strip()
    content = C.full_text.strip()
    if label.isdecimal():
        text = f"{label} {content}"
        cls = C.classification
    else:
        text = f"**{label}**：{content}"
        cls = "body"
    left = min(B.left, C.left)
    top = min(B.top, C.top)
    right = max(B.left + B.width, C.left + C.width)
    bottom = max(B.top + B.height, C.top + C.height)
    return ContentBlock(
        top=top, left=left, width=right - left, height=bottom - top,
        block_type="text",
        classification=cls,
        md=text,
        paragraphs=[{"text": text,
                     "runs": [{"text": text, "font_size_emu": None,
                               "bold": None}]}],
        placeholder_type=None,
        dominant_font_pt=C.dominant_font_pt,
        is_bold=C.is_bold,
        full_text=text,
    )


def _bind_label_content(blocks: list[ContentBlock]) -> list[ContentBlock]:
    """将窄标签块与其右侧同带、更宽、相邻的内容块绑成一个逻辑块。

    解决"标签在左、内容在右"版面被硬分栏打散的问题（病灶 1），
    并顺带把独立编号块并入其右侧标题（病灶 2 的同行场景）。
    只处理 text 块；表格 / 图片 / 图表不参与。
    """
    ordered = sorted((b for b in blocks if b.block_type == "text"),
                     key=lambda b: (b.top, b.left))
    consumed: set[int] = set()
    combined_map: dict[int, ContentBlock] = {}

    for B in ordered:
        if id(B) in consumed:
            continue
        label = B.full_text.strip()
        if not label or len(label) > BIND_LABEL_MAX_CHARS:
            continue
        best = None
        best_gap = None
        for C in ordered:
            if C is B or id(C) in consumed:
                continue
            # 文字标签只绑"正文或成句长文本"——流程图里相邻的标题/
            # 强调节点是并列关系而非"标签→内容"，短的不得吞并
            # （纯数字编号除外）
            if (not label.isdecimal()
                    and C.classification != "body"
                    and len(C.full_text.strip()) <= BIND_LABEL_MAX_CHARS):
                continue
            # 垂直重叠须达到较矮块高度的一半，防止上下相邻的块误绑
            min_h = min(B.height, C.height)
            if min_h > 0:
                overlap = (min(B.top + B.height, C.top + C.height)
                           - max(B.top, C.top))
                if overlap < min_h * BIND_MIN_OVERLAP:
                    continue
            elif abs(C.top - B.top) > ROW_TOLERANCE_EMU:
                continue
            if C.left < B.left:
                continue
            gap = C.left - (B.left + B.width)
            if gap > BIND_GAP_EMU or gap < -BIND_OVERLAP_EMU:
                continue
            if C.width < B.width * BIND_WIDTH_RATIO:   # 内容须明显更宽
                continue
            if best_gap is None or gap < best_gap:
                best, best_gap = C, gap
        if best is None:
            continue
        consumed.add(id(B))
        consumed.add(id(best))
        combined_map[id(B)] = _make_combined(B, best)

    result: list[ContentBlock] = []
    for b in blocks:
        if id(b) in combined_map:
            result.append(combined_map[id(b)])
        elif id(b) in consumed:
            continue                        # 被吞并的内容块
        else:
            result.append(b)
    return result


def _cluster_rows(blocks: list[ContentBlock]) -> list[list[ContentBlock]]:
    """按 top 坐标聚类为阅读行。"""
    if not blocks:
        return []
    sorted_blocks = sorted(blocks, key=lambda b: (b.top, b.left))
    rows: list[list[ContentBlock]] = [[sorted_blocks[0]]]
    ref_top = sorted_blocks[0].top
    for blk in sorted_blocks[1:]:
        if abs(blk.top - ref_top) <= ROW_TOLERANCE_EMU:
            rows[-1].append(blk)
        else:
            rows.append([blk])
            ref_top = blk.top
    for row in rows:
        row.sort(key=lambda b: b.left)
    return rows


def _detect_columns(
    rows: list[list[ContentBlock]], slide_w: float
) -> list[float] | None:
    """检测全局列边界位置（基于 left 坐标聚类而非间隙）。

    收集所有块的 left 值，按相近度聚类。如果第一列外还有 ≥40% 的块
    落在第二列起始位置，判定为分栏。返回边界 X 列表，或 None。
    """
    all_lefts = sorted(set(b.left for row in rows for b in row))
    if len(all_lefts) < 2:
        return None

    # 聚类 left 值（间距 < 10% slide_w 的归为同一列）
    clusters: list[list[float]] = [[all_lefts[0]]]
    for v in all_lefts[1:]:
        if v - clusters[-1][-1] < slide_w * 0.10:
            clusters[-1].append(v)
        else:
            clusters.append([v])

    if len(clusters) < 2:
        return None

    blocks = [b for row in rows for b in row]
    total = len(blocks)
    if total < 4:
        return None

    # 候选边界 = 相邻簇的中点；按块中心统计各列块数
    boundaries = [(clusters[i][-1] + clusters[i + 1][0]) / 2.0
                  for i in range(len(clusters) - 1)]
    edges = [float("-inf")] + boundaries + [float("inf")]
    counts = [0] * (len(edges) - 1)
    for b in blocks:
        for i in range(len(edges) - 1):
            if edges[i] < b.left <= edges[i + 1]:
                counts[i] += 1
                break

    # 块数 < 2 的列并入相邻列（删除对应边界）
    while len(counts) > 1 and min(counts) < 2:
        i = counts.index(min(counts))
        if i == 0:
            counts[1] += counts[0]
            del counts[0], boundaries[0]
        else:
            counts[i - 1] += counts[i]
            del counts[i], boundaries[i - 1]

    if not boundaries:
        return None
    # 恰好两列时沿用旧规则：第二列须有足够块数，防止零星右侧块误判分栏
    if len(counts) == 2 and counts[1] < max(2, total * 0.3):
        return None
    return boundaries


# ===================================================================
#  格式化输出
# ===================================================================


# -------------------------------------------------------------------
#  合并编号块到标题（如 "01" + "控规技术方法" → "01 控规技术方法"）
# -------------------------------------------------------------------

def _is_number_block(blk: ContentBlock) -> bool:
    """判断是否为 1-3 位纯数字的独立块（如 "01"、"02"）。"""
    return (blk.block_type == "text"
            and blk.full_text.strip().isdecimal()
            and len(blk.full_text.strip()) <= 3)


def _merge_number_into_title(num_blk: ContentBlock, title_blk: ContentBlock) -> None:
    """将数字块的内容合并到标题块（原地修改 title_blk）。"""
    number = num_blk.full_text.strip()
    title_blk.full_text = f"{number} {title_blk.full_text.strip()}"
    # 更新段落数据，供 _format_text_block 使用
    if title_blk.paragraphs:
        first_para = title_blk.paragraphs[0]
        if first_para["runs"]:
            first_para["runs"][0]["text"] = f"{number} {first_para['runs'][0]['text']}"
        first_para["text"] = f"{number} {first_para['text']}"


def _merge_number_blocks(rows: list[list[ContentBlock]]) -> list[list[ContentBlock]]:
    """合并行结构中孤立编号块到后续标题块。

    处理两种模式：
    - 同行合并：[01, 控规技术方法] → [01 控规技术方法]
    - 跨行合并：[01] 上一行 + [控规技术方法] 下一行 → 标题行获得 "01"
    """
    result: list[list[ContentBlock]] = []
    i = 0
    while i < len(rows):
        row = rows[i]
        # --- 跨行：单数字块行 + 下一行首块是标题 ---
        if (len(row) == 1
                and _is_number_block(row[0])
                and i + 1 < len(rows)
                and rows[i + 1]
                and rows[i + 1][0].classification == "title"):
            _merge_number_into_title(row[0], rows[i + 1][0])
            i += 1  # 跳过当前行
        # --- 同行合并 ---
        else:
            j = 0
            while j < len(row) - 1:
                if _is_number_block(row[j]) and row[j + 1].classification == "title":
                    _merge_number_into_title(row[j], row[j + 1])
                    del row[j]
                else:
                    j += 1
            result.append(row)
            i += 1
    return result


def _format_text_block(blk: ContentBlock) -> str:
    """单个文本块 → 格式化 markdown 行。"""
    parts: list[str] = []
    for para in blk.paragraphs:
        t = para["text"].strip()
        if t:
            parts.append(t)
    text = "\n".join(parts)
    if not text:
        return ""

    if blk.classification == "title":
        return f"## {text}"
    elif blk.classification == "emphasis":
        return f"**{text}**"
    elif blk.classification == "legend":
        return text  # legend 由外层统一包裹 quote
    else:
        return text


def _format_rows(rows: list[list[ContentBlock]]) -> str:
    """行列表 → 连续 markdown（无分栏时使用）。"""
    rows = _merge_number_blocks(rows)
    out_lines: list[str] = []
    legends: list[str] = []
    for row in rows:
        for blk in row:
            if blk.classification == "legend":
                legends.append(blk.full_text)
            elif blk.block_type == "text":
                t = _format_text_block(blk)
                if t:
                    out_lines.append(t)
            else:
                # table / image / chart
                out_lines.append(blk.md)
    if legends:
        out_lines.append("")
        out_lines.append("> 📌 **图例 / 标注**")
        for leg in legends:
            out_lines.append(f"> - {leg}")
    return "\n".join(out_lines)


def _format_columns(
    rows: list[list[ContentBlock]], boundaries: list[float], slide_w: float
) -> str:
    """分栏 + 每列内再聚类行 → markdown。"""
    edges = [float("-inf")] + boundaries + [float("inf")]
    col_blocks: list[list[ContentBlock]] = [[] for _ in range(len(edges) - 1)]
    legends: list[ContentBlock] = []

    for row in rows:
        for blk in row:
            if blk.classification == "legend":
                legends.append(blk)
                continue
            for i in range(len(edges) - 1):
                if edges[i] < blk.left <= edges[i + 1]:
                    col_blocks[i].append(blk)
                    break

    col_blocks = [c for c in col_blocks if c]
    if len(col_blocks) <= 1:
        return _format_rows(rows)

    out = ["::: columns", ""]
    two_col_labels = ["left", "right"]
    for i, col in enumerate(col_blocks):
        label = (two_col_labels[i] if len(col_blocks) == 2
                 else f"col{i + 1}")
        out.append(f"<!-- {label} -->")
        # 列内再聚类行，保持小节编号先于标题文字
        mini_rows = _cluster_rows(col)
        mini_rows = _merge_number_blocks(mini_rows)
        for mini_row in mini_rows:
            for blk in mini_row:
                if blk.block_type == "text":
                    t = _format_text_block(blk)
                    if t:
                        out.append(t)
                else:
                    out.append(blk.md)
        out.append("")
    out.append(":::")

    if legends:
        out.append("")
        out.append("> 📌 **图例 / 标注**")
        for leg in legends:
            out.append(f"> - {leg.full_text}")

    return "\n".join(out)


def _segment_bands(
    rows: list[list[ContentBlock]], slide_w: float
) -> list[tuple[bool, list[list[ContentBlock]]]]:
    """把行序列切成条带：含全宽块（≥ FULLWIDTH_RATIO 页宽）的行为
    顺序条带，其余连续行为分栏候选条带。返回 [(is_fullwidth, rows)]。

    版面常见"全宽介绍段 + 多列清单区 + 全宽结尾段"混排，全局硬分栏
    会把全宽段落塞进某一栏；按条带分治后各区独立排版。
    """
    bands: list[tuple[bool, list[list[ContentBlock]]]] = []
    for row in rows:
        fw = any(b.width >= slide_w * FULLWIDTH_RATIO for b in row)
        if bands and bands[-1][0] == fw:
            bands[-1][1].append(row)
        else:
            bands.append((fw, [row]))
    return bands


def _format_slide(slide_num: int, blocks: list[ContentBlock],
                  slide_w: float, slide_h: float) -> str:
    """单页幻灯片 → 完整 markdown 段落。"""
    # 1. 分类
    _classify_blocks(blocks, slide_w, slide_h)

    # 2. 分离 legend 与主内容
    main_blocks: list[ContentBlock] = []
    legends: list[ContentBlock] = []
    for blk in blocks:
        if blk.classification == "legend":
            legends.append(blk)
        else:
            main_blocks.append(blk)

    # 2.5 标签-内容绑定（分栏前的全局空间成组，见病灶 1 / 病灶 2）
    main_blocks = _bind_label_content(main_blocks)

    # 3. 行聚类
    rows = _cluster_rows(main_blocks)

    # 4. 条带分割，各条带独立做列检测与排版
    parts: list[str] = []
    for fw, band_rows in _segment_bands(rows, slide_w):
        if fw:
            parts.append(_format_rows(band_rows))
        else:
            boundaries = _detect_columns(band_rows, slide_w)
            if boundaries:
                parts.append(_format_columns(band_rows, boundaries, slide_w))
            else:
                parts.append(_format_rows(band_rows))
    body = "\n".join(p for p in parts if p.strip())

    # 附加游离 legend（不在行内的）
    extra_legends = [l.full_text for l in legends
                     if l.full_text not in body]
    if extra_legends:
        body += "\n\n> 📌 **图例 / 标注**\n"
        for leg in extra_legends:
            body += f"> - {leg}\n"

    # 包上 slide 标记
    if body.strip():
        return f"\n<!-- Slide number: {slide_num} -->\n\n{body.strip()}\n"
    return f"\n<!-- Slide number: {slide_num} -->\n\n*（此页无文字内容）*\n"


# ===================================================================
#  表格渲染（保留自旧版）
# ===================================================================


def _render_table(table, lines: list[str]) -> None:
    """python-pptx 表格 → markdown 表格。"""
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [cell.text.replace("\n", " ").replace("|", "/")
                 for cell in row.cells]
        rows.append(cells)
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    for r in rows:
        while len(r) < ncol:
            r.append("")
    lines.append("| " + " | ".join(rows[0]) + " |")
    lines.append("| " + " | ".join(["---"] * ncol) + " |")
    for r in rows[1:]:
        lines.append("| " + " | ".join(r) + " |")


# ===================================================================
#  主入口
# ===================================================================


def _pptx_to_md_direct(path: Path, only_slide: int | None = None) -> str:
    """python-pptx 直读 → 结构化 markdown。"""
    from pptx import Presentation

    prs = Presentation(str(path))
    slide_w = float(int(prs.slide_width))
    slide_h = float(int(prs.slide_height))
    out_slides: list[str] = []
    total = len(prs.slides)

    for slide_num, slide in enumerate(prs.slides, start=1):
        if only_slide is not None and slide_num != only_slide:
            continue
        blocks = _extract_content_blocks(slide.shapes)
        if not blocks:
            out_slides.append(
                f"\n<!-- Slide number: {slide_num} -->\n\n*（此页无文字内容）*\n"
            )
            continue
        out_slides.append(
            _format_slide(slide_num, blocks, slide_w, slide_h)
        )

    if only_slide is not None and not out_slides:
        return f"[错误] 幻灯片第 {only_slide} 页不存在（共 {total} 页）"

    return f"# 来源：{path.name}\n" + "\n".join(out_slides)


# -------------------------------------------------------------------
# 高质量模式（保持外部签名不变）
# -------------------------------------------------------------------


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
    return s


def _pptx_to_md_heavy(path: Path) -> str:
    t1 = _pptx_to_md_direct(path)
    t2 = _try_pandoc(path)
    if t2 is None:
        return t1
    s1 = _score(t1)
    s2 = _score(t2)
    best = t1 if s1 >= s2 else t2
    return f"# 来源：{path.name}\n\n（高质量模式）\n\n{best}"


# -------------------------------------------------------------------
# 对外接口（兼容 main.py）
# -------------------------------------------------------------------


def pptx_to_md(path: Path, heavy: bool = False,
               only_slide: int | None = None) -> str:
    if only_slide is not None:
        return _pptx_to_md_direct(path, only_slide=only_slide)
    if heavy:
        return _pptx_to_md_heavy(path)
    return _pptx_to_md_direct(path)


# ===================================================================
#  测试入口（直接运行）
# ===================================================================

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)

    path = Path(args[0])
    if not path.exists():
        print(f"[错误] 文件不存在：{path}", file=sys.stderr)
        sys.exit(1)

    slide = None
    if "--slide" in args:
        try:
            idx = args.index("--slide")
            slide = int(args[idx + 1])
        except (IndexError, ValueError):
            print("[错误] --slide 需要页码参数", file=sys.stderr)
            sys.exit(1)

    md = pptx_to_md(path, only_slide=slide)
    print(md)
