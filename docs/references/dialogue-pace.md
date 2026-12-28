# 对白语速测量与批量放行

适用于有逐句生成计划、采用记录和可恢复领取台账的配音项目。项目在冻结计划中提供计量单位、参考音身份与测量数据、最低比率、检测方法，以及在有批量误判风险时需要先录的代表句。单位、语言、口径和比率由批准的项目规则确定。

## 对齐测量口径

候选原音或修后有效时长取自实际 WAV 的有效帧及采样率。以同一单位数除以有效时长，得到该候选的语速。达标所容许的最长有效时长为单位数除以（参考单位数／参考有效时长 × 最低比率）。

- 参考和候选用同一冻结测量口径。明确用逐样本峰值、按窗峰值或按窗 RMS 检测，保存实际 PCM 阈值与窗长。保留句内停连，低电平区用来定位可听查的剪点。
- 同槽分别保留原音和修后 WAV 的 SHA-256、有效帧、采样率、语速比例。保留冻结稿单位数，并标明本次是按文本估算，还是已按同版可追溯证据核对实际发音。列明方法与覆盖，未实听不得声称实听。疑似跳读、重复或转写分歧时补同版词句证据。
- 返工先比较达标所需净缩短量和已经听证可收短的停顿。能修时只改副本，复核字头、尾音和接缝。需要再录时，定位最慢的具体词位，沿原许可核范围和余额。

## 冻结前的生成策略

在凡人正常对白首次定稿或准备新演绎指令时，从 fanren-work 运行以下只读命令。标准来自本话轮的参考音、计数和测量方法，格式见下文。项目策略取本目录的 workflows/pace/project-policy.json。意图只写角色、关系和这句话的语气，不重复台词、地名、数字或逐字提示。

```sh
python3 -IB scripts/dialogue_pace.py plan --standard "$STANDARD" --policy "$POLICY" --units "$UNITS" --intent "$INTENT"
python3 -IB scripts/dialogue_pace.py plan --standard "$STANDARD" --policy "$POLICY" --units "$UNITS" --intent "$INTENT" --wav "$ORIGINAL" --sha256 "$SHA256"
```

先按原卡复测同词同声的历史版本，有达标件优先核听。只有全部未达标且本次确需拟稿才比较失败样本，沿同一参考音和口径选择词句完整、声线可信、节奏接近目标的版本作对照。模型转写冲突时先核争议字，不把漏读当提速。短句以完整语意为先，剧情慢读和另定的角色要求仍用原范围。

- first_take 按参考字速反算整轮目标秒数。将 draft_instruction 作为 CustomVoice 表演草稿，保留场景意图和一句节奏提示。原词只进 spoken_text，避免在指令中反复示范台词。
- review_existing 直接核收该版原音和接话，check_source 先核文件。两者不提供续录指令。
- link_phrases 优先连贯意群，句内转折以语调表达，保持自然字速。tighten_syllables 同时收短拖腔、减少逐字重读和句间停滞。一次只比较一个主要变化，保留音色、原词、种子和模型参数。上次相同策略已失败时先查实际下发指令及听证，不靠近义改写连续试录。

target_seconds 按项目目标区间计算，project_max_seconds 仅指现行兜底，不覆盖原任务更严格的验收目标。low_intervals_frames 用原音帧坐标列出有效范围内的低电平段，左闭右开。simulated_seconds 是将长间隔假设为各保留 200 ms 的估算，remaining_to_target_seconds 表示仍需缩短多少秒才能进入目标区间。可用 --retain-ms 150 或 250 对照。低电平可能含弱音，严禁按这些数字自动剪音、改速或宣称已达标。

由负责人把核过的草稿写入待冻结的 instruct 或 retake_instruction。已有批准的指令和音频范围保持原样。正式执行前核对实际解析的指令；有授权和剩余额度时才走原入口。执行后按同口径比较实际时长、词句、语气、声线与接话，先验一个完整话轮。没有录制额度时只留草稿，不调模型、不排窗。

受管生成可调用 `plan_generation`，同一次计算生成指引与 token 上限。输入为冻结台词、字数、本槽表演意图、原有角色请求及已发布的模型资源配置。原角色请求与本槽配置的角色、声线、种子、语言、模型和模型版本保持一致。角色策略沿已核请求中的 `role_style` 继承语气和停连标签，本槽按场景微调。旧台词及旧演绎指令保留在来源记录。本槽指令只承载角色和场景，统一的速度、意群和整轮提醒由规划器产生。

