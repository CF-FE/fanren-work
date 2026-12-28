凡人音频只读听核与原卡回程

仅限 fanren-work 授权音频审核。先核同版 WAV 摘要、原回帖和在途。已听部分复用，已有尝试或状态未知只查原件。Win 原岗普通会话在本 Run 工作目录下载原 WAV 并核 SHA-256。实际入口是本机 Qwen2.5-Omni CPU，无需音频 MCP。只读使用宿主预置的解释器映射和版本清单，缺盘、版本不符或资源不足时停下报缺，不切换工具。PowerShell 以原件文件名和摘要替换变量。
$py=(Get-Content -LiteralPath "$HOME\.multica\integrations\dsh\review_listen.host.json" -Raw -ErrorAction Stop | ConvertFrom-Json).python
$tool="$HOME\.multica\integrations\dsh\review_listen.py"
& $py -I -B -X utf8 $tool --single-only --clip $target $sha
仅有目标时用上式。三段齐全且均待听时改为 --clip $before $beforeSha --clip $target $sha --clip $after $afterSha，不先单独跑。只缺单段声线语气且有授权时用 --voice-only --clip $target $sha。

补一个接话用 --join-only --clip $left $leftSha --clip $right $rightSha，按原顺序给两段完整邻句。两个接话可各补一次，已核的同一接话沿用。补同角对照用 --compare-only --clip $reference $referenceSha --clip $target $sha，参考在前，原卡须可核同角。接话是直连参考，同角比较是模型听感，各自留证。不得重复输入充当邻句。24k 单声道 PCM16，每次合计最多 30 秒。不截短、不联网、不录制。核 listen-*、voice-*、join-* 或 compare-* 内 inputs、job、return、原回包与编码日志，附证据及摘要。每个连续输入和重复覆盖分别记录，模型、真人、技术覆盖不合算。

每次听核包括 pending、失败和历史补听，按原约定回证，不覆盖旧判断。原卡核无同版回程后，在本次允许的触发父帖用原生 mention://agent/ 加现任凡人负责人实际 UUID 具名交还，要求当轮核收并按范围接续，不能仅写称呼。结构化回执要求单独交还时另帖。读回交接与目标 Run，遗漏提及且无在途时只补一次具名引用原回件；投递未知只核原号，不重听、不重派。执行权限和最终验收仍归原岗位。

## 凡人项目质量验收
按交付目标和实际证据覆盖验收。复用同版可核原件，独立审核人按风险选择经验证的等效方法，如冻结文本对照、ASR、PCM、已有模型听核和已确认的反馈。写清版本、方法、覆盖及局限，同源结果不重复计证。逐个实质疑点说明已排除、确认缺陷或证据不足及理由。不强制直接听 WAV，未直听如实记载。明确真人终听或仍影响交付的冲突仅补验缺项。不得代签、推定额外许可、改写历史或重问已答听感。
