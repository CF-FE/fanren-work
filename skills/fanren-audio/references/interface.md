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

- 本包八件为 SKILL.md、references/{interface,production}.md、scripts/{audio,qa_client,stage_qa}.py、tests/{test_audio,test_qa_client}.py。Win 维护人核受管 Git 同提交可取，独审后在 fanren-repo 取包器仅更新目标音频岗的 fanren-audio 固定提交和聚合 pin，复核其余组合未变。缓存按新 REV 隔离，不覆盖旧树。目标岗本人在独立 Run 使用 read_fanren_skill，唯一参数 skill=fanren-audio。核返回 commit、逐件 sha256、directory 与 python_executable；不接受转发目录、附件或自行安装。旧 pin 拒绝新版是预期行为。
- Python 3.11 标准库，Win 核 3.11.15 隔离环境。编码与复验需受控 PATH 的 ffmpeg、ffprobe 8.1.2，核 docs/locks/ffmpeg-8.1.2-sources.json。生成宿主另核 docs/locks/qwen-tts-int4-win64-py311-cu128.lock.txt、CUDA 设备/显存、包导入及权重实际加载；项目保管方按独立清单核模型、合同和许可。Skill 不读权重、密钥或原账。岗只读冻结件与程序，只写自己的新候选与交件目录。先用 --help 和独立临时目录 tests/test_audio.py 验安装。
- 回退先由维护端停新，监督端核原操作号、Job 终态、余进程、扣用和产物，未知继续封停。保留运行目录及全部回执。恢复目标岗的 0.3.0 取包映射（见下），其他角色与 Skill 维持原映射，不恢复旧授权。

### 操作顺序

以下用 Python 参数数组表示。共同参数 M 需要再加 --acceptance 原件计划.json（生成、修订必需，仅核材料时可省略），其余为 --script turns.json --turns-sha256 原帖摘要 --manifest selected.json --manifest-sha256 选版摘要。新命令要求每轮都有槽行，含 turn_id、character_id、text_sha256、voice_version、contract_sha256（独立核准合同原件摘要）。未选槽省略 artifact 和 sha256。已采用槽沿上文。只在可信私有目录使用；备料引用、哈希及本地缺槽均不能证明准录、未消耗或采用。

1. recover M 列原序 plan、已选原音行与 missing。读取失败、摘要不符、坏音、UNKNOWN 均先保全对账。每次中断先核原号，再从最近核准清单恢复。缺 WAV 而有账或已报先找回原件，禁止自动补录。
2. first M --turn ID --operation 原号 请求单首件。按独审采用及新许可用 batch M --turn ID --operation 原号 按计划逐项请求缺项，每次一个独立原号和一个槽。revise M --turn ID --operation 返修原号 只对已选单轮，受管端从该号取已批表演调整，保留原词原声。只接收 receipt_ref，另核原号、实物和采用决定。无客户端返回 disabled，无任何裸模型回落。
3. 核新原音 wav、levels、pace 及独听。replace M --turn ID --replacement slot.json --replacement-sha256 采用行摘要 --new-manifest selected-v2.json 使用完整新采用行，原件另名，清单同目录只建新文件。失败的新清单隔离。回读后按新采用摘要更新 M，重复 recover。缺未选槽可用同命令补入。
4. 按上文 check、assemble，用更新后的脚本与清单，导出前核 recover 全齐，保留旧目录。handoff M --output-dir candidate-v2 --mp3-sha256 指定轨独立摘要 输出 JSON，含母带、原音、采样边界、回执摘要与 MP3 流 start_time 秒数。流起点与播放器实际延迟分别核。沿原卡交该 JSON、原音各版、清单、母带、MP3、采样回执、合同定位、原号及用量、接收人、听审与未验范围。工具不代发。

### 受管边界

同一固定入口经同版 qa_client.py 派发，文件名为兼容旧包保留。CLI 不接收卡号、授权范围、密钥、连接或账根。任务由受保护的 active.json 绑定已核契约、原号和顺序，切换任务仅更新受管数据。首件、批次、修订都要求完整原件、合同、原生授权、已报领用和工具内置进程监控。默认同 Run；仅原卡明确核准的未生成续办可核对受保护恢复记录和原领用回执，在本人新 Run 绑定一次。旧回执不能再次领用，不能作为新的生成权。当前仅支持已批准的本地中文 CustomVoice 逐槽契约，不外推到克隆或正片。无直接模型回落。

出现 UNKNOWN 时执行 `-B -I scripts/audio.py receipt --operation 原号`，从当前任务持久记录取回原请求，并由受管桥核原 Job、同 Run 与 Guard 回执。回执只取证，不重发、不退还额度或清锁。若权限已撤或无终态，沿原卡保留 UNKNOWN 并核账。recover 只核材料，不代替 receipt。

固定入口示例（参数均来自原卡，以下命令互相独立，不串行重放）。P 为 read_fanren_skill 返回的 python_executable，工作目录为其 directory。

```sh
"$P" -B -I scripts/audio.py --help
"$P" -B -I scripts/audio.py first --script turns.json --turns-sha256 "$T" --manifest selected.json --manifest-sha256 "$M" --acceptance plan.json --turn "$TURN" --operation "$OP"
"$P" -B -I scripts/audio.py receipt --operation "$OP"
"$P" -B -I scripts/audio.py handoff --script turns.json --turns-sha256 "$T" --manifest selected.json --manifest-sha256 "$M" --output-dir candidate --mp3-sha256 "$MP3"
```

416 只在获准的实际验收中使用同一入口。QA101 first、QA102 batch、QA102 原音采用后 revise。分别用独立原号，验收配置见同版受管端 profiles/416.json。临时权限不得扩展至其他任务。用毕先停 Win 再停 Mac，留证并保留工具。

### 0.4.0 禁用安装和复验

仅工程隔离环境运行 `-B -I -m unittest discover -s tests`。合成桥仅用于离线回归，临时树固定一次测试绑定后切换两个隔离任务。无真实录音。只安装双文件可使用 `-B -I -S scripts/stage_qa.py 新目录 audio.py摘要 qa_client.py摘要`。本工程候选 RELEASE=None，发行绑定及变更后摘要须另审。Win 获准发行后另起本人 Run 核全包逐件、聚合、版本与帮助。若须回退目标岗，恢复 7d5f6673d634e8d82daa81ae99241e018f2d3805，聚合 15355c9bbbea04d6ec6157cb53ab99f35c278f5ebc0fed97f3203a83f393e9eb，另目录读回五件。
