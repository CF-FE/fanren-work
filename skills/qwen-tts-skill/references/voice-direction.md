# 稳定角色声线和逐句表演

角色的年龄感、音色和常态表达放在已选角色的固定指令。场景、力度、停连和收尾跟随完整话轮。只填会改变演绎的项；普通对白可直接沿用既有配置。同一角色从平述转为喝问时，保留角色 ID、speaker、language、模型修订和已选采样参数，只调整该句需要的表演字段。年龄感是表演目标；原著年龄证据和真实听感分别记录。

## 制作前生成候选参数

在 Skill 根目录运行以下只读工具。输出到新文件，源草稿保持可回查。示例参数用于说明写法，按角色与上下文取舍。

```sh
python3 scripts/voice_direction.py base --age '成熟年长' --timbre '沉稳、略沙' > base.candidate.json
python3 scripts/voice_direction.py turn turn.draft.json --delivery '叫名有力' --phrasing '两个称谓之间短顿' --ending '问句收全，尾字清楚' > turn.candidate.json
```

- **角色层**：把候选 `base_instruct` 与原角色指令对照，保留已采用的声线特征，按角色原有确认范围合并进配置。`audible_age_proposal` 保留人物设计依据。单独填写年龄提议不会自动改变合成。
- **普通话轮**：输入一个冻结前的原段对象，例如 `{"id":"turn-07","character_id":"role-A","text":"你可听见？","emotion_key":"neutral","scene_intent":"隔门询问"}`。工具输出同一对象，新增现有 `performance`，将指令绑定原文精确 UTF-8 SHA-256。沿用角色词表内的 emotion_key。已有手写 performance 时保留原件，对照后选择采用版本。
- **已审标注流程**：输入待冻结的完整 scene-control entry，保留其 canonical_id、完整 span、turn、证据与摘要。工具只把表演参数编入已有 scene_intent。将该条放回原 sidecar，走现有校验和正式绑定；技术切分后的子句由原适配器继承。固定旁白沿旁白合同。Base clone 依固定参考和克隆参数工作；0.6B CustomVoice 缺少指令能力。这两类不套用 1.7B CustomVoice 的表演指令。

用原 `fanren_qwen_tts.py plan` 和同版输入生成 plan.json，照常保留原流程所需的标注与许可。需要验证参数是否落到模型请求时运行下例；其中 SEGMENT_ID 是 plan 内实际片段 ID。角色基线本次有变化时传 --base，其他情况可省。跨多个技术片段时按对应的片段 ID 核对。

```sh
python3 scripts/voice_direction.py preview --plan plan.json --expected turn.candidate.json --base base.candidate.json --segment-id "$SEGMENT_ID"
```

遇到场景字段存在而最终 instruct 没包含目标，先查选定角色及当前适配分支。沿原授权在制作前修正候选，避免为查配置而试录。

## 制作后核实际输入

```sh
python3 scripts/voice_direction.py receipt --run "$RUN_DIR" --cache "$CACHE_DIR" --segment-id "$SEGMENT_ID"
```

工具对齐原生计划、已完成片段、缓存键、Qwen 后端设置、生成回执及两份 WAV 摘要。结果含角色、模型、实际 instruct、采样、seed、原音 SHA、缓存命中情况。Base 记录其参考及空指令；mock 仅用于测试。原卡引用片段、原音摘要和回执位置即可。单集专用监督器另有回执格式时，沿其同一 Job 核实参、冻结指令与产物；缺失项标为未知，勿用事后写出的候选指令补当时的记录。历史成品无需为新格式重录。

字词清晰、角色年龄感、语气和同场可辨性按实际听到的范围分别记录。制作方优先对照同角色已采用样音，只有影响当下取舍的未决听点才合并送听。
