#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
md_to_docx.py — Markdown → Word（套用模板样式）

用法:
  python md_to_docx.py <文档.md> [模板.docx] [输出.docx]   （或 -o 输出.docx）
      [--mode auto|报批稿|通用] [--tables auto|real|placeholder]
      [--style-map 样式映射.json] [--font-map 字体映射.json]
      [--images 图集目录] [--placeholder 占位图] [--no-fig-asset]
      [--check] [--render] [--render-pages auto|all|1,3,5] [--render-out 目录]

两种模式（--mode auto 时：模板正文里有「标题 1」段落 → 报批稿，否则 → 通用）：
  报批稿：保留模板封面、目录、页眉页脚，只替换第一个「标题 1」起的正文；
          表格默认输出占位表、图注处插占位图；标题剥离【可选】等编辑标注；
          引用块（>）视为编辑备注不输出；不解析列表。
  通用：  清空模板正文后写入；第一个一级标题作为全文题目（「标题」样式），其余标题依次为标题 1–4；表格输出真实内容；支持无序/有序列表（Word 自动编号）、
          引用块、**加粗**、*斜体*、`代码`。不指定模板时使用本技能 assets/通用模板.docx。

字体与样式：模板已定义的格式优先；模板没定义或只引用主题字体/主题色的，按 docx_styles.FONT_MAP
补齐（标题黑体、正文宋体、西文 Times New Roman）；文档东亚语言统一改为中文。

