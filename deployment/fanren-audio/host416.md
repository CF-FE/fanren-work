# Windows 本机配音工具与历史核账

## 0.7.3 取包与离线验证

沿用 0.7.2 的录音和回程程序，按音频契约 v1.4 区分制作自检和成品独听。仓库候选不改变现役安装或旧卡定版。

生产和独验须取同一项目提交。配音岗取得受管生产包，质量岗只取核验摘录和已授权原件。发行记录分别核对 Git 提交、原包摘要、派生包摘要及独验摘录摘要。旧实装和停令不随仓库更新。下列构建和演练不启动模型。

- 每次派工由父级提供冻结输入、独立摘要与原卡选版。Guard 核验身份、授权、撤权和原号消费。按角色发放入口，禁止跨岗借用。
- 桥接程序持有原启动句柄，挂起时加入 Windows Job，核实子进程后再准入。撤权查询异步执行，资源检查不等待网络。硬超时与关闭清退保留。删除独立看护线程、文件心跳、启动器文件放行、退出文件等待和客户端回填等待。
- 唯一进程终态在 `work/monitor/<槽>/terminal`。它与同号的 `final` 和客户端账本分别证明进程、结果与送达。核收校验原身份、请求摘要、退出码、调用次数、零残留和 WAV 摘要，仍需原卡三项独立回证。新件不再生成或等待 .process。
- Run 的标准错误流只作排障。started、completed、failed 关联执行号，标准输出仅承载业务响应。日志失效不撤销原件。原号有未决就不再生产。旧卡不使用新程序补签或重建账本。

GPU 是共享硬件。配音岗独占配音工具的生产调用权。Qwen 互斥锁只协调同一工具的作业，不预留整块显卡。按可用显存核本次预算，发生争用再协调。

## QA101 的回程排查与候选边界

2026-12-28 只读复核 [416 原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-416) 修订 163。原 Run `01a2b6a4-f924-7202-85e0-2a04616cf4b8` 最终 completed，工具序号 16 退出 1。原领用与生成已耗已报。Windows 原件的 UTC 写入顺序为 08:39:45.244 terminal、08:39:47.114 final、08:39:47.134 该号 .stop、08:39:47.165 两处 STOP 与 .unknown。原库与 final 的绑定仅 Run 不同，符合原 Job 跨 Run 接续；原行的两项回执由维护补齐。缺 0.process，保留 .unknown 和 STOP，禁止代签或补造进程证明。单槽原音核收不证明自动回程通过。

0.6.1 的 monitor.run 在 finally 中重新抛监控异常，可遮蔽 invoke 的异常。原帖 check_live@51 只证明监控看到期限或停标条件失败，不能据此选定原始故障。0.6.2 在 416 上仅为离线候选，分开报告客户端异常类型、受限代码行号、退出码和监控错误；不记录异常正文及凭据。测试注入断回包、回执写入失败和停标失败，仅证明故障分流，未确认当时的首因。缺证沿原号只读核查，禁止重试。不得将保留的 QA101 作为新候选的生成测试。

