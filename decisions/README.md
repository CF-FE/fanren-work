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

### 结果上报来源

常规 `record / flush` 沿用原负责人和原服务身份。启用来源证明时，受管宿主与 Decision Service 为同一项目和原登记服务主体配独立的 `DECISION_OUTCOME_REPORT_ATTESTATION_KEY`，宿主运行时须同步支持接收证明的服务模型。证明签名随首次送出的原观察入库，断线沿同一判定和出箱修订重试。钥匙未配置时普通回传照常；首次入库时只保存实已核实的身份和原件，旧观察继续沿原件查证。

负责人持原 Run 身份回传时，宿主可以直接从冻结的独立审核员及原 `verification` 评论确认核验人。它同时核对原生 Run、核验时点和实际结论。原生上报人另外查证，普通回传无需加评论，有意留上报出处时由实际发帖人沿原线程保存以下结构化原件。批复、催办或审核人签字各有自己的权限。

| 原件 | 证明范围 |
| --- | --- |
| `result_report` | 由实际原生上报者发布。绑定 `unit_id`、`artifact_version`、`registration_id`、所见含执行的 `registration_revision`、`execution_comment_id` 和 `verification_comment_id`。核本人时以评论的原作者和同一 Issue Run 为准。 |
| `result_report_delegation` | 由原登记负责人在具名核验后发布。与上报同一范围，并填 `delegate:{"kind":"agent","id":"代理 UUID"}`。代理本人在原评论里填 `delegation_comment_id`。业务动作批准和独审意见都不赋予代报权。服务传输继续使用原负责人的登记凭证。 |
| `result_followup` | 由受管 Multica 网关以已绑定的 Dot 原生成员发送。正文使用同一登记、所见修订、工作单元、版、执行原件和 `target_id`，网关的原有幂等 `request_id` 与正文保持一致。核验尚未出现时可省 `verification_comment_id`。实际发布者可在上报原件里附 `dot_followup_comment_id`，宿主核原作者、指向、时点和同一动作后附来源。催办单独发生时不产生上报记录。 |

所有原件沿用 `FANREN-ADR005` 正文标记和原卡树。只证明实际有原件的字段；仅核到独审就展示具名审核者及服务实际入账人，原生上报方式留待核。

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

新音频授权使用未编辑的 `FANREN-ADR005` 结构化原件，`kind:authorization`、`state:approved`，明确 `candidate_id:retake-segment`、`unit_id`、`episode_id`、`segment_id`、`artifact_version`、`transcript_revision`、`line_text`、`voice_reference`、`defect_ref`，以及 `transcript_sha256`、有序 `segments`、整数 `max_generation_per_segment`。各片逐字相连必须等于原话轮。以原卡评论的实际作者为准，不接受正文声明的身份。