依赖：python-docx（含 lxml）。--render 另需 PyMuPDF 与本机 Microsoft Word。
"""

import re
import sys
import io
import json
import copy
import zipfile
import os
from pathlib import Path
from difflib import SequenceMatcher

sys.path.insert(0, str(Path(__file__).resolve().parent))

import docx_styles as ds  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = SKILL_DIR / "assets" / "通用模板.docx"
FIG_ASSET = SKILL_DIR / "assets" / "图图.jpg"

STYLE_MAP = {
    "title":        "Title",           # 中文名：标题（全文题目）
    "h_chapter":    "heading 1",
    "h_section":    "heading 2",
    "h_subsection": "heading 3",
    "h_item":       "heading 4",
    "body":         "Normal Indent",   # 中文名：正文缩进
    "caption":      "Caption",         # 中文名：题注
    "fig":          "插图",
    "table":        "Table Grid",
    "table_cell":   "表格文字",
    "appendix":     "附表条目",
    "list":         "列表段落",
    "quote":        "引用段落",
}
HEADING_KEYS = ["h_chapter", "h_section", "h_subsection", "h_item"]

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif"}
MATCH_THRESHOLD = 0.8
MODE_ALIASES = {"auto": "auto", "报批稿": "报批稿", "baopi": "报批稿", "report": "报批稿",
                "通用": "通用", "general": "通用"}


# --------------------------------------------------------------------------- #
# Markdown 解析
# --------------------------------------------------------------------------- #
RE_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
RE_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)、])\s+(.*)$")
RE_FIG = re.compile(r"^!\[(.*?)\]\((.*?)\)\s*$")
RE_CAPTION_LOOSE = re.compile(r"^[图表]\s*\d+")
RE_CAPTION_STRICT = re.compile(r"^[图表]\s*\d+(?:[-—.．]\d+)*\s+\S.{0,40}$")


def heading_kind(level):
    return HEADING_KEYS[min(level, 4) - 1]


def normalize_headings(blocks):
    """通用模式：第一个块是一级标题时作为全文题目（Word「标题」样式）；
    其余标题按实际用到的层级从高到低依次对应标题 1、2、3、4，中间不空级。"""
    if blocks and blocks[0]["type"] == "heading" and blocks[0]["level"] == 1:
        blocks[0] = {"type": "title", "text": blocks[0]["text"]}
    levels = sorted({b["level"] for b in blocks if b["type"] == "heading"})
    rank = {lv: i + 1 for i, lv in enumerate(levels)}
    for b in blocks:
        if b["type"] == "heading":
            b["level"] = rank[b["level"]]
    return blocks


def parse_md(text, mode):
    """返回块列表，每块为 dict：type ∈ heading/body/caption/fig/table/appendix/list/quote/code。"""
    blocks = []
    lines = text.splitlines()
    general = mode == "通用"
    caption_re = RE_CAPTION_STRICT if general else RE_CAPTION_LOOSE
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()

        if general and s.startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            blocks.append({"type": "code", "lines": code})
            continue

        m = RE_HEADING.match(line)
        if m:
            blocks.append({"type": "heading", "level": len(m.group(1)), "text": m.group(2).strip()})
            i += 1
            continue

        if s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            blocks.append({"type": "table", "rows": parse_table(rows)})
            continue

        if not s or re.fullmatch(r"[-*_]{3,}", s):
            i += 1
            continue

        if s.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            if general:
                for q in quote:
                    if q.strip():
                        blocks.append({"type": "quote", "text": q.strip()})
            continue

        if general and RE_LIST.match(line):
            items = []
            while i < len(lines):
                lm = RE_LIST.match(lines[i])
                if not lm:
                    break
                indent = len(lm.group(1).expandtabs(4))
                items.append({"level": min(indent // 2, 2),
                              "ordered": lm.group(2)[0].isdigit(),
                              "text": lm.group(3).strip()})
                i += 1
            blocks.append({"type": "list", "items": items})
            continue

        fm = RE_FIG.match(s)
        if fm:
            blocks.append({"type": "fig", "alt": fm.group(1), "src": fm.group(2).strip()})
            i += 1
            continue
        if s.startswith("[附表]"):
            blocks.append({"type": "appendix", "text": s[4:].strip()})
            i += 1
            continue
        if caption_re.match(s):
            blocks.append({"type": "caption", "text": s})
            i += 1
            continue

        blocks.append({"type": "body", "text": s})
        i += 1
    return blocks


def parse_table(lines):
    rows = []
    for line in lines:
        line = line.strip()
        if not line or re.match(r"^\|[\s\-:|]+\|$", line):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)]
        if cells and cells[0] == "":
            cells = cells[1:]
        if cells and cells[-1] == "":
            cells = cells[:-1]
        if cells:
            rows.append([c.replace("\\|", "|") for c in cells])
    return rows


# --------------------------------------------------------------------------- #
# 行内格式
# --------------------------------------------------------------------------- #
RE_INLINE = re.compile(r"(\*\*.+?\*\*|__.+?__|`[^`]+`|(?<![\*\w])\*(?!\s)[^*\n]+?\*(?!\*))")


def add_inline(paragraph, text):
    """把 **加粗**、*斜体*、`代码` 转为对应格式的 run；反斜杠加星号表示字面星号。"""
    esc = "\x00"
    text = text.replace("\\*", esc)
    pos = 0
    for m in RE_INLINE.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos:m.start()].replace(esc, "*"))
        tok = m.group(0)
        if tok.startswith("**") or tok.startswith("__"):
            paragraph.add_run(tok[2:-2].replace(esc, "*")).bold = True
        elif tok.startswith("`"):
            paragraph.add_run(tok[1:-1].replace(esc, "*"))
        else:
            paragraph.add_run(tok[1:-1].replace(esc, "*")).italic = True
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:].replace(esc, "*"))
    return paragraph


# --------------------------------------------------------------------------- #
# 模板操作
# --------------------------------------------------------------------------- #
def find_h1_index(doc):
    """正文里第一个「标题 1」段落的下标（按样式名判断，不依赖 styleId）；没有返回 None。"""
    from docx.oxml.ns import qn
    h1 = ds.find_style(doc, "heading 1")
    if h1 is None:
        return None
    for i, el in enumerate(doc.element.body):
        if el.tag == qn("w:p"):
            pst = el.find(qn("w:pPr") + "/" + qn("w:pStyle"))
            if pst is not None and pst.get(qn("w:val")) == h1.style_id:
                return i
    return None


def clear_body(doc, start):
    """删除 body 中下标 start 起、最后 sectPr 之前的全部元素，返回删除数。"""
    from docx.oxml.ns import qn
    body = doc.element.body
    removed = 0
    for el in list(body)[start:]:
        if el.tag == qn("w:sectPr"):
            continue
        body.remove(el)
        removed += 1
    return removed


def set_update_fields(docx_path):
    """往 word/settings.xml 写 <w:updateFields w:val="true"/>，Word 打开时提示更新目录。"""
    tmp = docx_path + ".tmp"
    with zipfile.ZipFile(docx_path, "r") as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    settings = "word/settings.xml"
    if settings in data:
        xml = data[settings].decode("utf-8")
        if "w:updateFields" not in xml:
            xml = re.sub(r"(<w:settings[^>]*>)", r'\1<w:updateFields w:val="true"/>', xml, count=1)
            data[settings] = xml.encode("utf-8")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names:
            zout.writestr(n, data[n])
    os.replace(tmp, docx_path)


def load_json_map(path, valid_keys, label):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    unknown = [k for k in data if k not in valid_keys]
    if unknown:
        print(f"[警告] {label}中的未知键将被忽略: {', '.join(unknown)}", file=sys.stderr)
    return {k: v for k, v in data.items() if k in valid_keys}


# --------------------------------------------------------------------------- #
# 图集匹配（提供 --images 时按图注模糊匹配真实图片）
# --------------------------------------------------------------------------- #
def _match_score(caption_name, filename):
    if caption_name == filename:
        return 1.0
    shorter, longer = sorted([caption_name, filename], key=len)
    if shorter in longer and len(shorter) / len(longer) >= 0.5:
        return 0.9
    return SequenceMatcher(None, caption_name, filename).ratio()


def build_image_map(captions, image_dir):
    if not image_dir or not image_dir.is_dir():
        return {}
    files = {}
    for f in image_dir.iterdir():
        if f.suffix.lower() in IMAGE_EXTENSIONS:
            files[f.stem] = (re.sub(r"^\d+[\s_]*", "", f.stem), f)
    pairs = []
    for cap in captions:
        m = re.match(r"^图\s*\d+(?:[-—.．]\d+)*\s*(.+)$", cap)
        if not m:
            continue
        for stem, (clean, fpath) in files.items():
            pairs.append((_match_score(m.group(1).strip(), clean), cap, stem, fpath))
    pairs.sort(key=lambda x: -x[0])
    result, used = {}, set()
    for score, cap, stem, fpath in pairs:
        if cap in result or stem in used or score < MATCH_THRESHOLD:
            continue
        result[cap] = fpath
        used.add(stem)
        print(f"  [匹配] {cap} → {fpath.name} ({score:.0%})")
    return result


# --------------------------------------------------------------------------- #
# 构建
# --------------------------------------------------------------------------- #
def column_alignments(rows):
    """表内正文对齐（整列统一）：短内容（≤12 字）居中；较长的纯数字右对齐；其余左对齐。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A
    ncols = max(len(r) for r in rows)
    aligns = []
    for c in range(ncols):
        data = [r[c] for r in rows[1:] if c < len(r) and r[c].strip()]
        if all(len(v) <= 12 for v in data):
            aligns.append(A.CENTER)
        elif all(re.fullmatch(r"[-+]?[\d,]*\.?\d+%?", v.replace(" ", "")) for v in data):
            aligns.append(A.RIGHT)
        else:
            aligns.append(A.LEFT)
    return aligns


