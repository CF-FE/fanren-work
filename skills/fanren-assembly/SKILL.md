---
name: fanren-assembly
description: 凡人单集成品装配、换件恢复、Windows 单次实播及独立终验。用于核收 MP3、SRT、PNG 同名三件、母带及恢复索引。
metadata:
  version: "0.3.0"
---

# 凡人单集装配

仅需 Python 3.10+、Pillow、FFmpeg 和 FFprobe。以原卡给出的集号、定版摘要、采用记录、独审范围、接收人和用途为准。未到件先核独立分支，列出实际缺口、供给方和恢复点。不要取最新附件替代已选版。

## 产物处理岗装配

在受派单集目录准备以下输入，均相对本集 selection.json 定位。目录名可改，内部文件名固定。母带、回执和恢复索引只在获准范围交接。

- audio 内的 master.wav、delivery.mp3、assembly-receipt.json。采用零起点完整轨。回执声明 bitrate_kbps 时按 FFprobe 的音频流 bit_rate 重核，冲突交原岗更正。核起点、时轴、接缝与实长，最终单集不超过 1200 秒。
- subs 内的 episode.srt、subtitle.json。字幕回执须绑定本轨 MP3、原始音频回执、采样率、帧数、纯口播及校时表摘要。变速、插入、裁切或偏移改变时交字幕岗重新核收。
- cover 内的 original.png、manifest.json。限已采用的同用途高清图。核封面集号、字体与图源授权、独验和实际采用版。

三份回执为 UTF-8 JSON，episode_id 须一致。音频回执含 result=assembled_candidate、complete=true、playback_origin_frame=0、script_version、sample_rate_hz、subtotal_frames、master.sha256 和 mp3.sha256。字幕回执的 result 为 technical_only，含 mp3_sha256、srt_sha256、timeline_sha256（音频回执原始摘要）、spoken_sha256、cues_sha256、sample_rate_hz 和 frames。视觉清单含 artifact_version 和 files 中 original.png 的 sha256。原件或引用缺失时交实际提供方补件，不从待验文件虚构采用依据。

**写入前核选版。** 制作与独审各自从父卡取 `selection.json` 原件和独立摘要，核适用修订、用途、采用记录及六项摘要。禁止用候选目录自签、转换换行或重新序列化。`receipt_sha256` 取音频回执原字节摘要。缺件、冲突或换版时只停相关消费。脚本不核提供者权限。

```json
{"episode":"12-01","version":"r1","usage":"内部核收","adoption":"采用记录定位",
 "audio":"audio","subtitle":"subs","cover":"cover",
 "receipt_sha256":"音频回执摘要","mp3_sha256":"音轨摘要",
 "cover_manifest_sha256":"封面清单摘要","subtitle_receipt_sha256":"字幕回执摘要",
 "srt_sha256":"字幕摘要","png_sha256":"封面摘要"}
```

在单集目录运行，S 指向本包 scripts，PIN 为父级已确认的 selection.json 原始字节 SHA-256。仅写全新目录，异常中断保留现场，核已成后另选新版本。

```sh
python3 "$S/assemble.py" build selection.json package-r1 --selection-sha256 "$PIN"
python3 "$S/assemble.py" check selection.json package-r1 --selection-sha256 "$PIN"
```

核 `delivery` 内同名三件原字节与 `recovery.json` 的版本、来源和摘要。保留相对路径和原件，说明外部依赖与未备份范围。按约交原生附件集时到此即可，重编码交音频岗另出新版。

## 按约交接双包

先核恢复资料交接权限。三个相对目录固定为 audio、subs、cover，补齐定版 subs/spoken.txt 和 subs/cues.json。build 后执行以下命令，双包均回验成功再交。

```sh
python3 "$S/assemble.py" pack selection.json package-r1 --selection-sha256 "$PIN"
python3 "$S/assemble.py" restore package-r1/recovery.zip restored --delivery-zip package-r1/delivery.zip --selection-sha256 "$PIN"
```

- delivery.zip 仅含集号同名三件，如 12-01.mp3、12-01.srt、12-01.png。恢复包含 selection.json、上述九份输入及 package 下的 delivery 三件与 recovery.json。交付范围另有约定时按契约执行，不自改文件名冒充已验版本。
- restore 仅写全新目录，按白名单重建固定路径，核对两个包字节和选版，再执行 check。拒收重名、越界、链接和意外文件。单包展开超过 2 GiB 或选版文件超过 1 MiB 时不走本封装，沿原卡另核授权传递方式。失败保留现场，不手动清理。不得执行附件代码。
- 原卡交双包、两份摘要、选版来源及自检覆盖与缺项。

## 质量岗独验

独审先核独立性、附件读权、解释器及本次必验动作所需工具。双包交件先核原交件两份摘要，再从父级原卡另取 PIN，对接收处的实际两包独立运行 restore 并核恢复结果。散件交付用独立取得的选版文件运行 check；从原卡反查应交三件和母带，独立打开接收位置的实际文件，核摘要、命名和可恢复性。核全长解码结果与实际时长，在有效实播授权内再播放成品首尾、接缝与变化处，对照字幕起点、交接和末句。核实封面与集号、采用版和用途一致。源 WAV 听核不能替代导出后检查。模拟只按原卡明示范围替代，注明实测与未验项。

同版同范围证据可引用，核变化项及其下游绑定，原卡交缺陷位置或结论。仅已绑定旧单元时，沿原单元记录查既有投递，新件不启动旧检查点。单元接受、整集正式接受和公开发布分别核权，正式接受前核负责人原件、成品、原任务绑定、受管 episode.accept 和 acceptance_execution。失联查原执行号，不手改 SQLite。上传与外发另核实际写者和许可。

## 装配与质量岗独验的实播边界

各岗从直接父级独立取得同版 MP3、SRT 原件及两份 SHA-256。在本包目录用 Python 3.10+ 和 PATH 内的 FFmpeg（可用 `--ffmpeg` 指定可执行路径）。预检仅解码和核字幕时窗。离线复核先按原卡独立核历史回执来源和原件摘要，再用 inspect 读取原始事件数组。两者均不打开声卡。

```sh
python scripts/playback.py preflight episode.mp3 episode.srt --mp3-sha256 MP3_PIN --srt-sha256 SRT_PIN
python scripts/playback.py inspect episode.mp3 episode.srt --mp3-sha256 MP3_PIN --srt-sha256 SRT_PIN --receipt history.json
```

**仅当原卡明确授权本岗在该 Windows 主机对该版整轨实播一次**，确认该动作未被停令禁止、无既有执行、当前默认多媒体输出可安全发声且无其他音频后，以原执行号约定唯一新回执路径。质量岗不得沿用制作岗播放授权。未授权只做上述离线工作。禁止换名重跑，失败、失联、回执空缺先按原号对账。

```sh
python scripts/playback.py play episode.mp3 episode.srt --mp3-sha256 MP3_PIN --srt-sha256 SRT_PIN --authorized-once --receipt RUN.json
```

脚本只在内存解码为 24 kHz 单声道并衰减至 10%，不录音、不改设备配置。交原始 JSON 和标准输出，核默认端点 ID、音量静音、背景、WinMM 设备号、播放中同进程活跃会话、位置与峰值、WHDR_DONE、尾段和释放结果。按输出 cues 与 gaps 核每个字幕窗和空档的采样。空档无采样或峰值未回落时只列观测局限，不能判定静默。非零退出或缺证列未验，零退出仅说明本模式技术检查满足。端点混音与位置采样不能证明唯一声源、100 ms 接缝静默、主观听感或字幕语义同步。历史回执复核不得签为本岗实播。
