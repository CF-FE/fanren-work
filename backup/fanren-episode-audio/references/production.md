# 音频执行与经验依据

本资料是生产实务说明，现行原卡所指定的同版合同优先。历史样板不等于新制作批准。以下链接为 CF-FE/fanren-work 2026-12-23 实读来源，记录 Git blob SHA 用于核内容版本；若仓库更新，不自动替换当次原卡定版。

## 1. 输入与资产

- 负责人给出已冻结脚本、逐轮正文、角色归属与表演意图。本集 TSV、角色配置、speaker-annotations、独立审查、Win 生产输入分别核字节和版本，不以候选替代。整句话轮跨父段保持同一 dialogue_turn_id；旁白插话单列 narrator_aside，后续恢复同一发言者。Python Unicode 码点零起点半开区间，标注必须完整无缺无叠；纯口播保留原标点。
- 稳定角色 ID 与声线 ID 分离。已归档样片用角色/样片 ID、版本、文件摘要、adoption_ref、source_ref 和许可定位。旁白 Base B 固定参考 v3 (6.70s 24kHz mono PCM16) 与韩立 Base A 已选试听 MP3 性质不同：后者不能冒充 Base 真参考 WAV。本库档案读取不授复制/训练/克隆/生成发布权。
- 固定 Base 声线核正式合同、参考 WAV、逐字稿原串、模型 registry/references、批准版本、真实采样与种子、独立核源与当前生效入口。可从获准同版副本逐件核，不要求旧目录在线；不主动汇集私有材料。缺失或不符就停相关录制，当前有效决定仍保留。确需重建时新禁用候选、另核独审与登记，旧原件不覆盖。
- 当下旁白声线以当前正式合同为准，实读 source 提示 Base B 显式 seed 20261030，中性 DSP（0 半音 / 1.0 倍速 / 0 dB）；韩立固定 Base 保持合同约定，历史 seed 20262002。种子仅是版本参数，不保证同声。旧 Uncle_Fu / 1.08x / -1 半音属于历史，不能带入新 Base B。具体模型与依据从实际有效合同核对。
- 普通新配角在当集明确委托内可首用已获准 CustomVoice 预置并查本机的实际 speaker/language：Vivian、Serena、Uncle_Fu、Dylan、Eric、Ryan、Aiden、Ono_Anna、Sohee 是初筛范围，中文口音与辨角听证决定。Qwen 1.7B CustomVoice 支持逐句 instruct，而 0.6B 不具同样能力；Base 固定参考调用 create_voice_clone_prompt/generate_voice_clone，不传 speaker/instruct/emotion，不宣称本次实现逐句情绪控制。
- 表演指令短而针对：固定角色常态年龄、声线、节奏；本句层写语气、重音、停连、收尾。不要在 instruct 中复述台词；台词只由冻结正文精确切片得到，不把制作标签送进模型。

## 2. 用原受管程序，而非另造录音器

本包提供本地机械核对、装配，不包含直接 TTS、旧宿主脚本或令牌。真实录制必须由当次原岗沿已发布的入口办理，不因本包而打开已停路线。

