# -*- coding: utf-8 -*-
import sys

sys.dont_write_bytecode = True
from login import session
from private_paths import check_page


def find_next(page):
    loc = page.get_by_text("向后翻", exact=True)
    if not loc.count():
        return None
    return loc.first.evaluate(
        "e => { const a = e.closest('a'); return a ? a.href : null; }"
    )


def main():
    url = check_page(sys.argv[1])
    with session() as page:
        page.goto(url, wait_until="domcontentloaded")
        check_page(page.url)
        page.wait_for_timeout(3000)
        next_url = find_next(page)
        print(check_page(next_url) if next_url else "没有下一章", flush=True)


if __name__ == "__main__":
    main()
