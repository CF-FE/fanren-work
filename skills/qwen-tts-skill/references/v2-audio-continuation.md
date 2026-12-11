# 单集音频 V2 接续

按原项目、场景、集号、槽、版本和既有请求定位工作。音频定点返工从已发布的 audio.targeted-rework 路由登记。首件选声、续制合同与宿主发布按各自原入口办。已有登记、审核或 Job 继续沿原号；同一请求投递结果未知时先对账，仅核实没有受理才按同一意图补办。T5 标准转达的终点是具名签收，节目采用仍以生产索引为准。

## 已接入音频槽的后续优化

凡人负责人在 mac-work 原卡 Run 使用 `root=$HOME/.config/decision-service/fanren-cover`。先用 `python3 -I -B "$root/audio-speed-bridge/audio_speed_bridge.py" mac profiles 原卡UUID` 核启用时间、原槽、台本和声线。仅接续已接入的同词同声整槽，每个合格来源至多一回。旧登记和专票沿原号核账。新增优化版本沿下列入口续办，免逐版发布。

- 已有逐笔批准时，读原批准和前序执行。沿原线程准备，保留前序登记号、目标版本、原声线和冻结指令。用同一份输入走 `"$root/run" audio-approval-check`，核 `verified` 及 `managed_ticket.status=eligible_before_registration`，再走原 `pilot-register`、具名采用、`record`。已有登记直接恢复。仅有批准且缺额度时不启动。
- 常设语速许可须有同版独审、可核实测和当前直接结果 `not_met`。收到 `FANREN-CYCLE/1 renew` 后，依据该版实测和语境写新演绎提示到工作目录，执行 `"$root/audio-cycle" renew 上一版登记UUID --direction-file UTF8文件`。工具按前序找唯一后继，核原授权，办准备、登记及采用；未选择返工时按真实决策处理。其他缺陷不借用语速额度。
- 已采用时用 `"$root/audio-cycle" resume 本版登记UUID`。遇 `waiting_window`，本人沿 11-05 原 GPU0 排程核在途并按本 Run、本登记、目标修订和槽取得实窗，再执行同一 resume。冲突时沿原归窗事件接回。在途或结果未知只查原认领和 Job，禁止改号再录。完成后及时归窗。
- 生产者在同一 Run 先发同版结构化 execution 和实际 WAV，再从该执行线程具名交原定独审。审核者使用默认工作目录核原附件摘要和实测，回同版 verification 并交回原负责人。负责人补原结果和 pilot-observe。通过即停止优化。授权撤回、额度用尽、范围变化、证据矛盾只报具体缺项。
- 原登记器在采用或结果确认后检查一次性唤醒。当前 Run 能办的继续办，收尾唤醒先对账。触发失败用 `"$root/audio-cycle" after 登记UUID` 补查，已有同源唤醒不另派。无须重复请示或另开录音任务。新槽首次接入、换声线或能力改变才交维护者处理。

### 给独审的交件要求

在发起审核的原评论里写明以下要求，不能假定独审岗已挂载本 Skill。先发带 WAV 的 execution，确认首次执行已入账并读回登记修订，再由同一生产 Run 沿本次触发评论允许的父帖具名交原审核者，在正文引用刚发的执行帖。评论触发的 Run 用原 trigger_comment_id 作父评论，让审核请求与执行帖同父，不能把新执行帖当作可回复父帖。附实际登记修订、执行评论号、原基准和前后接话材料。前序目标修订不能代替已记载执行的修订。

请独审本人核原件，在原线程发不可编辑的初版原始回执。正文末尾独占一行写 FANREN-ADR005，下一行起只放一个 JSON 对象，不加代码围栏。kind 为 verification，逐项填写 unit_id、artifact_version、registration_id、registration_revision、execution_comment_id、audio_scope（逐字段复用原执行范围）、outcome、reason、evidence_refs（含 sha256:原WAV摘要）。checks 必须列 transcript、voice、target_defect、seams、technical，每项只取 pass、fail、pending。已冻结测速基准且作出明确速度结论时，按原方法附 speed_measurement，包括原基准、实测帧数、采样率、字数依据、摘要和各槽分项。未取到的资料和实际听审时长如实记录。仅在证据充分时判 met 或 not_met；未足以判断时明确待核缺项，保留原任务。回执后另帖具名交还原负责人核收。不得代评。

