#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
检测 / 接受 / 拒绝 Word 修订痕迹。

背景：python-docx 只读段落里的直接 run，w:ins 里的插入内容和 w:del 里的删除内容
都会丢失，导致转录出现空档。wyn-document-reader 在读取 docx 前会先检测修订状态，
检测到未接受的修订时阻断读取，要求先询问用户保留还是放弃修订。

命令行：
    python accept_revisions.py detect <文件.docx>
    python accept_revisions.py accept <源.docx> <输出.docx>
    python accept_revisions.py reject <源.docx> <输出.docx>

处理范围：word/ 目录下所有 XML（正文、页眉页脚、脚注尾注）。
原文件不会被修改，只产出新副本。限制见《接受修订.md》。
"""

import sys
import zipfile
from pathlib import Path

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def q(tag):
    return "{%s}%s" % (W, tag)


def _word_parts(z):
    for name in z.namelist():
        if name.startswith("word/") and name.endswith(".xml"):
            yield name


def detect_revisions(path):
    """返回 {部件名: (插入数, 删除数)}；没有修订时返回空字典。"""
    counts = {}
    with zipfile.ZipFile(path) as z:
        for name in _word_parts(z):
            data = z.read(name)
            if b"<w:ins" not in data and b"<w:del" not in data:
                continue
            try:
                root = etree.fromstring(data)
            except etree.XMLSyntaxError:
                continue
            ins = len(root.findall(".//" + q("ins")))
            dele = len(root.findall(".//" + q("del")))
            if ins or dele:
                counts[name] = (ins, dele)
    return counts


def _unwrap(el):
    """拆掉元素外壳，把子节点原样放回父节点。"""
    parent = el.getparent()
    if parent is None:
        return
    idx = parent.index(el)
    for child in list(el):
        el.remove(child)
        parent.insert(idx, child)
        idx += 1
    parent.remove(el)


def _process_root(root, mode):
    assert mode in ("accept", "reject")

    # 整行修订：接受时删掉“删除行”，拒绝时删掉“插入行”
    for tr in list(root.iter(q("tr"))):
        tr_pr = tr.find(q("trPr"))
        if tr_pr is None:
            continue
        ins_mark = tr_pr.find(q("ins"))
        del_mark = tr_pr.find(q("del"))
        if mode == "accept" and del_mark is not None:
            tr.getparent().remove(tr)
            continue
        if mode == "reject" and ins_mark is not None:
            tr.getparent().remove(tr)
            continue
        for mark in (ins_mark, del_mark):
            if mark is not None:
                tr_pr.remove(mark)

    if mode == "accept":
        # 接受删除：删除 w:del 整块（含 delText）
        for el in list(root.iter(q("del"))):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
        # 接受插入：保留内容，拆掉 w:ins 外壳
        for el in list(root.iter(q("ins"))):
            _unwrap(el)
    else:
        # 拒绝插入：删除 w:ins 整块
        for el in list(root.iter(q("ins"))):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
        # 拒绝删除：恢复 delText / delInstrText 为正常文本
        for el in list(root.iter(q("delText"))):
            el.tag = q("t")
        for el in list(root.iter(q("delInstrText"))):
            el.tag = q("instrText")
        # 拆掉 w:del 外壳，内容归位
        for el in list(root.iter(q("del"))):
            _unwrap(el)


def process_docx(src, dst, mode):
    """按 mode（accept/reject）处理全部 word/*.xml，写出新副本，返回处理报告。"""
    src, dst = Path(src), Path(dst)
    with zipfile.ZipFile(src) as zin:
        entries = [(info, zin.read(info.filename)) for info in zin.infolist()]

    report = []
    out_entries = []
    for info, data in entries:
        name = info.filename
        if name.startswith("word/") and name.endswith(".xml"):
            try:
                root = etree.fromstring(data)
            except etree.XMLSyntaxError:
                out_entries.append((info, data))
                continue
            ins = len(root.findall(".//" + q("ins")))
            dele = len(root.findall(".//" + q("del")))
            if ins or dele:
                _process_root(root, mode)
                data = etree.tostring(
                    root, xml_declaration=True, encoding="UTF-8", standalone=True
                )
                report.append((name, ins, dele))
        out_entries.append((info, data))

    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info, data in out_entries:
            zout.writestr(info, data)
    return report


def _print_detect(path):
    counts = detect_revisions(path)
    if not counts:
        print("未检测到修订痕迹。")
        return 0
    total_ins = sum(v[0] for v in counts.values())
    total_del = sum(v[1] for v in counts.values())
    print(f"检测到未接受的修订：插入 {total_ins} 处、删除 {total_del} 处")
    for name, (ins, dele) in counts.items():
        print(f"  {name}: w:ins={ins} w:del={dele}")
    return 1


def _main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "detect":
        if len(argv) != 3:
            print("用法：accept_revisions.py detect <文件.docx>", file=sys.stderr)
            return 2
        return _print_detect(argv[2])
    if cmd in ("accept", "reject"):
        if len(argv) != 4:
            print(f"用法：accept_revisions.py {cmd} <源.docx> <输出.docx>", file=sys.stderr)
            return 2
        src, dst = argv[2], argv[3]
        report = process_docx(src, dst, cmd)
        total_ins = sum(v[0] for v in report)
        total_del = sum(v[1] for v in report)
        action = "接受" if cmd == "accept" else "拒绝"
        print(f"已{action}全部修订：插入 {total_ins} 处、删除 {total_del} 处")
        left = detect_revisions(dst)
        print(
            "处理结果："
            + ("无残留修订" if not left else f"仍有修订 {left}，请人工检查")
        )
        return 0 if not left else 1
    print(f"未知命令：{cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
