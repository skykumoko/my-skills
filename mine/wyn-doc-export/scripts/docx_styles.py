#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
docx_styles.py — wyn-doc-export 共用的样式、字体兜底与自动编号工具。

原则：模板优先，缺什么补什么。
  - 样式继承链（不含 docDefaults）里已经明确定义的属性，一律保留；
  - 未定义、或只引用了主题字体/主题色的属性，按 FONT_MAP 补齐；
  - docDefaults 没有明确中文字体、或文档东亚语言不是中文时，改为中文并指定宋体。
"""

from docx.oxml import parse_xml
from docx.oxml.ns import qn, nsdecls
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

ZH_BODY_FONT = "宋体"
ZH_HEAD_FONT = "黑体"
WEST_FONT = "Times New Roman"

# 各块类型的默认格式（参照豆包官方 Word 技能「一般 Word 排版格式要求」，西文改用 Times New Roman）
FONT_MAP = {
    "title":        {"eastAsia": ZH_HEAD_FONT, "ascii": WEST_FONT, "size": 18, "bold": True, "color": "000000",
                     "before": 0, "after": 18, "align": "center", "keep_next": True, "first_line_chars": 0,
                     "no_border": True},
    "h_chapter":    {"eastAsia": ZH_HEAD_FONT, "ascii": WEST_FONT, "size": 16, "bold": True, "color": "000000",
                     "before": 14, "after": 6, "keep_next": True, "first_line_chars": 0},
    "h_section":    {"eastAsia": ZH_HEAD_FONT, "ascii": WEST_FONT, "size": 14, "bold": True, "color": "000000",
                     "before": 11, "after": 5, "keep_next": True, "first_line_chars": 0},
    "h_subsection": {"eastAsia": ZH_HEAD_FONT, "ascii": WEST_FONT, "size": 12, "bold": True, "color": "000000",
                     "before": 9, "after": 4, "keep_next": True, "first_line_chars": 0},
    "h_item":       {"eastAsia": ZH_HEAD_FONT, "ascii": WEST_FONT, "size": 12, "bold": True, "color": "000000",
                     "before": 6, "after": 3, "keep_next": True, "first_line_chars": 0},
    "body":         {"eastAsia": ZH_BODY_FONT, "ascii": WEST_FONT, "size": 12, "line": 1.5,
                     "before": 0, "after": 0, "first_line_chars": 200, "align": "both"},
    "caption":      {"eastAsia": ZH_BODY_FONT, "ascii": WEST_FONT, "size": 10.5, "bold": False, "color": "000000",
                     "before": 4, "after": 4, "align": "center", "first_line_chars": 0},
    "fig":          {"align": "center", "first_line_chars": 0, "before": 6, "after": 0, "line": 1.0},
    "table_cell":   {"eastAsia": ZH_BODY_FONT, "ascii": WEST_FONT, "size": 10.5, "line": 1.0,
                     "before": 0, "after": 0, "first_line_chars": 0},
    "appendix":     {"eastAsia": ZH_BODY_FONT, "ascii": WEST_FONT, "size": 12, "line": 1.5,
                     "before": 0, "after": 0, "first_line_chars": 0},
    "list":         {"eastAsia": ZH_BODY_FONT, "ascii": WEST_FONT, "size": 12, "line": 1.5,
                     "before": 0, "after": 0, "first_line_chars": 0},
    "quote":        {"eastAsia": "楷体", "ascii": WEST_FONT, "size": 12, "line": 1.5,
                     "before": 0, "after": 0, "first_line_chars": 0, "left_chars": 200},
}

# 自定义样式（模板里没有时补建）：名称 → (styleId, 块类型)
CUSTOM_STYLES = {
    "插图": ("a-fig", "fig"),
    "表格文字": ("a-tablecell", "table_cell"),
    "附表条目": ("a-appendix", "appendix"),
    "列表段落": ("a-list", "list"),
    "引用段落": ("a-quote", "quote"),
}

# 内置样式规范名 → styleId
BUILTIN_IDS = {
    "heading 1": "Heading1", "heading 2": "Heading2", "heading 3": "Heading3",
    "heading 4": "Heading4", "heading 5": "Heading5", "heading 6": "Heading6",
    "normal": "Normal", "normal indent": "NormalIndent", "caption": "Caption",
    "list paragraph": "ListParagraph", "quote": "Quote", "table grid": "TableGrid", "title": "Title",
}

ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
         "right": WD_ALIGN_PARAGRAPH.RIGHT, "both": WD_ALIGN_PARAGRAPH.JUSTIFY}


# OOXML 对子元素顺序有严格要求，插入时按规定顺序放置
TBLPR_ORDER = ["w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize",
               "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders",
               "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription"]
SETTINGS_AFTER_THEMEFONTLANG = ["w:themeFontLang", "w:clrSchemeMapping", "w:doNotIncludeSubdocsInStats",
                                "w:doNotAutoCompressPictures", "w:forceUpgrade", "w:captions",
                                "w:readModeInkLockDown", "w:smartTagType", "w:schemaLibrary",
                                "w:shapeDefaults", "w:doNotEmbedSmartTags", "w:decimalSymbol", "w:listSeparator"]


def _insert_in_order(parent, element, order):
    """把 element 插到 parent 中符合 order 的位置：放在第一个排在它后面的已有子元素之前。"""
    name = element.tag
    tags = [qn(t) for t in order]
    later = tags[tags.index(name) + 1:] if name in tags else []
    for child in parent:
        if child.tag in later:
            child.addprevious(element)
            return
    parent.append(element)


# --------------------------------------------------------------------------- #
# 样式查找与补建
# --------------------------------------------------------------------------- #
def find_style(doc, name):
    """按样式名（大小写不敏感）或 styleId 查找段落/表格样式。"""
    low = name.lower()
    for s in doc.styles:
        if s.name and s.name.lower() == low:
            return s
    for s in doc.styles:
        if s.style_id == name:
            return s
    return None


def _style_by_id(doc, style_id):
    for el in doc.styles.element.findall(qn("w:style")):
        if el.get(qn("w:styleId")) == style_id:
            return el
    return None


def ensure_style(doc, name, style_type="paragraph", based_on="Normal"):
    """查找样式；不存在时补建一个最小样式，返回 (style, 状态)。"""
    s = find_style(doc, name)
    if s is not None:
        return s, "模板已有"
    low = name.lower()
    style_id = BUILTIN_IDS.get(low) or (CUSTOM_STYLES.get(name, (None,))[0]) or \
        "a-" + "".join(ch for ch in name if ch.isalnum())
    el = parse_xml(
        '<w:style %s w:type="%s" w:styleId="%s"><w:name w:val="%s"/>%s<w:qFormat/></w:style>'
        % (nsdecls("w"), "table" if style_type == "table" else "paragraph", style_id, name,
           '<w:basedOn w:val="%s"/>' % based_on if style_type != "table" and based_on else ""))
    doc.styles.element.append(el)
    return find_style(doc, name), "自动补建"


def style_chain(doc, style):
    """返回样式自身及其 basedOn 链上的 w:style 元素列表（不含 docDefaults）。"""
    chain, seen = [], set()
    el = style.element if style is not None else None
    while el is not None and el.get(qn("w:styleId")) not in seen:
        seen.add(el.get(qn("w:styleId")))
        chain.append(el)
        b = el.find(qn("w:basedOn"))
        el = _style_by_id(doc, b.get(qn("w:val"))) if b is not None else None
    return chain


def _chain_find(chain, tag_path, attr=None, exclude_theme_attr=None):
    """在继承链上查找第一个明确定义的值。主题字体/主题色视为未定义。"""
    for el in chain:
        node = el
        for t in tag_path:
            node = node.find(qn(t)) if node is not None else None
        if node is None:
            continue
        if exclude_theme_attr and node.get(qn(exclude_theme_attr)) is not None:
            continue  # 引用了主题字体/主题色：Word 以主题为准，视为未明确定义
        if attr is None:
            return node
        if node.get(qn(attr)):
            return node.get(qn(attr))
    return None


def apply_defaults(doc, style, cfg, force=False):
    """按 cfg 给样式补齐未定义的格式，返回补齐的属性名列表。force=True 时全部覆盖。"""
    if style is None or not cfg:
        return []
    chain = style_chain(doc, style)
    changed = []

    def undefined(tag, attr=None, theme_attr=None):
        """字体类属性（rFonts/sz/b）查 rPr。"""
        return force or _chain_find(chain, ["w:rPr", tag], attr, theme_attr) is None

    rfonts = None
    if "eastAsia" in cfg and undefined("w:rFonts", "w:eastAsia", "w:eastAsiaTheme"):
        rfonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        rfonts.set(qn("w:eastAsia"), cfg["eastAsia"])
        if rfonts.get(qn("w:eastAsiaTheme")) is not None:
            del rfonts.attrib[qn("w:eastAsiaTheme")]
        changed.append("中文字体=" + cfg["eastAsia"])
    if "ascii" in cfg and undefined("w:rFonts", "w:ascii", "w:asciiTheme"):
        rfonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for a in ("w:ascii", "w:hAnsi"):
            rfonts.set(qn(a), cfg["ascii"])
        for a in ("w:asciiTheme", "w:hAnsiTheme"):
            if rfonts.get(qn(a)) is not None:
                del rfonts.attrib[qn(a)]
        changed.append("西文字体=" + cfg["ascii"])
    if "size" in cfg and undefined("w:sz", "w:val"):
        style.font.size = Pt(cfg["size"])
        changed.append("字号=%s" % cfg["size"])
    if "bold" in cfg and undefined("w:b"):
        style.font.bold = cfg["bold"]
        changed.append("加粗=%s" % cfg["bold"])
    if "color" in cfg and (force or _chain_find(chain, ["w:rPr", "w:color"], "w:val", "w:themeColor") is None):
        style.font.color.rgb = RGBColor.from_string(cfg["color"])
        c = style.element.rPr.find(qn("w:color"))
        for a in ("w:themeColor", "w:themeShade", "w:themeTint"):
            if c is not None and c.get(qn(a)) is not None:
                del c.attrib[qn(a)]
        changed.append("颜色=" + cfg["color"])

    pf = style.paragraph_format
    spacing_defined = _chain_find(chain, ["w:pPr", "w:spacing"])
    if "before" in cfg and (force or spacing_defined is None or
                            (spacing_defined.get(qn("w:before")) is None and spacing_defined.get(qn("w:beforeLines")) is None)):
        pf.space_before = Pt(cfg["before"])
        changed.append("段前=%s" % cfg["before"])
    if "after" in cfg and (force or spacing_defined is None or
                           (spacing_defined.get(qn("w:after")) is None and spacing_defined.get(qn("w:afterLines")) is None)):
        pf.space_after = Pt(cfg["after"])
        changed.append("段后=%s" % cfg["after"])
    if "line" in cfg and (force or spacing_defined is None or spacing_defined.get(qn("w:line")) is None):
        pf.line_spacing = cfg["line"]
        changed.append("行距=%s" % cfg["line"])
    if ("first_line_chars" in cfg or "left_chars" in cfg) and \
            (force or _chain_find(chain, ["w:pPr", "w:ind"]) is None):
        ind = style.element.get_or_add_pPr().get_or_add_ind()
        flc = cfg.get("first_line_chars", 0)
        ind.set(qn("w:firstLineChars"), str(flc))
        ind.set(qn("w:firstLine"), str(flc * 12 // 100 * 20 if flc else 0))
        if "left_chars" in cfg:
            ind.set(qn("w:leftChars"), str(cfg["left_chars"]))
            ind.set(qn("w:left"), str(cfg["left_chars"] * 12 // 100 * 20))
        changed.append("缩进")
    if "align" in cfg and (force or _chain_find(chain, ["w:pPr", "w:jc"]) is None):
        pf.alignment = ALIGN[cfg["align"]]
        changed.append("对齐=" + cfg["align"])
    if cfg.get("keep_next") and (force or _chain_find(chain, ["w:pPr", "w:keepNext"]) is None):
        pf.keep_with_next = True
        changed.append("与下段同页")
    if cfg.get("no_border"):
        ppr = style.element.pPr
        bdr = ppr.find(qn("w:pBdr")) if ppr is not None else None
        if bdr is not None:
            ppr.remove(bdr)
            changed.append("去掉边框线")
    return changed


LAYOUT_KEYS = ("first_line_chars", "left_chars", "align", "keep_next", "before", "after", "line", "no_border")


def template_has_fonts(doc):
    """模板是否自己设过字体：文档默认设置里明确写了中文字体（不是主题字体）。"""
    dd = doc.styles.element.find(qn("w:docDefaults"))
    rfonts = dd.find(".//" + qn("w:rFonts")) if dd is not None else None
    return rfonts is not None and bool(rfonts.get(qn("w:eastAsia"))) and rfonts.get(qn("w:eastAsiaTheme")) is None


def layout_only(cfg):
    """只保留版式类属性（缩进、对齐、间距、与下段同页），字体交给模板继承。"""
    return {k: v for k, v in (cfg or {}).items() if k in LAYOUT_KEYS}


# --------------------------------------------------------------------------- #
# 文档级：东亚语言与默认中文字体
# --------------------------------------------------------------------------- #
def fix_document_defaults(doc):
    """东亚语言改为中文；docDefaults 未明确指定中文字体时设为宋体。返回修改说明列表。"""
    notes = []
    settings = doc.settings.element
    tfl = settings.find(qn("w:themeFontLang"))
    if tfl is None:
        tfl = parse_xml('<w:themeFontLang %s w:val="en-US" w:eastAsia="zh-CN"/>' % nsdecls("w"))
        _insert_in_order(settings, tfl, SETTINGS_AFTER_THEMEFONTLANG)
        notes.append("新增主题语言：东亚=zh-CN")
    elif tfl.get(qn("w:eastAsia")) != "zh-CN":
        notes.append("主题东亚语言 %s → zh-CN" % tfl.get(qn("w:eastAsia")))
        tfl.set(qn("w:eastAsia"), "zh-CN")

    styles = doc.styles.element
    dd = styles.find(qn("w:docDefaults"))
    if dd is None:
        dd = parse_xml("<w:docDefaults %s><w:rPrDefault><w:rPr/></w:rPrDefault></w:docDefaults>" % nsdecls("w"))
        styles.insert(0, dd)
    rpr_default = dd.find(qn("w:rPrDefault"))
    if rpr_default is None:
        rpr_default = parse_xml("<w:rPrDefault %s><w:rPr/></w:rPrDefault>" % nsdecls("w"))
        dd.insert(0, rpr_default)
    rpr = rpr_default.find(qn("w:rPr"))
    if rpr is None:
        rpr = parse_xml("<w:rPr %s/>" % nsdecls("w"))
        rpr_default.append(rpr)
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = parse_xml("<w:rFonts %s/>" % nsdecls("w"))
        rpr.insert(0, rfonts)
    if not rfonts.get(qn("w:eastAsia")):
        rfonts.set(qn("w:eastAsia"), ZH_BODY_FONT)
        if rfonts.get(qn("w:eastAsiaTheme")) is not None:
            del rfonts.attrib[qn("w:eastAsiaTheme")]
        notes.append("默认中文字体 → " + ZH_BODY_FONT)
    if not rfonts.get(qn("w:ascii")):
        for a in ("w:ascii", "w:hAnsi"):
            rfonts.set(qn(a), WEST_FONT)
        for a in ("w:asciiTheme", "w:hAnsiTheme"):
            if rfonts.get(qn(a)) is not None:
                del rfonts.attrib[qn(a)]
        notes.append("默认西文字体 → " + WEST_FONT)
    lang = rpr.find(qn("w:lang"))
    if lang is not None and lang.get(qn("w:eastAsia")) not in (None, "zh-CN"):
        lang.set(qn("w:eastAsia"), "zh-CN")
        notes.append("默认东亚语言标记 → zh-CN")
    return notes


# --------------------------------------------------------------------------- #
# 自动编号
# --------------------------------------------------------------------------- #
_ORDERED_LEVELS = [("decimal", "%1."), ("decimal", "（%2）"), ("decimalEnclosedCircle", "%3")]
_BULLET_LEVELS = ["•", "◦", "▪"]


def _numbering_root(doc):
    """取得 numbering.xml 根元素；文档没有编号部件时新建。"""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT, CONTENT_TYPE as CT
    from docx.opc.packuri import PackURI
    from docx.parts.numbering import NumberingPart
    part = doc.part
    for rel in part.rels.values():
        if rel.reltype == RT.NUMBERING:
            return rel.target_part.element
    xml = '<w:numbering %s/>' % nsdecls("w")
    np = NumberingPart(PackURI("/word/numbering.xml"), CT.WML_NUMBERING,
                       parse_xml(xml), part.package)
    part.relate_to(np, RT.NUMBERING)
    return np.element


class ListNumbering:
    """为 Markdown 列表创建 Word 自动编号：有序列表每段重新从 1 开始，无序列表共用项目符号。"""

    def __init__(self, doc):
        self.root = _numbering_root(doc)
        self._ordered_abs = self._add_abstract(ordered=True)
        self._bullet_abs = self._add_abstract(ordered=False)
        self._bullet_num = self._add_num(self._bullet_abs)

    def _next_id(self, tag, attr):
        ids = [int(e.get(qn(attr))) for e in self.root.findall(qn(tag)) if e.get(qn(attr), "").isdigit()]
        return max(ids) + 1 if ids else 1

    def _add_abstract(self, ordered):
        aid = self._next_id("w:abstractNum", "w:abstractNumId")
        lvls = []
        for i in range(3):
            left, hanging = 840 + 420 * i, 420
            if ordered:
                fmt, text = _ORDERED_LEVELS[i]
                if "（" in text:
                    hanging = 630
                lvls.append(
                    '<w:lvl w:ilvl="%d"><w:start w:val="1"/><w:numFmt w:val="%s"/><w:lvlText w:val="%s"/>'
                    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="%d" w:hanging="%d"/></w:pPr></w:lvl>'
                    % (i, fmt, text, left, hanging))
            else:
                lvls.append(
                    '<w:lvl w:ilvl="%d"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="%s"/>'
                    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="%d" w:hanging="%d"/></w:pPr>'
                    '<w:rPr><w:rFonts w:ascii="%s" w:hAnsi="%s"/></w:rPr></w:lvl>'
                    % (i, _BULLET_LEVELS[i], left, hanging, WEST_FONT, WEST_FONT))
        el = parse_xml('<w:abstractNum %s w:abstractNumId="%d"><w:multiLevelType w:val="multilevel"/>%s</w:abstractNum>'
                       % (nsdecls("w"), aid, "".join(lvls)))
        first_num = self.root.find(qn("w:num"))
        if first_num is not None:
            first_num.addprevious(el)
        else:
            self.root.append(el)
        return aid

    def _add_num(self, abstract_id, restart=False):
        nid = self._next_id("w:num", "w:numId")
        overrides = "".join('<w:lvlOverride w:ilvl="%d"><w:startOverride w:val="1"/></w:lvlOverride>' % i
                            for i in range(3)) if restart else ""
        self.root.append(parse_xml('<w:num %s w:numId="%d"><w:abstractNumId w:val="%d"/>%s</w:num>'
                                   % (nsdecls("w"), nid, abstract_id, overrides)))
        return nid

    def new_ordered(self):
        return self._add_num(self._ordered_abs, restart=True)

    @property
    def bullet(self):
        return self._bullet_num


def set_numbering(paragraph, num_id, level):
    ppr = paragraph._p.get_or_add_pPr()
    numpr = ppr.get_or_add_numPr()
    numpr.get_or_add_ilvl().val = level
    numpr.get_or_add_numId().val = num_id


# --------------------------------------------------------------------------- #
# 表格
# --------------------------------------------------------------------------- #
def style_real_table(table, header=True):
    """细线边框、铺满版心、表头浅灰加粗居中且跨页重复、行不跨页、单元格垂直居中。"""
    tbl = table._tbl
    tblpr = tbl.tblPr
    for tag in ("w:tblW", "w:tblBorders"):
        old = tblpr.find(qn(tag))
        if old is not None:
            tblpr.remove(old)
    _insert_in_order(tblpr, parse_xml('<w:tblW %s w:w="5000" w:type="pct"/>' % nsdecls("w")), TBLPR_ORDER)
    _insert_in_order(tblpr, parse_xml(
        '<w:tblBorders %s>'
        '<w:top w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:left w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:right w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '</w:tblBorders>' % nsdecls("w")), TBLPR_ORDER)
    for r_idx, row in enumerate(table.rows):
        trpr = row._tr.get_or_add_trPr()
        trpr.append(parse_xml('<w:cantSplit %s/>' % nsdecls("w")))
        if header and r_idx == 0:
            trpr.append(parse_xml('<w:tblHeader %s/>' % nsdecls("w")))
        for cell in row.cells:
            tcpr = cell._tc.get_or_add_tcPr()
            if header and r_idx == 0:
                tcpr.append(parse_xml('<w:shd %s w:val="clear" w:color="auto" w:fill="D9D9D9"/>' % nsdecls("w")))
            tcpr.append(parse_xml('<w:vAlign %s w:val="center"/>' % nsdecls("w")))
