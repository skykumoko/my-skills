# -*- coding: utf-8 -*-
"""核对一个收录根目录下每篇的章节完整性与合集质量。

用法：
    python verify_folders.py "<收录根目录>"

输出每篇的文件数、编号范围、缺号、重复、合集标题数量与是否混入界面文字。
"""

import re
import sys
from pathlib import Path

END_MARKERS = ("分享", "向前翻", "向后翻")
SKIP_DIRS = {"Scripts", "Clippings"}


def main():
    root = Path(sys.argv[1])
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if folder.name.startswith(".") or folder.name in SKIP_DIRS:
            continue
        files = [f for f in sorted(folder.glob("*.md"))
                 if not f.name.endswith("（合集）.md")]
        rows, bad = [], []
        for f in files:
            t = f.read_text(encoding="utf-8")
            m = re.search(r"目录\(\s*(\d+)\s*/\s*\d+\s*\)", t)
            fences = list(re.finditer(r"^```[^\n]*\n(.*?)^```", t, re.S | re.M))
            if not m or not fences:
                bad.append(f.name + ":PARSE")
                continue
            idx = int(m.group(1))
            body = fences[0].group(1).strip("\n")
            if body.rstrip().endswith("展开"):
                bad.append(f.name + ":UNEXPANDED")
            for line in body.splitlines():
                s = line.strip()
                if s in END_MARKERS or s.startswith("￥") or s.startswith("你可以查看该"):
                    bad.append(f.name + ":JUNK")
                    break
            if len(body) < 300 and body.strip() != "缺失":
                bad.append(f.name + ":SHORT")
            rows.append(idx)

        rows.sort()
        gaps = ([i for i in range(min(rows), max(rows) + 1) if i not in set(rows)]
                if rows else [])
        merged = folder.parent / f"{folder.name}（合集）.md"
        if merged.exists():
            mt = merged.read_text(encoding="utf-8")
            h1 = len(re.findall(r"^# ", mt, re.M))
            h2 = len(re.findall(r"^## ", mt, re.M))
            mok = "HAS-H1" if h1 else ("OK" if h2 == len(set(rows)) else "COUNT-MISMATCH")
        else:
            h1 = h2 = -1
            mok = "NO-MERGED"
        print(f"{folder.name}: files={len(rows)} "
              f"idx={min(rows) if rows else '-'}-{max(rows) if rows else '-'} "
              f"gaps={gaps} dup={len(rows) - len(set(rows))} "
              f"merged_h1={h1} merged_h2={h2} {mok}")
        for b in bad[:5]:
            print("   FLAG", b)


if __name__ == "__main__":
    main()
