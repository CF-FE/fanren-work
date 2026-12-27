# 教程与操作说明

V3 的契约、岗位包和制作指南在 [workflow-by-multica](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/README.md) 维护。知识页更新按[契约同步说明](https://github.com/CF-FE/workflow-by-multica/blob/main/docs/v3/contract-sync.md)办理。

- [五个岗位 Skill](../README.md#单集制作与独立验收) · [音频交付契约](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/contracts/audio.md) · [Qwen 引擎与回程](../skills/qwen-tts-skill/README.md)
- [凡人项目创作资料与使用顺序](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/production-reference-guide.md) — 封面、台本、角色配音及访问边界。凡人封面按[封面契约 v3](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/contracts/cover.md)交办，依[视觉 Skill](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/skills/fanren-visual/SKILL.md)办理，可按需查[封面案例](../assets/covers/)。
- [新篇章原料一次性交办](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/production-reference-guide.md#新篇章原料一次性交办) — 整篇交付、核收、分集与缺段接续。
- [凡人项目字幕制作交付契约](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/contracts/subtitle.md) — 单集字幕的委派、交件、复核与换轨处理。
- [首次续制合同的原批准读回](continuation-contract.md) — 从原提案生成同号审批输入，核对具名回执并接回单集绑定。
- [V3 配音受管入口](https://github.com/CF-FE/workflow-by-multica/blob/main/deployment/fanren-audio/host416.md) · [既有语音桥及旧绑定](audio-episode-binding.md)
- [Windows 小显存 Qwen-TTS：环境重建准备指南](audio-environment-windows-int4.md) — 前置条件、模型规格、隔离依赖、完整 92 包核验及模型/参考准备。
- [依赖验证器](tools/verify_environment.py)与[回归检查](tools/test_verify_environment.py)仅使用标准库，不导入生产模型。

[旧 Lody 巡检手册](https://github.com/CF-FE/fanren-work/blob/39ed668a3d242b9da351bcac5498179b19b6fe88/docs/session-lifecycle-management.md)仅供核对历史记录，原巡检入口已停用。
