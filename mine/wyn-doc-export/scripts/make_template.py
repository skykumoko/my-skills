#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
make_template.py — 生成本技能内置的通用模板 assets/通用模板.docx。

A4、页边距 2.5 cm、页脚居中页码、东亚语言中文；各块类型样式按 docx_styles.FONT_MAP 写全。
修改 FONT_MAP 后重新运行本脚本即可更新模板。

用法: python make_template.py [输出路径]
"""

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from docx import Document  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.oxml import parse_xml  # noqa: E402
from docx.oxml.ns import qn, nsdecls  # noqa: E402
from docx.shared import Cm  # noqa: E402

import docx_styles as ds  # noqa: E402
from md_to_docx import STYLE_MAP  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "assets" / "通用模板.docx"


def add_page_number_footer(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p._p.append(parse_xml(
        '<w:r %s><w:fldChar w:fldCharType="begin"/></w:r>' % nsdecls("w")))
    p._p.append(parse_xml(
        '<w:r %s><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>' % nsdecls("w")))
    p._p.append(parse_xml(
        '<w:r %s><w:fldChar w:fldCharType="separate"/></w:r>' % nsdecls("w")))
    p._p.append(parse_xml('<w:r %s><w:t>1</w:t></w:r>' % nsdecls("w")))
    p._p.append(parse_xml(
        '<w:r %s><w:fldChar w:fldCharType="end"/></w:r>' % nsdecls("w")))


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    doc = Document()
    body = doc.element.body
    for el in list(body):
        if el.tag != qn("w:sectPr"):
            body.remove(el)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    for side in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(sec, side, Cm(2.5))
    add_page_number_footer(sec)

    ds.fix_document_defaults(doc)
    ppr_default = doc.styles.element.find(qn("w:docDefaults") + "/" + qn("w:pPrDefault") + "/" + qn("w:pPr"))
    if ppr_default is not None:
        sp = ppr_default.find(qn("w:spacing"))
        if sp is not None:
            ppr_default.remove(sp)

    normal = ds.find_style(doc, "Normal")
    ds.apply_defaults(doc, normal, {"eastAsia": ds.ZH_BODY_FONT, "ascii": ds.WEST_FONT, "size": 12,
                                    "line": 1.5, "before": 0, "after": 0}, force=True)
    for key, name in STYLE_MAP.items():
        if key == "table" or name is None:
            continue
        style, _ = ds.ensure_style(doc, name)
        ds.apply_defaults(doc, style, ds.FONT_MAP.get(key), force=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    print(f"已生成模板: {out}")


if __name__ == "__main__":
    main()