def build_docx(blocks, template_path, output_path, mode, tables_mode, style_map, font_map,
               image_dir=None, placeholder_image=None, fig_asset=None, md_dir=None):
    from docx import Document
    from docx.shared import Emu, Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A

    doc = Document(str(template_path))
    h1_index = find_h1_index(doc)
    if mode == "auto":
        mode = "报批稿" if h1_index is not None else "通用"
    if mode == "报批稿" and h1_index is None:
        raise RuntimeError("报批稿模式需要模板正文里有「标题 1」段落作为正文起点；"
                           "该模板没有，请改用 --mode 通用，或在模板正文开头放一个「标题 1」段落。")
    if tables_mode == "auto":
        tables_mode = "placeholder" if mode == "报批稿" else "real"
    print(f"模式：{mode}；表格：{'真实表格' if tables_mode == 'real' else '占位表'}")

    # 文档级字体与语言。模板自己设过字体时，模板已有样式一律不动，补建样式只补版式、字体继承正文样式
    styled = ds.template_has_fonts(doc)
    print("模板字体：" + ("模板已设定字体，已有样式保持不变" if styled else "模板未设定字体，按默认字体补齐"))
    for note in ds.fix_document_defaults(doc):
        print(f"  [字体兜底] {note}")

    # 样式解析与补齐
    resolved = {}
    print("\n样式映射报告:")
    print(f"  {'块类型':<14} {'样式':<18} {'状态':<8} 补齐的格式")
    body_style = ds.find_style(doc, style_map.get("body") or "Normal")
    for key, name in style_map.items():
        if key == "table":
            resolved[key] = ds.find_style(doc, name) if name else None
            print(f"  {key:<14} {name or '—':<18} {'模板已有' if resolved[key] else '不使用':<8}")
            continue
        if name is None:
            resolved[key] = None
            continue
        based_on = body_style.style_id if (styled and body_style is not None and key != "body"
                                           and not key.startswith("h_")) else "Normal"
        style, status = ds.ensure_style(doc, name, based_on=based_on)
        if status == "自动补建":
            cfg = ds.layout_only(font_map.get(key)) if styled else font_map.get(key)
            changed = ds.apply_defaults(doc, style, cfg, force=True)
        elif styled:
            changed = []
        else:
            changed = ds.apply_defaults(doc, style, font_map.get(key))
        resolved[key] = style
        print(f"  {key:<14} {name:<18} {status:<8} {'、'.join(changed) if changed else '—'}")

    # 母版占位表：模板中第一张 2~10 行的表（删除正文前先取）
    master_tbl = None
    for t in doc.tables:
        if 2 <= len(t.rows) <= 10:
            master_tbl = copy.deepcopy(t._tbl)
            break

    placeholder = None
    if placeholder_image and Path(placeholder_image).exists():
        placeholder = Path(placeholder_image)
    elif mode == "报批稿" and fig_asset and Path(fig_asset).exists():
        placeholder = Path(fig_asset)

    start = h1_index if mode == "报批稿" else 0
    removed = clear_body(doc, start)

    sec = doc.sections[-1]
    text_width = Emu(sec.page_width - sec.left_margin - sec.right_margin)

    fig_captions = [b["text"] for b in blocks if b["type"] == "caption" and b["text"].startswith("图")]
    image_map = build_image_map(fig_captions, image_dir) if image_dir else {}
    numbering = None
    stats = {k: 0 for k in ("title", "h1", "h2", "h3", "h4", "body", "list", "quote", "fig_real", "fig_placeholder",
                            "tbl_real", "tbl_placeholder", "caption", "appendix", "code")}

    after_table = False

    def para(text, key, inline=True):
        nonlocal after_table
        p = doc.add_paragraph(style=resolved.get(key) or resolved.get("body"))
        if after_table:
            p.paragraph_format.space_before = Pt(6)  # 表格后的第一段留出间距
            after_table = False
        if inline:
            add_inline(p, text)
        elif text:
            p.add_run(text)
        return p

    def add_picture(path):
        p = doc.add_paragraph(style=resolved.get("fig") or resolved.get("body"))
        p.alignment = A.CENTER
        shape = p.add_run().add_picture(str(path))
        max_w = int(text_width * (0.9 if path == placeholder else 1.0))
        if shape.width > max_w:
            ratio = max_w / shape.width
            shape.width = Emu(max_w)
            shape.height = Emu(int(shape.height * ratio))
        p.paragraph_format.keep_with_next = True
        return p

    def add_real_table(rows):
        ncols = max(len(r) for r in rows)
        rows = [r + [""] * (ncols - len(r)) for r in rows]
        table = doc.add_table(rows=len(rows), cols=ncols)
        if resolved.get("table"):
            table.style = resolved["table"]
        aligns = column_alignments(rows)
        for r_idx, row in enumerate(rows):
            for c_idx, value in enumerate(row):
                cell = table.cell(r_idx, c_idx)
                p = cell.paragraphs[0]
                p.style = resolved.get("table_cell") or resolved.get("body")
                add_inline(p, value)
                if r_idx == 0:
                    p.alignment = A.CENTER
                    for run in p.runs:
                        run.bold = True
                else:
                    p.alignment = aligns[c_idx]
        ds.style_real_table(table, header=len(rows) > 1)
        return table._tbl

    def add_placeholder_table():
        if master_tbl is not None:
            new_tbl = copy.deepcopy(master_tbl)
            doc.element.body.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sectPr") \
                .addprevious(new_tbl)
            return new_tbl
        table = doc.add_table(rows=2, cols=2)
        ds.style_real_table(table)
        return table._tbl

    last_table_el = None
    for idx, b in enumerate(blocks):
        t = b["type"]
        prev = blocks[idx - 1]["type"] if idx > 0 else None
        nxt = blocks[idx + 1]["type"] if idx + 1 < len(blocks) else None

        if t == "title":
            para(b["text"], "title")
            stats["title"] += 1
        elif t == "heading":
            text = b["text"]
            if mode == "报批稿":
                text = re.sub(r"【[^】]*】", "", text).strip() or text
            para(text, heading_kind(b["level"]))
            stats["h" + str(min(b["level"], 4))] += 1
        elif t == "body":
            para(b["text"], "body")
            stats["body"] += 1
        elif t == "appendix":
            para(b["text"], "appendix")
            stats["appendix"] += 1
        elif t == "quote":
            para(b["text"], "quote")
            stats["quote"] += 1
        elif t == "code":
            for ln in b["lines"]:
                para(ln, "quote", inline=False)
            stats["code"] += 1
        elif t == "list":
            if numbering is None:
                numbering = ds.ListNumbering(doc)
            ordered_nums = {}
            for item in b["items"]:
                lvl = item["level"]
                for deeper in [k for k in ordered_nums if k > lvl]:
                    del ordered_nums[deeper]
                if item["ordered"]:
                    num_id = ordered_nums.setdefault(lvl, numbering.new_ordered())
                else:
                    num_id = numbering.bullet
                p = para(item["text"], "list")
                ds.set_numbering(p, num_id, lvl)
                stats["list"] += 1
        elif t == "fig":
            src = Path(b["src"])
            if md_dir and not src.is_absolute():
                src = md_dir / src
            if src.exists() and src.suffix.lower() in IMAGE_EXTENSIONS:
                add_picture(src)
                stats["fig_real"] += 1
            elif placeholder:
                add_picture(placeholder)
                stats["fig_placeholder"] += 1
            else:
                print(f"[警告] 图片不存在，已跳过：{b['src']}", file=sys.stderr)
        elif t == "table":
            if not b["rows"]:
                continue
            if tables_mode == "real":
                last_table_el = add_real_table(b["rows"])
                stats["tbl_real"] += 1
            else:
                last_table_el = add_placeholder_table()
                stats["tbl_placeholder"] += 1
            after_table = nxt != "caption"
        elif t == "caption":
            text = b["text"]
            if text.startswith("图"):
                if prev != "fig":
                    if text in image_map:
                        add_picture(image_map[text])
                        stats["fig_real"] += 1
                    elif placeholder:
                        add_picture(placeholder)
                        stats["fig_placeholder"] += 1
                para(text, "caption")
            else:
                cap = para(text, "caption")
                if prev == "table" and last_table_el is not None:
                    last_table_el.addprevious(cap._p)          # 表题移到表格上方
                    cap.paragraph_format.keep_with_next = True
                    after_table = True
                elif nxt == "table":
                    cap.paragraph_format.keep_with_next = True
                elif mode == "报批稿":
                    last_table_el = add_placeholder_table()   # 只有表题、没有表格：补占位表
                    stats["tbl_placeholder"] += 1
            stats["caption"] += 1

    doc.save(str(output_path))
    if mode == "报批稿":
        set_update_fields(str(output_path))
        print(f"\n封面/目录保留前 {start} 个元素，删除旧正文 {removed} 个")
    print(f"全文标题={stats['title']}；标题 H1={stats['h1']} H2={stats['h2']} H3={stats['h3']} H4={stats['h4']}；正文={stats['body']}；"
          f"列表项={stats['list']}；引用={stats['quote']}；图片={stats['fig_real']}；占位图={stats['fig_placeholder']}；"
          f"表格={stats['tbl_real']}；占位表={stats['tbl_placeholder']}；题注={stats['caption']}；附表条目={stats['appendix']}")
    print(f"已生成: {output_path}")
    return mode, stats


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Markdown → Word（套用模板样式）")
    parser.add_argument("md", help="Markdown 文件")
    parser.add_argument("template", nargs="?", help="Word 模板（不填则用技能内置 assets/通用模板.docx）")
    parser.add_argument("output", nargs="?", help="输出文件（默认与 md 同名 .docx）")
    parser.add_argument("-o", "--out", dest="out", help="输出文件（与第三个位置参数等价）")
    parser.add_argument("--mode", default="auto", help="auto（默认）/ 报批稿 / 通用")
    parser.add_argument("--tables", default="auto", choices=["auto", "real", "placeholder"],
                        help="表格输出方式（默认：报批稿=占位表，通用=真实表格）")
    parser.add_argument("--style-map", help="样式映射 JSON（覆盖块类型对应的样式名）")
    parser.add_argument("--font-map", help="字体映射 JSON（覆盖块类型的默认字体、字号、间距等）")
    parser.add_argument("--images", help="图集目录，按文件名匹配图注插入真实图片")
    parser.add_argument("--placeholder", help="占位图路径（报批稿默认用技能 assets/图图.jpg）")
    parser.add_argument("--no-fig-asset", action="store_true", help="报批稿模式不插内置占位图")
    parser.add_argument("--no-title", action="store_true",
                        help="通用模式下不把第一个一级标题作为全文题目（默认作为题目，用 Word「标题」样式）")
    parser.add_argument("--check", action="store_true", help="生成后运行结构检查（check_docx.py）")
    parser.add_argument("--render", action="store_true", help="生成后用 Word 转 PDF 并抽查页面截图（需 --check 或单独运行）")
    parser.add_argument("--render-pages", default="auto", help="抽查页：auto（默认，最多 6 页）/ all / 1,3,5")
    parser.add_argument("--render-out", help="抽查截图输出目录（默认系统临时目录）")
    args = parser.parse_args()

    mode = MODE_ALIASES.get(args.mode)
    if mode is None:
        print(f"[错误] 未知模式：{args.mode}（可用 auto / 报批稿 / 通用）", file=sys.stderr)
        sys.exit(1)

    md_path = Path(args.md)
    if not md_path.exists():
        print(f"[错误] 文件不存在: {md_path}", file=sys.stderr)
        sys.exit(1)
    template_arg, output_arg = args.template, args.out or args.output
    if template_arg and not Path(template_arg).exists() and not output_arg and template_arg.lower().endswith(".docx"):
        template_arg, output_arg = None, template_arg   # 只给了一个不存在的 .docx：视为输出文件，模板用内置
    template_path = Path(template_arg) if template_arg else DEFAULT_TEMPLATE
    if not template_path.exists():
        print(f"[错误] 模板不存在: {template_path}", file=sys.stderr)
        sys.exit(1)
    output_path = Path(output_arg) if output_arg else md_path.with_suffix(".docx")

    if output_path.suffix.lower() != ".docx":
        parser.error("输出文件后缀必须为 .docx")
    for source in (md_path, template_path):
        if output_path.resolve() == source.resolve() or (output_path.exists() and output_path.samefile(source)):
            parser.error("输出路径与输入或模板相同，请用 -o 指定不同的文件名")

    style_map = dict(STYLE_MAP)
    if args.style_map:
        style_map.update(load_json_map(args.style_map, STYLE_MAP.keys(), "样式映射"))
    font_map = copy.deepcopy(ds.FONT_MAP)
    if args.font_map:
        for key, cfg in load_json_map(args.font_map, ds.FONT_MAP.keys(), "字体映射").items():
            font_map[key].update(cfg)

    image_dir = None
    if args.images:
        image_dir = Path(args.images)
        if not image_dir.is_dir():
            print(f"[错误] 图集目录不存在: {image_dir}", file=sys.stderr)
            sys.exit(1)

    # 模式需要先读模板才能判断，解析 Markdown 时按「报批稿/通用」规则；auto 先预判
    probe_mode = mode
    if mode == "auto":
        from docx import Document
        probe_mode = "报批稿" if find_h1_index(Document(str(template_path))) is not None else "通用"
    blocks = parse_md(md_path.read_text(encoding="utf-8"), probe_mode)
    if probe_mode == "通用" and not args.no_title:
        normalize_headings(blocks)
    counts = {}
    for b in blocks:
        counts[b["type"]] = counts.get(b["type"], 0) + 1
    print(f"解析完成: {len(blocks)} 个块（" + "，".join(f"{k} {v}" for k, v in sorted(counts.items())) + "）")

    build_docx(blocks, template_path, output_path, probe_mode, args.tables, style_map, font_map,
               image_dir=image_dir, placeholder_image=args.placeholder,
               fig_asset=None if args.no_fig_asset else FIG_ASSET, md_dir=md_path.parent)

    if args.check or args.render:
        import check_docx
        ok = check_docx.check(output_path, expected=counts)
        if args.render:
            check_docx.render(output_path, args.render_pages, args.render_out)
        sys.exit(0 if ok else 3)


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")
    main()
