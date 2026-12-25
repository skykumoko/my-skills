# My Skills

个人 Agent Skills 库。用 Git 同步到不同电脑，供 Codex 等工具读取。

## 给管理本仓库的 Agent

| 路径 | 放什么 |
| --- | --- |
| `mine/<skill>/` | 自写的 skill 和它的脚本、参考资料 |
| `collected/<skill>/` | 从上游收录的完整 skill |
| `collected/<skill-group>/.../<skill>/` | 同一上游技能组收录的多个 skill，保留上游的分组层级（见各组 README） |

- **新增 skill**时，每个 skill 用独立目录，入口文件是 `SKILL.md`。填写清楚 `name` 和 `description`，用相对路径引用配套文件。
- **收录或更新上游 skill**时，在下方清单记录来源和许可证，保留原文件中的署名。已用 Git subtree 收录的 skill 继续用 subtree 更新，合并时保留本仓库的路径适配等改动。
- **提交前**检查差异和引用路径，运行该 skill 已有的自检。令牌、原书、译文和运行产物留在本地。

## 收藏清单

- [Translate Book](collected/translate-book-skill/SKILL.md) 将英文 EPUB 制作成英中双语 EPUB。这里调整了 Codex 中的 skill 路径。[上游](https://github.com/3eyes88/translate-book-skill) · [AGPL-3.0-only](collected/translate-book-skill/LICENSE)

- [pstack](collected/pstack/README.md) 技能组，含 how、why、sharpen、reframe、in-your-own-words、reflect 六个技能。以安装版本手动快照收录。[上游](https://github.com/cursor/plugins/tree/main/pstack) · [MIT](collected/pstack/LICENSE)

- [mattpocock-skills](collected/mattpocock-skills/README.md) Matt Pocock 整套技能（39 个），保留上游的分类目录结构。以 GitHub 上游 commit `688f28b` 手动快照收录。[上游](https://github.com/mattpocock/skills) · [MIT](collected/mattpocock-skills/LICENSE)

在仓库根目录运行下面的命令可更新 Translate Book。

```bash
git subtree pull --prefix=collected/translate-book-skill https://github.com/3eyes88/translate-book-skill.git main --squash
```

## 多端同步

每台电脑克隆一次，Codex 即可发现仓库中的 skill。

```bash
git clone https://github.com/skykumoko/my-skills.git "$HOME/.agents/skills/my-skills"
```

之后在仓库中运行 `git pull`，同步已推送到本仓库的改动。
