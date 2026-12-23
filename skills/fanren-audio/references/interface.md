# 本地程序调用说明

Python 3.10+ 标准库。可选 MP3 生成和核验需要当前环境 FFmpeg + FFprobe，且已有实际编码许可。仅在授权的输入及新输出目录运行，不扫描历史工作区或模型目录。路径用命令实际所在平台引号。程序不联网、不录音、不写审批或采用账，不能证明引用回执的真实性，调用方需从原卡核实。命令以 0 表示本次明确机械检查成功，1 表示不合、缺项或错误；不是业务验收或授权。

```bash
python3 scripts/audio.py --help
python3 scripts/audio.py wav ./take.wav --rate 24000 --sha256 "$WAV_SHA256"
python3 scripts/audio.py levels ./take.wav --window-ms 200 --sha256 "$WAV_SHA256" > levels.json
python3 scripts/audio.py check --script ./turns.json --turns-sha256 "$TURNS_SHA256" --manifest ./audio-manifest.json > check.json
python3 scripts/audio.py assemble --script ./turns.json --turns-sha256 "$TURNS_SHA256" --manifest ./audio-manifest.json --output-dir ./assembly-v1
python3 scripts/audio.py assemble --script ./turns.json --turns-sha256 "$TURNS_SHA256" --manifest ./audio-manifest.json --output-dir ./assembly-v2 --mp3-bitrate 128
python3 scripts/audio.py mp3 ./assembly-v2/delivery.mp3 --sha256 "$MP3_SHA256"
```

`TURNS_SHA256` 来自原卡已选话轮文件的独立 SHA-256，取其原字节，不按文件名推断。0.2.1 的 assemble 和 verify 必传 `--turns-sha256`，缺失返回参数错误 2。check 可不带以诊断结构，不能据此认定已选版。工具只在指定新目录独占写入，Windows 继承获准父目录权限，不创建额外临时树，不自动删除。失败保留半成品，回执最后写入。缺失、截断或摘要不符均不能交付。

MP3 128 kb/s 仅为调用示例。按原卡选与采样率兼容的码率。assemble 读取实际音频流 bit_rate，缺失或与请求不符时不写完成回执。verify 复测并逐项核回执。发现旧回执失实时停用该候选，按原卡核实处理，不能直接篡改交件。指定 tighter --max-seconds 可小于 1200，不允许大于 1200。已有目录无论成功或不完整都不重写，先对账。输出路径的父目录要真实存在；写新目录时中途故障保留不完整目录，只有完整 receipt 才确认结束。程序仅本地组装，因此执行前另核当前业务许可，尤其是配音及声线相关。每个槽只取声明的采用 WAV，原音签证和保留另沿原索引。

## 最简冻结稿 JSON

以下只说明形状，不是实际台词、冻结或许可。台本包可输出相同接口，旧格式通过同版无损人工映射得到。对象支持 turns 或旧 frozen_turns，两者不要混合；顺序是实际播放顺序。角色/标注词之外的内部标签不进 text。

```json
{
  "episode_id": "DEMO-01",
  "script_version": "example-v1",
  "turns": [
    {"id": "T001", "character_id": "NARRATOR", "text": "这里是示例文字。"},
    {"id": "T002", "character_id": "C001", "text": "且慢！"}
  ]
}
```

台本程序导出的 candidate_not_frozen / production_authorized=false 状态保持原字节；只有从原卡另行取得实际定版与独审证据，且证据绑定该确切 SHA-256，才可作为真实冻结输入。不得修改这些候选状态字段伪造冻结。

manifest 采用真实 script 文件的整体字节 SHA-256；每个 text_sha256 是该话轮 text 值 UTF-8 的 SHA-256（非包含 JSON 引号的字节）。实物同版关联需要可追溯的冻结、文字独审、配方版本、源、独审核及采用引用。示意占位符**必须替换为实测和真实证据**。没有 adopted 槽仍可 check 定位缺项，但不能 assemble。manifest 路径相对自身目录，允许子目录，不允许越出父目录、绝对路径或符号链接逃逸；不用复制原件只为聚齐文件，只有获准同版文件位于共同受控根时建立清单，受限件由原持有人核查。