返回 `fanren.audio-generation-plan.v1`、策略摘要、文本摘要、实际指引、完整生成参数和 `token_budget`。目标语速决定指令中的时长。硬截断预算另给停连、尾音、终止标记留余量。按当前底线反算有效时长，再取其 1.4 倍加 0.5 秒作为希望保留的原音容量，便于把字词齐全、停顿偏长的结果交回修复。Qwen 12.5 Hz 下，一个 token 留作终止，480 的可播放预算约 38.32 秒。短句保留至少 128 个 token 和 10 秒容量。受管硬上限与原请求的上限取较小值。必要预算超出上限时返回 `resource_limit`，在领取前处理。若只缺额外余量，计划保持可用并标记 `recovery_reserve_limited`。可用计划随原请求一并冻结，实际整轮调用仍沿原授权和额度。

## 样板登记与续制分开

仅供声线、节奏参照的同版样板可以在相应审核和授权范围内登记。明确限定适用角色、版本、范围和遗留观察，不因此占用录音槽。下列实读计数、测速与同组余批判据适用于实际制作及续制放行。识别 token 数不能填入实读单位数，质量观察不能自动签为合格。

## 首件与余批

首件采用与同类余批放行各有一个判断。首件原音达标、词句已核实且已采用，照原计划续制。首件原音偏慢时，负责人可采用合格的修后 WAV，再从原计划和额度开放一条有代表性的同角色完整对白。放行余批前读回代表句的原音达标结果和词句证据。可沿用同版本已完成、已核过的代表句。首件缺证据、首件低速且未采用修后成品，或词句有已知缺陷时，沿原卡补证或修复。

采用过的修复版也可经具名授权担任代表句。负责人核实同一冻结槽的原音与修后摘要、正式采用回执、修后实读单位数及当前测速，并取得该版本的原词、声线、接话和正常对白代表性核证。明确写下代表句、适用角色与逐槽范围。初次采用的旧首件若只覆盖本槽或用了另一种声线，可按原授权明确指定同组代表句来核余批，保留旧首件的原口径。整体试听意见按原表述留档，逐字和其他缺证项继续核对。

代表句仍偏慢或词句未核实，保留已交原件，暂停同角色受影响余槽。具名负责人按本项目方法办理定向修复、补录或例外。例外绑定具体话轮、版本和采用范围。其他独立就绪槽沿现有授权续制。

在实际领取入口同时列出可领槽、等待槽和原因。领取与生成继续使用任务本身的额度、锁和恢复账。轮换执行会话时据原账认领仍缺的槽，保留原音、修后候选和放行依据。

## 工程接入

`dialogue_pace.py` 提供可独立复用的只读命令。用本项目认可的计数单位填入标准和数量，原音和修后候选分别测量。

```sh
python3 -IB scripts/dialogue_pace.py measure --standard STD.json --wav CANDIDATE.wav --units N
python3 -IB scripts/dialogue_pace.py measure --standard STD.json --wav CANDIDATE.wav --units N --verified-units N
python3 -IB scripts/dialogue_pace.py measure --standard STD.json --policy PROJECT-POLICY.json --wav CANDIDATE.wav --units N
python3 -IB scripts/dialogue_pace.py eligible --snapshot SNAPSHOT.json
```

`--units` 传冻结稿单位数。只有同版实际发音已核对时才加 `--verified-units`，数值取实际发音单位数。放行快照包含 `plan`、`ready_ids`、`first_by_group`、`receipts` 和 `standard`，需要指定代表句时另传 `representatives`。实际领取由项目的生产入口按原授权和恢复账办理。

按当前项目标准复核时，`--policy` 取[凡人项目的同源配置](../../workflows/pace/project-policy.json)或各项目自己的配置，覆盖本轮硬下限。候选达硬下限且偏离目标区间时，回执标明需连听相邻对白。复核沿冻结参考音和检测口径，保存新测量回执。历史用途可直接传入当时的冻结标准。