| 原卡发生的事件 | 接手人与当轮可执行动作 | 可以据以继续的原件 |
|---|---|---|
| 尚缺明确批准，或批准人与范围在两份来源 | 项目负责人对同槽同版查重，使用同一冻结数据生成给批准人看的范围和登记输入。保留原时点，旧准备之后收到的决定沿新准备读回。 | 有权人的当前原件或受信私聊回执、同一冻结范围、原账额度。续制参照与返工许可分别办理。 |
| 绑定缺失、审核岗无法取件 | 将具体服务、对象、操作和拒绝回交能维护该服务的运维岗位。对方用受管入口修复，目标执行人用自己的身份读回。 | 活动版本与绑定、审核岗取到的 WAV 摘要及其覆盖范围。单票发布和单集脚本发布各自验收。 |
| 首件已采用但同角色续制仍缺许可 | 先入账首件，同一原卡按一个代表轮冻结用途、声线和次数；查已有请示，缺失时由唯一经办提交一次。 | 代表轮合同、许可和真实单槽窗。其他音色、角色或审核分支依各自原件续办。 |
| 已采用的源位数变化 | 原卡负责人发布并读回装配索引后，核回总卡现有 ledger-snapshot 行，再办理下一件有前置的事。 | 原卡、原评论及索引附件、目标总卡读回；整集签认按原合同。 |

## 首次续制合同先登记再请示

项目负责人在同一原请求下冻结唯一的代表槽提案，使用随包 `scripts/audio_continuation_contract.py` 生成 `approval_input`。仓库源码位于项目根的 `scripts/audio_continuation_contract.py`，完整示例见项目 `docs/continuation-contract.md`。选择私聊核证路线时，原经办在发给批准人前用项目身份按同号查询，确无记录时登记一次并读回 pending，再将原范围交给 G8。符合项目现行约定的本人原生批准沿原路验源。首次续制由单集的续制入口核绑定，已获准的定点返工沿原音频登记器，分别使用原额度。

收到既有私聊转达而正式记录缺失时，按原号、确切提案和真实时点对账。G8 只能对亲见且范围一致的原答复具名核证；登记冲突、无法确认答复顺序或已撤回，继续核查原件。独立工具只读回执的 `receipt_readable` 表示批准来源可核；提出合同、声线已绑定、实际签窗及领用分别回证。

## 入账和恢复

在已启用 qwen-tts-skill 的凡人项目，负责人随真实采用回执附当前 audio-index.json，正文写版本、已采用/计划槽数和该附件的 SHA-256。用下列入口从原生附件重算，命令所需的是五个原生 UUID。先以项目工作区的 CLI 读回，再在来源原卡或篇章原卡的负责人 Run 内加 --apply。若不需要改行则直接返回 already_current。超时、并发冲突或本轮中断，保留原附件、评论和 Run，下一次沿同一条命令复查。

```sh
python3 scripts/audio_index_rollup.py --workspace-id "$WS" --summary "$CHAPTER" \
  --issue "$EPISODE" --receipt "$COMMENT" --attachment "$ATTACHMENT"
```

当前入口适配 clou101.audio-index.v1 的已采用 pieces 和 unresolved，以及已有指向同集原卡的 ledger-snapshot 行。它核作者、原附件字节、源槽唯一性和已采用件的摘要/帧数，更新对应集的数字、来源链接和本行各集的合计，同时保留原卡其余内容。受信主体仍是项目主责对源 WAV 的生产验收。新版本改分母、撤回采用、其他索引格式或来源冲突留原卡核对，由负责人按原件修订。如果已有原件不带该附件，不为补报计数触发新录制。发布前后均可从总卡原描述独立读取本行；accepted、Run 完成、宿主零副作用演练和实际采用分别计数。
