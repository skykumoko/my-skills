"""
向 Word 文档插入批注的标准工具。

使用方法：
    from add_comments import add_comment, find_paragraph

    doc = Document("xxx.docx")
    p = find_paragraph(doc, "1.1 编制背景")        # 关键词定位段落
    add_comment(p, "这一段缺少数据来源", author="审查员(AI)")
    doc.save("xxx_审查20260521.docx")

说明：
- 优先使用 python-docx 原生批注接口；旧版回退到 OOXML。
- 已处理 Python 3.13+ datetime.utcnow() 弃用问题
- _get_or_create_comments_part 是幂等的，多次调用安全

依赖：python-docx, lxml
"""

import datetime
from docx import Document
from lxml import etree
from docx.opc.part import Part
from docx.opc.packuri import PackURI

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
COMMENTS_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)
COMMENTS_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)


def _get_or_create_comments_part(document):
    """获取或创建 comments.xml part，幂等。"""
    for rel in document.part.rels.values():
        if rel.reltype == COMMENTS_REL_TYPE:
            return rel.target_part

    xml_bytes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:comments xmlns:w="{W}">\n</w:comments>'
    ).encode("utf-8")

    part = Part(
        PackURI("/word/comments.xml"),
        COMMENTS_CT,
        xml_bytes,
        document.part.package,
    )
    document.part.relate_to(part, COMMENTS_REL_TYPE)
    return part


def _is_heading(paragraph):
    """检测段落是否为标题（含大纲级别或标题样式），避免批注标记污染目录。"""
    style_name = paragraph.style.name if paragraph.style else ''
    if any(
        style_name.startswith(prefix)
        for prefix in ('Heading', 'A标题', 'toc', 'TOC')
    ):
        return True
    pPr = paragraph._element.find(f'{{{W}}}pPr')
    if pPr is not None:
        outline_lvl = pPr.find(f'{{{W}}}outlineLvl')
        if outline_lvl is not None:
            return True
    return False


def _find_next_body_paragraph(paragraph):
    """找到当前段落下一个非标题段落，找不到则返回原段落。"""
    doc = paragraph.part.document
    paragraphs = doc.paragraphs
    target_elem = paragraph._element
    found = False
    for i, p in enumerate(paragraphs):
        if p._element is target_elem:
            for j in range(i + 1, len(paragraphs)):
                if not _is_heading(paragraphs[j]):
                    return paragraphs[j]
            break
    return paragraph


def add_comment(paragraph, comment_text, author="审查员(AI)"):
    """
    给一个段落添加批注。如果目标段落是标题，自动跳转到下一个正文段落，
    避免批注标记污染 Word 目录。

    参数：
        paragraph: python-docx 的 Paragraph 对象
        comment_text: 批注内容（字符串）
        author: 批注作者，默认 "审查员(AI)"

    返回：批注 ID（int）
    """
    if paragraph is None:
        raise ValueError("没有匹配段落，请核对原文或改用审查清单。")
    if _is_heading(paragraph):
        next_p = _find_next_body_paragraph(paragraph)
        if next_p is not paragraph:
            print(f'  [自动跳转] 批注目标"{paragraph.text[:40]}"为标题，'
                  f'已移至下一段落"{next_p.text[:40]}"')
            paragraph = next_p

    doc = paragraph.part.document
    # 新版 CommentsPart 用 XML 树序列化，直接赋值 _blob 会在保存时丢掉新增批注。
    if hasattr(doc, "add_comment"):
        runs = paragraph.runs
        if not runs:
            raise ValueError("没有可批注的正文，请改用审查清单。")
        return doc.add_comment(runs, text=comment_text, author=author, initials="").comment_id
    comments_part = _get_or_create_comments_part(doc)

    tree = etree.fromstring(comments_part.blob)
    existing = tree.findall(f"{{{W}}}comment")
    ids = [int(c.get(f"{{{W}}}id", -1)) for c in existing]
    cid = max(ids + [-1]) + 1

    cmt = etree.SubElement(tree, f"{{{W}}}comment")
    cmt.set(f"{{{W}}}id", str(cid))
    cmt.set(f"{{{W}}}author", author)
    cmt.set(
        f"{{{W}}}date",
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    cp = etree.SubElement(cmt, f"{{{W}}}p")
    cr = etree.SubElement(cp, f"{{{W}}}r")
    ct = etree.SubElement(cr, f"{{{W}}}t")
    ct.text = comment_text
    ct.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

    comments_part._blob = etree.tostring(
        tree, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    p_elem = paragraph._element
    children = list(p_elem)

    insert_pos = 0
    for idx, child in enumerate(children):
        if child.tag == f"{{{W}}}pPr":
            insert_pos = idx + 1
        else:
            break

    rs = etree.Element(f"{{{W}}}commentRangeStart")
    rs.set(f"{{{W}}}id", str(cid))
    p_elem.insert(insert_pos, rs)

    re_el = etree.Element(f"{{{W}}}commentRangeEnd")
    re_el.set(f"{{{W}}}id", str(cid))
    p_elem.append(re_el)

    ref_run = etree.Element(f"{{{W}}}r")
    ref = etree.SubElement(ref_run, f"{{{W}}}commentReference")
    ref.set(f"{{{W}}}id", str(cid))
    p_elem.append(ref_run)

    return cid


def find_paragraph(doc, keyword, exact=False):
    """
    按文本内容查找段落，返回第一个匹配的正文段落（跳过目录 TOC）。

    参数：
        doc: Document 对象
        keyword: 关键词
        exact: True 则全文匹配，False 则子串匹配（默认）

    返回：Paragraph 对象，找不到则 None
    """
    for p in doc.paragraphs:
        text = p.text.strip()
        # 跳过目录段落（TOC 样式），避免批注误落到目录超链接上
        style_name = p.style.name if p.style else ''
        if any(style_name.startswith(prefix) for prefix in ('toc', 'TOC')):
            continue
        if exact:
            if text == keyword:
                return p
        else:
            if keyword in text:
                return p
    return None


def find_paragraphs(doc, keyword, exact=False):
    """同 find_paragraph，但返回所有匹配的正文段落（跳过目录 TOC）。"""
    result = []
    for p in doc.paragraphs:
        text = p.text.strip()
        style_name = p.style.name if p.style else ''
        if any(style_name.startswith(prefix) for prefix in ('toc', 'TOC')):
            continue
        if exact:
            if text == keyword:
                result.append(p)
        else:
            if keyword in text:
                result.append(p)
    return result
