---
name: fanren-assembly
description: 凡人单集成品装配、换件恢复和独立终验。用于核收 MP3、SRT、PNG 同名三件、母带及恢复索引。
metadata:
  version: "0.2.0"
---

# 凡人单集装配

仅需 Python 3.10+、Pillow、FFmpeg 和 FFprobe。以原卡给出的集号、定版摘要、采用记录、独审范围、接收人和用途为准。未到件先核独立分支，列出实际缺口、供给方和恢复点。不要取最新附件替代已选版。

## 产物处理岗装配

在受派单集目录准备以下输入，均相对本集 selection.json 定位。目录名可改，内部文件名固定。母带、回执和恢复索引只在获准范围交接。

- audio 内的 master.wav、delivery.mp3、assembly-receipt.json。采用零起点完整轨。核起点、时轴、接缝与实长，最终单集不超过 1200 秒。
- subs 内的 episode.srt、subtitle.json。字幕回执须绑定本轨 MP3、原始音频回执、采样率、帧数、纯口播及校时表摘要。变速、插入、裁切或偏移改变时交字幕岗重新核收。
- cover 内的 original.png、manifest.json。限已采用的同用途高清图。核封面集号、字体与图源授权、独验和实际采用版。

三份回执为 UTF-8 JSON，episode_id 须一致。音频回执含 result=assembled_candidate、complete=true、playback_origin_frame=0、script_version、sample_rate_hz、subtotal_frames、master.sha256 和 mp3.sha256。字幕回执的 result 为 technical_only，含 mp3_sha256、srt_sha256、timeline_sha256（音频回执原始摘要）、spoken_sha256、cues_sha256、sample_rate_hz 和 frames。视觉清单含 artifact_version 和 files 中 original.png 的 sha256。原件或引用缺失时交实际提供方补件，不从待验文件虚构采用依据。

从原卡采用依据提取下列字段。三件实物及其三份回执的摘要必须来自获准版本，不能从待验目录自签。receipt_sha256 对应原始 assembly-receipt.json 文件字节。

```json
{"episode":"12-01","version":"r1","usage":"内部核收","adoption":"采用记录定位",
 "audio":"audio","subtitle":"subs","cover":"cover",
 "receipt_sha256":"音频回执摘要","mp3_sha256":"音轨摘要",
 "cover_manifest_sha256":"封面清单摘要","subtitle_receipt_sha256":"字幕回执摘要",
 "srt_sha256":"字幕摘要","png_sha256":"封面摘要"}
```

在单集目录运行，S 指向本包 scripts。仅写全新目录，异常中断保留现场，核已成后另选新版本。

```sh
python3 "$S/assemble.py" build selection.json package-r1
python3 "$S/assemble.py" check selection.json package-r1
```

delivery 内同名三件逐字节复用，无重复编码。recovery.json 记录恢复来源、版本、选版依据和摘要，保留相对目录结构与原件。交接时说明外部依赖和未备份范围。另需重编码时由音频岗另交新版并重新核对时轴。授权内重取已交文件须重算摘要，未知结果按原号查证。

## 质量岗独验

用独立取得的选版文件运行 check；从原卡反查应交三件和母带，独立打开接收位置的实际文件，核摘要、命名和可恢复性。核全长解码结果与实际时长，再播放成品首尾、接缝与变化处，对照字幕起点、交接和末句。核实封面与集号、采用版和用途一致。复用适用的子件独审，不能用源 WAV 的听核替代导出后检查。标明实际覆盖与未验范围，局部检查不外推全片。

原卡交缺陷位置或同版结论。父级核实接收人取到实物后交篇章接回。仅已绑定旧单元时，沿原单元记录查既有投递，新件不启动旧检查点。单元接受、整集正式接受和公开发布分别核权，正式接受前核负责人原件、成品、原任务绑定、受管 episode.accept 和 acceptance_execution。失联查原执行号，不手改 SQLite。上传与外发另核实际写者和许可。
