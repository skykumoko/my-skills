#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
check_docx.py — 检查生成的 Word：结构检查（全文）+ 页面抽查渲染（可选）。

用法:
  python check_docx.py <文档.docx> [--render] [--render-pages auto|all|1,3,5] [--render-out 目录]

结构检查（读 docx 内部设置，几十页也只需几秒）：
  [!!] 必须处理：中文字体未指定或解析为日文字体、东亚语言非中文、残留 Markdown 符号、
       表格文字带首行缩进、编号与手写序号重复
  [!]  需要留意：标题为主题色/非黑色、占位图/占位表数量
  [i]  统计：各级标题、正文段落、列表项、表格、图片数量
退出码：没有 [!!] 为 0，否则为 1。

抽查渲染（--render）：后台调用本机 Word 把文档转成 PDF，再把抽中的页转成 PNG，
供有看图能力的模型查看。auto 抽查首页、正文首页、首张表格页、首张图片页、中间页、末页（最多 6 页）。
需要 PyMuPDF 与 Microsoft Word；运行时后台短暂启动 Word，不影响已打开的文档。
"""

import re
import sys
import io
import hashlib
import subprocess
import tempfile
import zipfile
from pathlib import Path

if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

from docx import Document
from docx.oxml.ns import qn

SKILL_DIR = Path(__file__).resolve().parent.parent
FIG_ASSET = SKILL_DIR / "assets" / "图图.jpg"
JAPANESE_FONTS = {"ＭＳ 明朝", "ＭＳ ゴシック", "MS Mincho", "MS Gothic", "游明朝", "游ゴシック",
                  "Yu Mincho", "Yu Gothic", "メイリオ", "Meiryo"}
SCRIPT_BY_LANG = {"ja-JP": "Jpan", "zh-CN": "Hans", "zh-TW": "Hant", "ko-KR": "Hang"}
RE_MD_LEFTOVER = re.compile(r"\*\*|__|`|^#{1,6}\s|^\s*[-*+]\s|^\s*\|.*\|\s*$|^>\s?")
RE_MANUAL_NUMBER = re.compile(r"^\s*(\d+[.、)）]|[（(]\d+[)）]|[-•·▪◦]\s)")


# --------------------------------------------------------------------------- #
# 字体解析
# --------------------------------------------------------------------------- #
class FontResolver:
    def __init__(self, doc, path):
        self.doc = doc
        self.styles = {el.get(qn("w:styleId")): el for el in doc.styles.element.findall(qn("w:style"))}
        tfl = doc.settings.element.find(qn("w:themeFontLang"))
        self.ea_lang = tfl.get(qn("w:eastAsia")) if tfl is not None else None
        self.theme = self._read_theme(path)
        dd = doc.styles.element.find(qn("w:docDefaults"))
        self.default_rfonts = dd.find(".//" + qn("w:rFonts")) if dd is not None else None

    def _read_theme(self, path):
        fonts = {"major": {}, "minor": {}}
        with zipfile.ZipFile(path) as z:
            name = next((n for n in z.namelist() if n.startswith("word/theme/") and n.endswith(".xml")), None)
            if not name:
                return fonts
            xml = z.read(name).decode("utf-8")
        for kind in ("major", "minor"):
            m = re.search(r"<a:%sFont>(.*?)</a:%sFont>" % (kind, kind), xml, re.S)
            if not m:
                continue
            ea = re.search(r'<a:ea typeface="([^"]*)"', m.group(1))
            fonts[kind]["ea"] = ea.group(1) if ea else ""
            for script, face in re.findall(r'<a:font script="([^"]+)" typeface="([^"]*)"', m.group(1)):
                fonts[kind][script] = face
        return fonts

    def _from_rfonts(self, rfonts):
        if rfonts is None:
            return None
        if rfonts.get(qn("w:eastAsia")):
            return rfonts.get(qn("w:eastAsia"))
        theme = rfonts.get(qn("w:eastAsiaTheme"))
        if theme:
            kind = "major" if theme.startswith("major") else "minor"
            face = self.theme[kind].get("ea") or self.theme[kind].get(SCRIPT_BY_LANG.get(self.ea_lang, ""), "")
            return face or ""
        return None

    def style_chain(self, style_id):
        chain, seen = [], set()
        while style_id and style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            el = self.styles[style_id]
            chain.append(el)
            b = el.find(qn("w:basedOn"))
            style_id = b.get(qn("w:val")) if b is not None else None
        return chain

    def east_asia(self, paragraph):
        for run in paragraph.runs:
            f = self._from_rfonts(run._r.find(qn("w:rPr") + "/" + qn("w:rFonts")))
            if f is not None:
                return f
        style_id = paragraph.style.style_id if paragraph.style is not None else None
        for el in self.style_chain(style_id):
            f = self._from_rfonts(el.find(qn("w:rPr") + "/" + qn("w:rFonts")))
            if f is not None:
                return f
        f = self._from_rfonts(self.default_rfonts)
        return f if f is not None else ""

    def first_line_indent(self, paragraph):
        ind = paragraph._p.find(qn("w:pPr") + "/" + qn("w:ind"))
        chain = [ind] if ind is not None else []
        style_id = paragraph.style.style_id if paragraph.style is not None else None
        chain += [el.find(qn("w:pPr") + "/" + qn("w:ind")) for el in self.style_chain(style_id)]
        for node in chain:
            if node is None:
                continue
            for a in ("w:firstLineChars", "w:firstLine"):
                v = node.get(qn(a))
                if v is not None:
                    return int(v) != 0
        return False

    def heading_color(self, paragraph):
        style_id = paragraph.style.style_id if paragraph.style is not None else None
        for el in self.style_chain(style_id):
            c = el.find(qn("w:rPr") + "/" + qn("w:color"))
            if c is not None:
                if c.get(qn("w:themeColor")):
                    return "主题色 " + c.get(qn("w:themeColor"))
                return c.get(qn("w:val"))
        return None


# --------------------------------------------------------------------------- #
# 结构检查
# --------------------------------------------------------------------------- #
def _body_paragraphs(doc):
    """正文段落（不含表格内）与表格内段落分别返回。"""
    body = list(doc.paragraphs)
    cells = []
    for table in doc.tables:
        for row in table.rows:
            seen = set()
            for cell in row.cells:
                if id(cell._tc) in seen:
                    continue
                seen.add(id(cell._tc))
                cells.extend(cell.paragraphs)
    return body, cells


def check(path, expected=None):
    path = Path(path)
    doc = Document(str(path))
    fr = FontResolver(doc, path)
    errors, warns, infos = [], [], []

    if fr.ea_lang and fr.ea_lang != "zh-CN":
        errors.append(f"文档东亚语言为 {fr.ea_lang}，中文可能显示为外文字体")

    body, cells = _body_paragraphs(doc)
    bad_font, leftovers, double_num = {}, [], []
    stats = {"全文标题": 0, "标题1": 0, "标题2": 0, "标题3": 0, "标题4": 0, "正文段落": 0, "列表项": 0}
    heading_colors = {}

    for p in body + cells:
        if not p.text.strip():
            continue
        font = fr.east_asia(p)
        if not font or font in JAPANESE_FONTS:
            key = f"{p.style.name if p.style else '?'} → {font or '未指定'}"
            bad_font.setdefault(key, p.text.strip()[:30])

    for p in body:
        text = p.text
        if not text.strip():
            continue
        name = (p.style.name or "").lower() if p.style is not None else ""
        m = re.fullmatch(r"heading (\d)", name)
        if name == "title":
            stats["全文标题"] += 1
            color = fr.heading_color(p)
            if color and (color.startswith("主题色") or color.upper() not in ("000000", "AUTO")):
                heading_colors.setdefault(p.style.name, color)
        elif m:
            lvl = int(m.group(1))
            if lvl <= 4:
                stats[f"标题{lvl}"] += 1
            color = fr.heading_color(p)
            if color and (color.startswith("主题色") or color.upper() not in ("000000", "AUTO")):
                heading_colors.setdefault(p.style.name, color)
        elif p._p.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None:
            stats["列表项"] += 1
            if RE_MANUAL_NUMBER.match(text):
                double_num.append(text.strip()[:30])
        else:
            stats["正文段落"] += 1
        if RE_MD_LEFTOVER.search(text):
            leftovers.append(text.strip()[:40])

    indented_cells = sum(1 for p in cells if p.text.strip() and fr.first_line_indent(p))

    for key, sample in bad_font.items():
        errors.append(f"中文字体异常：样式 {key}（例：「{sample}」）")
    if leftovers:
        errors.append(f"残留 Markdown 符号 {len(leftovers)} 处（例：「{leftovers[0]}」）")
    if indented_cells:
        errors.append(f"表格文字带首行缩进 {indented_cells} 处（会导致居中失效）")
    if double_num:
        errors.append(f"自动编号与手写序号重复 {len(double_num)} 处（例：「{double_num[0]}」）")
    for style_name, color in heading_colors.items():
        warns.append(f"标题颜色不是黑色：{style_name} = {color}")

    images = doc.element.body.findall(".//" + qn("w:drawing"))
    placeholder_count = 0
    if FIG_ASSET.exists():
        asset_hash = hashlib.sha1(FIG_ASSET.read_bytes()).hexdigest()
        rel_ids = [b.get(qn("r:embed")) for b in doc.element.body.iter(
            "{http://schemas.openxmlformats.org/drawingml/2006/main}blip")]
        for rid in rel_ids:
            part = doc.part.related_parts.get(rid)
            if part is not None and hashlib.sha1(part.blob).hexdigest() == asset_hash:
                placeholder_count += 1
    if placeholder_count:
        warns.append(f"占位图 {placeholder_count} 张，需在 Word 中替换为真实图片")

    stats["表格"] = len(doc.tables)
    stats["图片"] = len(images)
    infos.append("，".join(f"{k} {v}" for k, v in stats.items()))
    if expected:
        exp_headings = expected.get("heading", 0) + expected.get("title", 0)
        got_headings = stats["全文标题"] + sum(stats[f"标题{i}"] for i in range(1, 5))
        if got_headings < exp_headings:
            errors.append(f"标题数量少于 Markdown：Markdown {exp_headings} 个，Word {got_headings} 个")
        if expected.get("table", 0) > stats["表格"]:
            errors.append(f"表格数量少于 Markdown：Markdown {expected['table']} 张，Word {stats['表格']} 张")

    print(f"\n===== 结构检查：{path.name} =====")
    for e in errors:
        print(f"  [!!] {e}")
    for w in warns:
        print(f"  [!]  {w}")
    for i in infos:
        print(f"  [i]  {i}")
    if not errors:
        print("  [OK] 未发现必须处理的问题")
    return not errors


# --------------------------------------------------------------------------- #
# 抽查渲染
# --------------------------------------------------------------------------- #
_PS_EXPORT = r"""
param([string]$InPath, [string]$OutPath)
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($InPath, $false, $true, $false)
    foreach ($toc in $doc.TablesOfContents) { $toc.Update() }  # 只刷新内存中的目录，不保存原文件
    $doc.ExportAsFixedFormat($OutPath, 17)
    $doc.Close(0)
} finally {
    if ($word.Documents.Count -eq 0) { $word.Quit() }
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($word) | Out-Null
}
"""


def export_pdf(docx_path, pdf_path):
    script = Path(tempfile.gettempdir()) / "doc_export_word2pdf.ps1"
    script.write_text(_PS_EXPORT, encoding="utf-8-sig")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         str(Path(docx_path).resolve()), str(Path(pdf_path).resolve())],
        capture_output=True, text=True, timeout=300)
    if result.returncode != 0 or not Path(pdf_path).exists():
        raise RuntimeError("Word 转 PDF 失败：" + (result.stderr or result.stdout).strip()[:300])


def pick_pages(pdf, docx_path, spec):
    n = pdf.page_count
    if spec == "all":
        return [(i, "") for i in range(1, n + 1)]
    if spec != "auto":
        pages = sorted({int(x) for x in re.split(r"[,，\s]+", spec) if x.strip().isdigit()})
        return [(p, "指定") for p in pages if 1 <= p <= n]

    picks = {1: "首页"}
    doc = Document(str(docx_path))
    first_h1 = next((p.text.strip() for p in doc.paragraphs
                     if p.style is not None and (p.style.name or "").lower() == "heading 1" and p.text.strip()), None)
    labels = [("正文首页", lambda pg: first_h1 and first_h1[:15] in pg.get_text()),
              ("首张表格页", lambda pg: bool(pg.find_tables().tables)),
              ("首张图片页", lambda pg: pg.number > 0 and bool(pg.get_images()))]
    for label, test in labels:
        for i in range(n):
            try:
                if test(pdf[i]):
                    picks.setdefault(i + 1, label)
                    break
            except Exception:
                break
    picks.setdefault(n // 2 + 1, "中间页")
    picks.setdefault(n, "末页")
    return sorted(picks.items())[:6]


def render(docx_path, spec="auto", out_dir=None):
    import fitz
    docx_path = Path(docx_path)
    out = Path(out_dir) if out_dir else Path(tempfile.gettempdir()) / f"doc_export_render_{docx_path.stem}"
    out.mkdir(parents=True, exist_ok=True)
    pdf_path = out / (docx_path.stem + ".pdf")
    print(f"\n===== 抽查渲染：{docx_path.name} =====")
    print("  正在后台调用 Word 转 PDF……")
    export_pdf(docx_path, pdf_path)
    pdf = fitz.open(str(pdf_path))
    print(f"  共 {pdf.page_count} 页")
    images = []
    for page_no, label in pick_pages(pdf, docx_path, spec):
        png = out / f"{docx_path.stem}_第{page_no}页.png"
        pdf[page_no - 1].get_pixmap(dpi=110).save(str(png))
        images.append(png)
        print(f"  第 {page_no} 页{('（' + label + '）') if label else ''} → {png}")
    pdf.close()
    print("  请查看以上截图，检查字体、分页、表格与图题位置。")
    return images


def main():
    import argparse
    parser = argparse.ArgumentParser(description="检查生成的 Word（结构检查 + 可选抽查渲染）")
    parser.add_argument("docx", help="要检查的 .docx")
    parser.add_argument("--render", action="store_true", help="用 Word 转 PDF 并抽查页面截图")
    parser.add_argument("--render-pages", default="auto", help="auto（默认）/ all / 1,3,5")
    parser.add_argument("--render-out", help="截图输出目录（默认系统临时目录）")
    args = parser.parse_args()
    ok = check(args.docx)
    if args.render:
        render(args.docx, args.render_pages, args.render_out)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
