# 凡人封面内部评审登记

[单集封面制作流程与验收规范](../skills/fanren-yanyi-storytelling/references/15-series-cover-consistency.md) · [封面案例](../assets/covers/README.md)

此入口只适用于 Multica 的原 `fanren-work` 项目。工作区和项目的原生 UUID 及实例由宿主受信绑定提供。项目负责人沿原卡收齐证据并登记。独立审核员沿原卡记录看过的版本、160px 首读和高清核验。负责人沿原业务发生的采用与结果分别回传。

运行端将已批准发布的规则 Git ref、实际仓库根路径、启用时间和路由版本存入私有绑定。仓库为 `CF-FE/fanren-work`，规则目录为 `decisions`，场景为 `cover.internal_review`。源能力使用负责人已获准的私有服务凭据，本地出箱保留跨 Run 的原 Scope 与事件。未启用的场景继续原链，既有原卡和在途检查点继续沿原版本。

使用 [Decision Service 项目输入结构](https://github.com/CF-FE/decision-service/blob/main/docs/v2/registration-contract.md) 和项目规则适配器的 `Site` 快照。原卡及父评论须用原生 UUID，登记证据须引用原图、实际 160px 图、审核原回复及本集实际采用的参照图号、版本和适用范围。将原图和小图的实际版本分别写入 `original_version` 与 `sample_version`。只有同版导出链路、SHA-256、独立复核和本集所用参照出处已核实时，才从对应原件给四个 `*_verified` 字段填 `true`。必过项结论用 `mandatory_checks_pass`。发现已证实 P0/P1 或其他明确阻塞项时填 `false`，待查结论保持空。技术内部采用只允许 `adopt`，原工作流实际可退修时可提供 `revise`。小图单独通过仍需高清和同版回件。已发布或已签认的结果继续以原业务证据为准。

在执行端已装 Decision Service 时使用下列入口，`RUN_BINDING` 与 `RUN_CHECKPOINT` 由宿主提供。默认登记只读快照并持久出箱，已启用服务传输时按原凭据同步。没有新自然业务时，用隔离账本及 `sample_kind=exercise` 验收。

```sh
python scripts/cover_decision.py --config "$RUN_BINDING" --checkpoint "$RUN_CHECKPOINT" --offline \
  preview --draft-ref refs/heads/review-rules < original-assessment.json
python scripts/cover_decision.py --config "$RUN_BINDING" --checkpoint "$RUN_CHECKPOINT" \
  register < original-assessment.json
python -m decision_service.project_rules --config "$RUN_BINDING" --checkpoint "$RUN_CHECKPOINT" \
  record REGISTRATION_ID < original-observation.json
```

采用和结果各用原观察及自己的事件版本，可乱序到账。回包未知时沿既有检查点与原号执行 `inspect`、`pending` 或 `flush`。正式启用后首笔沿新原卡核查；历史 CLOU-102、CLOU-114、CLOU-116、CLOU-117 只提供规则与回程对照。

## 在线直接结果试点

仅用在获准后首次开始的本项目自然 `cover.internal_review` 工作单元。原负责人沿本单位的原 Issue 和原评论线程操作，生产调用由 Multica Run 注入原 Agent 凭据。缺在线冻结回执时，该单位仍可沿既有业务路径办理，直接结果试点保持待验，历史或已开始的单位不得补入。

原线程的结构化记录用单独评论保存，正文第一行 `FANREN-ADR005`，之后为一个 JSON 对象。仅使用未编辑的原评论。时间取原生评论创建时刻；有独立的更早原件时仍留原业务证据，当前试点入口使用可按原生时间直接验证的评论事件。负责人事前指定具体执行者和独立核验者，核验者与负责人及执行者各为不同原生 Agent。评论都要带相同的 `unit_id`，以本单位的起始评论为根或祖先。

| 角色与 kind | JSON 中的附加字段与时点 |
| --- | --- |
| 负责人 `prepare` | `artifact_version`、`goal_scope`、`criterion`、`acceptance_node`、`producer_id`、`reviewer_id`、`execution_started:false`。准备事项发布时采用和执行尚未发生，后续 `snapshot` 沿同项目、Issue、工作单元、版本及标准。 |
| 负责人 `adoption` | 实际选定时发布 `artifact_version`、`candidate_id`，保留原业务采用。 |
| 执行者 `execution` | 实际把该版本交进原线程时发布 `artifact_version`、`adoption_comment_id`、`evidence_refs`。评论保留实际被提交的产物及可复核出处。 |
| 独立核验者 `verification` | 按事前标准核被提交的实际产物。填 `execution_comment_id`、被核 `artifact_version`、`registration_id` / `registration_revision`、`outcome`、`reason`、`evidence_refs`。`met/not_met` 须包含原件佐证，仍欠查证则留待验。更正原核验另发原生回执并附 `supersedes_revision`。 |
| 负责人 `version_link` | 跨版时同一单位用既有 `register` 的 `prior_registration_id` 登记后继，填 `from_registration_id`、`to_registration_id`、`goal_scope`；核验评论另带 `version_link_comment_id`。两笔仍以精确产物和同一已冻结目标核对。 |
| 负责人 `use` | 看见此前结果确实影响本次选择或做法后，填冻结的 `source_reference` 及实际 `applied_effect`。这是原负责人具名声明，佐证沿本次决定及实际动作留在原卡。 |

入口沿现有宿主的 `run`。事前 JSON 使用 `{"snapshot":{...},"prepare_comment_id":"原生评论UUID"}`。先查同场景候选，必要时带 `--cursor` 翻到末页。确要把某结果带入新决定时，向登记输入添加响应中的 `source_reference`，程序会在冻结前核精确修订仍可用并嵌入原决定输入。无合适结果时照常继续。取用与实际作用另走后续回执。

```sh
~/.config/decision-service/fanren-cover/run pilot-recall < next-cover.json
~/.config/decision-service/fanren-cover/run pilot-register < next-cover.json
~/.config/decision-service/fanren-cover/run record "$REGISTRATION_ID" < actual-application.json
~/.config/decision-service/fanren-cover/run record "$REGISTRATION_ID" < actual-legacy-result.json
~/.config/decision-service/fanren-cover/run pilot-observe "$REGISTRATION_ID" < verification-ids.json
~/.config/decision-service/fanren-cover/run pilot-use "$REGISTRATION_ID" < effect-id.json
~/.config/decision-service/fanren-cover/run pilot-flush "$REGISTRATION_ID"
```

采用沿原 `record` 写入，采用观察时间与原采用事件一致，采用证据须含对应评论引用。在时间不早于执行的真实业务结果回件内填写既有 `first_effective_action`，时间对应执行评论，证据含执行评论引用。若业务结果当时仍待验，应如实记待验。引用格式为 `multica:tencent:<issue UUID>:comment:<comment UUID>`。核验输入只传 `revision`、`application_registration_revision`、`adoption_comment_id`、`execution_comment_id`、`verification_comment_id`。取用输入传 `registration_revision`、`effect_comment_id`。后台读回作者、原线程、工作单元、事件时点及本地已确认版本回执，使用独立持久出箱。回包未知用 `pilot-flush` 沿同号送回。普通 `register/record/flush`、历史记录、项目统计等沿既有合同。角色确认和真实核验仍由原项目完成。

### 音频定点返工

音频试点使用 `audio.targeted-rework`。用于原单集、一个 P 槽内已确认且已获业务批准的补录或定点处理。整集重做、选声、未定的裁切处置及仅供技术测量的片段按原流程办理。报名试点只记录已经获准的动作。仍待批准的拆句、收停或换声应先沿原卡确认，不执行。

新窗口内，获准的业务批准人须在原线程发不可编辑的结构化 `FANREN-ADR005` 评论，JSON 的 `kind` 为 `authorization`，`state` 为 `approved`，并明确 `candidate_id:retake-segment`、`unit_id`、`episode_id`、`segment_id`、`artifact_version`、`transcript_revision`、`line_text`、`voice_reference` 和 `defect_ref`。撤销另发 `kind:authorization`、`state:revoked`、`authorization_comment_id`。负责人持用该原评论引用，准备条目与负责人身份本身不授业务批准。

- **事前边界。** 用 `<episode_id>:<segment_id>` 作为稳定 `unit_id`，如 `11-04:P023`。在 snapshot 的 `facts` 和原负责人 prepare 评论的 `audio_scope` 中锁同样的 `episode_id`、`segment_id`、`transcript_revision`、`line_text`、`voice_reference`、`defect_ref` 和 `action_authorization_ref`。在 facts 中按原件记录 `defect_confirmed`、`scope_verified`、`action_authorized`。标准来自本卡实际要求。在 facts 和 audio_scope 另锁数组 required_checks（直接目标必须核的项，至少 target_defect）与 preservation_checks（本次结论须保持的约束）。原生 prepare 的两数组分别按名称排序。无批准、无独立核听人或已执行的原单位均不纳入。
- **执行与后验。** 允许候选 `retake-segment` 和 `hold-for-listening`。暂缓保持待验；采用定点返工后，原执行者按现用入口产出小段及相邻实际接缝，给版本、原 Job 或 Run、成品及摘要。执行、核验都附同一 `audio_scope`。独立核听者在 verification 的 `checks` 分别填 `transcript`（实际台词）、`voice`（原角色声线）、`target_defect`（本次问题）、`seams`（相邻接缝、必要时字幕）、`technical`（对应卡上的实测）；值为 `pass`、`fail` 或 `pending`。五项原状态保留在被精确引用的独立核验原评论。仅冻结的直接必验与保真项决定 met/not_met。该集合全通过才写 met，有已证失败才写 not_met，否则保持待验。其他未验或失败项仍留原评论，供原整段验收独立办理。单修尾字时，可以只锁目标尾字及确需核实的保真项。
- **后继与取用。** 后继版本使用同一单集、P 槽、台本、声线、事前目标和原批准范围，沿 `prior_registration_id` 及原线程 version_link；改变台词、声线或返工范围时重新确认业务授权。定点返工结果可由现任负责人在新决策前按同场景读回，来源可来自项目内其他执行者。先核确切原观察、版本、范围和失败原因，由负责人决定是否适用。只有产生实际影响才写消费登记的原线程取用回执。现有登记及观察出箱做原号对账，已收响应不重写。

### 日常入口

现场以凡人宿主原 `run register`、`run record` 和 `run flush` 为主。沿真实工作线程原本就会留下的准备、采用、执行及核验评论，在末段追加一行 `FANREN-ADR005` 和一个 JSON 对象。正文给人阅读，末段沿上表核角色、版本和原件。不要为同一个业务动作再写一份旁账。已有有效业务批准沿原卡引用。试点本身不增加任何生成或其他额度。

- **原登记。** `run register < snapshot.json` 读取同线程、同单位和产物版本的原生准备。符合试点时在线冻结，输出保留原登记字段，另有 `direct_outcome.target` 回执。真实采用和执行由原角色按原任务获准范围办理。已要求试点的动作使用 `run register --require-outcome`，缺回执先用同一输入恢复。旧登记、未设新原生准备的普通工作、演练及同单位后继沿原入口。
- **历史先查后用。** 同一输入可先执行 `run register --recall-only < snapshot.json`，按实际 `next_cursor` 继续。判断同场景其他执行者的精确结果确有价值时，再执行 `run register --outcome-source 登记ID:观察修订 < snapshot.json`。确定来源与新决定一同冻结。读取不代表使用，发生具体影响时在原回件附上具名 use 机器区块。
- **原回传。** `run record 登记ID < 业务观察.json` 仍保存原采用、结果或到达节点，并检查已确认采用/动作与同原线程具名核验，生成独立观察。若核验比传统回件晚，`run flush --registration-id 登记ID` 会再看原线程。普通 `run flush` 也会重放已冻结的结果出箱。同号已办不会重记，进度仍待或失败时保留原意见和实际状态。既有 `pilot-*` 可继续恢复已知旧操作号。
