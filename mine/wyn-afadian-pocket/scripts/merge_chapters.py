# -*- coding: utf-8 -*-
"""把一章一个 md 的文件夹合并成一篇文章。

规则：
- 每个文件只取第一个代码块作为正文；
- 代码块上面的一行作为二级标题（不使用一级标题）；
- 按文件内「目录(n / 总数)」的编号排序、去重；
- 原文单换行 -> 空一行（2 个换行），段落空行 -> 空两行（3 个换行）；
- 输出到文件夹的上一级，文件名为「文件夹名（合集）.md」。

用法：
    python merge_chapters.py "章节文件夹路径"
"""

import re
import argparse
from collections import Counter
import sys

sys.dont_write_bytecode = True
from private_paths import outside_skill


def parse_clipping(path):
    text = path.read_text(encoding="utf-8")

    m = re.search(r"目录\(\s*(\d+)\s*/\s*", text)
    fences = list(re.finditer(r"^```[^\n]*\n(.*?)^```", text, re.S | re.M))
    if not m or not fences:
        return None

    first = fences[0]
    lines = [l.strip() for l in text[: first.start()].splitlines() if l.strip()]
    if not lines:
        return None
    title = lines[-1]
    if title.startswith("目录") or title == "分享":
        return None

    body = first.group(1).strip("\n")
    return int(m.group(1)), title, body


def spread(body):
    """单换行 -> 空一行，段落空行 -> 空两行。"""
    return re.sub(r"\n+", lambda m: "\n" * (len(m.group()) + 1), body)


def story_name(title):
    return re.split(r"[（(]", title, maxsplit=1)[0].strip()


def main():
    ap = argparse.ArgumentParser(description="按章节顺序合并本地 Markdown。")
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--output", help="合集文件名，位于章节文件夹的上一级")
    args = ap.parse_args()
    raw = args.folder or input("章节目录：")
    folder = outside_skill(raw.strip().strip('"').strip("'"))

    if not folder.is_dir():
        print(f"找不到文件夹：{folder}")
        raise SystemExit(1)

    chapters, skipped = [], []
    for path in sorted(folder.glob("*.md")):
        if path.name.endswith("（合集）.md"):
            continue
        parsed = parse_clipping(path)
        if parsed is None:
            skipped.append(path.name)
        else:
            chapters.append((*parsed, path.name))

    if not chapters:
        print("没有找到可合并的文件（需要包含「目录(n / 总数)」和至少一个代码块）。")
        raise SystemExit(1)

    names = {story_name(title) for _, title, _, _ in chapters}
    if len(names) != 1:
        print("发现多篇不同的文章，已停止。")
        print("请把不同文章的章节分开放进各自的文件夹。")
        raise SystemExit(1)

    chapters.sort(key=lambda x: x[0])
    seen, unique, duplicates = set(), [], []
    for idx, title, body, filename in chapters:
        if idx in seen:
            duplicates.append(filename)
            continue
        seen.add(idx)
        unique.append((idx, title, body, filename))

    idxs = [c[0] for c in unique]
    gaps = [i for i in range(min(idxs), max(idxs) + 1) if i not in seen]

    before = Counter()
    after = Counter()
    for _, _, body, _ in unique:
        before.update(len(r) for r in re.findall(r"\n+", body))
        after.update(len(r) for r in re.findall(r"\n+", spread(body)))

    out = outside_skill(args.output or folder.parent / f"{folder.name}（合集）.md")
    if out.parent != folder.parent or out.suffix.lower() != ".md":
        ap.error("合集必须是章节目录上一级的 Markdown 文件")
    lines = []
    for _, title, body, _ in unique:
        lines += ["## " + title, "", spread(body), ""]
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")

    print(f"章节：{len(unique)} 章，编号 {min(idxs)}–{max(idxs)}")
    if gaps:
        print("缺号：", gaps)
    if duplicates:
        print("重复跳过：", len(duplicates))
    if skipped:
        print("不是章节文件、已跳过：", len(skipped))
    print(f"换行：单行 {before.get(1, 0)} 处 -> 空一行；段落 {before.get(2, 0)} 处 -> 空两行")
    print("已生成本地合集。")


if __name__ == "__main__":
    main()
