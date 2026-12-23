---
name: fanren-assembly
description: 凡人单集成品装配、换件恢复和独立终验。用于核收 MP3、SRT、PNG 同名三件、母带及恢复索引。
metadata:
  version: "0.2.2"
---

# 凡人单集装配

仅需 Python 3.10+、Pillow、FFmpeg 和 FFprobe。以原卡给出的集号、定版摘要、采用记录、独审范围、接收人和用途为准。未到件先核独立分支，列出实际缺口、供给方和恢复点。不要取最新附件替代已选版。

## 产物处理岗装配

在受派单集目录准备以下输入，均相对本集 selection.json 定位。目录名可改，内部文件名固定。母带、回执和恢复索引只在获准范围交接。

- audio 内的 master.wav、delivery.mp3、assembly-receipt.json。采用零起点完整轨。回执声明 bitrate_kbps 时按 FFprobe 的音频流 bit_rate 重核，冲突交原岗更正。核起点、时轴、接缝与实长，最终单集不超过 1200 秒。
- subs 内的 episode.srt、subtitle.json。字幕回执须绑定本轨 MP3、原始音频回执、采样率、帧数、纯口播及校时表摘要。变速、插入、裁切或偏移改变时交字幕岗重新核收。
- cover 内的 original.png、manifest.json。限已采用的同用途高清图。核封面集号、字体与图源授权、独验和实际采用版。

三份回执为 UTF-8 JSON，episode_id 须一致。音频回执含 result=assembled_candidate、complete=true、playback_origin_frame=0、script_version、sample_rate_hz、subtotal_frames、master.sha256 和 mp3.sha256。字幕回执的 result 为 technical_only，含 mp3_sha256、srt_sha256、timeline_sha256（音频回执原始摘要）、spoken_sha256、cues_sha256、sample_rate_hz 和 frames。视觉清单含 artifact_version 和 files 中 original.png 的 sha256。原件或引用缺失时交实际提供方补件，不从待验文件虚构采用依据。

**前置解除只允许准备。** 父级按实际独审交件在原卡确定选版，给出下列 selection.json 原件及其原始字节 SHA-256。制作与质量岗各自从原卡独立核对修订、采用范围及六项摘要。正式消费前重读该修订，原件未到、只有候选、摘要冲突或换版即停相关步骤，沿原号交回缺口。不得重新序列化文件、转换换行或用候选目录现算值充当父级定版。脚本只验证传入证据，不能证明提供者资格。三件实物及其三份回执的摘要必须来自获准版本，不能从待验目录自签。receipt_sha256 对应原始 assembly-receipt.json 文件字节。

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

delivery 内同名三件逐字节复用，无重复编码。recovery.json 记录恢复来源、版本、选版依据和摘要，保留相对目录结构与原件。交接时说明外部依赖和未备份范围。另需重编码时由音频岗另交新版并重新核对时轴。授权内重取已交文件须重算摘要，未知结果按原号查证。

## 按约交接双包

原卡允许直接交原生附件集时无需打包。要求 ZIP 时由装配岗自办，不交父级补包。先核内部恢复资料可在本卡传递。选版中三个相对目录固定为 audio、subs、cover，补齐 subs/spoken.txt 与 subs/cues.json，均用定版原字节。下例在 build 后运行，先复验三件、纯口播与校时表。用标准库封装，重新打开校验成员、CRC 和字节。双包均生成并回验成功才交付。

```sh
python3 "$S/assemble.py" pack selection.json package-r1 --selection-sha256 "$PIN"
python3 "$S/assemble.py" restore package-r1/recovery.zip restored --delivery-zip package-r1/delivery.zip --selection-sha256 "$PIN"
```

- delivery.zip 仅含集号同名三件，如 12-01.mp3、12-01.srt、12-01.png。恢复包含 selection.json、上述九份输入及 package 下的 delivery 三件与 recovery.json。交付范围另有约定时按契约执行，不自改文件名冒充已验版本。
- restore 仅写全新目录，按白名单重建固定路径，核对两个包字节和选版，再执行 check。拒收重名、越界、链接和意外文件。单包展开超过 2 GiB 或选版文件超过 1 MiB 时不走本封装，沿原卡另核授权传递方式。失败保留现场，不手动清理。不得执行附件代码。
- 原卡一次具名交双包和两份摘要、选版来源、接收人、自检范围与未验项。独审通过后同版可按原约定直接供父级核收；缺件、退修或换版仍由原岗接回。

## 质量岗独验

独审人先核未参与该版制改、附件读权和本次解释器依赖。双包交件先核原交件两份摘要，再从父级原卡另取 PIN，对接收处的实际两包独立运行 restore 并核恢复结果。散件交付用独立取得的选版文件运行 check；从原卡反查应交三件和母带，独立打开接收位置的实际文件，核摘要、命名和可恢复性。核全长解码结果与实际时长，再播放成品首尾、接缝与变化处，对照字幕起点、交接和末句。核实封面与集号、采用版和用途一致。复用适用的子件独审，不能用源 WAV 的听核替代导出后检查。标明实际覆盖与未验范围，局部检查不外推全片。

原卡交缺陷位置或同版结论。父级核实接收人取到实物后交篇章接回。仅已绑定旧单元时，沿原单元记录查既有投递，新件不启动旧检查点。单元接受、整集正式接受和公开发布分别核权，正式接受前核负责人原件、成品、原任务绑定、受管 episode.accept 和 acceptance_execution。失联查原执行号，不手改 SQLite。上传与外发另核实际写者和许可。
