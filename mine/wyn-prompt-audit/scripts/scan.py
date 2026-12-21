"""wyn-prompt-audit 阶段一扫描脚本。

用法: python scan.py <入口文件> [<入口文件> ...] [--no-follow]
  默认顺着 @引用 把被引用的 .md 文件一起纳入审查集；--no-follow 只扫传入的文件。
输出: 结构化扫描结果（UTF-8），供 SKILL.md 阶段二评估使用。只读，不修改任何文件。
"""
import os
import re
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8")

DIV = "=" * 50
SUB = "-" * 50
MAX_LINES = 40

AT_REF = re.compile(r"(?<![a-zA-Z0-9_.%+-])@([^\s'`\"<>|，。；、：！？（）【】]+)")
REL_REF = re.compile(r"(?<![\w/\\])\.{1,2}[/\\][^\s`)\"'|，。；、]+")
CODE_PATH = re.compile(r"`([^`\n]+)`")
WIN_ABS = re.compile(r"(?<![\w\\])(?:[A-Za-z]:\\|\\\\[\w.$-]+\\)[^\s`)\"'|，。；、]*")
HOME_ABS = re.compile(r"(?<![\w/])~[/\\][^\s`)\"'|，。；]*")
PLACEHOLDER = re.compile(r"[<{【]|YYYY|xx|XX|\*")
FILE_MENTION = re.compile(r"[^\s`|(（「『《》\"'，。；、：:]+\.(?:md|txt|py|ps1|bat|json|yaml|yml|sh)\b")
FOLDER_NUM = re.compile(r"\b\d{2}_[^\s/\\`|）)\"':：，。]{2,}")

NEG = re.compile(r"禁止|不要|不许|不得|严禁|不允许|never|do not|don't|forbidden|prohibited", re.I)
POS = re.compile(r"必须|一律|始终|总是|always|must|shall|强制|硬性", re.I)
VAGUE = re.compile(r"适当|酌情|必要时|视情况|根据需要|一般来说|通常|大概|可能需要|看情况|as needed|when necessary|appropriately|use your judgment|be careful", re.I)
ACTION = re.compile(r"调用|使用|查[^看]|检索|执行|运行|启动|切换到|读取")
XREF = re.compile(r"详见|见\s?§|参见|参考\s?§|见上方|见下方|使用方式见|见第\s?\d+\s?[节章条]")
FALLBACK_ROW = re.compile(r"都不匹配|其他|其它|else|default|以上都不是|兜底", re.I)
NOISE = re.compile(r"直接调用.*工具|输入.*关键词|关键词要|要具体|要专业|多用.*术语|搜索关键词即可|认真|仔细")
CONSTRAINT = re.compile(r"禁止|必须|不要|不得|优先|为准|一律")

CLIENT_TOOLS = re.compile(
    r"present_files|mcp__\w+|\bWebSearch\b|\bWebFetch\b|\bTodoWrite\b|artifact-preview|verifier-hub"
    r"|\bGlob\b|\bGrep\b(?!\s*检索)|Read 工具|Bash 工具|Task 工具|computer-use|claude-in-chrome"
)
AT_FALLBACK = re.compile(r"看不到.{0,20}(正文|内容)|用工具.{0,6}读|未自动注入|没有自动注入|读不到")
NEEDS_VISION = re.compile(r"图片|图件|截图|扫描件|OCR|视觉|看图|读图")
NEEDS_WEB = re.compile(r"联网|网络检索|网络搜索|上网|在线搜索")
NEEDS_KB = re.compile(r"知识库|MCP")
SELF_CHECK_VISION = re.compile(r"(无法|不能|不支持).{0,6}(查看|读|识别).{0,4}(图|图片)|能力自检")
SELF_CHECK_WEB = re.compile(r"(无法|不能|不支持).{0,6}联网|能力自检")
SELF_CHECK_KB = re.compile(r"(无法|不能|没有).{0,6}(知识库|MCP)|能力自检")
COMMON_BLOCK = re.compile(r"<!-- 通用规则 开始.*?<!-- 通用规则 结束 -->", re.S)


