"""Apply bilingual publishing metadata to an EPUB without extracting it."""
from __future__ import annotations

import os
import posixpath
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from lxml import etree

DC = "http://purl.org/dc/elements/1.1/"
DCTERMS = "http://purl.org/dc/terms/"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
XHTML = "http://www.w3.org/1999/xhtml"


def _package_path(zf: zipfile.ZipFile) -> str:
    root = etree.fromstring(zf.read("META-INF/container.xml"))
    for node in root.iter():
        if etree.QName(node).localname == "rootfile" and node.get("full-path"):
            return node.get("full-path")
    raise ValueError("EPUB container has no package document")


def _default_title(current: str, mode: str) -> str:
    suffix = "英中双语版" if mode == "bilingual" else "中文译本"
    return current if suffix in current else f"{current} — {suffix}"


def _navigation_targets(data: bytes, opf_path: str) -> tuple[str | None, str | None]:
    """Return (nav archive path, non-linear cover document archive path)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser)
    manifest = {}
    nav_href = None
    for node in root.iter():
        if etree.QName(node).localname != "item":
            continue
        item_id = node.get("id") or ""
        href = node.get("href") or ""
        manifest[item_id] = href
        if "nav" in (node.get("properties") or "").split():
            nav_href = href
    nonlinear = {
        node.get("idref")
        for node in root.iter()
        if etree.QName(node).localname == "itemref" and (node.get("linear") or "").lower() == "no"
    }
    cover_href = next(
        (
            href
            for item_id, href in manifest.items()
            if item_id in nonlinear and "cover" in f"{item_id} {posixpath.basename(href)}".lower()
        ),
        None,
    )
    base = posixpath.dirname(opf_path)

    def resolve(href):
        return posixpath.normpath(posixpath.join(base, href)) if href else None

    return resolve(nav_href), resolve(cover_href)


def _ensure_cover_landmark(data: bytes, nav_path: str, cover_path: str, label: str) -> bytes:
    """Make a non-linear cover reachable without changing the spine reading order."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser)
    for node in root.iter():
        if etree.QName(node).localname != "a" or not node.get("href"):
            continue
        href = node.get("href").split("#", 1)[0]
        target = posixpath.normpath(posixpath.join(posixpath.dirname(nav_path), href))
        if target == cover_path:
            return data

    namespace = etree.QName(root).namespace or XHTML
    body = next((node for node in root.iter() if etree.QName(node).localname == "body"), None)
    if body is None:
        raise ValueError("EPUB navigation document has no body")
    landmarks = next(
        (
            node
            for node in root.iter()
            if etree.QName(node).localname == "nav" and "landmarks" in (node.get(EPUB_TYPE) or "").split()
        ),
        None,
    )
    if landmarks is None:
        landmarks = etree.SubElement(body, f"{{{namespace}}}nav")
        landmarks.set(EPUB_TYPE, "landmarks")
        etree.SubElement(landmarks, f"{{{namespace}}}h2").text = "Landmarks"
    ordered = next((node for node in landmarks if etree.QName(node).localname == "ol"), None)
    if ordered is None:
        ordered = etree.SubElement(landmarks, f"{{{namespace}}}ol")
    item = etree.SubElement(ordered, f"{{{namespace}}}li")
    anchor = etree.SubElement(item, f"{{{namespace}}}a")
    anchor.set(EPUB_TYPE, "cover")
    anchor.set("href", posixpath.relpath(cover_path, posixpath.dirname(nav_path)))
    anchor.text = label
    doctype = root.getroottree().docinfo.doctype or None
    return etree.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
        doctype=doctype,
    )


def _update_opf(data: bytes, *, mode: str, source_language: str, target_language: str,
                title: str | None, description: str | None, creator: str | None) -> bytes:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser)
    metadata = next((node for node in root.iter() if etree.QName(node).localname == "metadata"), None)
    if metadata is None:
        raise ValueError("EPUB package has no metadata element")

    title_nodes = metadata.findall(f"{{{DC}}}title")
    current_title = (title_nodes[0].text or "Untitled") if title_nodes else "Untitled"
    if not title_nodes:
        title_nodes = [etree.SubElement(metadata, f"{{{DC}}}title")]
    title_nodes[0].text = title or _default_title(current_title, mode)

    for node in metadata.findall(f"{{{DC}}}language"):
        metadata.remove(node)
    languages = [source_language, target_language] if mode == "bilingual" else [target_language]
    for language in languages:
        etree.SubElement(metadata, f"{{{DC}}}language").text = language

    if description is None:
        description = (
            "AI-assisted edited English-Chinese bilingual edition."
            if mode == "bilingual"
            else "AI-assisted edited Chinese translation."
        )
    desc_nodes = metadata.findall(f"{{{DC}}}description")
    if not desc_nodes:
        desc_nodes = [etree.SubElement(metadata, f"{{{DC}}}description")]
    desc_nodes[0].text = description

    if creator:
        creator_nodes = metadata.findall(f"{{{DC}}}creator")
        if not creator_nodes:
            creator_nodes = [etree.SubElement(metadata, f"{{{DC}}}creator")]
        creator_nodes[0].text = creator

    modified = next(
        (node for node in metadata if etree.QName(node).localname == "meta" and node.get("property") == "dcterms:modified"),
        None,
    )
    if modified is None:
        modified = etree.SubElement(metadata, "meta")
        modified.set("property", "dcterms:modified")
    modified.text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)


def _update_html_language(data: bytes, language: str) -> bytes:
    text = data.decode("utf-8")

    def replacement(match):
        attrs = re.sub(r"\s+(?:xml:)?lang=(['\"]).*?\1", "", match.group(1), flags=re.I)
        return f'<html{attrs} lang="{language}" xml:lang="{language}">'

    return re.sub(r"<html\b([^>]*)>", replacement, text, count=1, flags=re.I).encode("utf-8")


def enhance_epub(
    path: str | Path,
    *,
    mode: str,
    source_language: str = "en",
    target_language: str = "zh-CN",
    title: str | None = None,
    description: str | None = None,
    creator: str | None = None,
) -> dict:
    epub = Path(path).resolve()
    fd, temporary_name = tempfile.mkstemp(prefix=epub.name + ".tmp.", dir=epub.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(epub, "r") as zin, zipfile.ZipFile(temporary, "w") as zout:
            opf = _package_path(zin)
            nav_path, cover_path = _navigation_targets(zin.read(opf), opf)
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == opf:
                    data = _update_opf(
                        data,
                        mode=mode,
                        source_language=source_language,
                        target_language=target_language,
                        title=title,
                        description=description,
                        creator=creator,
                    )
                elif nav_path and cover_path and info.filename == nav_path:
                    data = _ensure_cover_landmark(
                        data,
                        nav_path,
                        cover_path,
                        "Cover / 封面" if mode == "bilingual" else "封面",
                    )
                    data = _update_html_language(data, "mul" if mode == "bilingual" else target_language)
                elif info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                    data = _update_html_language(data, "mul" if mode == "bilingual" else target_language)
                zout.writestr(info, data)
        os.replace(temporary, epub)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return {
        "path": str(epub),
        "mode": mode,
        "languages": [source_language, target_language] if mode == "bilingual" else [target_language],
        "title": title,
    }
