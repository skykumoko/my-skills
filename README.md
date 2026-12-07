# My Skills

我的 Agent Skills 收藏库。自写的 skill 放在 `mine/`，收录的开源 skill 放在 `collected/`。

## 收藏的 Skills

- [Translate Book](collected/translate-book-skill/SKILL.md) 将英文 EPUB 制作成英中双语 EPUB。原项目为 [3eyes88/translate-book-skill](https://github.com/3eyes88/translate-book-skill)，使用 [AGPL-3.0-only](collected/translate-book-skill/LICENSE)。

## 在 Codex 中使用

将本仓库克隆到个人技能目录，让 Codex 读取其中的 `SKILL.md`。

```bash
git clone https://github.com/skykumoko/my-skills.git "$HOME/.agents/skills/my-skills"
```

以后在仓库中运行 `git pull`，即可同步这份收藏。

## 更新收藏

Translate Book 通过 Git subtree 收录。在本仓库运行下面的命令即可拉取上游更新。

```bash
git subtree pull --prefix=collected/translate-book-skill https://github.com/3eyes88/translate-book-skill.git main --squash
```