- **作者与来源分开核。** `pilot.json` 的 `audio_authorizers` 仍登记原批准成员；本人可直发。转达由登记的 `audio_g8_member_id`（G8 后端实际成员）、原生项目 `lead_id` 与宿主绑定一致的现任负责人，或登记的 `audio_coordinator_agent_id`（所属工作区原生 `system_key=mika`）发出。转达正文与原批准范围必须一致，`approval_ref` 引用由原批准人发布的同卡不可变原件；不能引用另一条转达冒充原件。转达不新增权限。撤销由原授权成员留 `kind:authorization`、`state:revoked` 和 `authorization_comment_id` 或 `approval_ref`；原批准、转达或其同源引用的撤销均阻断。
- **同卡自然语言批准。** 原批准成员已在原线程明确批准，但未附机器正文时，维护方独立核对全文和原件后，可在私有 `pilot.json` 的 `audio_native_approvals` 下以该完整原评论引用为键，固定 `{actor_id, created_at, sha256, grant}`。`sha256` 是原评论全文 UTF-8 摘要；`grant` 只记录核实过的完整授权范围，含上列候选版本、台本、分片及上限。入口仍实时读原评论，核同 Issue/线程、作者、未编辑状态、时间、全文摘要，再与结构化转达及冻结范围逐项比对。映射缺失或不符一律拒绝；坏的结构化原件也不得按自然语言降级。额度键为该原评论引用，正文引用的外部消息编号只留作线索，不证明原会话已读取，也不另增额度。
- **私域 G8 原话。** 只有维护方在持有原会话读取权时，才在宿主私有 `pilot.json` 的 `audio_external_approvals` 下按真实 `Sentinel_…` 存 `{original, grant, attestation}`。`original` 含 `ref`、`actor_id`、`actor_type`、`session_ref`、`created_at`、`raw_text`（原字节内容）；`grant` 是从原批准和本卡受信范围核出的上述结构化授权；`attestation` 含原批准人同线程确认原消息的 `comment_id` 和原正文 `sha256`。转达用该 `Sentinel_…` 作 `approval_ref`。仅有 Sentinel 字符串、转达人自述或未核原会话，不得录入。配置和原文留宿主，不入公开仓库。
- **已保存的 UI 转义。** 优先由可信发布端使用 UTF-8 正文文件发布干净 JSON。核过原生发帖身份后先严格解析。仅在 JSON 语法错误时对行级键名、已知数组边界及 G8 来源行的保存转义处理一层，再作严格解析和完整范围核验。新转达使用明确的 `approval_ref`，同格式无需按评论加入名单。既有 G8 标准来源行内的原卡评论号只作为查找线索，仍核其原生批准者、原文及范围。已有 `audio_imported_relays` 私有绑定可读，适用于缺少规范来源引用的历史条目。

**先定请示范围，再由原批准人确认。** 负责人从同一份事前 snapshot 运行以下命令。此时可留空 `action_authorization_ref`，待批准后填原生来源。默认输出可直接给 G8 的范围文本，`--packet` 额外输出原卡父评论、范围 SHA-256、`native_proposal` 和兼容的原生授权草稿。新原卡请示由负责人以原生评论发布完整 `native_proposal`，原批准人直接回复「同意」。私聊请示按原请求号保存 `scope` 全文。程序核可读范围与冻结字段，按实际回复时间核作者、原帖和同一额度。范围有变化时沿原工作流明确实际变更，再按新的真实时间确认。

```sh
~/.config/decision-service/fanren-cover/run audio-approval-scope --packet < approval-draft.json
~/.config/decision-service/fanren-cover/run audio-approval-check < prepared.json
```

已发布的旧提案只有在能核真实父帖、同一份唯一附件及范围摘要时，才由宿主维护者在私有 `audio_native_proposals` 逐笔绑定评论原文、附件和范围摘要。入口用当前 Run 身份取原附件，验证作者、归属及实际字节；原批准人仍在同一父帖直接回复。保留历史评论及原批准，回复后的准备回执沿实际发生顺序留档。

仅在维护方已独立核对原批准人顶层确认与同卡唯一、早于确认定稿的提案，且已核历史冲突与撤销时，宿主可在私有 `audio_native_confirmation_links` 下固定原证。键用顶层确认完整原生引用；值固定 `binding_method: host_verified_native_confirmation`、`actor_id`、`confirmation_created_at`、`confirmation_sha256`、`proposal_id`、`proposal_revision`、`proposal_created_at`、`proposal_updated_at`、`origin_parent_comment_id`、`question_key`，并以 `excluded_delegation_comment_id` 明列只作经办审计的代发评论。对应提案仍须有 `audio_native_proposals` 的全文及唯一附件绑定。入口实时核本人未编辑确认、具名提案、附件、时序及原槽一次；不读取经办委托来作本人见证，登记和显式目标的授权证据也不包含它。原业务及确认线程内对原确认或提案的结构化撤销仍有效。旧的同显示账号指回映射不兼容，须整条替换后再启用，不深合并。

`prepared.json` 沿既有 `{"snapshot": {...}, "prepare_comment_id": "..."}`。验源执行与登记相同的原作者、线程、摘要、范围、时点和撤销校验，以只读方式查询已有额度占用。返回 `verified` 时按原入口登记，`recover_existing` 时按返回的 `registration_id` 找原账。正式登记再次对账并原子预留。同一集、原卡、工作单元和候选版即使换请示号、question key 或批准来源，也只沿一份登记恢复。

