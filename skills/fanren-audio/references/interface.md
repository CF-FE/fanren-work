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

## 岗位操作

### 禁用安装与回退

- 本包八件为 SKILL.md、references/{interface,production}.md、scripts/{audio,qa_client,stage_qa}.py、tests/{test_audio,test_qa_client}.py。Win 维护人核受管 Git 同提交可取，独审后在 fanren-repo 取包器同时固定 REV、fanren-audio 的 PINS 并复核其余包。缓存按新 REV 隔离，不覆盖旧树。目标岗本人在独立 Run 使用 read_fanren_skill，唯一参数 skill=fanren-audio。核返回 commit、逐件 sha256、directory 与 python_executable；不接受转发目录、附件或自行安装。旧 pin 拒绝新版是预期行为。
- Python 3.11 标准库，Win 核 3.11.15 隔离环境。编码与复验需受控 PATH 的 ffmpeg、ffprobe 8.1.2，核 docs/locks/ffmpeg-8.1.2-sources.json。生成宿主另核 docs/locks/qwen-tts-int4-win64-py311-cu128.lock.txt、CUDA 设备/显存、包导入及权重实际加载；项目保管方按独立清单核模型、合同和许可。Skill 不读权重、密钥或原账。岗只读冻结件与程序，只写自己的新候选与交件目录。先用 --help 和独立临时目录 tests/test_audio.py 验安装。
- 回退先由维护端停新，监督端核原操作号、Job 终态、余进程、扣用和产物，未知继续封停。保留运行目录及全部回执。恢复取包器此前 REV fe2da1de9a5ab4b22db0bfa9ddd0cedd8d154eea 和音频 pin 9c41410f25db9bc52d4a5ff1d937a7d4ed99542aeb82ac2cbb71592ba1b2261e，另起空目录读回五件及 0.2.4。回退不恢复旧授权。

### 操作顺序

以下用 Python 参数数组表示。共同参数 M 为 --script turns.json --turns-sha256 原帖摘要 --manifest selected.json --manifest-sha256 选版摘要。新命令要求每轮都有槽行，含 turn_id、character_id、text_sha256、voice_version、contract_sha256（独立核准合同原件摘要）。未选槽省略 artifact 和 sha256。已采用槽沿上文。只在可信私有目录使用；备料引用、哈希及本地缺槽均不能证明准录、未消耗或采用。

1. recover M 列原序 plan、已选原音行与 missing。读取失败、摘要不符、坏音、UNKNOWN 均先保全对账。每次中断先核原号，再从最近核准清单恢复。缺 WAV 而有账或已报先找回原件，禁止自动补录。
2. first M --turn ID --operation 原号 请求单首件。按独审采用及新许可用 batch M --turn ID [--turn ID] --operation 原号 原序请求缺项。revise M --turn ID --operation 返修原号 只对已选单轮，受管端从该号取已批表演调整，保留原词原声。只接收 receipt_ref，另核原号、实物和采用决定。无客户端返回 disabled，无任何裸模型回落。
3. 核新原音 wav、levels、pace 及独听。replace M --turn ID --replacement slot.json --replacement-sha256 采用行摘要 --new-manifest selected-v2.json 使用完整新采用行，原件另名，清单同目录只建新文件。失败的新清单隔离。回读后按新采用摘要更新 M，重复 recover。缺未选槽可用同命令补入。
4. 按上文 check、assemble，用更新后的脚本与清单，导出前核 recover 全齐，保留旧目录。handoff M --output-dir candidate-v2 --mp3-sha256 指定轨独立摘要 输出 JSON，含母带、原音、采样边界、回执摘要与 MP3 流 start_time 秒数。流起点与播放器实际延迟分别核。沿原卡交该 JSON、原音各版、清单、母带、MP3、采样回执、合同定位、原号及用量、接收人、听审与未验范围。工具不代发。

### 受管边界

