# 配角首件与续制接入

`scripts/dialogue_pace.py` 提供通用只读测速和计划回放。`scripts/fanren_cast_pace.py` 将同一检查接入凡人型配角首件、续制入口。对原生 `resume` 生成的 READY 计划取交集，实际领槽还在原监督器互斥锁内重新核对同一计划、原槽账与语速证据。原生 worker 和归档回执继续用于执行和恢复。

## 项目语速口径

凡人项目当前语速下限与目标区间统一取 [project-policy.json](project-policy.json)。普通配角的查领、首件和续制自动读取该文件。项目配置决定当前硬下限；历史 profile 即使仍写有 9000，也按配置计算当前结果。profile 继续提供冻结参考音、检测口径、文本、角色和原生计划。原回执和历史判定保留，复核同一个 WAV 时另存本轮结果。

目标区间含两端。语速达硬下限但低于目标区间，或高于目标区间时，负责人按 `adjacent_listening_required` 连听相邻对白，根据落差决定取舍。原词、声线、接缝和当集其他质量项按同版核对。剧情需要的迟疑、强调或停顿，逐句注明位置和原因。整集装配以同版采用回执和放行范围为准。

## win-work 调用

版本目录 `D:\fanren-workspace\audio-speed-runtime\pace-v1` 包含以下发布文件。

- `audio_pace.py`、`audio_pace_entry.py`、`audio_pace_policy.py`、`fanren_cast_pace.py` 和 `dialogue_pace.py` 取自仓库 `scripts/`。`project-policy.json` 从本目录同源发布到脚本同级。
- 每集参考与生产绑定放在 `profiles/`。CLOU-126 v1 的原始配置由 [clou126-v1-win.json](clou126-v1-win.json) 提供。

沿该集已有的 Python、任务身份、GPU 准入和额度执行。先核 `resume` 的 `pace_gate.eligible_slot_ids`，再使用当集原槽的轮号与生产 Run。CLOU-126 的两条首件和 21 条原续制均已完成，可直接用下例回放。

```powershell
$pace = 'D:\fanren-workspace\audio-speed-runtime\pace-v1'
$entry = Join-Path $pace 'fanren_cast_pace.py'
$paceConfig = Join-Path $pace 'profiles\clou126-v1-win.json'
& $q -I -B -X utf8 $entry --profile $paceConfig first resume
& $q -I -B -X utf8 $entry --profile $paceConfig continue resume
```

新批次正常领槽由对应已发布 profile 调用。先查本卡在途，再核 `pace_gate.eligible_slot_ids` 和原授权。

```powershell
& $q -I -B -X utf8 $entry --profile $episodePaceProfile continue run $turn $run
```

`pace_gate` 记录原生就绪槽、当前可领槽、各组的状态与代表槽，以及已交件同摘要的原音和修后数据。收到原生终态后可从同入口再次核账。若回件的 `pace_evidence_pending` 有值，沿原槽补测速与词句核对。

独审现有候选时，复用原 WAV 和同版冻结参考，显式传入当前项目配置。需要重现某份历史判定时，使用当次冻结的标准单独回放。

```powershell
& $q -I -B -X utf8 (Join-Path $pace 'dialogue_pace.py') measure --standard $frozenReference --policy (Join-Path $pace 'project-policy.json') --wav $candidateWav --units $frozenUnits
```

## 接入下一份正式冻结计划

1. 项目负责人确认适用的正常对白、原审批范围和实际原生计划。已冻结或在途的独立单句补录走其原授权回程。新普通批次由维护者在本轮原卡交付带语速核验的唯一操作命令。
2. 为计划发布一份 profile，声明原卡、冻结文本版本、读稿摘要、首件与续制入口路径及固定 SHA。沿实际生产合同写入测速单位、参考版本与帧数、采样率和检测方法。新 profile 的门槛从项目配置读取。由负责人在冻结读稿中确认完整、有代表性的计划槽，显式录入 `representative_candidates`，有已选定代表句时填 `representatives`。未核完整的拆片不录为候选。
3. 本启动器适配原生 `inspect/load/main` 和由 `custom.dispatch` 在同一互斥锁内调用 `custom.reconcile` 的首件、续制组合，例如本目录的 CLOU-126 配置。不同接口由原工具维护者接入 `audio_pace_entry` 的只读交集与锁内核验，并以原生完整冻结计划和 READY 槽为输入。先用隔离复现验证非空领槽结果和重复 Run 的同槽恢复，再发布新批次的命令。
4. 候选词句核听沿原独审回执，明确完整性、实际发音单位和候选 WAV SHA。负责人从原卡读取作者和原回件后，可由适配工具提供同 scope 的 `review_evidence_file`。记录为 `slots[槽ID].raw` 或 `slots[槽ID].adopted`，包含 `artifact_sha256`、`completeness`、`spoken_units`、`review_comment_id`、`reviewer_id`。程序核输入格式、范围和产物摘要，原回件真实性由发布该证据的负责人核实。已采用首件的摘要必须来自当集原生采用回执。

`review_evidence_file` 使用 Windows 绝对路径。未落原卡核听时保持缺省状态。以下为文件结构，字段值由当集原件提供。

```json
{
  "scope": {
    "issue_id": "原卡 UUID",
    "text_version": "冻结文本版本",
    "reading_list_sha256": "原生读稿摘要"
  },
  "slots": {
    "原生槽 ID": {
      "raw": {
        "artifact_sha256": "被听审的原音 WAV 摘要",
        "spoken_units": 28,
        "review_comment_id": "原卡独审回件 UUID",
        "reviewer_id": "原独审岗位 UUID",
        "completeness": "verified"
      }
    }
  }
}
```

修后件用 `adopted` 键并绑定该件实际 WAV 摘要。完成独立听审前，保留 `unverified` 或省略该件记录。


## 既有修复版作为续制代表句

受管单集适配器先读取正式装配采用账与同摘要的核词、声线、接话、代表性回执，再提供按组授权快照。字段见[按组读回已采用代表句](../../skills/qwen-tts-skill/references/dialogue-pace.md#按组读回已采用代表句)。使用 `dialogue_pace.py eligible --snapshot` 做无副作用回放，业务入口调用 `audio_pace_entry.narrow` 取授权范围和原生可领槽的交集，并在原锁内用同一证据重新核对。只要组授权已指定且证据待核，保留该组等待状态。受历史工具摘要固定的旧入口保留原发行字节，新能力按宿主受管发行入口独立验证。