`scripts/audio_pace.py` 提供两项通用判断。项目适配把原始和修后 WAV 各自交给 `measure_wav`，传入已冻结的 `standard`、`frozen_units` 与已有听证时的 `verified_units`。当前测量支持单声道 PCM16 WAV。标准包含 `unit`、`reference_id`、`reference_units`、`reference_effective_frames`、`reference_sample_rate_hz`、`minimum_ratio_bps` 与 `detector`。检测类型为 `sample_peak`、`frame_peak` 或 `frame_rms`，均需传真实的 `threshold_pcm16`，窗口检测还需传 `window_ms`。`frame_peak` 以每窗最大绝对值判定是否超过阈值，从首个到末个达到条件的窗口取有效时长，保留窗口内及窗口间停顿，末窗以文件末帧为限。输出的 `count_basis` 记录文本估算或同版核实，`actual_ratio_bps` 用于显示，最低比率的判定在此之前比较精确值。

适配用 `eligible_slots` 对照冻结计划、当前可领槽、按组首件、测量、采用及词句回执。冻结计划以 `representative_candidate` 标记符合条件的完整话轮，可显式指定其中一条作为代表句。查领和实际领取都核可领范围，实际领取时在原生锁内重查。测量和放行结果只能收窄原生产入口的可领范围。负责人在写入听审证据前，核原卡审核人、原评论、原始或修后版本和 WAV 摘要，沿当前项目的采用权限办理。已有生成产物继续以原恢复账为准。


### 按组读回已采用代表句

生产适配器从本卡冻结计划、当前采用账和具名授权读取快照。每组 `representative_releases` 可为 `null`，表示本组沿新规则等待完整回执。缺少该组则沿原判断。每条明确的组授权按下列字段传入。

| 字段 | 证据 |
|---|---|
| `first_slot_id`、`slot_id` | 原首件槽与所选的本组完整代表槽。后者须在冻结计划中标为 `representative_candidate` |
| `target_slot_ids`、`voice_binding` | 本次授权覆盖的唯一槽列表及原生声线绑定，例如 `C139/Ryan/960901`。代表句与目标槽的计划行使用相同 `voice_binding` |
| `version`、`raw_sha256`、`artifact_sha256` | 所选版本、原音摘要和正式采用 WAV 摘要 |
| `adoption_ref`、`authority_ref` | 采用回执及本组具名授权的可核引用 |
| `review` | 同版独审记录，按原目标核方法与覆盖，不统一要求审核者本人直接听 WAV。包含 `version`、`artifact_sha256`、`reference`，以及 `words`、`voice`、`seams`、`representative` 的 `verified` 结论 |

适配器将采用回执解读为该代表槽 `receipts` 条目中的 `adopted_version`、`adopted_sha256`、`adoption_ref` 和 `voice_binding`。原 WAV 与修后 WAV 按现行标准分别测量，放在 `raw` 与 `edited`。所选版本的 `count_basis` 使用 `verified_performance`，实读 `unit_count` 与冻结槽的 `frozen_units` 一致。选择原音时直接从 `raw` 取实测。旧原音的历史结果保留原件和原读回。

适配器负责从原卡复核作者、冻结范围、具体版本与撤回状态。缺证或冲突保持等待，已知缺陷进入修复分支。只有授权目标与原生 `ready_ids` 的交集可返回，原领取权限、余额、资源窗及互斥仍由现有受管入口逐次核实。


### 整体试听认可用作业务参照

有权批准人可对具体组的同版片段作整体试听取舍，并一次核定各目标槽的音频范围。适配器沿具名原件读回批准范围和撤回状态。组记录传 `mode: approved_reference`、`authorization_status: approved`、`authority_ref`、原负责人回执 `owner_ref`、`maximum_attempts: 1`，并按原计划列唯一的 `target_slot_ids`。代表槽和各目标槽的可信计划行提供相同的 `continuation_scope` 与 `voice_binding`。前者与组记录的 `scope` 对齐，包括 `project_id`、`issue_id`、`text_version`、`owner_id` 及 `scene: audio.continuation-contract`。声线绑定使用该组已核的原生参数。撤回或范围有变化时，保持原槽等待。

`review` 记录同版本、同 WAV 摘要、试听回执和 `overall: accepted`。已有采用件填 `reference_use: adopted`，沿原采用字段核实。仅作参照的片段填 `reference_use: reference_only`，用组记录的 `reference_ref` 对齐 `receipts` 中的 `reference_ref`、`reference_version` 和 `reference_sha256`。装配采用沿原账。音频须按当前标准达到底线，允许保留 `text_estimate`，已经证实的缺陷仍待处理。通过后返回 `approved_reference_pass`。实际生成沿原入口逐槽检查权限、余额和可领状态，产物逐件验收。
