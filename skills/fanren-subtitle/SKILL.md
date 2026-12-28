---
name: fanren-subtitle
description: 凡人项目单集中文 SRT 制作、换轨复核和独立验收。按冻结纯口播、指定音轨与采样位置核正文及同步。
metadata:
  version: "0.3.0"
---

# 凡人字幕

草稿、生成、静态复核仅需 Python 3.10+ 标准库。另核原卡指定的播放与听辨能力。先核集号、用途、接收人、区间、重点接缝与容差。未交轨时可整理句段，不能用字数推正式时码。

## 从采样表制作

正式对时前重读选版，制作与独验各自从原卡取同版原件。TEXT_PIN 是纯口播 `spoken.txt` 原字节的 SHA-256，AUDIO_PIN 是 `audio/assembly-receipt.json` 的 SHA-256。另核 `audio/delivery.mp3` 原卡摘要与回执绑定。不得从候选反推或更改换行。预选须核实满足原约，缺件、版本冲突或换版先停相关消费。

以受派单集目录为当前目录，S 指向本包 scripts。示例采用整轨零起点，每话轮一行纯口播，交件目录 subs 预先备好。

```sh
python3 "$S/subtitle.py" draft spoken.txt audio subs/cues.json --spoken-sha256 "$TEXT_PIN" --receipt-sha256 "$AUDIO_PIN"
# 按下方质量岗独验节的 locate 用法取证，草稿阶段省略 --srt 和 --subtitle-receipt。对照证据校时、修订 cues.json 后再生成
python3 "$S/subtitle.py" build spoken.txt audio subs/cues.json subs/episode.srt --spoken-sha256 "$TEXT_PIN" --receipt-sha256 "$AUDIO_PIN" --receipt subs/subtitle.json
python3 "$S/subtitle.py" check spoken.txt audio subs/cues.json subs/episode.srt --spoken-sha256 "$TEXT_PIN" --receipt-sha256 "$AUDIO_PIN" --receipt subs/subtitle.json
```

- 草稿取每轮真实片段边界，含自然停顿，不能当成实听校时。播放起点有偏移先核实剪切和映射，当前工具只收同版、零偏移完整回执。按原轨采样帧编辑 turns 下每轮的数组，起点含、终点不含。24 kHz 下可将一轮改成 `[[0,12000,"走吧。"],[13200,24000,"快！"]]`。一项一条，保留姓名、括号、标点及字间空格，拼回须等于该轮原文。不得把制作提示、编号或语气标签写入正文。
- 遇错读、截断交音频岗处理。换轨后重新导出草稿，按实际变更点核到重新对齐或片尾，未变短语可复用。不得只改摘要。整轮边界不足以表达跨轮特殊同步时，按原件另验，不伪造采样位置。
- 原岗一次具名交 subs 内的 episode.srt、cues.json 和 subtitle.json，引用同版 spoken.txt 原件，注明重点序号、时段、实听覆盖及未验影响。换版另开目录，不覆盖原件。若写入中断，先查文件完整性，未齐不交，勿重写已核收文件。

### 输入接口

采样回执为 UTF-8 JSON。要求 result 为 assembled_candidate、complete 为 true、playback_origin_frame 为 0。episode_id、sample_rate_hz、subtotal_frames、slot_count 分别对应集号、采样率、总帧数和话轮数。mp3 含 sha256 与 sample_rate_hz。rows 与口播行一一对应，每行含唯一 turn_id、原词 UTF-8 的 text_sha256（不含 LF）、start_frame、end_frame_exclusive、frames 和 gap_after_frames。时段从零连续覆盖含停顿的全轨。确认真实播放帧与回执一致后再对时，文件摘要只能证明同版。

## 只读检查

在本 Skill 目录运行，同一时间原点下给出允许的起止毫秒。整集默认从 0 开始，末尾位置参数为实际结束毫秒。整集时码选段必须给 --start-ms，片段时码另核与原轨的偏移。

```sh
python3 scripts/check_srt.py spoken.txt episode.srt 1080000
python3 scripts/check_srt.py excerpt.txt excerpt.srt 7000 --start-ms 5000
```

