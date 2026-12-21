#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
wyn-document-reader —— 国土空间规划项目文件读取工具。

支持格式：.docx / .xlsx / .pptx / .pdf
- xlsx：自制逻辑（合并单元格填充 + 坐标标注）
- docx / pptx / pdf：调用 markitdown / pymupdf4llm 等
- --heavy：高质量模式（多工具合并）
- --extract-images：提取 PDF 内嵌图片

子命令：
    main.py list  [--project DIR]
    main.py read <名字> [--project DIR] [--sheet 名称] [--slide 页码] [--heavy] [--extract-images [--out DIR]]
                 [--accept-revisions | --reject-revisions]

约定：
    - 源文件放 01_指导文件 / 02_基础资料 / 04_过程文件，AI 衍生的镜像落 03_分析文件，前缀 [ai处理XXX]（XXX = WORD/EXCEL/PPT/PDF）
"""

import sys
import argparse
import tempfile
from pathlib import Path

import io

try:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


# --------------------------------------------------------------------------- #
# AI 可读的错误标记
# --------------------------------------------------------------------------- #
def _error(msg: str, advice: str = ""):
    """输出 AI 可读的错误标记。Claude 读到 stderr 里的 [AI_ERROR] 时应告知用户。"""
    print(f"\n[AI_ERROR] {msg}", file=sys.stderr)
    if advice:
        print(f"[AI_ADVICE] {advice}", file=sys.stderr)


def _alert(msg: str):
    """输出 AI 可读的告警标记（不阻断，但需注意）。"""
    print(f"\n[AI_ALERT] {msg}", file=sys.stderr)


def _check_output_quality(md: str, src_name: str, src_size: int = 0) -> bool:
    """检查转换输出质量。有问题打 [AI_ALERT]，返回 False。"""
    if not md or not md.strip():
        _error(f"文件「{src_name}」读取结果为空",
               "可能是文件损坏、格式不支持或缺少依赖。")
        return False
    content = md.strip()
    # 大文件但输出极短 → 可能转换不完全
    if src_size > 50 * 1024 and len(content) < 100:
        _alert(f"文件「{src_name}」体积较大（{src_size / 1024:.0f}KB）"
               f"但读取结果仅 {len(content)} 字符，可能转换不完全。"
               "建议尝试 --heavy 高质量模式。")
    return True

from read_xlsx import xlsx_to_md, xlsx_list_sheets
from read_docx import docx_to_md
from read_pptx import pptx_to_md
from read_pdf import pdf_to_md
from extract_pdf_images import extract_images
from accept_revisions import detect_revisions, process_docx

SOURCE_DIRS = ["01_指导文件", "02_基础资料", "04_过程文件"]
MIRROR_DIR = "03_分析文件"
READABLE_EXT = {".docx", ".xlsx", ".pptx", ".pdf"}
ALL_LISTED_EXT = {".docx", ".xlsx", ".pptx", ".pdf", ".doc", ".md", ".txt"}


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #
def _update_mirror_slide(mirror_path: Path, slide_num: int, new_md: str):
    """替换镜像文件中指定幻灯片的内容块。"""
    import re
    text = mirror_path.read_text(encoding="utf-8")

    pattern = re.compile(
        rf'(\n*)<!-- Slide number: {slide_num} -->.*?(?=<!-- Slide number: \d+ -->|\Z)',
        re.DOTALL,
    )
    match = pattern.search(text)
    if match:
        leading = match.group(1) or "\n\n"
        text = text[: match.start()] + leading + new_md.strip() + "\n\n" + text[match.end() :]
    else:
        text = text.rstrip() + "\n\n" + new_md.strip() + "\n"

    mirror_path.write_text(text, encoding="utf-8")


def find_project_root(start: Path) -> Path:
    cur = start.resolve()
    for d in [cur, *cur.parents]:
        if (d / "02_基础资料").is_dir():
            return d
    return start.resolve()


def list_source_files(root: Path):
    out = []
    for sub in SOURCE_DIRS:
        d = root / sub
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() in ALL_LISTED_EXT:
                out.append(f)
    return out


def match_source(root: Path, name: str):
    name = name.strip().lower()
    candidates = []
    for sub in SOURCE_DIRS:
        d = root / sub
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if f.is_file() and f.suffix.lower() in READABLE_EXT:
                stem = f.stem.lower()
                if name == stem or name in stem or stem in name:
                    candidates.append(f)
    exact = [c for c in candidates if c.stem.lower() == name]
    if len(exact) == 1:
        return exact[0], candidates
    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #
def cmd_list(args):
    root = Path(args.project).resolve() if args.project else find_project_root(Path.cwd())
    files = list_source_files(root)
    print(f"项目根：{root}")
    print(f"可读源文件（共 {len(files)} 个；docx/xlsx/pptx/pdf 可用 read 读取）：")
    print()
    cur_dir = None
    for f in files:
        d = f.parent.name
        if d != cur_dir:
            print(f"[{d}]")
            cur_dir = d
        tag = f.suffix.lower().lstrip(".")
        readable = "  ✓read" if f.suffix.lower() in READABLE_EXT else "       "
        print(f"  {readable}  ({tag})  {f.name}")
    return 0


def cmd_read(args):
    root = Path(args.project).resolve() if args.project else find_project_root(Path.cwd())

    # 定位源文件
    direct = Path(args.name)
    if direct.is_file() and direct.suffix.lower() in READABLE_EXT:
        src = direct.resolve()
    else:
        src, candidates = match_source(root, args.name)
        if src is None:
            if not candidates:
                print(f"[未找到] 没有匹配 \"{args.name}\" 的 docx/xlsx/pptx/pdf 文件。",
                      file=sys.stderr)
                print("传文件名（在项目里找）或完整路径均可；或先 `list` 看有哪些。",
                      file=sys.stderr)
            else:
                print(f"[多个匹配] \"{args.name}\" 匹配到 {len(candidates)} 个，请用更精确的名字：",
                      file=sys.stderr)
                for c in candidates:
                    print(f"  - {c.name}", file=sys.stderr)
            return 2

    ext = src.suffix.lower()

    if args.sheet is not None and (ext != ".xlsx" or not args.sheet or args.list_sheets):
        _error("--sheet 需要指定 Excel 的工作表名，且不能与 --list-sheets 同用。")
        return 2
    if args.slide is not None and (ext != ".pptx" or args.slide < 1):
        _error("--slide 仅适用于 PPTX，页码从 1 开始。")
        return 2
    if (args.accept_revisions or args.reject_revisions) and ext != ".docx":
        _error("修订选项仅适用于 DOCX。")
        return 2
    if args.out and not args.extract_images:
        _error("--out 仅用于 --extract-images。")
        return 2
    # 图片提取模式（仅 PDF）
    if args.extract_images:
        if ext != ".pdf":
            print(f"[不支持] 图片提取仅支持 PDF 格式。", file=sys.stderr)
            return 2
        if args.out:
            out_dir = Path(args.out).resolve()
        elif (root / "02_基础资料").is_dir():
            out_dir = root / MIRROR_DIR
        else:
            print("[需要 --out] 当前目录不是含 02_基础资料 的项目，请用 --out 指定图片保存文件夹。",
                  file=sys.stderr)
            return 2
        img_dir = out_dir / f"{src.stem}_图片"
        md_ref = out_dir / f"{src.stem}_图片引用.md"
        extract_images(src, img_dir, md_ref)
        return 0

    # 普通读取
    heavy = args.heavy

    # xlsx 预览模式：只列 sheet 名称，不读数据
    if args.list_sheets:
        if ext != ".xlsx":
            print(f"[不支持] --list-sheets 仅支持 xlsx 格式。", file=sys.stderr)
            return 2
        print(xlsx_list_sheets(src))
        return 0

    revision_mode = None
    if ext == ".docx":
        rev = detect_revisions(src)
        if not rev:
            md = docx_to_md(src, heavy=heavy)
        elif args.accept_revisions or args.reject_revisions:
            revision_mode = "accept" if args.accept_revisions else "reject"
            with tempfile.TemporaryDirectory(prefix="document_reader_rev_") as tmpdir:
                read_src = Path(tmpdir) / src.name
                process_docx(src, read_src, revision_mode)
                if detect_revisions(read_src):
                    _error("处理后仍有未解决的修订，已停止转录，请人工核对。")
                    return 2
                md = docx_to_md(read_src, heavy=heavy)
        else:
            ins, deleted = map(sum, zip(*rev.values()))
            _error(f"文件「{src.name}」含未接受的修订：插入 {ins} 处、删除 {deleted} 处。",
                   "请确认读取修订后内容（--accept-revisions）还是修订前内容（--reject-revisions）。")
            return 2
    elif ext == ".xlsx":
        try:
            md = xlsx_to_md(src, only_sheet=args.sheet)
        except ValueError as err:
            _error(str(err))
            return 2
    elif ext == ".pptx":
        md = pptx_to_md(src, heavy=heavy, only_slide=args.slide)
    elif ext == ".pdf":
        md = pdf_to_md(src, heavy=heavy)
    else:
        print(f"[不支持] {src.name} 不支持的格式。", file=sys.stderr)
        return 2

    if md and md.startswith("[错误]"):
        _error(md)
        return 2

    # 输出质量检查（单 sheet/slide 模式跳过文件大小比对）
    partial = bool(args.sheet or args.slide)
    if not _check_output_quality(md, src.name, 0 if partial else src.stat().st_size):
        return 2

    # 写镜像
    mirror_path = None
    if (root / "02_基础资料").is_dir() and src.is_relative_to(root):
        try:
            mirror_dir = root / MIRROR_DIR
            mirror_dir.mkdir(exist_ok=True)
            type_tag = {".docx": "WORD", ".xlsx": "EXCEL", ".pptx": "PPT", ".pdf": "PDF"}.get(ext, "")
            suffix = f"_{args.sheet}" if args.sheet else ""
            mirror_path = mirror_dir / f"[ai处理{type_tag}]{src.stem}{suffix}.md"
            if args.slide:
                if mirror_path.exists() and "<!-- Slide number:" in md:
                    _update_mirror_slide(mirror_path, args.slide, md)
                else:
                    mirror_path = None
            else:
                mirror_path.write_text(md, encoding="utf-8")
        except Exception as e:
            print(f"[警告] 镜像写入失败（不影响读取）：{e}", file=sys.stderr)

    try:
        shown = src.relative_to(root)
    except ValueError:
        shown = src
    mode_tag = "高质量" if heavy else "快速"
    print(f"<<< [{mode_tag}] 已读取源文件：{shown} >>>")
    if revision_mode:
        action = "接受" if revision_mode == "accept" else "拒绝"
        print(f"<<< [修订] 原文含修订痕迹，已按{action}全部修订后的内容读取（原文件未修改） >>>")
    if mirror_path:
        print(f"<<< 镜像：{mirror_path.relative_to(root)} >>>")
    print()
    print(md)
    return 0


def main():
    parser = argparse.ArgumentParser(prog="wyn-document-reader", description="国土空间规划项目文件读取工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="列出项目可读源文件")
    p_list.add_argument("--project", help="项目根目录（默认自动向上探测）")
    p_list.set_defaults(func=cmd_list)

    p_read = sub.add_parser("read", help="读取并转换源文件为 markdown")
    p_read.add_argument("name", help="源文件名（可模糊匹配）")
    p_read.add_argument("--project", help="项目根目录（默认自动向上探测）")
    p_read.add_argument("--sheet", help="只读 xlsx 的指定 sheet")
    p_read.add_argument("--slide", type=int, help="只读 pptx 的指定幻灯片页码，已有镜像时局部更新")
    p_read.add_argument("--list-sheets", action="store_true", help="列出 xlsx 所有 sheet 名称和行列数（不读数据）")
    p_read.add_argument("--heavy", action="store_true", help="高质量模式（多工具合并，仅 pdf/docx/pptx）")
    rev_group = p_read.add_mutually_exclusive_group()
    rev_group.add_argument("--accept-revisions", action="store_true",
                           help="docx 含未接受修订时，先接受全部修订再读取（原文件不改）")
    rev_group.add_argument("--reject-revisions", action="store_true",
                           help="docx 含未接受修订时，先拒绝全部修订再读取（原文件不改）")
    p_read.add_argument("--extract-images", action="store_true", help="提取 PDF 内嵌图片（仅 pdf）")
    p_read.add_argument("--out", help="--extract-images 的保存文件夹（默认：含 02_基础资料 的项目存 03_分析文件，其他情况必须指定）")
    p_read.set_defaults(func=cmd_read)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    try:
        main()
    except ImportError as e:
        _error(f"缺少依赖：{e.name}",
               "请运行当前目录下的 setup.bat 安装所需组件（markitdown / openpyxl / pymupdf 等）。")
        sys.exit(1)
    except Exception as e:
        _error(f"运行异常：{type(e).__name__}: {e}",
               "可能是文件损坏或格式特殊。尝试用 --heavy 模式，或检查文件是否被其他程序占用。")
        sys.exit(1)
