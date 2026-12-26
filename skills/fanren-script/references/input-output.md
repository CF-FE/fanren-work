# 候选数据接口与调用

所有示例是虚构短句，不是项目实物。脚本只读明确的输入，写新文件或新目录；不会读网络、调用模型、申请凭据、领取资源、更新原卡、生产或冻结。Python 3.10+ 标准库。

## EPUB 原件与篇章供料

如果已收到固定同版纯文本原料包，跳过 EPUB 检索，按现有包、原文件和前后锚点查。需要 EPUB 时：

```sh
python3 scripts/episode_script.py epub-index --epub approved.epub --out epub-spine.json
```

索引按 OPF spine 真实顺序列出 idref、文件、linear、XML 标题、p 元素数、每个段落的序号及 SHA（包含空段，按解析后 Unicode 文字）。不将 spine index 当章节号；实际原料依照原正文的章段标题、文本和锚确认。未支持的媒体明确列出；损坏/XML DTD/多 rendition 等不支持时返回错误，不猜。索引包括原 EPUB SHA；并不证明与所登记 EPUB 相同，须对比项目的可信摘要。

`source-spec.json` 示例，路径相对 `--root`，before/body/after 按顺序。start/end 用当前底本真实定位字符串，程序不猜章号或段号；有可信摘要才填 expected_sha256，未知时保留未证，不伪造。允许紧邻上集末段、后集首段只作接缝；正文来源引用限定 body。一个正文条目可覆盖连续多个章段。

```json
{
  "edition": "示意 EPUB v0",
  "source_ref": "原篇章卡或已核料包引用",
  "entries": [
    {"id":"before","region":"before","path":"prev.txt","start":"上章最后一段","end":"上章最后一段"},
    {"id":"body-01","region":"body","path":"body.txt","start":"本集首段","end":"本集末段"},
    {"id":"after","region":"after","path":"next.txt","start":"下章首段","end":"下章首段"}
  ]
}
```

```sh
python3 scripts/episode_script.py sources --spec source-spec.json --root raw --out source-manifest.json
```

对获准的特定文件计算实际大小 SHA-256，有 expected_sha256 时不符即拒绝；路径必须在 root 内且为文件，不软链越界。输出不复制原文。若 EPUB 字节未取回，不能因此把固定包冒作原 EPUB；有权人已指定固定包才作为当次直接底本。源材料各自权限、摘要同一性和剧情连续性分开核。

## 逐轮候选编译

`episode.json` 至少包含：

```json
{
  "episode_id": "12-XX",
  "script_version": "v1",
  "title": "古阵疑云",
  "couplet": ["石阶回首见风云", "一语探知旧阵疑"],
  "roadmap_ref": "篇章计划的版本和位置",
  "source_ref": "本集原材料引用",
  "primary_question": "他为何停下脚步？",
  "endpoint": "了解进门的条件",
  "scene_brief": "候选镜头：人物立石阶凝视前方"
}
```

必填 episode_id 和 script_version；其余为可选候选元数据（若已给 couplet 则两行各七汉字）。正式封面使用负责人已定稿而非候选元数据。角色投影 `roles.json` 为 `{"character_ids":["NARRATOR","C001"]}`，从当集权威角色库提取稳定 ID，不重建声线库。

`turns.tsv` UTF-8（支持 BOM）、真正 TAB 分隔，CSV 引号规则允许字段内 TAB 或换行。必填列 `id, character_id, text, kind`，实际 dialogue/narrator_aside 必填 `dialogue_turn_id`；可选 `emotion, instruction, source_refs`。举例：

```tsv
id	character_id	text	kind	dialogue_turn_id	emotion	instruction	source_refs
P001	NARRATOR	眼前的石阶忽然暗了下来。	narration		平静	自然停顿	body-01
P002	C001	你先等一等。	dialogue	D001	警觉	轻重音	body-01
P003	NARRATOR	他抬起一只手。	narrator_aside	D001			body-01
P004	C001	此处似乎有些古怪。	dialogue	D001	审慎	留尾	body-01
```

- id 是本集稳定候选行 ID。同一发言被旁白打断时，不同候选行以同一 dialogue_turn_id 关联；角色保持一致，插话后即回原发言。连续普通叙述用 narration 无 dialogue_turn_id；另一角色或普通叙述关闭之前发言，禁止复活旧 ID。
- `text` 单独记录真正朗读文字，`instruction` 等只交给表演/音频岗作候选提示；声线合同和模型能力另核，不能由提示替代。
- source_refs 为可选逗号分隔 body 来源 id；来源清单已提供时，程序禁止引用 before/after 当作当集正文。没有明确引用会提示待核，不强迫每个普通原创连接句做机械考据。
- 输入转为统一候选 JSON 不是对已有原有正式 `speaker-annotations.json` 或生产 TSV schema 的兼容承诺。已有原冻件应先沿正式工具核 `validate-annotations / compile-annotations` 全字符图、五源绑定、活动摘要、独审及冻结许可，禁止直接替换。

