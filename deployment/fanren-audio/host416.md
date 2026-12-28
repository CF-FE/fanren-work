# Win 本机音频入口 · 416

制作和监控均在音频岗的 `fanren-audio` 内。宿主提供受保护解释器、身份与原账适配。写者只能操作自己的 work。0.6.1 仅在启动器与工作进程核身期间限制为两个进程。核身后允许同一 Job 内的依赖探测，保留内存、超时和关闭清退限制，退出核实进程身份、退出码和零残留。按原号和实际生成调用防重。安装本身不授权恢复生产。监控记录是技术证据，不能替代原生账证、独立听验或父级核收。

GPU 是共享硬件。配音岗独占配音工具的生产调用权。Qwen 互斥锁只协调同一工具的作业，不预留整块显卡。按可用显存核本次预算，发生争用再协调。

## QA101 的回程排查与候选边界

2026-12-28 只读复核 [416 原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-416) 修订 163。原 Run `01a2b6a4-f924-7202-85e0-2a04616cf4b8` 最终 completed，工具序号 16 退出 1。原领用与生成已耗已报。Windows 原件的 UTC 写入顺序为 08:39:45.244 terminal、08:39:47.114 final、08:39:47.134 该号 .stop、08:39:47.165 两处 STOP 与 .unknown。原库与 final 的绑定仅 Run 不同，符合原 Job 跨 Run 接续；原行的两项回执由维护补齐。缺 0.process，保留 .unknown 和 STOP，禁止代签或补造进程证明。单槽原音核收不证明自动回程通过。

0.6.1 的 monitor.run 在 finally 中重新抛监控异常，可遮蔽 invoke 的异常。原帖 check_live@51 只证明监控看到期限或停标条件失败，不能据此选定原始故障。0.6.2 在 416 上仅为离线候选，分开报告客户端异常类型、受限代码行号、退出码和监控错误；不记录异常正文及凭据。测试注入断回包、回执写入失败和停标失败，仅证明故障分流，未确认当时的首因。缺证沿原号只读核查，禁止重试。不得将保留的 QA101 作为新候选的生成测试。

构建检查使用下面两条离线命令。候选上线须核对独立审核、受管实装、授权及全新测试输入；原单停令不因候选发布而失效。平台受信发行仍为 4672c12，使用该提交的 0.6.1。不要将不同提交的构建器和包混用。

```sh
python3 -IB -m unittest discover -s deployment/fanren-audio -p test_return_path.py
python3 -B deployment/fanren-audio/test_local_release.py --build-only
```

## 受管发行方一次构建

