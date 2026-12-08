"""EPUB inline-markup helpers shared by parsing, export, and QA."""
from __future__ import annotations

import hashlib
import json
from collections import Counter

from bs4 import BeautifulSoup, NavigableString, Tag

def inner_markup(tag: Tag) -> str:
    return "".join(str(child) for child in tag.contents)


def visible_text(tag: Tag) -> str:
    """Return text without deleting spaces that sit beside inline elements."""
    return tag.get_text(separator="", strip=False).strip()


def markup_text(markup: str) -> str:
    """Return visible text from an inline-markup fragment."""
    soup = BeautifulSoup(f"<tb-root>{markup}</tb-root>", "html.parser")
    root = soup.find("tb-root")
    return root.get_text(separator="", strip=False).strip() if root else markup


def markup_signature(markup: str) -> list[dict]:
    """Return ordered tag/critical-attribute signatures for strict comparison."""
    soup = BeautifulSoup(f"<tb-root>{markup}</tb-root>", "html.parser")
    root = soup.find("tb-root")
    if root is None:
        return []
    result = []
    for tag in root.find_all(True):
        attrs = {
            str(name): " ".join(str(value) for value in raw) if isinstance(raw, list) else str(raw)
            for name, raw in tag.attrs.items()
        }
        result.append({"tag": tag.name, "attrs": attrs})
    return result


def tag_counter(markup: str) -> Counter:
    return Counter(row["tag"] for row in markup_signature(markup))


def validate_markup(source_markup: str, translated_markup: str) -> list[str]:
    """Validate ordered inline tags and all source attributes."""
    source = markup_signature(source_markup)
    target = markup_signature(translated_markup)
    errors: list[str] = []
    if [row["tag"] for row in source] != [row["tag"] for row in target]:
        errors.append(f"tag_sequence source={[r['tag'] for r in source]} target={[r['tag'] for r in target]}")
        return errors
    for position, (src, dst) in enumerate(zip(source, target)):
        if src["attrs"] != dst["attrs"]:
            errors.append(
                f"attribute_drift position={position} tag={src['tag']} "
                f"source={src['attrs']!r} target={dst['attrs']!r}"
            )
    return errors


def source_digest(*, text_index: int, item_id: str, source_text: str, source_markup: str) -> str:
    payload = json.dumps(
        [int(text_index), str(item_id), source_text or "", source_markup or ""],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def set_inner_markup(tag: Tag, markup: str) -> None:
    """Replace a tag's children with a parsed HTML fragment."""
    fragment = BeautifulSoup(f"<tb-root>{markup}</tb-root>", "html.parser")
    root = fragment.find("tb-root")
    tag.clear()
    if root is None:
        tag.append(NavigableString(markup))
        return
    for child in list(root.contents):
        tag.append(child.extract())


def add_class(tag: Tag, class_name: str) -> None:
    classes = list(tag.get("class") or [])
    if class_name not in classes:
        classes.append(class_name)
    tag["class"] = classes
