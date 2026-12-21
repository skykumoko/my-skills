---
name: wyn-doc-export
description: 把 Markdown 底稿按中文模板导出 Word，支持规划报批稿、纪要和审查意见。需要保留封面目录、套用自定义样式或检查导出结果时使用。
---

# 导出模板化 Word

先确定 Markdown 底稿、输出文件、项目模板和模式。阅读用 `wyn-document-reader`；国土空间规划成果审查用 `wyn-expert-review`。原位修改已有 Word 应走编辑流程，不能用整篇重新生成代替。

| 模式 | 模板和正文 | 图表与标记 |
|---|---|---|
| 通用 | 默认用 `assets/通用模板.docx`。清空模板正文，首个一级标题作全文题目，其余标题依次分级 | 真实表格、自动编号、引用和行内格式 |
| 报批稿 | 用项目正式模板，保留封面、目录、页眉页脚，从第一个「标题 1」开始替换 | 默认占位图表，剥离标题编辑标注，省略引用备注，不解析列表 |

`auto` 根据模板是否含「标题 1」判断。普通模板留有示例标题时显式用 `通用`。报批稿要求真实表格时加 `--tables real`。输入版式、图注、样式映射、字体、标题跳级或排版异常，查 [格式与维护](references/格式与维护.md)。

## 生成和核对

下例用 PowerShell，`$skill` 是技能根目录，使用装有 python-docx 的 Python。模板用位置参数，输出固定用 `-o`。先确认模板存在，输出与底稿、模板分开，已有同名成稿时默认另存。

```powershell
python "$skill/scripts/md_to_docx.py" "纪要.md" --mode 通用 -o "纪要.docx" --check
python "$skill/scripts/md_to_docx.py" "文本.md" "模板.docx" --mode 报批稿 -o "文本_送审.docx" --check
```

1. 风格以模板为先。`--style-map`、`--font-map` 可按 JSON 覆盖。`--images` 指定实图目录，`--placeholder` 更换占位图，`--no-fig-asset` 取消占位图，`--no-title` 取消通用全文题目。更多参数见脚本 `--help`。
2. `--check` 检查字体、标题、编号、Markdown 残留、图表数量等。退出码 3 或 `[!!]` 表示检查未过，修复后重做。独立复查可用 `scripts/check_docx.py`。
3. 用 `wyn-document-reader` 回读输出，与底稿逐节对照，确认首尾、表格及预期的占位项。若技能不可用，用可用的 Word 阅读器做同样核对。
4. 对版面敏感的文档，加 `--render` 抽查分页、目录、表图题注。需 Word 和 PyMuPDF，`--render-pages` 选 `auto`、`all` 或页码列表，`--render-out` 选目录。未查看渲染图时说明只做了哪些检查。
5. 交付文件路径、模式和检查结果，明示待替换的占位图表。