正片客户端为空。QA 由同解释器隔离启动固定摘要的 qa_client.py，替代单独 EXE，宿主绑定为空。须由独立发行方另定版独审。操作人无配置入口。客户端协议为 stdin 单份 UTF-8 fanren.audio-request/v1 JSON（见 managed），stdout 返回 request 原样、state=returned、pending=false、receipt_ref。受管端按原号独立解析冻结件与合同，核当前本人、限次、原件、期限、停令及同 Job 监督，串行复核与消费，持久防重。Guard 维护方签发，监督人独立停新核退。客户端断联或超时须宿主独立收回 Job，现场未证不得启用。异常 STOP UNKNOWN 只按原号交维护人，禁止重试或重置。415 的 first_cast.independent_take 仅原单槽且有独立 Owner，不实现此通用协议，禁止借用。

QA-AUDIO-01 v1 在 M 另加 --acceptance 原验收清单，scope=qa-only，保留原稿 production_authorized=false。QA101 Vivian 对应 first、QA102 Ryan 对应 batch，仅 QA102 可 revise v2，按原验收清单延长指定停连。QA 受管宿主须独立核中文 CustomVoice 版本、两预置许可、本人及每项唯一原号，各最多一次合计三次，零增费，截止北京时间 2027-01-02 22:10 或现权更早截止。只限内部，禁克隆、入库、发布。业务同意与清单不授执行权。三份原音与两版采用清单均保留，分别核听。QA 不得转往正片或 415。

### 0.3.1 禁用构建与安装复核

无需编译或下载。先核整包独立摘要与八件原字节。受管 Python 3.11 运行
`-B -I -S scripts/stage_qa.py 新空目录 audio.py摘要 qa_client.py摘要`。
只建新目录，复制两件并回读，不配置服务或建账。使用只读 ACL，禁目录重定向。按取包器定版时保留整个 Skill。安装核实 RELEASE 为空、系统环境变量不能选端点，QA 请求返回 disabled。回退至 0.3.0 禁用版 7d5f6673，聚合 15355c9bbbea04d6ec6157cb53ab99f35c278f5ebc0fed97f3203a83f393e9eb；更早基线见上。先停新、核退、保留原账和在途，切回旧只读树并复核摘要，不删目录。

禁网私有临时根用 `-B -I -m unittest discover -s tests`。正例须在截止前至少 300 秒执行。测试只在临时副本替换 RELEASE 并重算测试 pin，独立合成桥不提供真实身份、权限、音频或账证。生产不得使用该副本。

### 416 专用桥交接

发行方另核固定三元组 RELEASE（只读 Python 桥绝对路径、SHA256、唯一已有 SQLite 文件绝对路径）及 Skill 内客户端 pin。不可由岗位提供。该库必须跨 Run 保留在受控宿主，客户端需受保护运行，岗位不可直接修改。表结构为
`attempts(slot INTEGER PRIMARY KEY, operation TEXT UNIQUE NOT NULL, binding TEXT NOT NULL, wav TEXT, receipt TEXT)`。
不自动建表。客户端顺序限定 first → batch → revise，第一次预检前即提交 pending。任何不明保留原行，不发下一项；本地文件不能替代服务端原子限次。由宿主覆盖客户端被杀、超时、最后回包丢失与跨端撤权，未核禁止启用。

受管桥以同一隔离解释器接收 JSON {mode,binding} 并回显 binding。字段见 qa_client.py。preflight 从真实 416 Run 取原号、同 Job、监督、许可、版本和 subject，按 6b799ac 的 managed_voice.Job.subject/preflight 及 guard_writer.operation 独立重算，另核 parent 所需 claim，不移用其他业务。dispatch 只按核定参数一次调用，消费前再验权限、同 Job 与停令，按 Job.exchange 及 worker 的 report 核 writer_returned，监督端确认零余进程、一次使用及 WAV 摘要。宿主须保管每次输入、终态与原始回执。当前没有可直接调用的现场桥，协议适配不得作为现场通过。

维护人以原始 stdin 请求原样交 `qa_client.py --receipt`，仅按已落盘的原号、Job、Run 查询 receipt，核实同一终态；返回 evidence_only，不解封、不改账。未完成预检无 Job、缺证或未用状态继续封停，交原监督人沿原号核退。无权不得代查。岗位 recover 只核材料。