在项目仓同级准备完整的 [workflow-by-multica 仓库](https://github.com/CF-FE/workflow-by-multica/tree/79609ad176fb8d94e57d13cb67355fcafedf75a5/authorization)。416 离线构建从本地 Git 读取该提交的 Guard 原件，保留原发行摘要，不用视觉服务的新客户端覆盖配音。test_inspect416.py 另按同级工作树验证当前 Guard 协议。

在 deployment/fanren-audio 执行，所有路径取物理绝对路径。Skill 源必须为 CF-FE/fanren-work 的 skills/fanren-audio 同提交的候选源文件（当前 0.6.3 仅限离线验证），排除本机缓存和 .DS_Store。用 local_release.skill_pin 核对 local_release.SKILL。取包器 --help 成功不证明能生成，原包 RELEASE=None。本工具保留上游为输入，另建本机候选，在派生包中绑定受保护解释器、桥和客户端摘要，不覆盖 Git、缓存或现役。禁止把派生包冒作原 pin。

输入 SITE 由受权维护方独立交付。site.json 的 SHA-256 从独立回证取。字段如下。

- principals 只含 writer。supervisor 是沿用原工单的监控标识，不是第二个登录账户。看护账户、S4U 任务、跨身份句柄授权及跨机桥均已退役。
- launcher 固定为 C:/ProgramData/FanrenAudioRuntime416/venv/Scripts/python.exe，interpreter、bridge_python 填其实际基础解释器映像，使用 Win 进程读回的规范绝对路径。pins 按 launcher、interpreter、bridge_python、cert.pem、endpoint.json、quant_factory.py 逐项填已核 SHA-256。后三份为 SITE 同名受信原件，不接受业务岗上传替代。无密钥、令牌输入。模型和工具仍按 managed_voice.load_context 的原路径与原 pin 校验。
- 维护端先验源码与 SITE，执行下列命令。OUT 是新目录。输出的 manifest、skill 及 files 必须独立取件复核；实际绑定改变字节，审完后才允许安装。manifest.json 自身摘要为 MANIFEST。现场参数缺失不得用测试值。禁止手改程序常量。

```sh
python -B -I -S local_release.py build "$SKILL" "$SITE" "$OUT" "$SITE_SHA"
python -B -I -S local_release.py verify "$OUT" "$MANIFEST"
```

Win 有权维护人在受保护暂存目录先独立核 maintain.ps1 与 manifest.json，然后按实际授权运行下列命令。保留原包目录供回退，禁止执行未获准脚本或改变执行策略。

```powershell
.\maintain.ps1 -Action Install -Expected $Manifest
```

固定根 `C:\ProgramData\FanrenAudioLocal`。Install 仅用于新装，不覆盖存量目录。存量更新先停新、核原件和账，再按独审清单更新程序，读回每项摘要与原账锚。禁止重建 attempts 表或覆盖已交付版本。原卡指定入口时用受保护解释器直接调用 Skill。

## QA201 独立验收

CLOU-426 单独使用 0.6.2、profiles/426.json 和 `C:/ProgramData/FanrenAudioQA426`。构建用 `local_release.py build-assignment 426 "$SKILL" "$SITE" "$OUT" "$SITE_SHA"`。同一套运行时只读复用，任务、工作目录、账本与授权全部独立。默认 build 仍选择 416，禁止用于本次验收。

配音岗先在原生 Run 核验 status。仅 ready 时执行一次 produce，核对自动回传、监控终态和原件。下游未收到响应时，只能在同 Run 用 audio.py receipt --operation 加原执行号恢复。核对前后票据、消费、报告与实物，禁止补写或重放。原 QA101 停令保持。

### Windows 新装权限验收

本次现场发行来自项目提交 `7b332d3`，清单 `e2c26586d2c8b4c932373173f40228ed71fadc1c85818aa4237a73b8bd0d4d07`。通用路由来自 `115cd57`。保留管理端和岗位端两次权限验证。受限 Run 必须通过 effective416.writer。

1. 安装后仅将该卡 work 根目录归属设为 principals.json 中的 writer。不要递归转移所有权。program、skill、inputs、owner、配置和锚点保持管理端保护。
2. 首次 Prepare 后核 Status。Windows 上创建 monitor 的 0700 模式可能产生独立 OWNER RIGHTS。若新库尚未领用，确认目录为空、无重定向后，仅对该空目录恢复 work 的权限继承。Prepare 已建账就不能重复执行。
3. 由原岗在工作目录先执行 status。DSH 初次写入 work 的受限权限不一定传播到已存在的 gate.sqlite3 与 monitor。若 check_workspace 拒绝，先核 Run 已退出、Guard 零票零执行、库零尝试无停标。核对 work 仅有一个 DSH 受限 SID、掩码 0x110156 且可继承。仅当两子项无独立规则且未重定向时，维护端可对这两项刷新继承。还须单独检查强制完整性标签。若 work 已由 DSH 标为低完整性，确认预建库与 monitor 同级，后者带子目录和文件继承。仅刷新 DACL 不会同步标签。复核库的 SHA256、文件身份与受限权限，再以新 Run 预检。禁止复制其他工作目录的 SID 或放宽受保护目录。
4. 领用或生成出现任何在途、未决或已耗记录，停止上述新装处理，按原号核账。不得重建账本。

### QA201 现场结果和后续候选

[原岗回报](http://10.207.56.3:3000/cloud-work/issues/CLOU-426#comment-01a2bb92-0915-710e-be15-31b4ca0cbed3) 中 status 已就绪，dispatch 退出成功后客户端解析标准输出失败。Guard 领用与生成各消费、报告一次。实物 3.92 秒，与 final 和 terminal 一致。本地唯一尝试行缺 wav 和 receipt，缺 0.process，同号 unknown 和停令保留。未进入同 Run 只读恢复，禁止重放、补签或据此核收。

Windows 同启动方式的无模型对照复现了工作进程标准输出进入桥接管道，旧入口还额外输出空对象。未保留现场管道原文，不能排除其他原因。后续源码候选隔离工作进程标准输出，仅桥接端返回单个 JSON，客户端继续严格解码。进程级合成验证不等于实岗通过。QA201 仍按原发行核账，禁止用改版程序覆盖原目录；复验另需独立新输入与原生授权。

### QA202 实岗复验

CLOU-427 另用项目提交 `f1ac8e2` 的 0.6.2 修复版、profiles/427.json 与 `C:/ProgramData/FanrenAudioQA427`。实装清单 `862b9b49cea4803195e775d7c42bbdc846b7613fddb90a9ec93e645f3f9841dc`。后续构建器不得用于替换本卡实装。QA101、QA201 均保留原停令。

[本次 Run 回报](http://10.207.56.3:3000/cloud-work/issues/CLOU-427#comment-01a2bbbb-2816-77cc-a4ef-bb606c8c8b96) 所涉领用和生成各消费、报告一次，有 4.96 秒 WAV 与 writer_returned 对账记录。监控已准入，缺 exit、terminal、final、0.process。监控 STOP 早于派发失败记录约 1.26 秒。派发等待 exit 时触发存活断言，不能据此归因 Windows 权限或确定工作进程退出码。没有进入客户端成功回执解析或同 Run 恢复。原件、双 STOP、同号 unknown 和空回执列保持，不能补造进程证明或重放。

0.6.3 仅为诊断候选。新增监控异常所在阶段和退出采样信息，保留原有拒绝条件。不替代原号证据、不解除停令、不证明实岗故障消除。下次实岗前先用合成数据核对受限 Job 的退出、监控、桥接和单次回程，另需独立授权。

## 416 原号续办记录

[416 原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-416) 在 0.5.0 下首次预检已通过，原临时看护账户的执行策略拒绝运行脚本。领用 441138bf 已报，生成 59ac1e31 未出票，未见模型启动意图或音频。临时账户和任务已撤。原 Job 07c3dab7 保留。

0.6.0 已沿原 Job 续办一次。配音岗本人预检通过，领用未重扣，生成原号已出票，票到期未使用。未见 consume、生成开始记录或 WAV。保留本轮两个 STOP、原行、启动和监控记录。原未绑定行续办条件已不适用。禁止凭本节历史过程重放。

2026-12-27，0.6.1 按[原审结论和负责人决定](http://10.207.56.3:3000/cloud-work/issues/CLOU-324#comment-01a2b69f-5a40-73ef-9093-8b8af921a214)停机安装。清单 `1e0e1e2bce9e0c157999cb09710a06cf1aa63a88bbe1dcca0934bfdbaa1e446e` 共 38 件，旧工作目录 21 件逐项核符，原库锚、绑定和领用不变。[装后读回](http://10.207.56.3:3000/cloud-work/issues/CLOU-324#comment-01a2b6a0-3743-7813-89b8-735328379843)时双 STOP 仍生效。仅在原卡核准且临用条件成立时，原岗可同号同 Job 新 Run 接续一次。新派发记录与旧绑定分开，领用不重扣，原行只回填实物摘要和回执。结果未知即查原号，不重放。

**本次续办机会已用完。** [修订 82 原岗接手](http://10.207.56.3:3000/cloud-work/issues/CLOU-324#comment-01a2b6a5-1cdb-770b-b254-d8e0b71f9660)后，QA101 在同号下实际生成一次，原生消费与报告齐全。外层停报时原件、终态与监控摘要一致。[按原件补回](http://10.207.56.3:3000/cloud-work/issues/CLOU-324#comment-01a2b6aa-41f7-78f9-9799-e8ae7c577d68)原库空缺的两列，未重录。新停令、独听和核收状态查原卡。终态已确认时只补缺失回程，外层异常不得触发重做。

## 0.6.0 隔离复现记录（仅追溯）

固定 qwen-tts 0.1.1 的 `core/tokenizer_25hz/vq/speech_vq.py` 在导入时调用 SoX 帮助命令。双进程 Job 中该调用触发 WinError 1816。12 Hz 预置声线不需要 25 Hz 的 XVectorExtractor。当时仅在隔离副本把模块顶层的 `import sox` 移到 `XVectorExtractor.__init__` 内第一处 `sox.Transformer()` 之前。保持其余字节与行尾不变，保留原件。两版 SHA-256 分别为 `7c68fcba8c508d8a18e2241b563302d1bf46f8ecb1515c59222263d8524bb298` 和 `437a97e02e991b1d892e76928287abca2f988244b5101cbe86a11477c9efd759`。该修改不纳入新版部署。

隔离副本在原双进程限制下完成离线导入，确认 Qwen 来自该副本、CUDA 构建 12.8、SoX 未加载、退出码 0。受保护发行未更换。实岗首次异常未回传，不能只凭隔离复现推定实岗首因。验证不读取权重或生成音频。宿主导入成功不证明实际岗位生成通过。保留原程序、模型、权限、进程限制及业务停令。

## 每项准备与本人入口

1. 沿原受管输入核 profiles/416.json 和同版脚本、验收清单、逐项内容。QA101 Vivian 与 QA102 Ryan 分别 recording.produce 一次，仅 QA102 v2 recording.rework 一次，原词同声线同种子仅延长指定停连。必须有前版原音与核收依据。三次合计上限，不借正片额度，不克隆、发布或入库。最晚北京时间 2027-01-02 22:10 或更早现权截止。
2. 仅实际写者 416 本人在获准 Run 用原生工具。固定 subject 的 operation_id 为 QA-AUDIO-01/轮号/版本/generate_custom_voice；版本按 qa416.material 与 managed_voice.Job.subject 的完整 unit、冻结及领用版本重建。合同、参数、授权和先前 WAV 必须确证。原生 question、同卡有权答复、bind、独审及必要 claim 分别核实。仅使用原生算出的执行号。安装包带未修改的 native_qualification.py、policy.py、reply_client.py、guard_writer.py；含糊答复拒绝，不自动采纳建议，不调用第三方语义服务。

```powershell
$R='C:\ProgramData\FanrenAudioLocal'
$P='C:\ProgramData\FanrenAudioRuntime416\venv\Scripts\python.exe'
& $P -B -I "$R\program\runtime_local.py"
& $P -B -I "$R\program\native_qualification.py" question auto QA-AUDIO-01 --action $Action --subjects $Subjects --terms $Reviewer 1 $From $Until
& $P -B -I "$R\program\native_qualification.py" bind auto QA-AUDIO-01 --action $Action --subjects $Subjects
```

3. 派工前父级冻结原料。受保护交接执行 `maintain.ps1 -Action Prepare -InputPath $Inputs -Expected $IndexSha`。索引含 issue、slot、operation 和七件摘要，另核脚本、计划与内容。正常备料用新 Job，禁止预填 Run 或覆盖旧件。原号续办不再 Prepare。就绪目录按原生成号唯一。未领用且已核旧 Run 结束、双号有效未用、无异常，才可由本人新 Run 临用同一份备料。
4. 配音岗在受派 work 使用同一入口。可先查 status，produce 自动核本人身份、工作区、原账、模型和双号，按已定槽位完成一次领用及制作或返修。出现错误、已有领用、未知或失联立即停新，凭原号对账。禁止拆步重放或替换身份。

```powershell
$Station="$R\skill\scripts\station.py"
& $P -I -B $Station produce
```

三槽均核收后由配音岗执行 `deliver`。质量岗用 `verify --mp3-sha256 $Digest` 独立核验，摘要从交件取得。技术核验通过仍需独听和父级核收。

### 只读否决复现

test_inspect416.py 用真实 authority.authorize、协议、适配器和判定，替换 native.allowed 与 native.query。三种录音动作均实测如下。inspect 返回 blocked、ticket=null，所有有结果的行都含 diagnostic_only。下表列除此之外的完整原因。空集不授权。

| 隔离输入 | 附加原因或分支 |
|---|---|
| eligible 或 pending | 无，remaining=1。依 route_check 和本次 prepare 记录区分 |
| 授权锚点撤销信号 | revoked_or_ambiguous |
| 独审帖定向信号 | 无，但 signals=1，拒绝 |
| 缺 proof 或失权 | authority_invalid |
| 缺登记或快照 | authorize 返回 None，HTTP 层拒绝 |
| 到期、锚点变更、连续性断裂 | 分别为 outside_period、anchor_changed、continuity_gap |
| 适配器前提失效 | invalid_evidence_or_clearance |
| 成员代际变化 | 无，但 inspect.version 改变，拒绝。consume 版本冲突单独返回 blocked 与 version_changed |
| committed 或 writer_returned | quota_exhausted，remaining=0。只核本次已消费原号，领用另核同 Run 回执与独审引用 |
| 已耗且撤权 | authority_invalid、quota_exhausted |

每个在办进程独立固定快照版本，inspect 版本不与 prepare 版本混用。新操作不从已耗状态恢复。任何额外原因、信号、失联、跨版本或阶段矛盾均停。真实 SQL、网络、出票与消费未运行。

### 监督与回退

内置线程通过原始句柄核对挂起进程、命令、受限 Job、退出及实际 WAV，证据在 work/monitor。0.claim 与监控记录均不授予新执行权。质量岗独听后由父级核收，受保护交接沿 `maintain.ps1 -Action Accept` 导入原卡三项回证。异常先 Status 核账，已撤销的任务用 Rollback 封停并保留原件。旧版本仅用于追溯。

## 独审离线复验

从本仓 skills/fanren-audio 导出与 local_release.SKILL 一致的目录作为 SKILL。DATA 仅含 416 三份 JSON 数据，TMP 为私有空目录。Mac 执行以下命令。

```sh
for suite in test_host416.py test_qa416.py test_local_release.py test_inspect416.py; do
  sandbox-exec -p '(version 1)(allow default)(deny network*)' /usr/bin/env -i TMPDIR="$TMP" /Users/ghy/.venvs/fanren-skills/bin/python -B -I -S "$suite" "$SKILL/scripts/qa_client.py" "$DATA/416-inputs.json" || exit 1
done
```

Guard 测试使用真实判定及合成原生数据，其余测试以临时 SQLite、模拟调度与句柄及合成站点元数据验证程序分支。离线套件不验证真实 Windows 任务、ACL、清退、登记、权重、模型导入、音频或独听。现场参数和派生包摘要仅在实际受信输入到件后核定。