构建检查使用下面两条离线命令。候选上线须核对独立审核、受管实装、授权及全新测试输入；原单停令不因候选发布而失效。仓库取包版本按[宿主维护流程](../dsh-ops/fanren-skill-read.md#宿主维护)核对平台绑定和实际入口，受管录音安装版按原卡核对。不要将不同提交的构建器和包混用。

```sh
python3 -IB -m unittest discover -s deployment/fanren-audio -p test_return_path.py
python3 -B deployment/fanren-audio/test_local_release.py --build-only
```

## 受管发行方一次构建

在项目仓同级准备完整的 [workflow-by-multica 仓库](https://github.com/CF-FE/workflow-by-multica/tree/79609ad176fb8d94e57d13cb67355fcafedf75a5/authorization)。416 离线构建从本地 Git 读取该提交的 Guard 原件，保留原发行摘要，不用视觉服务的新客户端覆盖配音。test_inspect416.py 另按同级工作树验证当前 Guard 协议。

在 deployment/fanren-audio 执行，所有路径取物理绝对路径。Skill 源必须为 CF-FE/fanren-work 的 skills/fanren-audio 同提交的候选源文件，排除本机缓存和 .DS_Store。用 local_release.skill_pin 核对 local_release.SKILL。取包器 --help 成功不证明能生成，原包 RELEASE=None。本工具保留上游为输入，另建本机候选，在派生包中绑定受保护解释器、桥和客户端摘要，不覆盖 Git、缓存或现役。禁止把派生包冒作原 pin。

PROFILE 是父级冻结的同版任务 JSON，PROFILE_SHA 从已审核记录独立取得。assignment-policy.json 限定项目、专岗、审核身份、模型和退役卡。仅受信维护人可改策略。新卡不改源码，输出 assignment 供核对 DSH 限时绑定。输入 SITE 由受权维护方独立交付。site.json 的 SHA-256 从独立回证取。字段如下。

- principals 只含 writer。supervisor 是沿用原工单的监控标识，不是第二个登录账户。看护账户、S4U 任务、跨身份句柄授权及跨机桥均已退役。
- launcher 固定为 C:/ProgramData/FanrenAudioRuntime416/venv/Scripts/python.exe，interpreter、bridge_python 填其实际基础解释器映像，使用 Win 进程读回的规范绝对路径。pins 按 launcher、interpreter、bridge_python、cert.pem、endpoint.json、quant_factory.py 逐项填已核 SHA-256。后三份为 SITE 同名受信原件，不接受业务岗上传替代。无密钥、令牌输入。模型和工具仍按 managed_voice.load_context 的原路径与原 pin 校验。
- 维护端先验源码与 SITE，执行下列命令。OUT 是新目录。输出的 manifest、skill 及 files 必须独立取件复核；实际绑定改变字节，审完后才允许安装。manifest.json 自身摘要为 MANIFEST。现场参数缺失不得用测试值。禁止手改程序常量。

```sh
python -B -I -S local_release.py build-assignment "$PROFILE" "$PROFILE_SHA" "$SKILL" "$SITE" "$OUT" "$SITE_SHA"
python -B -I -S local_release.py verify "$OUT" "$MANIFEST"
```

Win 有权维护人在受保护暂存目录先独立核 maintain.ps1 与 manifest.json，然后按实际授权运行下列命令。保留原包目录供回退，禁止执行未获准脚本或改变执行策略。

```powershell
.\maintain.ps1 -Action Install -Expected $Manifest
```

新根由原卡 UUID 唯一派生，禁止覆盖存量。按独立摘要复验 Prepare 的索引、七件凭据和三份业务输入。未完成受管验权、独验与岗位权限核对前不得生产。

### Windows 新装权限验收

本次现场发行来自项目提交 `7b332d3`，清单 `e2c26586d2c8b4c932373173f40228ed71fadc1c85818aa4237a73b8bd0d4d07`。通用路由来自 `115cd57`。保留管理端和岗位端两次权限验证。受限 Run 必须通过 effective416.writer。

1. 安装后仅将该卡 work 根目录归属设为 principals.json 中的 writer。不要递归转移所有权。program、skill、inputs、owner、配置和锚点保持管理端保护。
2. 首次 Prepare 后核 Status。Windows 上创建 monitor 的 0700 模式可能产生独立 OWNER RIGHTS。若新库尚未领用，确认目录为空、无重定向后，仅对该空目录恢复 work 的权限继承。Prepare 已建账就不能重复执行。
3. 由原岗在工作目录先执行 status。DSH 初次写入 work 的受限权限不一定传播到已存在的 gate.sqlite3 与 monitor。若 check_workspace 拒绝，先核 Run 已退出、Guard 零票零执行、库零尝试无停标。核对 work 仅有一个 DSH 受限 SID、掩码 0x110156 且可继承。仅当两子项无独立规则且未重定向时，维护端可对这两项刷新继承。还须单独检查强制完整性标签。若 work 已由 DSH 标为低完整性，确认预建库与 monitor 同级，后者带子目录和文件继承。仅刷新 DACL 不会同步标签。复核库的 SHA256、文件身份与受限权限，再以新 Run 预检。禁止复制其他工作目录的 SID 或放宽受保护目录。
4. 领用或生成出现任何在途、未决或已耗记录，停止上述新装处理，按原号核账。不得重建账本。

## QA201 历史实装

CLOU-426 使用项目提交 7b332d3 构建，目录为 `C:/ProgramData/FanrenAudioQA426`。沿历史发行只读核对，默认构建命令和按卡号构建入口均已退役。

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

## 异常成果只读回收

原 Run 在途时仅按原号查询。原 Run 结束后，由当前有读权的维护方核实目录已停写、无在途写者和数据库旁文件，从受保护原目录只读核账。不复制或移动原库，不使用他人的 Run 身份。脚本不提供额外访问权。

```sh
python3 -IBS recover.py "$HOME_DIR" --issue "$ISSUE" --run "$RUN" --operation "$OP" \
  --contract-sha256 "$CONTRACT_SHA" --guard "$EXPORT" --guard-sha256 "$EXPORT_SHA" \
  --wav-sha256 "$WAV_SHA"
```

HOME_DIR 指向 tasks 下原卡目录。合同与 Guard 导出摘要均从工作目录外的可信来源取得。导出为 JSON 数组，字段沿用原号只读记录 issue、scope、action、execution、run、report_run、used_at、committed_at、reported_at。缺独立音频摘要时省略最后一个选项，仅报告本地一致性。核对退出码及 evidence_only 的 missing、stopped、unknown_marker、unresolved 和 independently_pinned。查询成功不代表交付成功，缺证仅供隔离审查。错号、错卡、摘要冲突、热库均拒绝。QA101 跨 Run 的历史补账仍按原发行追溯。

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

### 核收与回退

质量岗独听后由父级核收。受保护交接沿 `maintain.ps1 -Action Accept` 导入原卡三项回证。异常停新，按原号查账。回退保留原件、绑定、停令和已用额度。

## 无模型复验

从项目仓根目录执行，依赖同级 workflow-by-multica 的指定 Git 原件。默认不读取旧业务数据。旧件重建用例无私有原料时跳过。

```sh
python3 -B -m unittest discover -s skills/fanren-audio/tests
python3 -IB -m unittest discover -s deployment/fanren-audio -p test_return_path.py
python3 -IBS deployment/fanren-audio/test_recover.py
python3 -IBS deployment/fanren-audio/test_host416.py skills/fanren-audio/scripts/qa_client.py
python3 -B deployment/fanren-audio/test_local_release.py --build-only
python3 -IB deployment/fanren-audio/test_inspect416.py
python3 -B -m unittest discover -s deployment/dsh-ops -p test_fanren_skill_read.py
```

Windows 在隔离空目录中用 venv 的 python.exe -IB 分别运行 test_job_drill.py 和 test_launcher_drill.py。只需同级 trusted_take.py、monitor.py 和 supervisor/job_observer.py。使用合成子进程、资源读数和撤权信号。不得把测试通过视作真实 Guard、模型、岗位或业务交付验收。