- `source_unavailable` 沿同一请求等连接恢复，`awaiting_reply` 沿同一请示等原答复。收到 `source_not_found` 时先核当前原卡线程、服务和请求号。
- `source_incomplete` 或 `source_unverified` 由有权人补具体原证。 `scope_mismatch` 或 `prepare_scope_mismatch` 比对原批准、准备回执和冻结范围，沿原授权处理差异。
- `source_after_prepare` 或 `source_time_mismatch` 保留旧记录。合法的后续确认以实际发生时间留档；在原批准后由负责人另留准备回执，用既有显式 `pilot-register` 选择新准备。已有登记时先查原号及用量，再判断能否继续，不倒填旧记录或拆成第二份额度。

- **事前边界。** 使用稳定 `<episode_id>:<segment_id>`。在 snapshot 的 `facts` 和负责人 prepare 的 `audio_scope` 中锁同样的集号、段号、台本修订与摘要、原词、声线、缺陷、结构化授权评论引用、分片顺序和每片额度。facts 仍须 `defect_confirmed`、`scope_verified` 和 `action_authorized` 为真；两处都锁排序后的 `required_checks`（含 `target_defect`）和 `preservation_checks`，独立核听人不能是负责人或执行人。新轮先冻结在线目标，原生采用须引用同一登记及目标修订。`register` 读回 `audio_authorization` 来源及 `direct_outcome.target`；原文、角色、时间、摘要与批准范围存入原宿主检查点。
- **执行与后验。** 允许候选 `retake-segment` 和 `hold-for-listening`。暂缓保持待验；采用定点返工后，原执行者按现用入口产出小段及相邻实际接缝，给版本、原 Job 或 Run、成品及摘要。执行、核验都附同一 `audio_scope`。独立核听者在 verification 的 `checks` 分别填 `transcript`（实际台词）、`voice`（原角色声线）、`target_defect`（本次问题）、`seams`（相邻接缝、必要时字幕）、`technical`（对应卡上的实测）；值为 `pass`、`fail` 或 `pending`。五项原状态保留在被精确引用的独立核验原评论。仅冻结的直接必验与保真项决定 met/not_met。该集合全通过才写 met，有已证失败才写 not_met，否则保持待验。其他未验或失败项仍留原评论，供原整段验收独立办理。单修尾字时，可以只锁目标尾字及确需核实的保真项。
- **Decision Service 私聊核证。** 源端用 `scripts/audio_authorization.py < snapshot.json` 生成中文范围原文，私聊按这段文本请示。G8 冻结并取得原号后，具名角色在原线程转达，结构化字段用 `approval_request_id` 和 `approval_issue_ref`，后者引用原请示评论链接。维护方用 `pilot.json.audio_private_approval` 配置可信 `issue_base_url`、A 返回的 `attestors` 及继续走历史专项的 `protected_units`。Mac 用现任负责人既有项目凭据 GET 读回、核人和时序，核证人和批准人分别校验。
- **私聊补录出票。** 两端宿主在已受管 Issue 的 `execution_issues` 分别启用。Mac 保存在 `audio_private_approval`，Win 保存在 `private_approval`，沿用共享调度、原窗口、原项目负责人和受监督 Windows Job。首轮仅支持整句原槽一次补录，事先冻结 `retake_instruction`。声线引用由实际 Win 配置生成，格式为角色标识、预置、语言、`seed=` 和键排序紧凑 JSON 的原生成参数，按斜杠拼接。Win 按原槽及实际声线比对，执行只替换已批准的表演提示。已有专项的单元继续使用自己的原额度和原入口。关闭新领用时保留读回所需的历史脚本路径、票据及账本。
- **新一轮与取用。** 同一槽使用相同工作单元、目标、验收节点及 `prior_registration_id`，新版本用新 question key 和独立的新批准。检查点按原批准引用排他预留，不按转发评论号增额度；同一输入恢复原登记，不重复消费。旧登记、普通结果和独立核验保持原合同。真实取用仍按同场景先查原观察、版本、范围和失败原因，只在实际产生影响时记录。
- **拆段失败后获批整轮重录。** 仅在 `audio_native_whole_retake` 精确绑定原卡、已核前序、本人确认、候选版、原槽和一次上限时启用。旧登记的目标与验收节点继续作为系列关联键；新轮保留实际准备范围，在 `direct_outcome.target` 显式冻结整轮复查内容与本版验收标准，并引用具名准备和原批准。`record` 的账面 `goal_id` 仍用线上登记的关联键，独立听核按显式目标和本版 `audio_scope`；不改旧版观察。确认在线目标和原生采用且未撤销后，Mac、Win 两端的受保护桥配置同样逐条核对该绑定，沿原 Run、GPU 窗和同一额度账执行原槽一次。使用本地冻结原声线和表演提示，不从这个票据更改 instruct。撤下精确绑定只关闭新领用，已有 Job 沿原号恢复。

