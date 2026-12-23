# 本地可调用程序

依赖 Python 3.10+、Pillow ≥10、fontTools ≥4.40。安装由获准环境自行处理；`python -m pip install -r requirements.txt`。不需要联网运行或秘密凭据，读输入只在获准范围，新目录输出，旧目录存在就拒绝。不得在正式生产目录试跑。程序的校验通过不等于可生产、视觉合格、已采用或已发布。

`brief.json` 例（路径以 JSON 所在目录为根；实际文件哈希用 sha256sum 或 Python hashlib 生成。示例中的 <...> 必须换成真实记录，不可冒作业务依据）：

```json
{
  "episode_id": "12-01", "version": "r1", "program": "脚滑的小子",
  "chapter": "示例篇", "title": "善意示例", "couplet": ["山门灯火照归人", "云海风声传旧事"],
  "story_ref": "<冻结稿/话轮/原文章段>", "main_action": "<主体动作和可见反应>",
  "reference_ref": "<采用样板及用途>", "asset_rights_ref": "<获准素材及本地排版许可>",
  "source_relation_ref": "<已核底图/遮题与成图同版关系>",
  "font": {
    "path": "fonts/selected.ttf", "sha256": "<实际64位小写SHA256>",
    "family": "<字体家族>", "weight": "<字重>", "version": "<发行修订>",
    "source_url": "<官方发行位置>", "license_path": "fonts/LICENSE.txt",
    "license_sha256": "<实际64位小写SHA256>", "license_name": "<同版开源商用许可证>",
    "rights_ref": "<实际用字许可核证>", "commercial_use_confirmed": true,
    "open_source_confirmed": true, "face_index": 0
  }
}
```

- `preflight` 检查字段、完整集号、两行七汉字、实际字体文件和许可哈希、cmap字形覆盖。确认来源、版本、法律适用及无系统回退字体由有权人负责，脚本不访问官方网址。字体TTC可指定对应face_index。
- `render` 从真正无字的、≥320px的单帧不透明方形PNG等尺寸合成，生成透明文字层、导线层、实测字墨框和160px估算字高；主图不缩放不拉伸。默认金框、角花、侧云与朱底主匾为排版起点。沿用已核的完整装帧或有特殊题长和位置例外时用编辑器完成后 export，避免叠两套框。脚本不能识别人体、脸和动作遮挡，所以必须打开同版图实检。
- `export` 对有编辑器源件的现成高清原图和相同画布的高清遮题图生成三图，保留原字节，不自行遮盖裁切、不改画。须由提交人核两个输入是否同版同构图及题字是否真实无误；脚本只核相同画布和固定缩图算法。源件按文件名后缀存档，依赖文件需要项目自行按原有交件约定补齐；不默认打包字体软件。
- `verify` 重算清单字节和SHA256，检查高清尺寸、160缩图像素确从对应源按Lanczos缩放；render另重算透明层与底图合成像素。仅在可信原交件清单的前提下证明没有混版或修改，不是签名，也不独立证明清单真实性。

**核对文案。** 四个封面命令均接受 `--script turns.json`，与独立取得的定版稿核 `episode_id`、`title`、`couplet`，任一不一致即失败。先按原卡核三项输入的版本与摘要（台本、简报、底图），不要从待验包自己抄一份依据。`verify --spec brief.json --script turns.json` 报告 `script_checked`。无话轮时简报必须另有具名核字依据。

**重排与遮挡。** render 件用同版工具执行 verify 并携带 `--spec`，重新比对固定字体、字墨框、叠层像素和风险记录。旧件沿用原工具版本。若栅格库或字体环境不一致导致复排差异，核定原版本后复核，不把环境错误当成已证实的画面缺陷，不跳过原简报。已有图 export 不能证明实际用字，`rerender_checked=false`，必须人工逐字查源层和实际落字。

**位置提醒。** 简报可选 `"focus_boxes":{"灯":[0.36,0.39,0.47,0.5]}`，坐标依次为左、上、右、下相对边长的比例。render 在 `review_flags` 列出与题字或装帧相交的指定区域，实图确认是否遮挡。未给位置或无提醒也要开图；程序不会识别谁拿着灯。缩图集名字墨不高于 10px、与回目或篇牌等高或更小时也提示复核，不据单项阈值判退。

独立复核时先向原卡核 `manifest.json` 的 SHA-256，使用 `verify --package 目录 --spec 原卡简报.json` 校验完整文件集及简报。漏列、丢件、额外文件或空编辑源均失败。省略 `--spec` 时只核包内一致性，不能证明使用了指定简报。按原卡核原画、遮题图及编辑源摘要，实开编辑源确认可编辑范围。

每次写入全新输出目录。生成 original.png、masked-source.png、titled-160.png、masked-160.png、manifest.json；render另出 layout-overlay.png（可编辑合成层）、layout-guides.png（只供叠版核位，不进实际封面）、layout.json；export保存 editable-source.*。SHA-256贯穿每个候选。不要把guides或mask误用为正式封面。

具名复核模板（独立记录，不改manifest）：

| 项 | 原件/查看模式/尺寸 | 结论、证据及位置 | 影响/是否要修 |
|---|---|---|---|
| 本集版本、素材/字体依据 | | | |
| 设计师：实际160px集名/集号/主戏 | | | |
| 高清：主动作、反应、姿态、人体手部 | | | |
| 高清：节目名、篇牌、回目、字形、遮挡 | | | |
| 同尺寸系列并排与同阶段人物形象 | | | |
| 独立无提示首读（如已约定） | | | |
| 独立核证：未参与该版制作/修订者、实际覆盖 | | | |
| 负责人采用范围/与下游装配引用的同版本摘要 | | | |

## 独立角色素材卡

```json
{
  "identity": "角色ID与别名", "stage": "时期与形态", "version": "r1",
  "usage": "适用范围", "rights": "素材许可依据", "evidence": "原文位置、参照版本、已知设计与待核点",
  "required": "必画特征", "forbidden": "禁画项", "delta": "本镜与常态差异",
  "art": {"path":"character.png", "sha256":"换成原件摘要"}
}
```

输入为单帧 PNG，可非方形。角色卡路径相对简报，交件为 `art.png` 和 `source.json`。原件和版本号由原卡提供，不从候选包反推。程序不改原卡或索引，不签认身份与权利。

## 单集插画

输入可为非方形单帧 PNG，原卡定尺寸和用途。简报沿用角色素材卡的 version、usage、rights、evidence、required、forbidden、delta、art 字段，用 episode_id 和 main_action 代替 identity、stage。evidence 关联同版话轮、人物阶段与图源。制作岗用 `python scripts/cover.py illustration --spec scene.json --out ill-r1`，质量岗另取原简报和源图运行 `python scripts/cover.py illustration-check --spec scene.json --package ill-r1`。交 art.png 原字节与 source.json，按约附分层源。实看原画、对照主动作与许可。该包没有封面清单，不得作为最终封面装配。
