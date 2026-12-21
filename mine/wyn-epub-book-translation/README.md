# EPUB Book Translation

把英文 EPUB 做成英在前、中文紧跟的双语电子书。开工时一起确认术语和试译风格，之后按章翻译、抽查和保存进度。

## 安装和使用

把整个 `wyn-epub-book-translation` 目录放入 `~/.agents/skills/`。目录内包含脚本、依赖列表和参考文档。按 [SKILL.md](SKILL.md#runtime) 配置 Python 环境，准备本机的 EPUBCheck。Windows 使用虚拟环境中的 `Scripts\python.exe`，macOS/Linux 使用 `bin/python`。

在 Codex 中用 `$wyn-epub-book-translation`，附上 EPUB 并告知使用 OpenCode Go DeepSeek 还是 Codex 子代理。OpenCode Go 模式使用本机 OpenCode CLI 和已配置的凭据。项目目录保存原书副本、词表、译文缓存和校验报告，方便之后续跑。

## 来源

专业工具来自 [3eyes88/translate-book-skill](https://github.com/3eyes88/translate-book-skill/tree/0194dd64ae47724a3eea205104fd510f0df46f38)，个人工作流程见 [SKILL.md](SKILL.md)。本技能按 [AGPL-3.0-only](LICENSE) 发布，随附[上游组件声明](scripts/ainiee_translate/_vendor/NOTICE)。