**宿主发布与回退。** 维护方先备份实际仓库提交、启动器和绑定配置并做 SQLite 一致性备份，原检查点继续单写，禁止换空库。按原变更流程在 Mac 更新 `~/.config/decision-service/fanren-cover/run` 所指 checkout，核 `HEAD`、`binding.json` 的项目与场景、`pilot.json` 的两角色及原批准绑定；不要输出凭据或私域原文。用实际入口、隔离检查点及非生产服务回读注册目标和来源，验证角色拒绝、同源重放和旧登记；生产仅查原号状态，真实首单由负责人执行。需回退时暂停新音频授权，回切原启动器所指发布提交及私有配置；保留现有 SQLite、原事件和出箱，不恢复到旧库重置额度。新适配器的待发项待同版本恢复，旧登记仍走原读回；不动封面及通用审计。

### 语速失败续额

该常规授权仅覆盖凡人本场景。维护方将可回查的原生授权原件固定到宿主私有 `pilot.json` 的 `audio_speed_renewal`，包含 `issue_id`、`comment_id`、`actor_id`、`sha256`。适配器在线读取原成员原件，锁作者、项目、时间和未经修改的摘要。移除此绑定即可停开新续额。通用桥做单笔生产验证时设置 `execution_ticket_source`，以原 `registration_id`、已独立核证的主 `artifact_sha256` 和确需修改的 `slot_ids` 限定实际发票。其他合格源仍可按原监督入口登记、续办和复测。旧部署的 `pilot_source` 同时限制登记和取票，仍可读。历史出箱保留。

