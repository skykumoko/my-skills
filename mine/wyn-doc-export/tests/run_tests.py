#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
wyn-doc-export 回归测试。用法: python tests/run_tests.py

  T1 通用模式 + 内置模板：列表自动编号、真实表格、表题位置、行内格式、字体兜底
  T2 通用模式 + 字体设置有问题的模板（东亚语言为日语、中文字体为空）：确认不再出现日文字体
  T3 报批稿模式 + 模拟说明书模板：封面保留、模板已定义的字体不被改动
"""

import re
import sys
import io
import tempfile
import zipfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import md_to_docx as m2d  # noqa: E402
import check_docx  # noqa: E402
import docx_styles as ds  # noqa: E402
from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

OUT = Path(tempfile.gettempdir()) / "doc_export_tests"
OUT.mkdir(exist_ok=True)
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement

# Build synthetic templates instead of reading anything from a user's projects.
fixtures = tempfile.TemporaryDirectory(prefix="layout-tests-")
root = Path(fixtures.name)
BAD_TEMPLATE = root / "missing-font.docx"
APPROVAL_TEMPLATE = root / "approval.docx"
APPROVAL_MD = root / "approval.md"


def make_fixtures():
    test_doc = Document()
    lang = test_doc.settings.element.find(qn("w:themeFontLang"))
    if lang is None:
        lang = OxmlElement("w:themeFontLang")
        test_doc.settings.element.append(lang)
    lang.set(qn("w:eastAsia"), "ja-JP")
    test_doc.save(BAD_TEMPLATE)
    tpl = Document()
    fonts = tpl.styles.element.find(qn("w:docDefaults")).find(".//" + qn("w:rFonts"))
    for attr, value in (("w:eastAsia", "仿宋"), ("w:ascii", "Cambria"), ("w:hAnsi", "Cambria")):
        fonts.attrib.pop(qn(attr + "Theme"), None)
        fonts.set(qn(attr), value)
    tpl.add_paragraph("示例封面")
    tpl.add_page_break()
    tpl.add_paragraph("示例目录")
    tpl.add_heading("正文起点", level=1)
    tpl.add_paragraph("示例正文")
    for style in ("Normal Indent", "表格文字"):
        if style not in tpl.styles:
            tpl.styles.add_style(style, WD_STYLE_TYPE.PARAGRAPH)
    tpl.save(APPROVAL_TEMPLATE)
    APPROVAL_MD.write_text("# 练习一\n\n## 分组\n\n示意内容。\n\n### 标签\n\n示例。", encoding="utf-8")


results = []


def expect(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  ← ' + detail) if detail and not cond else ''}")


def convert(md, template, out, mode="auto"):
    probe = mode
    if mode == "auto":
        probe = "报批稿" if m2d.find_h1_index(Document(str(template))) is not None else "通用"
    blocks = m2d.parse_md(Path(md).read_text(encoding="utf-8"), probe)
    if probe == "通用":
        m2d.normalize_headings(blocks)
    counts = {}
    for b in blocks:
        counts[b["type"]] = counts.get(b["type"], 0) + 1
    used_mode, _ = m2d.build_docx(blocks, template, out, probe, "auto", dict(m2d.STYLE_MAP),
                                  {k: dict(v) for k, v in ds.FONT_MAP.items()},
                                  fig_asset=m2d.FIG_ASSET, md_dir=Path(md).parent)
    return used_mode, counts


def numpr(p):
    n = p._p.find(qn("w:pPr") + "/" + qn("w:numPr"))
    return None if n is None else n.find(qn("w:numId")).get(qn("w:val"))


def t1():
    print("\n=== T1 通用模式 + 内置模板 ===")
    out = OUT / "T1_通用.docx"
    mode, counts = convert(HERE / "sample_通用.md", m2d.DEFAULT_TEMPLATE, out)
    expect("自动判断为通用模式", mode == "通用", mode)
    expect("结构检查无必须处理的问题", check_docx.check(out, expected=counts))
    doc = Document(str(out))
    paras = doc.paragraphs
    title = [p for p in paras if p.style.name == "Title"]
    expect("全文题目用「标题」样式", len(title) == 1 and title[0].text.startswith("虚构样例"), str(len(title)))
    ppr = title[0].style.element.pPr if title else None
    expect("「标题」样式没有边框线", ppr is None or ppr.find(qn("w:pBdr")) is None)
    heads = [p for p in paras if (p.style.name or "").lower().startswith("heading")]
    expect("章节标题 4 个（标题1×2、标题2×2）",
           [p.style.name for p in heads] == ["Heading 1", "Heading 2", "Heading 1", "Heading 2"],
           str([p.style.name for p in heads]))
    listed = [p for p in paras if numpr(p)]
    expect("列表项 11 个且使用自动编号", len(listed) == 11, str(len(listed)))
    first = next(p for p in paras if p.text.startswith("【示例分组】"))
    second = next(p for p in paras if p.text == "新列表第一项")
    expect("两段有序列表使用不同编号（第二段重新从 1 开始）", numpr(first) != numpr(second))
    expect("手写序号没有留在文字里", not any(re.match(r"^\d+\.", p.text) for p in listed))
    tu = next(p for p in paras if p.text.startswith("图形示例的右侧"))
    expect("以「图」开头的普通句子按正文输出", tu.style.name == "Normal Indent", tu.style.name)
    expect("两张真实表格", len(doc.tables) == 2, str(len(doc.tables)))
    t = doc.tables[0]
    expect("表格内容真实写入", "不一致" in t.cell(2, 3).text)
    tr0 = t.rows[0]._tr.find(qn("w:trPr"))
    expect("表头跨页重复", tr0 is not None and tr0.find(qn("w:tblHeader")) is not None)
    shd = t.cell(0, 0)._tc.find(qn("w:tcPr") + "/" + qn("w:shd"))
    expect("表头浅灰底色", shd is not None and shd.get(qn("w:fill")) == "D9D9D9")
    body = list(doc.element.body)
    tbl2 = doc.tables[1]._tbl
    prev = body[body.index(tbl2) - 1]
    expect("表题从表格下方移到上方", "".join(prev.itertext()).startswith("表2"))
    prev1 = body[body.index(doc.tables[0]._tbl) - 1]
    expect("写在表格上方的表题保持在上方", "".join(prev1.itertext()).startswith("表1"))
    star = next(p for p in paras if p.text.startswith("转义字符演示"))
    expect("表格后的第一段有段前距", star.paragraph_format.space_before is not None and star.paragraph_format.space_before.pt == 6)
    expect("字面星号保留、反引号去除", "乘号用 * 表示" in star.text and "`" not in star.text, star.text)
    bold = [r for p in listed for r in p.runs if r.bold and "演示标签" in r.text]
    expect("**加粗** 转为加粗", bool(bold))
    quote = [p for p in paras if p.style.name == "引用段落"]
    expect("引用块输出为引用段落", len(quote) == 1, str(len(quote)))
    fr = check_docx.FontResolver(doc, out)
    expect("正文中文字体为宋体", fr.east_asia(tu) == "宋体", fr.east_asia(tu))
    expect("标题中文字体为黑体", fr.east_asia(heads[0]) == "黑体", fr.east_asia(heads[0]))


def t2():
    print("\n=== T2 通用模式 + 有字体问题的模板 ===")
    with zipfile.ZipFile(BAD_TEMPLATE) as z:
        settings = z.read("word/settings.xml").decode("utf-8")
    expect("前提：模板东亚语言为日语", 'w:eastAsia="ja-JP"' in settings)
    out = OUT / "T2_问题模板.docx"
    mode, counts = convert(HERE / "sample_通用.md", BAD_TEMPLATE, out, mode="通用")
    expect("结构检查无必须处理的问题（字体已兜底）", check_docx.check(out, expected=counts))
    doc = Document(str(out))
    fr = check_docx.FontResolver(doc, out)
    fonts = {fr.east_asia(p) for p in doc.paragraphs if p.text.strip()}
    expect("没有日文字体", not (fonts & check_docx.JAPANESE_FONTS), str(fonts))
    h1 = next(p for p in doc.paragraphs if (p.style.name or "").lower() == "heading 1")
    expect("标题主题色已改为黑色", fr.heading_color(h1) == "000000", str(fr.heading_color(h1)))
    tt = next(p for p in doc.paragraphs if p.style.name == "Title")
    expect("模板「标题」样式的蓝色边框线已去掉", tt.style.element.pPr.find(qn("w:pBdr")) is None)
    expect("模板「标题」样式改为黑色", fr.heading_color(tt) == "000000", str(fr.heading_color(tt)))
    expect("东亚语言改为中文", fr.ea_lang == "zh-CN", fr.ea_lang)


def t3():
    print("\n=== T3 报批稿模式 + 模拟说明书模板 ===")
    tpl = Document(str(APPROVAL_TEMPLATE))
    h1_tpl = m2d.find_h1_index(tpl)
    out = OUT / "T3_报批稿.docx"
    mode, counts = convert(APPROVAL_MD, APPROVAL_TEMPLATE, out)
    expect("自动判断为报批稿模式", mode == "报批稿", mode)
    doc = Document(str(out))
    expect("正文起点（封面与目录元素数）保持不变", m2d.find_h1_index(doc) == h1_tpl,
           f"{m2d.find_h1_index(doc)} vs {h1_tpl}")

    for name in ("heading 1", "heading 2", "heading 3", "heading 4", "Normal Indent", "Caption", "表格文字"):
        s_tpl, s_out = ds.find_style(tpl, name), ds.find_style(doc, name)
        if s_tpl is None:
            continue
        expect(f"模板样式「{name}」完全未被改动", s_out is not None and s_tpl.element.xml == s_out.element.xml)
    dd_tpl = tpl.styles.element.find(qn("w:docDefaults")).find(".//" + qn("w:rFonts")).attrib
    dd_out = doc.styles.element.find(qn("w:docDefaults")).find(".//" + qn("w:rFonts")).attrib
    expect("模板默认字体未被改动", dict(dd_tpl) == dict(dd_out))
    heads = sum(1 for p in doc.paragraphs if (p.style.name or "").lower().startswith("heading"))
    expect("标题数量与 Markdown 一致", heads >= counts.get("heading", 0), f"{heads} vs {counts.get('heading')}")
    check_docx.check(out, expected=counts)


def t4():
    print("\n=== T4 标题层级跳级的写法（# 题目、# 章、### 条目）===")
    md = OUT / "T4_跳级.md"
    md.write_text("# 演示文档\n\n# 二、图件\n\n### 2.10 图件文件名\n\n正文。\n\n# 三、文本\n\n### 3.1 正文与附表\n\n正文。\n",
                  encoding="utf-8")
    out = OUT / "T4_跳级.docx"
    convert(md, m2d.DEFAULT_TEMPLATE, out)
    doc = Document(str(out))
    names = [p.style.name for p in doc.paragraphs if p.text.strip() and p.style.name != "Normal Indent"]
    expect("题目为标题、章为标题1、条目为标题2（不空级）",
           names == ["Title", "Heading 1", "Heading 2", "Heading 1", "Heading 2"], str(names))


if __name__ == "__main__":
    make_fixtures()
    t1()
    t2()
    t3()
    t4()
    failed = [n for n, ok in results if not ok]
    print(f"\n共 {len(results)} 项，通过 {len(results) - len(failed)} 项，失败 {len(failed)} 项")
    print(f"输出文件在：{OUT}")
    sys.exit(1 if failed else 0)
