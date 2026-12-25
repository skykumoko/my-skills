# pstack 技能组

pstack 技能组的快照，收录自上海服务器 DSH 已安装的版本（2026-12-25）。

- 上游：<https://github.com/cursor/plugins/tree/main/pstack>（MIT，见 [LICENSE](LICENSE)）
- 快照对应上游 `pstack` 目录最后一次变更：`aa9d1df`（2026-12-04）
- 技能：`how`、`why`、`sharpen`、`reframe`、`in-your-own-words`、`reflect`

其中 `how`、`reflect` 相对上游有本地适配（多 harness 措辞），其余 4 个与上游一致。各技能下的 `agents/openai.yaml` 是 Codex 的调用策略文件，由 `mirror-assets/codex-policy.py` 生成。

本目录为手动快照，不自动跟随上游；需要更新时手动重新复制。