- 首次冻结在 `audio_scope` 与登记 facts 同时锁 `speed_standard`。按实际已采用参照填写 `method` 和 `reference_id`、`measurement_unit=pronounced_han_characters/second`、`reference_characters`、`reference_effective_frames`、`reference_sample_rate_hz` 及按顺序排列的 `slots`，逐槽填写真实 `slot_id` 和发音汉字数 `pronounced_han_characters`。`minimum_ratio_bps` 从[项目语速配置](../workflows/pace/project-policy.json)读取，冻结目标写「整轮字速至少参考值」和同一值换算后的百分数。旧单若只有文字百分比且原卡有可核验的精确参照，可在宿主按原登记号核证 `audio_prior_speed_standards`，绑定旧登记前的原评论、原文摘要、冻结台本摘要和当时的参照值。沿旧冻结目标复算历史结论，找不到原精确参照时保留待补证。
- 仅因旧语速下限卡住的活跃候选，先按[项目当前口径重测同一 WAV](../workflows/pace/README.md#win-work-调用)，另记本次阈值、原件摘要和独审结果。当前语速达标时由负责人继续核其余质量项，若考虑采用则沿原卡签认该版本。保留旧登记的目标、执行、结论和用量；确需续额仍沿原授权核验。
- `method` 支持 `rms-184-10ms-trim-outer-silence`、`rms-dbfs-minus40-10ms-trim-outer-silence` 和 `dbfs-minus45-trim-outer-silence`。沿本卡实际采纳的口径填，引用原测量记录，保留句内停连。早期缺方法字段的登记继续按其原 RMS 184 合同。整轮只有一个槽且交付就是槽件原字节时，两者可共用 SHA 和实测有效帧、采样率。多片仍须分别对齐实际执行槽和主回拼件。
- 执行回件在证据列本版成品及各 WAV 摘要，将本版主回拼件单独标为 `speed_artifact_sha256`，在 `speed_slots` 逐槽列 `slot_id / sha256` 与原 Job ID 或原复用引用。原具名审核员在 `verification.speed_measurement` 复述原冻结参照、单位、标准与事前冻结的同一 `method`，合件填 `artifact_sha256`、`pronounced_han_characters`、`effective_frames`、`sample_rate_hz`，并逐原生段填对应槽和摘要及同样的字数、有效帧率。系统根据整数帧求精确比率、用冻结声学口径判等，显示的四舍五入值不参与放行。仅语速这一冻结必验项的当前独立失败可续额。经过上条核证的旧 Win 分片回执可直接沿原执行评论读取：`pace` 内原话轮 WAV 是主件，按冻结顺序的 `partN.wav` 必须与 `wav_sha256`、同执行 Run/登记修订的原 `api_actions` 一一对账。旧评论原样保留。
- 续额后的执行回件区分本轮生成的槽和原样复用的槽。生成槽记本轮 `job_id`。复用槽的 SHA 必须与该轮事前计算的复用摘要一致，`reused_from` 填直接前一轮已确认的首次实际执行评论。连续原样复用时沿各轮执行引用回查起始文件。
- 负责人照常 `register --require-outcome`，同原工作单元、新产物版和新问题键，`prior_registration_id` 指向失败版，`action_authorization_ref` 指向上述原生规则。沿用台本文字、摘要、声线、分段、原目标和节点，加 `speed_adjustments`（用从 0 开始的原段索引作键，每个确需改的段写本轮完整引擎 `instruct`，执行时替换旧提示）。原生 prepare 应保留同一 `audio_scope`。相同失败 WAV、不同观察或转达仍只得同一份额度；如原失败版已有后继（含 P023 首轮的既有二轮），续办该后继。
- 目标收到后沿普通 `record` 记原采用。`run audio-speed-ticket <登记号>` 只读原 SQLite，并 GET 同登记当前目标；已采用、未执行、仍为当前目标才可能给出执行票。撤销常规授权仍沿原原件，用 `FANREN-ADR005` 的 `kind:authorization / state:revoked / authorization_comment_id`，或由发布方关停原政策绑定。Win 不接受 CLI 或独立文件传票；Mac 端通过原 SSH challenge 读票，再逐次复核当前原生 Run、负责人本人未编辑的调度评论和原 GPU0 窗。
- 通用桥仍处于单来源范围时，维护方在原作业终结、执行停发后，从下一笔已确认的登记和采用读回它所用的本项目当前观察、主合件和实际失败槽，再前移 `execution_ticket_source`。正常登记和额度分配由同一路径计算，各轮无需改代码或追加项目名单。
- 只有真实新成品仍未达同一冻结目标、取得新的独立核证，才评估下一轮。达到目标、证据不足、其他质量失败或原 Job 未知时停在原责任链。续额不等于采用候选、接缝通过或整集验收。

### 语速执行票原 SSH 桥接入

由发布方同版安装 `scripts/audio_speed_bridge.py`、`scripts/audio_speed_slots.py`、`scripts/audio_speed_supervisor.py`，使用原 `rerecord_authority.py`（SHA-256 `45901b3b7899c106d1848cf9b2056e67c1b7f2f54c369ee13e206f6d311e7ec7`），不修改该脚本、现用二轮入口或历史账。私有 `audio-speed-bridge.json` 与桥同目录，由宿主维护，不接收调用者传入的配置或凭据。两端绑定 `workspace_id`、`project_id`、`owner_id`（现任原负责人 Agent）、`authority_bridge`（原桥绝对路径）；`enable_execution` 默认不设或 `false`。Mac 另设原 `ssh_host` 别名、原 `launcher` 绝对路径、`win_python`、`win_entry`（Win 绝对路径），以及 `schedule` 的 `issue_id / thread_id / actor_id`，仅接原共享调度卡和有权发正式交窗的原生 Agent。Win 另设 `workspace_root` 和 `episodes`：键为准入的原 Issue UUID，值为同卡的 `{continuation: 工作区内现有 continue_episode.py 相对路径, sha256: 实际摘要}`；无绑定或台本、原声线、分片边界不合均拒绝，不为每轮新增 UUID 或片槽白名单。该适配器走既有 CustomVoice `load_cast` / 受监督单片路径；未接入的话轮或其他引擎不自动降级。

原调度者在**既有正式交窗回执**末尾追加 `FANREN-GPU-WINDOW-V1` 与以下 JSON 对象（占位替换成实际值，原正文保留，不使用 Markdown 代码围栏）。原生回执 UUID 即 `window_id`，`run_id` 取已启动的获窗执行 Run。起初仅有预约时沿原排程留预约，待实际 Run 身份可读且通过准入后签正式短窗。

```json
{"resource":"win-work/GPU0","status":"open","issue_id":"执行原卡 UUID","run_id":"执行 Run UUID","registration_id":"登记 UUID","target_revision":2,"slot_ids":["冻结原槽 ID"],"not_before":"含时区的实际开始时间","expires_at":"含时区的实际到期时间"}
```

若实际到期另记，原调度者沿同线程附 `resource`、`status:"expiry"`、`window_id`、`expires_at`；只能补缺或收紧既有截止，不能把过期窗口延长。交回、撤销同样在原调度回执留 `resource`、`status:"returned"` 或 `"revoked"`、`window_id`。原生窗口被新的正式交窗取代时不再可用。预约、资源空闲、无明确结束时刻或只有文字的旧交窗均不签新票；禁止根据当前时间推算时长。正式启用前须将机器块接入原开窗、到期和回窗动作，不能并行维护无关的排程表。

从原负责人 Run 的 Mac 入口执行只读探针及精确核账：

```sh
python3 -I -B -X utf8 "$BRIDGE" mac probe
python3 -I -B -X utf8 "$BRIDGE" mac check "$ISSUE" "$REGISTRATION" "$TARGET_REV" "$SLOT"
```

`probe` 复用已知主机与原 nonce 帧，不读票、不建账、不竞争 GPU0。`check` 不取新票：`complete` 含原 Job 动作键、PID、终态/请求/WAV 摘要；`reconcile` 保留原 `request.json` / `run.json` / WAV，查原动作，不重投；`unclaimed` 只说明通用检查点未见该槽，不检查专用二轮或表示可以提交。新票未启用时不得执行下一步。放行后，原负责人从同一活跃 Run 向冻结线程用原生评论添加单行 `FANREN-AUDIO-SPEED-V1 <登记UUID> r<目标修订> <原槽ID> <实际RunUUID> <正式交窗评论UUID>`；将该评论 UUID 给 `mac run "$ISSUE" "$REGISTRATION" "$TARGET_REV" "$SLOT" "$DISPATCH_COMMENT"`。Win 在原 GPU0 互斥下读票、按当前资源准入，先持久记录同一动作键再进原 Job 监督器；窗口在领槽、启动 worker 和真实调用前均核到期。断线先 `check` 同登记同槽，不复用过期授权。停发时关闭两端 `enable_execution` 和原新票政策绑定，留通用 `audio-speed-state` 和旧账；只读 `check` 继续可用。

### 运维岗位的单票发布与撤销

出票端和桥的私批配置可通过 `exact_policy_file` 绑定一个原批准、原卡、槽、候选版本和一次上限。该卡启用精确规则后优先核这组字段。出票仍需已冻结且已采用的登记和实时有效的原批准；实际执行继续使用原负责人 Run、调度窗及监督器的认领账。运维发布的是策略。

Mac 队长和 Win 成员各有一条固定的原卡策略备注。管理客户端核对当前小队任命、备注归属和实际编辑 Run，用原生修订号更新同一条备注。本人在该卡的 Run 中执行 `status`、`publish`、`revoke` 或 `check --slot <原槽> --version <候选版本>`。Mac 客户端位于登记器的 `ops-single-ticket/audio_exact_policy.py`。Win 客户端位于 `C:\Program Files\MulticaOps-P005\audio_exact_policy.py`，使用现有 Python 3 以 `-I -B` 运行。两岗以自身任务环境行权，令牌和 Win 岗位密钥只经现有受管环境注入。

Win 成员更新本岗备注后，客户端将该修订的签验记录追加到宿主审计文件。普通运行身份对文件只有读和追加权限。Mac 在原 nonce 交换中核当前 Win 备注，把读到的修订随可信票回传；Win 桥和监督器用受保护的本地验证材料核对该修订、状态和精确范围。原生备注已更新而本地回执缺失时，在同一备注上重跑同一操作即可对账。权限检查可使用原槽、只换槽、只换版和撤销后的原槽做无业务副作用复验。

日常撤权由对应岗位执行 `revoke`，读回原生修订，并在 Win 上读回本地审计修订。主机代码回退使用安装时固定的原发行、原桥和配置副本。回退前先撤两端策略，确认旧配置对该卡关闭并检查在途。Win 的专用能力需要彻底退役时，从该岗位移除单票密钥，保留其他环境项及审计材料。

### 日常入口

现场以凡人宿主原 `run register`、`run record` 和 `run flush` 为主。沿真实工作线程原本就会留下的准备、采用、执行及核验评论，在末段追加一行 `FANREN-ADR005` 和一个 JSON 对象。正文给人阅读，末段沿上表核角色、版本和原件。不要为同一个业务动作再写一份旁账。已有有效业务批准沿原卡引用。试点本身不增加任何生成或其他额度。

- **原登记。** `run register < snapshot.json` 读取同线程、同单位和产物版本的原生准备。符合试点时在线冻结，输出保留原登记字段，另有 `direct_outcome.target` 回执。真实采用和执行由原角色按原任务获准范围办理。已要求试点的动作使用 `run register --require-outcome`，缺回执先用同一输入恢复。旧登记、未设新原生准备的普通工作、演练及同单位后继沿原入口。
- **音频项目经验。** 经凡人受信绑定的音频登记（原生试点及普通登记，含离线冻结后待传）在冻结前默认启用 `recall=auto`。提交不含 `bank_ids`，由 Decision Service 按受权项目的 `project_id` 解析项目库。新音频登记拒绝手填非空库列表。多候选服务判断的原问题附场景、段号和本次冻结的验收标准，用来查同类失败及已验证的局部修法。已有硬规则直接选出的动作沿原规则。显式 `recall=skip` 或显式空 `bank_ids` 保持跳过，历史登记和待重发请求继续使用原输入。模型提交读超时为 55 秒，服务召回与推理共用 45 秒预算；回包未知时保留请求号，重跑原入口或按原号读回。召回素材只供判断，实际批准、指定核验与结果回执沿原入口。已有分片额度或语速续额要求的动作仍须在线核查原授权。
- **历史先查后用。** 同一输入可先执行 `run register --recall-only < snapshot.json`，按实际 `next_cursor` 继续。判断同场景其他执行者的精确结果确有价值时，再执行 `run register --outcome-source 登记ID:观察修订 < snapshot.json`。确定来源与新决定一同冻结。读取不代表使用，发生具体影响时在原回件附上具名 use 机器区块。
- **原回传。** `run record 登记ID < 业务观察.json` 仍保存原采用、结果或到达节点，并检查已确认采用/动作与同原线程具名核验，生成独立观察。若核验比传统回件晚，`run flush --registration-id 登记ID` 会再看原线程。普通 `run flush` 也会重放已冻结的结果出箱。同号已办不会重记，进度仍待或失败时保留原意见和实际状态。既有 `pilot-*` 可继续恢复已知旧操作号。
