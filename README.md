# fanren-work

本仓独立维护凡人 V3 项目工作流、六份交付契约、五个专岗 Skill、项目工具和业务资料。通用协作规则由 [workflow-by-multica](https://github.com/CF-FE/workflow-by-multica) 维护。新件固定本仓的完整提交与相对路径，在途任务沿用原卡选版和权限。

凡人项目定位开源，项目教程、制作流程与获准公开的复用资料在本目录维护。已确认采纳的角色配音样片归档项目仓库，允许公开下载，按[样片归档规范](docs/voice-sample-archive.md)办理。公子 2026-11-13 明确了这一持续适用的项目方针，同范围归档不重复请求公开许可。素材的明确来源限制及当前制作授权仍分别核对。

- [Windows 小显存 Qwen-TTS 环境重建准备指南](docs/audio-environment-windows-int4.md)
- [角色配音样片归档规范](docs/voice-sample-archive.md) · [已采纳样片及待补原件](assets/voice-samples/README.md)
- [核验 PCM16 WAV 并生成回执（命令、函数与复验）](docs/pcm-wav.md)

## 单集制作与独立验收

| 成果 | 交付契约 | 制作、自检与独验共用 Skill |
|---|---|---|
| 台本与口播 | [台本](docs/contracts/script.md) | [fanren-script](skills/fanren-script/SKILL.md) |
| 分轨与整轨 | [音频](docs/contracts/audio.md) | [fanren-audio](skills/fanren-audio/SKILL.md) |
| 角色素材、插画或封面 | [角色素材](docs/contracts/character-art.md) · [插画与封面](docs/contracts/cover.md) | [fanren-visual](skills/fanren-visual/SKILL.md) |
| 字幕与校时依据 | [字幕](docs/contracts/subtitle.md) | [fanren-subtitle](skills/fanren-subtitle/SKILL.md) |
| 成品与恢复材料 | [装配](docs/contracts/assembly.md) | [fanren-assembly](skills/fanren-assembly/SKILL.md) |

契约规定输入、交付物、验收条件与接收方。Skill 提供操作与核验方法。原卡固定提交、来源、权限与本次差异，影响验收的例外直达相关叶子和独审人。制作岗一次具名交件，独审岗按同版依据核原件，负责人核采用及集成差额。录音、制图和发布另核授权。

## 项目工作流

新篇章先按[原料一次性交办规范](docs/production-reference-guide.md#新篇章原料一次性交办)在篇章原卡交接，核收后按集引用。

[凡人项目创作资料与使用顺序](docs/production-reference-guide.md)是共用制作资料入口。后续单集按[插画与封面契约](docs/contracts/cover.md)交办，制作和独审按[视觉 Skill](skills/fanren-visual/SKILL.md)办理。[封面案例](assets/covers/)提供可按需选用的参考。

[项目语速配置](workflows/pace/project-policy.json)供制作和复核共同使用。项目沿本 README 共用已有教程与制作规则；项目进度、负责人及验收结论统一查 Multica 的 fanren-work 项目看板和对应 Issue。

## V3 维护与检查

按[项目分工](deployment/workspace-prompts/fanren-project.txt)选择专业岗，按[项目制作依据](docs/production-reference-guide.md)冻结本次输入。知识页发布映射见 [contract-sync.json](contract-sync.json)，仅由维护者按授权选页更新。台本审查示例见[盲审复盘](docs/blind-review.md)。

- [定版取包与质量岗隔离](deployment/dsh-ops/fanren-skill-read.md)
- [项目受管操作与原号对账](docs/managed-authorization.md)
- [视觉岗受管服务与独验](deployment/fanren-visual/README.md)
- [配音受管入口](deployment/fanren-audio/host416.md)
- [单集核收写者](workflows/episode-delivery/workflow.py)与同目录 definition.py 由现有受管 episode.accept 调用。禁止手工绕过验权。

通用授权客户端按部署工具指定版本读取。涉及部署和写者的联测使用同级 workflow-by-multica 检出，禁止用未核对版本替换在途运行时。以下只运行离线检查，字体按本机实际路径指定。

```sh
COVER_TEST_FONT=/System/Library/Fonts/PingFang.ttc COVER_TEST_FONT_INDEX=0 PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest -q -p no:cacheprovider skills tests docs/tools
python3 -B -m unittest discover -s deployment/dsh-ops
python3 -B -m unittest discover -s deployment/fanren-visual
python3 -B -m unittest discover -s deployment/fanren-audio -p test_managed_voice.py
```

专项附件核验在受管发布目录内执行。用协作仓 deployment/workspace-safety/attachment_release.py 显式指定平台站点目录与本仓 deployment/workspace-safety，核准散列后方可装配。通用层不默认装载本项目的模型与声线规则。
