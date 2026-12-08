import re
from copy import copy
from collections import defaultdict
from pathlib import Path
from typing import Callable

from bs4 import BeautifulSoup, NavigableString, Tag

from ainiee_translate.epub_markup import (
    add_class,
    inner_markup,
    set_inner_markup,
    validate_markup,
    visible_text,
)

from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheFile import CacheFile
from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheItem import TranslationStatus
from ainiee_translate._vendor.ModuleFolders.Service.Cache.CacheProject import ProjectType
from ainiee_translate._vendor.ModuleFolders.Domain.FileAccessor.EpubAccessor import EpubAccessor
from ainiee_translate._vendor.ModuleFolders.Domain.FileOutputer.BaseWriter import (
    BaseBilingualWriter,
    BaseTranslatedWriter,
    OutputConfig,
    PreWriteMetadata,
    BilingualOrder,
)


class EpubWriter(BaseBilingualWriter, BaseTranslatedWriter):
    def __init__(self, output_config: OutputConfig):
        super().__init__(output_config)
        self.file_accessor = EpubAccessor()

    def on_write_bilingual(
        self, translation_file_path: Path, cache_file: CacheFile,
        pre_write_metadata: PreWriteMetadata,
        source_file_path: Path = None,
    ):
        self._write_translation_file(
            translation_file_path, cache_file,
            source_file_path, self._rebuild_bilingual_tag
        )

    def on_write_translated(
        self, translation_file_path: Path, cache_file: CacheFile,
        pre_write_metadata: PreWriteMetadata,
        source_file_path: Path = None,
    ):
        self._write_translation_file(
            translation_file_path, cache_file,
            source_file_path, self._rebuild_translated_tag
        )

    def _write_translation_file(
        self, translation_file_path: Path, cache_file: CacheFile,
        source_file_path: Path, translate_html_tag: Callable[[str, str], str]
    ):
        content = self.file_accessor.read_content(source_file_path)

        translated_item_dict = defaultdict(list)
        pending = set()
        for item in cache_file.items:
            if item.translation_status not in (TranslationStatus.TRANSLATED, TranslationStatus.POLISHED):
                continue
            translated_item_dict[item.require_extra("item_id")].append(item)
            if item.text_index in pending:
                raise ValueError(f"duplicate text_index in EPUB cache: {item.text_index}")
            pending.add(item.text_index)
        translation_content = {}
        for item_id, item_filename, html_content in content:
            if item_id not in translated_item_dict:
                translation_content[item_filename] = html_content
                continue

            soup = BeautifulSoup(html_content, "xml")
            resolved = []
            legacy_items = []
            for item in translated_item_dict[item_id]:
                if item.translation_status not in (TranslationStatus.TRANSLATED, TranslationStatus.POLISHED):
                    continue
                path = item.get_extra("element_path")
                tag = self._resolve_element_path(soup, path) if path is not None else None
                if tag is None:
                    legacy_items.append(item)
                else:
                    expected_markup = str(item.get_extra("source_markup") or item.source_text or "")
                    mixed_positions = item.get_extra("mixed_child_positions")
                    mixed_nodes = None
                    if mixed_positions is not None:
                        try:
                            mixed_nodes = [tag.contents[int(position)] for position in mixed_positions]
                        except (IndexError, TypeError, ValueError):
                            mixed_nodes = None
                        actual_markup = "".join(str(node) for node in mixed_nodes or [])
                    else:
                        actual_markup = inner_markup(tag)
                    expected_tag = str(item.get_extra("tag_type") or "")
                    if (mixed_positions is not None and not mixed_nodes) or actual_markup != expected_markup or (expected_tag and tag.name != expected_tag):
                        raise ValueError(
                            f"source DOM mismatch at text_index={item.text_index}: "
                            f"expected_tag={expected_tag!r} actual_tag={tag.name!r}"
                        )
                    resolved.append((item, tag, mixed_nodes))

            # Resolve every DOM path before inserting bilingual siblings, so
            # path indexes cannot shift during the write.
            bilingual = translate_html_tag == self._rebuild_bilingual_tag
            for item, tag, mixed_nodes in resolved:
                if mixed_nodes is not None:
                    self._apply_mixed_translation(soup, mixed_nodes, item, bilingual=bilingual)
                else:
                    self._apply_dom_translation(soup, tag, item, bilingual=bilingual)
                pending.discard(item.text_index)

            modified_html_content = str(soup)
            for item in legacy_items:
                original_html = item.require_extra("original_html")
                count = modified_html_content.count(original_html)
                if count != 1:
                    raise ValueError(
                        f"legacy EPUB locator matched {count} times for text_index={item.text_index}"
                    )
                new_html = translate_html_tag(original_html, item.final_text)
                modified_html_content = modified_html_content.replace(original_html, new_html, 1)
                pending.discard(item.text_index)
            translation_content[item_filename] = modified_html_content
        if pending:
            missing = sorted(pending)
            raise ValueError(f"EPUB export did not consume translated cache items: {missing[:30]}")
        self.file_accessor.write_content(
            translation_content, translation_file_path, source_file_path
        )

    @staticmethod
    def _resolve_element_path(soup: BeautifulSoup, path) -> Tag | None:
        if not isinstance(path, list):
            return None
        current = soup
        try:
            for index in path:
                children = [child for child in current.children if isinstance(child, Tag)]
                current = children[int(index)]
        except (IndexError, TypeError, ValueError):
            return None
        return current if isinstance(current, Tag) else None

    @staticmethod
    def _set_language(tag: Tag, language: str) -> None:
        tag["lang"] = language
        tag["xml:lang"] = language

    @staticmethod
    def _safe_outer_attrs(tag: Tag) -> dict:
        """Copy presentation only; semantic IDs/roles belong to the source node."""
        return {name: value for name, value in tag.attrs.items() if name in {"class", "style", "dir"}}

    @staticmethod
    def _bilingual_target_markup(markup: str) -> str:
        """Remove duplicated non-text resources and identifiers from a target clone."""
        fragment = BeautifulSoup(f"<tb-root>{markup}</tb-root>", "html.parser")
        root = fragment.find("tb-root")
        if root is None:
            return markup
        for tag in list(root.find_all((
            "img", "picture", "audio", "video", "source", "track", "object",
            "embed", "iframe", "canvas", "svg", "math",
        ))):
            tag.decompose()
        for tag in root.find_all(True):
            tag.attrs.pop("id", None)
        return "".join(str(child) for child in root.contents)

    def _apply_mixed_translation(self, soup, original_nodes, item, *, bilingual: bool) -> None:
        translated = item.translated_text or ""
        source_markup = str(item.get_extra("source_markup") or "")
        errors = validate_markup(source_markup, translated)
        if errors:
            raise ValueError(f"inline markup drift at text_index={item.text_index}: {errors}")
        anchor = original_nodes[0]
        if not bilingual:
            fragment = BeautifulSoup(f"<tb-root>{translated}</tb-root>", "html.parser").find("tb-root")
            replacement = list(fragment.contents) if fragment else [NavigableString(translated)]
            for node in replacement:
                anchor.insert_before(node.extract())
            for node in original_nodes:
                node.extract()
            return

        source_span = soup.new_tag("span")
        target_span = soup.new_tag("span")
        self._set_language(source_span, self.output_config.source_language)
        self._set_language(target_span, self.output_config.target_language)
        add_class(source_span, "tb-source")
        add_class(target_span, "tb-translation")
        set_inner_markup(target_span, self._bilingual_target_markup(translated))
        if self.output_config.bilingual_order == BilingualOrder.SOURCE_FIRST:
            anchor.insert_before(source_span)
            source_span.insert_after(target_span)
        else:
            anchor.insert_before(target_span)
            target_span.insert_after(source_span)
        for node in original_nodes:
            source_span.append(node.extract())

    def _apply_dom_translation(self, soup, original_tag, item, *, bilingual: bool) -> None:
        translated = item.translated_text or ""
        source_markup = item.get_extra("source_markup", inner_markup(original_tag))
        markup_errors = validate_markup(source_markup, translated)
        if markup_errors:
            raise ValueError(f"inline markup drift at text_index={item.text_index}: {markup_errors}")

        special = item.get_extra("epub_special", "")
        if special == "ncx_label":
            target_text = BeautifulSoup(translated, "html.parser").get_text()
            value = f"{visible_text(original_tag)} — {target_text}" if bilingual else target_text
            original_tag.clear()
            original_tag.append(NavigableString(value))
            return
        if special == "nav_label":
            if not bilingual:
                set_inner_markup(original_tag, translated)
                self._set_language(original_tag, self.output_config.target_language)
                return
            source_copy = copy(original_tag)
            original_tag.clear()
            for child in list(source_copy.contents):
                original_tag.append(child.extract())
            original_tag.append(NavigableString(" / "))
            target_span = soup.new_tag("span")
            self._set_language(target_span, self.output_config.target_language)
            set_inner_markup(target_span, translated)
            original_tag.append(target_span)
            return

        if not bilingual:
            set_inner_markup(original_tag, translated)
            self._set_language(original_tag, self.output_config.target_language)
            add_class(original_tag, "tb-translation")
            return

        target_attrs = self._safe_outer_attrs(original_tag)
        target_tag = soup.new_tag(original_tag.name, attrs=target_attrs)
        set_inner_markup(target_tag, self._bilingual_target_markup(translated))
        self._set_language(target_tag, self.output_config.target_language)
        add_class(target_tag, "tb-translation")
        self._set_language(original_tag, self.output_config.source_language)
        add_class(original_tag, "tb-source")
        if self.output_config.bilingual_order == BilingualOrder.SOURCE_FIRST:
            original_tag.insert_after(target_tag)
        else:
            original_tag.insert_before(target_tag)

    # 译文版本
    def _rebuild_translated_tag(self, original_html, translated_text):
        soup = BeautifulSoup(original_html, 'html.parser')
        original_tag = soup.find()
        if not original_tag:
            return translated_text
        source_markup = inner_markup(original_tag)
        errors = validate_markup(source_markup, translated_text)
        if errors:
            raise ValueError(f"inline markup drift: {errors}")
        set_inner_markup(original_tag, translated_text)
        self._set_language(original_tag, self.output_config.target_language)
        add_class(original_tag, "tb-translation")
        return str(original_tag)

    # 双语版本
    def _rebuild_bilingual_tag(self, original_html, translated_text):
        soup = BeautifulSoup(original_html, 'html.parser')
        original_tag = soup.find()

        # 如果原始HTML中没有标签（纯文本），则使用div进行包裹作为回退方案
        if not original_tag:
            escaped_source = BeautifulSoup("", "html.parser").new_tag("div")
            escaped_source.string = original_html
            escaped_target = BeautifulSoup("", "html.parser").new_tag("div")
            escaped_target.string = translated_text
            self._set_language(escaped_source, self.output_config.source_language)
            self._set_language(escaped_target, self.output_config.target_language)
            add_class(escaped_source, "tb-source")
            add_class(escaped_target, "tb-translation")
            orig_div = str(escaped_source)
            trans_div = str(escaped_target)

            if self.output_config.bilingual_order == BilingualOrder.SOURCE_FIRST:
                return f"{orig_div}\n  {trans_div}"
            else:  # 默认为译文在前
                return f"{trans_div}\n  {orig_div}"

        source_markup = inner_markup(original_tag)
        errors = validate_markup(source_markup, translated_text)
        if errors:
            raise ValueError(f"inline markup drift: {errors}")
        target_attrs = self._safe_outer_attrs(original_tag)
        trans_tag = soup.new_tag(original_tag.name, attrs=target_attrs)
        set_inner_markup(trans_tag, self._bilingual_target_markup(translated_text))
        self._set_language(original_tag, self.output_config.source_language)
        self._set_language(trans_tag, self.output_config.target_language)
        add_class(original_tag, "tb-source")
        add_class(trans_tag, "tb-translation")
        trans_html = str(trans_tag)
        orig_html_styled = str(original_tag)
        
        if self.output_config.bilingual_order == BilingualOrder.SOURCE_FIRST:
            return f"{orig_html_styled}\n  {trans_html}"
        else:  # 默认为译文在前
            return f"{trans_html}\n  {orig_html_styled}"


    def _copy_leading_spaces(self, source_text, target_text):
        leading_spaces = re.match(r'^[ \u3000]+', source_text)
        leading_spaces = leading_spaces.group(0) if leading_spaces else ''
        return leading_spaces + target_text.lstrip()

    @classmethod
    def get_project_type(self):
        return ProjectType.EPUB
