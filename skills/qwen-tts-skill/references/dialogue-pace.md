# 对白语速测量与批量放行

适用于有逐句生成计划、采用记录和可恢复领取台账的配音项目。项目在冻结计划中提供计量单位、参考音身份与测量数据、最低比率、检测方法，以及在有批量误判风险时需要先录的代表句。单位、语言、口径和比率由批准的项目规则确定。

## 对齐测量口径

候选原音或修后有效时长取自实际 WAV 的有效帧及采样率。以同一单位数除以有效时长，得到该候选的语速。达标所容许的最长有效时长为单位数除以（参考单位数／参考有效时长 × 最低比率）。

- 参考和候选用同一冻结测量口径。明确用逐样本峰值、按窗峰值或按窗 RMS 检测，保存实际 PCM 阈值与窗长。保留句内停连，低电平区用来定位可听查的剪点。
- 同槽分别保留原音和修后 WAV 的 SHA-256、有效帧、采样率、语速比例。保留冻结稿单位数，并标明本次是按文本估算，还是已按同版实听核对发音。疑似跳读、重复或转写分歧时补同版词句证据。
- 返工先比较达标所需净缩短量和已经听证可收短的停顿。能修时只改副本，复核字头、尾音和接缝。需要再录时，定位最慢的具体词位，沿原许可核范围和余额。

## 首件与余批

首件采用与同类余批放行各有一个判断。首件原音达标、词句已核实且已采用，照原计划续制。首件原音偏慢时，负责人可采用合格的修后 WAV，再从原计划和额度开放一条有代表性的同角色完整对白。放行余批前读回代表句的原音达标结果和词句证据。可沿用同版本已完成、已核过的代表句。首件缺证据、首件低速且未采用修后成品，或词句有已知缺陷时，沿原卡补证或修复。

代表句仍偏慢或词句未核实，保留已交原件，暂停同角色受影响余槽。具名负责人按本项目方法办理定向修复、补录或例外。例外绑定具体话轮、版本和采用范围。其他独立就绪槽沿现有授权续制。

在实际领取入口同时列出可领槽、等待槽和原因。领取与生成继续使用任务本身的额度、锁和恢复账。轮换执行会话时据原账认领仍缺的槽，保留原音、修后候选和放行依据。

## 工程接入

`dialogue_pace.py` 提供可独立复用的只读命令。用本项目认可的计数单位填入标准和数量，原音和修后候选分别测量。

```sh
python dialogue_pace.py measure --standard STD.json --wav CANDIDATE.wav --units N
python dialogue_pace.py measure --standard STD.json --wav CANDIDATE.wav --units N --verified-units N
python dialogue_pace.py measure --standard STD.json --policy PROJECT-POLICY.json --wav CANDIDATE.wav --units N
python dialogue_pace.py eligible --snapshot SNAPSHOT.json
```

`--units` 传冻结稿单位数。只有同版实际发音已核对时才加 `--verified-units`，数值取实际发音单位数。放行快照包含 `plan`、`ready_ids`、`first_by_group`、`receipts` 和 `standard`，需要指定代表句时另传 `representatives`。实际领取由项目的生产入口按原授权和恢复账办理。

按当前项目标准复核时，`--policy` 取[凡人项目的同源配置](https://github.com/CF-FE/fanren-work/blob/main/workflows/pace/project-policy.json)或各项目自己的配置，覆盖本轮硬下限。候选达硬下限且偏离目标区间时，回执标明需连听相邻对白。复核沿冻结参考音和检测口径，保存新测量回执。历史用途可直接传入当时的冻结标准。

`scripts/audio_pace.py` 提供两项通用判断。项目适配把原始和修后 WAV 各自交给 `measure_wav`，传入已冻结的 `standard`、`frozen_units` 与已有听证时的 `verified_units`。当前测量支持单声道 PCM16 WAV。标准包含 `unit`、`reference_id`、`reference_units`、`reference_effective_frames`、`reference_sample_rate_hz`、`minimum_ratio_bps` 与 `detector`。检测类型为 `sample_peak`、`frame_peak` 或 `frame_rms`，均需传真实的 `threshold_pcm16`，窗口检测还需传 `window_ms`。`frame_peak` 以每窗最大绝对值判定是否超过阈值，从首个到末个达到条件的窗口取有效时长，保留窗口内及窗口间停顿，末窗以文件末帧为限。输出的 `count_basis` 记录文本估算或同版核实，`actual_ratio_bps` 用于显示，最低比率的判定在此之前比较精确值。

适配用 `eligible_slots` 对照冻结计划、当前可领槽、按组首件、测量、采用及词句回执。冻结计划以 `representative_candidate` 标记符合条件的完整话轮，可显式指定其中一条作为代表句。查领和实际领取都核可领范围，实际领取时在原生锁内重查。测量和放行结果只能收窄原生产入口的可领范围。负责人在写入听审证据前，核原卡审核人、原评论、原始或修后版本和 WAV 摘要，沿当前项目的采用权限办理。已有生成产物继续以原恢复账为准。