1. 先查项目 [Qwen skill](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/SKILL.md) 对应原卡定版及 actual executable --help。现有入口 `fanren_qwen_tts.py` 的 validate-config、validate-annotations、compile-annotations、plan 是结构校验/计划模式；原项目文档明确某些模式需要模型资源锁，不能仅凭名字假定不加载模型。运行前核所在宿主及范围。示例输入参数详见生产细则，而不是在本包伪造适配器。旧未获准 run 不能绕过 Windows 受管入口。
2. [现行语音桥](https://github.com/CF-FE/fanren-work/blob/main/docs/audio-episode-binding.md) 指向 [multica-4-dot 的 Win 发布目录](https://github.com/CF-FE/multica-4-dot/tree/main/deployment/fanren-audio/release/win)。Mac 仅组织调度和对账，Win 实岗在原卡真实 Run 核现役档案、同版槽位、父领用、实时票据、资源窗、实际余额、撤销/停新。禁止重新启用已退役单集脚本、借运维身份或用 SSH/模型直调绕行。
3. [对白语速策略](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/dialogue-pace.md) 的适用旧批可调用现行已发布的 `dialogue_pace.py plan/measure/eligible`，及原卡实际冻结适配器的 resume；调用前用实际版本帮助及原号确认，这是读取/核账并非可执行生产许可。仅原本获准且实时可领的动作能到实际 run，未知不得重发。
4. 首件及代表句分别核收。首件原音通过原词及语速并正式采用，受管仍逐槽验资格；原音偏慢的合格修后件可由负责人限定采用，代表句另核其同版实读或真实指定的 approved_reference 证据。其他不同组不被误封。拆语段仅在原授权明确且逐段计耗时使用；整轮与分段互斥，按完整原序拼回。
5. 模型推理与后期不把结果未知当零调用。查原进程、锁、调用账、实际 Job 和完整字节，确认真实缺项才补。受管超界不试写；额度耗尽/权限不明/停令原样保留。有额外资源费用或许可限制才设置实际必要额度；本地无额外费用的已获准任务以交付范围和验收标准为界，连续失败停止排查。

### 真实语速策略

参考有效单位数/有效秒数，与同检测器、阈值和窗口的候选实际 WAV 比。项目当前普通对白策略（实读 workflows/pace/project-policy.json）最低 7500 bps（75%），目标区间 9500–10500 bps（95–105%），韩立仍按其适用原目标。精确比值决定数值门，报告可取小数显示；同版实际词句未证时使用 text_estimate，不代表已通过。若已证字词不完整，不能通过少读获得提速。场景慢读例外按原批准，不推广。小于目标但达硬下限须连听上下文，判断情绪与自然节奏；不得按低电平机器值自动截断弱音。调整优先意群、快接、收尾，避免反复重抽相同策略；禁止用变速凑时长。

新录完整失败时保留 WAV/Job 证据。已验原音、修后音与采用件分开。原文本、角色、参考、同样 seed 不能推出音频相同，只有完整 SHA-256 同一且范围相容才能沿用原采用或独审。

## 3. 后期与最终质量

保持纯口播以及自然句末停顿。句界拼接时测两侧真实静音之和，不足原项目约 250 ms 才可经审核补差至约 300 ms；此是语义性规则，不是给每句/换角强加固定静音。需调整的停顿由 Agent 听清并在装配清单明确写批准差额；本包不自动剪、混、归一化或变速。逐点比较实际 WAV、processed、母带和最终 MP3，局部电平诊断与听感分列，弱声保留人物表演动态。有响度骤降先找具体短语、前后话轮和样本边界；技术检查不能代听。
 
历史天渊城 selected_light_b_v1 后期只在同版明确采用时使用一次 B，绑定未增强母版、确切配方/脚本和输出 SHA，保留采样数、时轴及 SRT 同一性；本包不复制未实读的 B 参数，不假定其他篇章也使用 B。若已增强仅补缺失层，不再套 B。换轨或真实时轴变化从改变点复验到重新对齐；不能证明重对齐就核片尾。封面嵌图另核最终采用版本，元数据操作不改变音频载荷，播放器实看为准。
 
最终候选播放起点、完整解码、时长、同版独审分别记录。质量审核人须有实际可验能力，且未参加本版制作；如已有可信同版听证可明确引用，若指定真人听审则不可代替。无需逐句请公子确认，合并真实待取舍的片段，其他获准且不依赖该决定的工作继续。

## 4. 可复查来源

| 原件 | 读回 blob SHA |
| --- | --- |
| [音频交付契约 v1.2](https://github.com/CF-FE/fanren-work/blob/main/docs/contracts/audio.md) | 283d5222d9c477d497830886065ed17c7949c914 |
| [音频作业手册 v1 候选](https://github.com/CF-FE/fanren-work/blob/main/docs/manuals/audio.md) | 522edae4482db9ae977f2ff0fde214840e5ecd2c |
| [本集执行模板](https://github.com/CF-FE/fanren-work/blob/main/docs/templates/audio.md) | e9e387eb18181dafdb997ba47c56d70226c998c1 |
| [Qwen 技能](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/SKILL.md) | fe0bd431ced0411be0a3fec2a6e8f8b73f2c0603 |
| [输入、声线、制作及恢复细则](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/production-details.md) | caa35f54ca7894f9d46a35c42987bb842aec9393 |
| [角色表演](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/voice-direction.md) | 858fd321a5c2a26850e622177becbdf2ed50cc9a |
| [对白语速](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/dialogue-pace.md) | 0e4e75a2be33102958a238632b0e07c0b8552818 |
| [普通对白项目策略](https://github.com/CF-FE/fanren-work/blob/main/workflows/pace/project-policy.json) | 97f6fb987a154a8569d9b21ed53a8c8a8fb6dec7 |
| [原 Win 受管语音桥](https://github.com/CF-FE/fanren-work/blob/main/docs/audio-episode-binding.md) | a2e086061f13ea1d72e33e672f6a1c205e49bb7b |
| [续制原批准读回](https://github.com/CF-FE/fanren-work/blob/main/docs/continuation-contract.md) | 5f6d92986e79c6374e0fb26b71d3fb99655a1cca |
| [现有 PCM 验证入口](https://github.com/CF-FE/fanren-work/blob/main/docs/pcm-wav.md) | ac85b8905ebfb1f9d7459c96bdd7c7342aeb8657 |
| [字幕交付契约 v1](https://github.com/CF-FE/fanren-work/blob/main/docs/contracts/subtitle.md) | bcb1350012c7d42f6cbc746ae0dbad96db5288b8 |
| [样本索引](https://github.com/CF-FE/fanren-work/tree/main/assets/voice-samples) | README e11160af21c7d9d8f5529902fe009f416b629d30 |
| [项目参考指南](https://github.com/CF-FE/fanren-work/blob/main/docs/production-reference-guide.md) | fd28bd8317037f37ffe9c25da43d09a14456d618 |

未能单独读取旧 B 后期详细参数、历史局部响度专项正文（当前仓库对应路径 404）；未据记忆补写。本包局部测量和拼接是新的独立辅助程序，不声称复现原音频完整生产链或工程受控接口。