def read(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def show(items, fmt=lambda x: x):
    items = list(items)
    for it in items[:MAX_LINES]:
        print("    " + fmt(it))
    if len(items) > MAX_LINES:
        print(f"    ……另有 {len(items) - MAX_LINES} 条未列出")


def grep(lines, pattern):
    return [(i, l.strip()) for i, l in enumerate(lines, 1) if pattern.search(l)]


def looks_like_path(s):
    if PLACEHOLDER.search(s) or " " in s.strip():
        return False
    return ("/" in s or "\\" in s) and not s.startswith(("http", "--"))


def resolve(base_dir, ref):
    ref = ref.rstrip(",;。，；）)")
    if WIN_ABS.fullmatch(ref) or re.match(r"[A-Za-z]:\\|\\\\", ref):
        return ref, ref
    if ref.startswith("~"):
        return ref, os.path.expanduser(ref)
    return ref, os.path.normpath(os.path.join(base_dir, ref))


def exists(target):
    if target.startswith(("\\\\", "//")):
        return "网络路径，未检查"
    return "FOUND" if os.path.exists(target) else "NOT FOUND"


def find_below(base_dir, ref, limit=20000):
    """省略了上级目录的简写路径：在 base_dir 子目录中查找结尾匹配的位置。"""
    tail = os.path.normpath(ref.rstrip("/\\")).lower()
    seen = 0
    for root, dirs, files in os.walk(base_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in dirs + files:
            seen += 1
            full = os.path.join(root, name)
            if os.path.normpath(full).lower().endswith(os.sep + tail):
                return os.path.relpath(full, base_dir)
            if seen > limit:
                return None
    return None


def collect_set(entries, follow):
    order, seen, queue = [], set(), [os.path.abspath(e) for e in entries]
    while queue:
        p = queue.pop(0)
        if os.path.normcase(os.path.realpath(p)) in seen or not os.path.isfile(p):
            continue
        seen.add(os.path.normcase(os.path.realpath(p)))
        order.append(p)
        if not follow:
            continue
        base = os.path.dirname(p)
        for m in AT_REF.finditer(read(p)):
            ref = m.group(1)
            if PLACEHOLDER.search(ref):
                continue
            ref, target = resolve(base, ref)
            if target.startswith(("\\\\", "//")):
                continue
            if target.lower().endswith(".md") and os.path.isfile(target):
                queue.append(target)
    return order


def find_template(path):
    d = os.path.dirname(path)
    for _ in range(6):
        cand = os.path.join(d, "_template", "AGENTS.md")
        if os.path.isfile(cand) and os.path.abspath(cand) != os.path.abspath(path):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def scan_file(path, text, lines):
    base = os.path.dirname(path)
    print(f"\n{SUB}\n  文件: {path}\n{SUB}")

    print("\n  [1] 基础信息")
    n_sec = len(grep(lines, re.compile(r"^#{1,4} ")))
    n_tab = len(grep(lines, re.compile(r"^\|")))
    n_code = len(grep(lines, re.compile(r"^```")))
    print(f"    行数 {len(lines)} ｜ 字符数 {len(text)} ｜ 章节 {n_sec} ｜ 表格行 {n_tab} ｜ 代码块标记 {n_code}")

    print("\n  [2] 路径与引用")
    refs = []
    for i, l in enumerate(lines, 1):
        spans = []
        for m in CODE_PATH.finditer(l):
            s = m.group(1).strip()
            if re.match(r"[A-Za-z]:\\|\\\\", s):
                if not s.startswith("\\\\") and not os.path.exists(s):
                    s = s.split(" ")[0]
                refs.append((i, "绝对", s))
                spans.append(m.span())
            elif looks_like_path(s) and not s.startswith(("./", "../", "~", "@")):
                refs.append((i, "代码内路径", s))
        in_span = lambda m: any(a <= m.start() < b for a, b in spans)
        for m in AT_REF.finditer(l):
            if not PLACEHOLDER.search(m.group(1)):
                refs.append((i, "@引用", m.group(1)))
        for m in REL_REF.finditer(l):
            refs.append((i, "相对", m.group(0)))
        for m in WIN_ABS.finditer(l):
            if not in_span(m):
                refs.append((i, "绝对", m.group(0)))
        for m in HOME_ABS.finditer(l):
            refs.append((i, "~路径", m.group(0)))
    uniq, dedup = [], set()
    for i, kind, ref in refs:
        if (i, ref) not in dedup:
            dedup.add((i, ref))
            uniq.append((i, kind, ref))
    if not uniq:
        print("    （无路径引用）")
    else:
        def fmt(x):
            i, kind, ref = x
            shown, target = resolve(base, ref)
            status = exists(target)
            if status == "NOT FOUND" and kind == "代码内路径":
                below = find_below(base, ref)
                if below:
                    status = f"简写，实际位于 {below}"
            return f"L{i} [{kind}] {shown} → {status}"
        show(uniq, fmt)
    abs_count = sum(1 for _, k, _ in uniq if k in ("绝对", "~路径"))
    print(f"    绝对路径/~路径共 {abs_count} 处（是否合规以文件自身声明的路径规则为准）")

    print("\n  [3] 提及的文件名")
    mentions = sorted({m.group(0) for m in FILE_MENTION.finditer(text)})
    show(mentions) if mentions else print("    （未提及其他文件）")

    print("\n  [4] 带编号的文件夹名")
    folders = sorted({m.group(0) for m in FOLDER_NUM.finditer(text)
                      if not re.search(r"\.\w{2,4}$|[【」「]", m.group(0))})
    if not folders:
        print("    （无）")
    else:
        show(folders, lambda f: f"{f}（出现 {text.count(f)} 次）")
        by_num = defaultdict(set)
        for f in folders:
            by_num[f[:2]].add(f)
        conflicts = {k: v for k, v in by_num.items() if len(v) > 1}
        for k, v in conflicts.items():
            print(f"    [!!] 编号 {k} 对应多个名称: {'、'.join(sorted(v))}")
        if not conflicts:
            print("    [OK] 无编号冲突")

    print("\n  [5] 矛盾信号（禁止类 / 强制类）")
    neg, pos = grep(lines, NEG), grep(lines, POS)
    print(f"    禁止类 {len(neg)} 条，强制类 {len(pos)} 条")
    show(neg, lambda x: f"禁 L{x[0]}: {x[1]}")
    show(pos, lambda x: f"强 L{x[0]}: {x[1]}")

    print("\n  [6] 歧义信号")
    vague = grep(lines, VAGUE)
    show(vague, lambda x: f"L{x[0]}: {x[1]}") if vague else print("    [OK] 未发现模糊表述")

    print("\n  [7] 动作指令与跨章节引用")
    show(grep(lines, ACTION), lambda x: f"动作 L{x[0]}: {x[1]}")
    xr = grep(lines, XREF)
    show(xr, lambda x: f"跳转 L{x[0]}: {x[1]}") if xr else print("    （无跨章节引用）")

    print("\n  [8] 判定表")
    rows = [(i, l) for i, l in grep(lines, re.compile(r"^\|.*\|.*\|")) if not re.match(r"^\|[\s:|-]+\|$", l)]
    if not rows:
        print("    （无表格）")
    else:
        fb = [(i, l) for i, l in rows if FALLBACK_ROW.search(l)]
        print(f"    表格内容 {len(rows)} 行；" + ("有兜底行:" if fb else "[?] 未发现显式兜底行"))
        show(fb, lambda x: f"L{x[0]}: {x[1]}")

    print("\n  [9] 常识模式（疑似教模型做默认行为）")
    noise = grep(lines, NOISE)
    show(noise, lambda x: f"L{x[0]}: {x[1]}") if noise else print("    [OK] 未发现")

    print("\n  [10] 文件内重复约束")
    norm = defaultdict(list)
    for i, l in enumerate(lines, 1):
        if CONSTRAINT.search(l):
            key = re.sub(r"^[\s>*#|\-\d.]+|[*|]", "", l).strip()
            if len(key) >= 8:
                norm[key].append(i)
    dups = [(k, v) for k, v in norm.items() if len(v) > 1]
    show(dups, lambda x: f"\"{x[0]}\" → L{','.join(map(str, x[1]))}") if dups else print("    [OK] 无完全重复的约束语句")

    print("\n  [11] 多客户端兼容性")
    at_lines = [i for i, kind, _ in uniq if kind == "@引用"]
    if at_lines:
        has_fb = bool(AT_FALLBACK.search(text))
        print(f"    @引用 {len(at_lines)} 处；"
              + ("[OK] 有「读不到就用工具读取」类兜底说明" if has_fb else "[!!] 未发现兜底说明（非 Claude Code 客户端不会展开 @）"))
    else:
        print("    （无 @引用）")
    tools = grep(lines, CLIENT_TOOLS)
    if tools:
        print("    [!] 疑似客户端专有工具名:")
        show(tools, lambda x: f"L{x[0]}: {x[1]}")
    else:
        print("    [OK] 未发现客户端专有工具名")
    for label, need, check in (("看图", NEEDS_VISION, SELF_CHECK_VISION),
                               ("联网", NEEDS_WEB, SELF_CHECK_WEB),
                               ("知识库", NEEDS_KB, SELF_CHECK_KB)):
        hits = grep(lines, need)
        if hits:
            ok = bool(check.search(text))
            print(f"    涉及「{label}」{len(hits)} 行（首次 L{hits[0][0]}）；"
                  + ("[OK] 有能力不足时的说明" if ok else "[?] 本文件未见能力不足时的处理说明（审查集入口文件已有则视为覆盖）"))
    block = COMMON_BLOCK.search(text)
    if block:
        tpl = find_template(path)
        if not tpl:
            print("    通用规则段：未找到 _template/AGENTS.md，无法比对")
        else:
            tb = COMMON_BLOCK.search(read(tpl))
            same = tb is not None and tb.group(0) == block.group(0)
            print(f"    通用规则段 vs {tpl}: " + ("[OK] 一致" if same else "[!!] 不一致"))


def scan_set(files, texts):
    print(f"\n{SUB}\n  [12] 跨文件扫描（审查集共 {len(files)} 个文件）\n{SUB}")
    where = defaultdict(list)
    for p in files:
        for i, l in enumerate(texts[p].splitlines(), 1):
            if CONSTRAINT.search(l):
                key = re.sub(r"^[\s>*#|\-\d.]+|[*|]", "", l).strip()
                if len(key) >= 8:
                    where[key].append(f"{os.path.basename(p)}:L{i}")
    cross = [(k, v) for k, v in where.items() if len({x.split(':')[0] for x in v}) > 1]
    print("\n  跨文件重复的约束语句（需确认哪一处是权威定义）:")
    show(cross, lambda x: f"\"{x[0]}\" → {'、'.join(x[1])}") if cross else print("    [OK] 无")
    print("\n  各文件禁止/强制类指令合计（阶段二逐对比较跨文件冲突）:")
    for p in files:
        ls = texts[p].splitlines()
        print(f"    {os.path.basename(p)}: 禁止 {len(grep(ls, NEG))} ／ 强制 {len(grep(ls, POS))}")


def main():
    args = [a for a in sys.argv[1:] if a != "--no-follow"]
    if not args:
        print(__doc__)
        sys.exit(1)
    if len(args) > 1:
        for entry in args:
            print(f"{DIV}\n独立审查集：{entry}")
            scan_entries([entry], "--no-follow" not in sys.argv)
    else:
        scan_entries(args, "--no-follow" not in sys.argv)


def scan_entries(args, follow):
    files = collect_set(args, follow=follow)
    print(f"{DIV}\n  提示词审查扫描\n{DIV}")
    for a in args:
        print(f"  入口: {a} → {'OK' if os.path.isfile(a) else 'NOT FOUND'}")
    if not files:
        print("没有找到任何有效文件，退出。")
        sys.exit(1)
    print("  审查集（入口 + @引用链）:")
    for p in files:
        print(f"    - {p}")
    texts = {p: read(p) for p in files}
    for p in files:
        scan_file(p, texts[p], texts[p].splitlines())
    if len(files) > 1:
        scan_set(files, texts)
    print(f"\n{DIV}\n  扫描完成。以上数据供阶段二评估使用。\n{DIV}")


if __name__ == "__main__":
    main()
