# Translate Book Skill

将英文 EPUB 制作为可恢复、可审校的英中双语 EPUB 的 Codex / Claude Code Skill。

它提供从源文件审计、DOM 级段落解析、术语锁定、分批翻译与润色，到双语 EPUB 导出、结构审计和 EPUBCheck 验证的一套可复现工作流。定位是 **AI 辅助校译出版管线**；自动检查不能替代最终人工语义审校。

## 主要能力

- 英文在前、中文在后的逐段双语排版
- 源 EPUB、项目、批次及术语/风格文件哈希绑定
- 可恢复的翻译与润色状态缓存
- 内联格式、链接、锚点、图片和非文字资源保护
- 嵌套列表与混合内容解析
- 漏译、数字、占位符、术语及格式漂移检查
- 英中段落配对、语言标签、重复 ID 和资源完整性审计
- 旧版缓存安全迁移及有理由的 review 级 QA 豁免

## 安装到 Codex

```bash
git clone https://github.com/3eyes88/translate-book-skill.git \
  "$HOME/.codex/skills/translate-book-skill"

python3 -m venv "$HOME/.venvs/translate-book-skill"
"$HOME/.venvs/translate-book-skill/bin/python" -m pip install \
  -r "$HOME/.codex/skills/translate-book-skill/scripts/requirements.lock"

"$HOME/.venvs/translate-book-skill/bin/python" \
  "$HOME/.codex/skills/translate-book-skill/scripts/selftest.py"
```

完整工作流、交付门槛和命令参见 [SKILL.md](SKILL.md)。

## 安装到 Claude Code

Claude Code 官方支持同一套 `SKILL.md` 与配套资源目录。安装为个人 Skill：

```bash
git clone https://github.com/3eyes88/translate-book-skill.git \
  "$HOME/.claude/skills/translate-book-skill"

python3 -m venv "$HOME/.venvs/translate-book-skill"
"$HOME/.venvs/translate-book-skill/bin/python" -m pip install \
  -r "$HOME/.claude/skills/translate-book-skill/scripts/requirements.lock"

"$HOME/.venvs/translate-book-skill/bin/python" \
  "$HOME/.claude/skills/translate-book-skill/scripts/selftest.py"
```

在 Claude Code 中可输入 `/translate-book-skill` 手动调用，也可以直接提出电子书翻译请求让 Claude 自动匹配。

## 隐私与版权

仓库不包含任何电子书正文、翻译缓存或生成的 EPUB。请只处理自己有权翻译和分发的材料，不要把受版权保护的源文件、译文或密钥提交到公开仓库。

## 来源与许可证

解析、缓存、验证和 EPUB 导出核心派生自 `xuanji86/ainiee-translate-skill` 的指定提交，并包含经裁剪的 AiNiee 组件。项目按 [AGPL-3.0-only](LICENSE) 发布；详细来源见 `scripts/ainiee_translate/_vendor/NOTICE`。
