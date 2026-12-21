# -*- coding: utf-8 -*-
import argparse
import json
import random
import re
import subprocess
import tempfile
import sys
import time
from datetime import date, datetime
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent

sys.dont_write_bytecode = True
from login import session
from private_paths import VAULT, check_page, outside_skill


def log(msg):
    print(msg, flush=True)


def expand(page):
    for name in ("展开", "展开全文", "展开小说", "查看全文"):
        loc = page.get_by_text(name, exact=True)
        for i in range(min(loc.count(), 3)):
            try:
                loc.nth(i).click(timeout=2000)
                page.wait_for_timeout(1500)
                return True
            except Exception:
                continue
    return False


INDEX_RE = re.compile(r"目录\(\s*(\d+)\s*/\s*(\d+)\s*\)")
COMMENT_RE = re.compile(r"评论\s*\d*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
END_MARKERS = ("分享", "向前翻", "向后翻")


def parse_chapter(text):
    m = INDEX_RE.search(text)
    if not m:
        return None
    idx, total = int(m.group(1)), int(m.group(2))

    if not 1 <= idx <= total:
        return None
    lines = text[m.end():].splitlines()
    nonempty = [(i, l.strip()) for i, l in enumerate(lines) if l.strip()]
    if not nonempty:
        return None

    title, start = None, None
    for pos, (i, s) in enumerate(nonempty[:8]):
        if DATE_RE.match(s) and pos + 1 < len(nonempty):
            title, start = nonempty[pos + 1][1], nonempty[pos + 1][0]
            break
    if title is None:
        title, start = nonempty[0][1], nonempty[0][0]

    end = len(lines)
    for k in range(start + 1, len(lines)):
        s = lines[k].strip()
        if (s in END_MARKERS or s.startswith("你可以查看该")
                or s.startswith("￥") or COMMENT_RE.match(s)):
            end = k
            break

    body = "\n".join(lines[start + 1:end]).strip("\n")
    return idx, total, title, body


def find_next(page):
    loc = page.get_by_text("向后翻", exact=True)
    if not loc.count():
        return None
    try:
        return loc.first.evaluate(
            "e => { const a = e.closest('a'); return a ? a.href : null; }"
        )
    except Exception:
        return None


def load_chapter(page, url):
    for attempt in range(6):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            log(f"  加载超时，第 {attempt + 1} 次重试…")
            page.wait_for_timeout(3000 * (attempt + 1))
            continue
        try:
            check_page(page.url)
            page.wait_for_function(
                "document.body && document.body.innerText.includes('目录')",
                timeout=30000,
            )
        except Exception:
            log(f"  页面未就绪，第 {attempt + 1} 次重试…")
            page.wait_for_timeout(3000 * (attempt + 1))
            continue
        page.wait_for_timeout(1500 + attempt * 1500)
        expand(page)
        page.wait_for_timeout(1500)
        parsed = parse_chapter(page.locator("body").inner_text())
        if parsed and parsed[3].strip() and not parsed[3].rstrip().endswith(("展开", "展开全文", "展开小说", "查看全文")):
            return parsed
        log(f"  解析失败或正文未展开，第 {attempt + 1} 次重试…")
        page.wait_for_timeout(3000 * (attempt + 1))
    return None


def load_state(path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_state(path, state):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(path)


def story_folder(root, prefix, active_folder, active_prefix):
    """同一篇沿用现有文件夹；新篇重名则加序号。"""
    if active_folder and active_prefix == prefix and (root / active_folder).is_dir():
        return active_folder
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", prefix).strip(" .")[:100].rstrip(" .") or "untitled"
    if re.fullmatch(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", base, re.I):
        base = "_" + base
    cand, n = base, 2
    while (root / cand).exists() or (root / f"{cand}（合集）.md").exists():
        cand = f"{base}-{n}"
        n += 1
    return cand


def merge_story(folder):
    """合并一篇，并把合集命名为「文件夹名（合集）.md」。"""
    target = folder.parent / f"{folder.name}（合集）.md"
    subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "merge_chapters.py"), str(folder),
         "--output", str(target)], check=True, stdout=subprocess.DEVNULL)
    return target


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start")
    ap.add_argument("--out", default=str(VAULT))
    ap.add_argument("--state", help="每个专辑用独立的本地断点文件")
    ap.add_argument("--limit", type=int, default=0, help="最多保存多少章，0 表示不限制")
    args = ap.parse_args()

    root = outside_skill(args.out)
    root.mkdir(parents=True, exist_ok=True)
    state_path = outside_skill(args.state or root / ".afdian_state.json")
    if state_path.name.lower() == "auth.json" or state_path.suffix.lower() != ".json":
        ap.error("请使用独立的 JSON 断点文件")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    check_page(args.start)
    if args.limit < 0:
        ap.error("--limit 不能为负")
    state = load_state(state_path)
    if not isinstance(state, dict) or (state_path.exists() and not {'next_url', 'last_idx'} <= state.keys()):
        ap.error('已有文件无法识别为断点，请使用新路径。')
    if state and state.get("start") not in (None, args.start):
        ap.error("该断点属于不同起始链接，请更换断点文件。")
    if state.get("root") not in (None, str(root)):
        ap.error("断点和输出目录不匹配。")
    if state.get("complete"):
        log("断点已标记完成。若要重新转录，请使用新的断点和输出目录。")
        return
    if state.get("folder") and (root / state["folder"]).resolve().parent != root:
        ap.error("断点含无效的作品目录。")
    context = {"start": args.start, "root": str(root)}
    url = state.get("next_url") or args.start
    folder = state.get("folder")
    prefix_now = state.get("prefix")
    last_idx = state.get("last_idx", 0)
    log(f"上次位置：{last_idx}")

    saved_total = 0
    stopped = False
    with session() as page:
        visited = set()
        while url and url not in visited and (not args.limit or saved_total < args.limit):
            check_page(url)
            try:
                parsed = load_chapter(page, url)
            except Exception as exc:
                log(f"页面异常（{type(exc).__name__}），请重新登录后续传。")
                parsed = None
            if not parsed:
                log("多次重试仍失败，记录后暂停本次任务。")
                with outside_skill(state_path.parent / "failures.log").open("a", encoding="utf-8") as f:
                    f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\tlast={last_idx}\n")
                save_state(state_path, {**context, "next_url": url, "folder": folder,
                                        "prefix": prefix_now, "last_idx": last_idx})
                stopped = True
                break
            idx, total, title, body = parsed
            visited.add(url)

            prefix = re.split(r"[（(]", title, maxsplit=1)[0].strip()
            new_folder = story_folder(root, prefix, folder, prefix_now)
            if new_folder != folder:
                if folder:
                    log("正在合并上一篇。")
                    merge_story(root / folder)
                folder = new_folder
                prefix_now = prefix
                log("开始新的章节组。")
            out_dir = outside_skill(root / folder)
            if out_dir.parent != root:
                raise ValueError("章节目录超出指定范围。")
            out_dir.mkdir(parents=True, exist_ok=True)

            safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title)[:110].rstrip(" .")
            path = outside_skill(out_dir / f"{idx:03d} {safe}.md")
            if path.parent != out_dir:
                raise ValueError("文件超出指定范围。")
            if not path.exists():
                path.write_text(
                    f'---\nsource: "{url}"\ncreated: {date.today().isoformat()}\n---\n\n'
                    f"目录( {idx} / {total} )\n\n{title}\n\n```\n{body}\n```\n",
                    encoding="utf-8",
                    newline="\n",
                )
                saved_total += 1
            log(f"当前进度 {idx}/{total}")

            last_idx = idx
            try:
                nxt = find_next(page)
            except Exception:
                nxt = None
            end = idx >= total
            if end:
                merge_story(out_dir)
                nxt = None
            elif not nxt or nxt in visited:
                stopped = True
                nxt = url
                log("尚未到末章且缺少有效的下一页，已保留断点。")
            if nxt:
                try:
                    check_page(nxt)
                except ValueError:
                    stopped = True
                    nxt = url
                    log("下一页链接需核对，已保留断点。")
            save_state(state_path, {**context, "next_url": nxt, "folder": folder,
                                    "prefix": prefix_now, "last_idx": last_idx, "complete": end})
            if end or stopped:
                break

            url = nxt
            if args.limit and saved_total >= args.limit:
                break
            if saved_total and saved_total % 25 == 0:
                time.sleep(random.uniform(20, 40))
            else:
                time.sleep(random.uniform(5.0, 9.0))

    if folder and not load_state(state_path).get("complete"):
        merge_story(root / folder)
    if stopped:
        raise SystemExit("本次转录未完成，请检查断点和本地日志。")
    log(f"本次新增 {saved_total} 章，最后编号 {last_idx}")


if __name__ == "__main__":
    main()
