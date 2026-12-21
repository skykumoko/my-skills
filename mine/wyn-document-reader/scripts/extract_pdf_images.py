#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
extract_pdf_images —— 从 PDF 提取内嵌图片 + 生成 markdown 引用。

用于规划 PDF 里那些 markitdown 读不到的图（现状图、结构图、示意图等）。
提取后可以配合有视觉能力的模型查看。

用法：
    python extract_pdf_images.py "规划文本.pdf" -o ./assets
    python extract_pdf_images.py "规划文本.pdf" --markdown images.md
"""

import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional


@dataclass
class ImageInfo:
    filename: str
    page: int
    width: int
    height: int
    size_bytes: int
    fmt: str


def extract_images(pdf_path: Path, output_dir: Path, markdown_file: Optional[Path] = None) -> list[ImageInfo]:
    """提取 PDF 内嵌图片，每张存为单独文件。"""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        print("需要安装 PyMuPDF：pip install pymupdf", file=sys.stderr)
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    extracted: list[ImageInfo] = []
    md_refs: list[str] = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        images = page.get_images(full=True)

        for idx, img in enumerate(images):
            xref = img[0]
            try:
                base = doc.extract_image(xref)
            except Exception:
                continue

            data = base["image"]
            ext = base["ext"]
            w = base.get("width", 0)
            h = base.get("height", 0)

            fname = f"p{page_num + 1}_{idx + 1}.{ext}"
            (output_dir / fname).write_bytes(data)

            info = ImageInfo(fname, page_num + 1, w, h, len(data), ext)
            extracted.append(info)

            md_refs.append(f"![第{page_num + 1}页图片]({output_dir.name}/{fname})")
            print(f"  ✓ {fname} ({w}×{h}, {len(data):,} bytes)")

    doc.close()

    # 元数据
    meta = {"source": str(pdf_path), "total": len(extracted), "images": [asdict(m) for m in extracted]}
    (output_dir / "images_metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    if markdown_file and md_refs:
        md_content = f"# 图片提取：{pdf_path.name}\n\n" + "\n\n".join(md_refs)
        markdown_file.write_text(md_content, encoding="utf-8")
        print(f"\n📝 Markdown 引用已写入 {markdown_file}")

    print(f"\n✅ 共提取 {len(extracted)} 张图片到 {output_dir}/")
    return extracted


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="从 PDF 提取内嵌图片")
    parser.add_argument("pdf_path", type=Path, help="PDF 文件路径")
    parser.add_argument("-o", "--output", type=Path, default=Path("assets"), help="输出目录")
    parser.add_argument("--markdown", type=Path, help="生成 markdown 引用文件")
    args = parser.parse_args()

    if not args.pdf_path.is_file():
        print(f"文件不存在：{args.pdf_path}", file=sys.stderr)
        sys.exit(1)

    extract_images(args.pdf_path, args.output, args.markdown)
