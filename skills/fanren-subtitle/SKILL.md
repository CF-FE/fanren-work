---
name: fanren-subtitle
description: 凡人项目单集中文 SRT 制作、换轨复核和独立验收。按冻结纯口播、指定音轨与采样位置核正文及同步。
metadata:
  version: "0.2.1"
---

# 凡人字幕

本包独立运行，仅需 Python 3.10+ 标准库。原卡提供冻结纯口播 spoken.txt、同目录下的指定 delivery.mp3 与 assembly-receipt.json、版本摘要及重点接缝。先核集号、允许区间、播放起点、容差与接收人。未交轨时可整理句段，不能用字数推正式时码。

## 从采样表制作

**前置解除只允许准备。** 先核原卡已选音轨、适用修订、用途与接收人。正式对时前重读采用依据，换版、缺件或仅有候选时停相关动作。制作岗与独审岗分别取得定版输入，TEXT_PIN 为已选 spoken.txt 原始字节 SHA-256，AUDIO_PIN 为父级已选 assembly-receipt.json 原始字节 SHA-256；另核原卡 MP3 摘要和回执绑定。不得用候选现算值替代独立依据，不改原件换行。若原卡明示预选条件，核实已满足并引用该依据。

以受派单集目录为当前目录，S 指向本包 scripts。示例采用整轨零起点，每话轮一行纯口播，交件目录 subs 预先备好。

```sh
python3 "$S/subtitle.py" draft spoken.txt audio subs/cues.json --spoken-sha256 "$TEXT_PIN" --receipt-sha256 "$AUDIO_PIN"
# 对照指定 MP3 逐句实听，修订 cues.json 后再生成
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

独验岗从原卡另取定版输入与摘要，独立核原件，运行 check 并传入 --receipt 对实际字幕回执逐项重算，逐项比对原卡交件摘要。检查实际字幕文件与候选摘要，独立核逐句覆盖、采样时轴与原卡容差，定位重点接话、首尾和换轨区间。自动检查无法判断台词是否与声音同步。即使总长不变，也要按实际起音位置检查每句，词界不可靠时以完整短语组和采样位置举证。ASR 只提示疑点，听审分列版本、人员、已听区间和未验影响。

必验缺口合并退原岗；若仅余契约允许后补的听感，注明跟进人和影响，交负责人限定采用。影响剪点或必须先听时，暂停对应装配。上传不明先核同版附件。