输入为 UTF-8 纯口播及标准毫秒 SRT。脚本只忽略换行，保留空格与标点。返回 0 表示正文一致、编号递增、时间合法且未检出重叠，返回非零查看具体差异。若项目允许重叠，按约逐处复核提示。原件不符先查版本，不改冻结正文来消除报错。

## 质量岗独验

未参与制改的独审岗只领取同版 scripts 下的 locate.py、timeline.py、check_srt.py。独立从原卡取同版原件、三件交付及摘要，核实本次原音使用权限。以单集目录为当前目录，S 指向脚本目录。TEXT_PIN、AUDIO_PIN、MP3_PIN 分别为原卡 spoken.txt、audio/assembly-receipt.json、audio/delivery.mp3 的 SHA-256，不从待验件反推。

仅核三件时用 Python 3.10+ 标准库重算正文、时码和回执，再与原帖摘要比对，不解码、不调用模型。

```sh
python3 -B "$S/locate.py" spoken.txt audio subs/cues.json --spoken-sha256 "$TEXT_PIN" --receipt-sha256 "$AUDIO_PIN" --mp3-sha256 "$MP3_PIN" --srt subs/episode.srt --subtitle-receipt subs/subtitle.json --mode check
```

授权全轨定位时，将上行的 `--mode check` 替换为下列参数。用已配 SenseVoice 独立环境的 Python（Windows sherpa_onnx 2.0.1）。FFMPEG、MTMD 分别指本机 ffmpeg 和 llama-mtmd-cli，MODEL、MMPROJ 指 Qwen2.5-Omni-7B Q4_K_M 与配套 F16 投影，ONNX、TOKENS 指 SenseVoice 模型与词表。仅非人声测试音用 `--mode tone --ffmpeg "$FFMPEG"` 核停连，不调用识别模型，另核频率。

```sh
--mode speech --ffmpeg "$FFMPEG" --mtmd "$MTMD" --model "$MODEL" --mmproj "$MMPROJ" --sense-model "$ONNX" --tokens "$TOKENS"
```

- 原生 24 kHz 单声道 MP3 整轨内存解码，对齐回执总帧，禁止切片、导出原音。speech 以原卡获准且模型上下文能覆盖的整轨为限，Qwen 全轨辅助转写（2048 上下文、最多生成 320 token），SenseVoice CPU 全轨一次定位。工具错误、超时、帧数或锚点异常退出非零，保留错误及已执行步骤，先对账，勿盲重试。上下文不足、截断或缺证均标未验。
- stdout JSON 按 turn_ids 对照每条 windows，display 是原轨采样帧左闭右开窗，除以 24 得毫秒。比对 qwen_stdout、tokens 与冻结原句，qwen_diff、sense_diff 仅提示忽略标点空格后的差异。anchors 来自全轨顺序匹配，null 表示无匹配，重复词可能错配。检查 flags 中的 unmatched、anchor_outside、quiet，尤其首尾、接话和换轨区间。不得用识别结果改定版或将末 token 锚点当字尾。
- active_dbfs 列出 10 ms RMS 达到 -50、-40、-30 dBFS 的各段帧区间。对照相邻锚点、跨阈值停连与显示窗，按原卡容差列出短语、起止、偏差和疑点。噪声、拖尾和弱音处保留不确定性。词界不稳时按完整短语组举证。仅字幕调整后沿用同版全轨证据，按新窗逐项复核并用 check 重算三件，旧报告不代表新窗已验。换轨或变更回执先重核绑定及受影响区间。
- 退出 0 仅表示取证完成。按契约区分可读显示窗、精确字界和主观听感。要求实听时实听指定 MP3，记录版本、人员、序号、已听时段和未验影响。自动取证不能证明实际同步或真人听感。测试音不作对白听感结论。

可修缺陷与可补证据一次退原岗，复核差额。缺少听辨能力交组长补位。若仅余契约允许后补的听感，注明跟进人和影响，交负责人限定采用。影响剪点或必须先听时，暂停对应装配。上传不明先核同版附件。
