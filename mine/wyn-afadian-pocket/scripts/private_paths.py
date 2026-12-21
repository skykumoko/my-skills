"""Private runtime paths. Do not write account, reading or output data into the skill."""
import os
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl

SKILL_ROOT = Path(__file__).resolve().parents[1]


def outside_skill(value):
    path = Path(value).expanduser().resolve()
    if path.is_relative_to(SKILL_ROOT):
        raise ValueError("请把运行数据保存在技能目录之外。")
    return path


def check_page(url):
    page = urlsplit(url)
    if (page.scheme != "https" or page.hostname not in {"afdian.com", "www.afdian.com",
            "afdian.net", "www.afdian.net", "ifdian.net", "www.ifdian.net"}
            or page.username is not None or page.port not in (None, 443)):
        raise ValueError("请使用爱发电的 HTTPS 页面链接。")
    if any(c.isspace() or c in '\\"' for c in url) or page.fragment:
        raise ValueError("请使用无片段和特殊字符的原始链接。")
    if any(key.lower() not in {"page", "id", "album_id", "post_id", "order"}
           for key, _ in parse_qsl(page.query, keep_blank_values=True)):
        raise ValueError("请移除分享、跟踪或访问参数后重试。")
    return url


_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
HOME = outside_skill(os.environ.get("AFDIAN_HOME") or _data / "AfdianPocket")
VAULT = outside_skill(os.environ.get("AFDIAN_VAULT") or HOME / "library")
