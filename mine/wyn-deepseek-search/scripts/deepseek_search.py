#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DeepSeek Search / Fetch API 命令行封装。

用法:
  deepseek_search.py search "query" [--count N] [--content] [--json]
  deepseek_search.py fetch "https://..." [--json]
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

BASE_URL = "https://api.deepseek.com"
SEARCH_URL = f"{BASE_URL}/v1/tools/search"
FETCH_URL = f"{BASE_URL}/v1/tools/fetch"
TIMEOUT = 30


def setup_stdout():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def read_env_file(path):
    try:
        if not path.is_file():
            return ""
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() == "DEEPSEEK_API_KEY":
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def get_api_key():
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    env_paths = (
        Path.home() / ".claude" / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    )
    for path in env_paths:
        value = read_env_file(path)
        if value:
            return value
    for path in (Path.home() / ".deepseek_api_key", Path.cwd() / ".deepseek_key"):
        try:
            if path.is_file():
                value = path.read_text(encoding="utf-8-sig").strip()
                if value:
                    return value
        except OSError:
            continue
    return ""


def missing_key():
    print(
        "缺少 DeepSeek API Key。任选一种方式提供：\n"
        "  1. 环境变量 DEEPSEEK_API_KEY\n"
        "  2. %USERPROFILE%\\.claude\\.env 里写 DEEPSEEK_API_KEY=...\n"
        "  3. 其他兼容路径见本技能说明，勿把密钥放入共享目录。",
        file=sys.stderr,
    )
    raise SystemExit(2)


def post_json(url, payload, key):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        hints = {
            400: "请求参数不合法。",
            401: "API Key 缺失或无效，检查 Key 位置和内容。",
            402: "账号余额不足。",
            403: "Fetch 请求被安全策略拒绝。",
            404: "Fetch 没有取到可用正文，换来源。",
            408: "读取请求体超时，稍后重试。",
            413: "请求体超过大小限制。",
            429: "超过 QPS 限制，等待后重试。",
            500: "服务端内部错误，稍后重试。",
            504: "下游请求超时，稍后重试。",
        }
        hint = hints.get(exc.code)
        print(
            f"HTTP {exc.code}" + (f"\n提示：{hint}" if hint else ""),
            file=sys.stderr,
        )
        raise SystemExit(1)
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("响应无法解析，请核对服务状态。", file=sys.stderr)
        raise SystemExit(1)
    except urllib.error.URLError as exc:
        print(f"网络错误：{exc.reason}", file=sys.stderr)
        raise SystemExit(1)
    except TimeoutError:
        print("请求超时。", file=sys.stderr)
        raise SystemExit(1)


def print_search(data, with_content):
    results = data.get("results") or []
    if not results:
        print("没有搜索结果。")
        return
    for index, item in enumerate(results, 1):
        print(f"{index}. {item.get('title') or '(无标题)'}")
        if item.get("url"):
            print(f"   {item['url']}")
        meta = []
        if item.get("site_name"):
            meta.append(str(item["site_name"]))
        if item.get("date"):
            meta.append(str(item["date"]))
        if item.get("authority") is not None:
            meta.append(f"权威性 {item['authority']}")
        if item.get("rerank_score") is not None:
            meta.append(f"排序分 {item['rerank_score']}")
        if meta:
            print("   " + " | ".join(meta))
        if item.get("summary"):
            print(f"   摘要：{item['summary']}")
        elif item.get("snippet"):
            print(f"   摘要：{item['snippet']}")
        if with_content and item.get("content"):
            print(f"   正文：{item['content']}")
        print()


def cmd_search(args, key):
    payload = {
        "query": args.query,
        "count": args.count,
        "need_content": args.content,
    }
    if args.ori_question:
        payload["ori_question"] = args.ori_question
    if args.localization:
        payload["localization"] = args.localization
    data = post_json(SEARCH_URL, payload, key)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print_search(data, args.content)


def cmd_fetch(args, key):
    data = post_json(FETCH_URL, {"url": args.url}, key)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(data.get("title") or "(无标题)")
    print()
    print(data.get("content") or "(无正文)")


def build_parser():
    parser = argparse.ArgumentParser(
        description="调用 DeepSeek Search / Fetch API 做网页检索与抓取。"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    search_parser = subparsers.add_parser("search", help="搜索网页")
    search_parser.add_argument("query", help="搜索词，1～10000 个字符")
    search_parser.add_argument(
        "--count", type=int, default=10, help="返回条数 1～50，默认 10"
    )
    search_parser.add_argument(
        "--content", action="store_true", help="在结果中返回网页正文"
    )
    search_parser.add_argument("--ori-question", help="触发搜索的用户原始问题")
    search_parser.add_argument("--localization", help="用于本地化结果的 IP 地址")
    search_parser.add_argument("--json", action="store_true", help="输出原始 JSON")
    search_parser.set_defaults(func=cmd_search)

    fetch_parser = subparsers.add_parser("fetch", help="抓取单个网页")
    fetch_parser.add_argument("url", help="HTTP/HTTPS 网页地址")
    fetch_parser.add_argument("--json", action="store_true", help="输出原始 JSON")
    fetch_parser.set_defaults(func=cmd_fetch)
    return parser


def main():
    setup_stdout()
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "search" and not 1 <= args.count <= 50:
        parser.error("--count 必须在 1～50 之间")
    if args.command == "search":
        if not args.query.strip() or len(args.query) > 10000:
            parser.error("查询须含非空白字符且长度不超过 10000")
        if args.ori_question is not None and not 1 <= len(args.ori_question) <= 10000:
            parser.error("原始问题须为 1～10000 个字符")
    else:
        try:
            page = urlsplit(args.url)
            valid = (page.scheme in ("http", "https") and page.hostname
                     and page.username is None and len(args.url) <= 8192
                     and not any(c.isspace() for c in args.url))
            _ = page.port
        except ValueError:
            valid = False
        if not valid:
            parser.error("请输入不含登录信息的有效 HTTP/HTTPS 网页地址")
    key = get_api_key()
    if not key:
        missing_key()
    args.func(args, key)


if __name__ == "__main__":
    main()