```json
{
  "schema": "fanren.episode-audio/v1",
  "episode_id": "DEMO-01",
  "script_version": "example-v1",
  "script_sha256": "REPLACE_WITH_EXACT_FILE_SHA256",
  "freeze_ref": "original-freeze-id",
  "script_review_ref": "original-script-review-id",
  "scope": "full_episode",
  "sample_rate_hz": 24000,
  "channels": 1,
  "slots": [
    {
      "turn_id": "T001",
      "character_id": "NARRATOR",
      "text_sha256": "REPLACE_WITH_EXACT_TEXT_SHA256",
      "voice_version": "actual-voice-binding-revision",
      "stage": "adopted",
      "artifact": "audio/T001-adopted.wav",
      "sha256": "REPLACE_WITH_EXACT_WAV_SHA256",
      "source_ref": "original-source-job-and-version",
      "review_ref": "actual-independent-review",
      "adoption_ref": "actual-lead-adoption",
      "gap_after_ms": 0
    },
    {
      "turn_id": "T002",
      "character_id": "C001",
      "text_sha256": "REPLACE_WITH_EXACT_TEXT_SHA256",
      "voice_version": "actual-voice-binding-revision",
      "stage": "adopted",
      "artifact": "audio/T002-adopted.wav",
      "sha256": "REPLACE_WITH_EXACT_WAV_SHA256",
      "source_ref": "original-source-job-and-version",
      "review_ref": "actual-independent-review",
      "adoption_ref": "actual-lead-adoption",
      "gap_after_ms": 0
    }
  ]
}
```

check 要求唯一槽/唯一 ID、同集同版、逐轮 text SHA 及角色相符、具体采用和独审的引用、可读已采用 WAV 摘要一致、单声道 PCM16 指定采样率、非空非纯静音、完整 PCM。部分 subtotal 不代表最终总时长或时间轴。分段装配如果不是整集，明确范围；不得以选段假装整集。

拼接是精确 PCM 原序串联，可按人工确认的 gap_after_ms 插入显式零帧；不会裁切源 WAV，不自动添加或推算停顿，不做 DSP。输出 master.wav 逐 PCM 摘要与各槽及静音串联复算，逐轮实帧左闭右开时轴、可选 delivery.mp3 实际探测/全解码，含总时长和 SHA。仅指定 `--draft-srt` 时，SRT 按整轮实际边界初排毫秒，保留全文；太短不可表示、存在空行分隔冲突时拒绝。该字幕含自然静音，必须核人声实际起止、行长、剪点和 MP3 起点，不能当作经审字幕。程序只证明技术与结构，不证明原件文本发音、响度是否适合叙事、正式采用或发布权限。

## 语速实测

```bash
python3 scripts/audio.py pace --wav ./take.wav --standard ./standard.json --units 24
# 已有同版可追溯实际单位核实才填 --verified-units 24
python3 scripts/audio.py pace --wav ./take.wav --standard ./standard.json --policy ./policy.json --units 24 --verified-units 24
```

standard.json 格式沿当前实读项目规范，下面数字纯属合成示意；应换为实际冻结 reference_id、计量单位、单位数、参考有效帧、采样率及真实 frozen detector。

```json
{
  "unit": "audible_character",
  "reference_id": "example-reference",
  "reference_units": 24,
  "reference_effective_frames": 120000,
  "reference_sample_rate_hz": 24000,
  "minimum_ratio_bps": 7500,
  "target_minimum_ratio_bps": 9500,
  "target_maximum_ratio_bps": 10500,
  "detector": {"type":"frame_peak","threshold_pcm16":400,"window_ms":20}
}
```

`sample_peak` 逐样本阈值；`frame_peak` 每窗最大绝对值；`frame_rms` 每窗均方根阈值，窗毫秒转帧用整数 floor，实际 window_frames 回执。阈值使用 >=，有效范围从首个到末个达阈窗保留中间停顿。参考和候选必须相同方法，禁止从另一异构工具口径硬拼。不同历史冻结检测器有差异时使用其真实原适配器。本包以数字测量作独立证据，不替代受管领取口的 eligible_slots。policy 若另传，须按当次适用项目规则（已实读的 75/95–105% 不是对历史许可的覆盖）。结果 numeric_floor_met 只说明实测速度，text_estimate/verified_performance 是输入证据声明；verified_units 必须来自同版外部实际字词核对，计数相等也不证明逐字无误。没有实际证据时不填 verified_units。

levels 输出 RMS/峰值/rail_samples 的固定实帧窗，零音 RMS 为 null；只帮助定位音量骤降、弱音和可能饱和。程序不自动修音或归一化。声音身份、发音、尾音、接话、短词、响度和语气自然度留独审。

## 质量岗只读复核

```sh
python3 scripts/audio.py verify --script ./turns.json --turns-sha256 "$TURNS_SHA256" --manifest ./audio-manifest.json --output-dir ./assembly-v2 --mp3-sha256 "$MP3_SHA256"
```

独立核实原件和外部交付摘要，使用与制作相同的时长上限。重算清单与每轮时轴，逐字节核母带和插入静音、逐轮草稿、实际 MP3 摘要、格式和完整解码帧数。verified_files 只说明这些项目吻合，不证明外部采用有效、编码后可懂度或实听合格。播放端的实际偏移仍单独核验。

## 测试

```bash
python3 -B -m unittest discover -s tests -v
```

所有夹具均为程序构造的模拟 PCM，不代表真实语音、生产首件、Guard 权限或人耳听评。测试不联网、不取模型、不启动生产。
