"""每次运行都由用户在新的非持久浏览器上下文中登录。"""
from contextlib import closing, contextmanager


@contextmanager
def session():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        with closing(playwright.chromium.launch(channel="msedge", headless=False)) as browser:
            with closing(browser.new_context(no_viewport=True, accept_downloads=False)) as ctx:
                gate = ctx.new_page()
                gate.set_content(
                    '<meta charset="utf-8"><title>登录确认</title>'
                    '<main style="margin:12%;font:20px sans-serif">'
                    '<p>请先在旁边的爱发电标签页完成登录，然后回到本页。</p>'
                    '<button style="font:inherit;padding:12px" '
                    'onclick="this.remove()">我已登录，开始本次操作</button></main>'
                )
                page = ctx.new_page()
                page.goto("https://afdian.com/", wait_until="domcontentloaded")
                page.bring_to_front()
                print("请在临时窗口登录，然后切回「登录确认」标签页点击按钮。", flush=True)
                gate.wait_for_selector("button", state="detached", timeout=600000)
                gate.close()
                if page.is_closed():
                    page = ctx.new_page()
                page.bring_to_front()
                yield page


if __name__ == "__main__":
    print("请直接运行归档或检查脚本。独立登录不会留给下次使用。")