```sh
python3 scripts/episode_script.py compile --meta episode.json --roles roles.json --turns turns.tsv \
  --sources source-manifest.json --cpm 300 --pause 0.3 --out draft-v1
python3 scripts/episode_script.py verify draft-v1
python3 scripts/episode_script.py diff draft-v1 draft-v2
```

`--cpm` 必须提供本集粗估假设（例 300）；估算只按 Han/字母/数字字符数除以每分钟字符数，并附句末标点粗估停顿，不使用 TTS 或字幕时轴。英文数字/BGM/停顿等实际差异可能明显，最终≤1200 秒须真实音频实测。

| 文件 | 用途 |
|---|---|
| turns.json | 统一候选数据：episode_id、script_version、turns[].id/character_id/text，加 kind、完整话轮关联和可选提示 |
| spoken.txt | 严格按原 TSV 文字串联，每行/块后 LF；保留正文 Unicode 字符和标点 |
| annotated-preview.txt | 人读可视文本，不用于 TTS 或字幕 |
| offsets.json | 纯口播的 0-based Unicode 码点半开区间，每行追加 LF 不计入该行区间 |
| manifest.json | 候选各输出文件相对路径、字节数、SHA-256；不包含自己，不无限递归 |
| review.json | 版本及摘要绑定、技术检查范围、粗估、缺口和人工复审待办；没有自动判定通过 |
| source-manifest.json | 若输入，可追溯的来源清单副本（仅摘要、定位及相对路径） |

首交编译用 v1。改稿在 compile 和 verify 同时指定 `--previous 前版目录`，核同集、连续版本及内容变更。旧 candidate-vN 可衔接 v(N+1)，其他旧标签先核定基线。无前版的 verify 和普通 diff 可查历史，不证明修订连续。

verify 查文件原字节、语音投影、offsets 和 review 绑定；不是签名或防伪授权，文件可被有权操作者改写，正式真实性回查原权威记录。diff 要求同集两份已验证候选，列新增/删除/改动/顺序及源与角色/元数据变化；它不决定是否只需修字幕或重录，同版独审和负责人核定影响。出错返回非零 2，不覆盖旧目录或原文件。部分新输出失败保留，修复后用新候选路径，不盲目覆盖旧件。

## 接入生产前

向负责人交原件引用、候选版实物、审稿证据及待核项，后续以原正式冻结/受管输入为准。音频 Skill 可读本 JSON 准备角色与话轮，但不得仅因本文件可解析即触发生产；字幕以实际音轨、冻结纯口播为准，封面以冻结剧情与定稿文字为准。候选版示例、语义验证和权限分开。

## 下游投影

仅当下游需要本地七列 TSV 候选时执行。原台本与下游候选分目录，勿互相覆盖。独验岗从原卡另取同版输入重算，核来源清单与实际章段；不得只读制作岗给出的哈希。

```sh
python3 scripts/project_tsv.py export draft-v1 --turns turns.tsv --roles roles.json --meta episode.json --out projection-v1
python3 scripts/project_tsv.py verify draft-v1 --turns turns.tsv --roles roles.json --meta episode.json --out projection-v1
```

投影需随候选提交 source-manifest.json，行号 P001 起顺排至多 100 条，每条均有正文来源和表演提示（emotion、instruction 至少一项），不可含制表符或行内换行。不满足时仍可交标准候选，不为投影篡改原词。输出为 turns.tsv（turn、role、direction、source、text、sha256、voice_contract）和 mapping.json，绑定输入 TSV 与纯口播摘要。role 沿用角色 ID，声线为 UNVERIFIED，授权与附件为 null，不是受管冻结件。

说话范围按 offsets.json 的 Unicode 码点半开区间查。mapping.json 对应 UTF-8 字节半开区间，原词摘要与末端不含行尾 LF，下一轮起点跨过该 LF。“走吧。”为 3 码点、9 字节，首轮正文 [0, 9)，下一轮字节起点 10。核逐轮原词及回拼完整口播。正式角色绑定、授权、附件、冻结与实际可读性另由原获权入口核验。
