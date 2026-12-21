# -*- coding: utf-8 -*-
import sys

sys.dont_write_bytecode = True
from login import session
from private_paths import check_page


def main():
    url = check_page(sys.argv[1])
    with session() as page:
        page.goto(url, wait_until="domcontentloaded")
        check_page(page.url)
        page.wait_for_timeout(3000)
        from run_all import parse_chapter, find_next
        parsed = parse_chapter(page.locator("body").inner_text())
        print("章节可解析", bool(parsed))
        print("正文非空", bool(parsed and parsed[3].strip()))
        print("存在后续链接", bool(find_next(page)))


if __name__ == "__main__":
    main()
