# Windows 受管语音桥与原单集绑定退役

V3 配音使用 [Win 本机受管入口](https://github.com/CF-FE/workflow-by-multica/blob/main/deployment/fanren-audio/host416.md)，按原卡核对定版、配音岗身份、授权和停令。现行[音频契约](https://github.com/CF-FE/workflow-by-multica/blob/main/projects/fanren-work/docs/contracts/audio.md)和[受管工具](https://github.com/CF-FE/workflow-by-multica/blob/main/deployment/dsh-ops/fanren-skill-read.md)在 workflow-by-multica 维护。

以下只供原卡已选用单票桥的案件核查。旧 [Windows 发布目录](https://github.com/CF-FE/multica-4-dot/tree/ddda1ca4d5828893203d5039815db302144d711f/deployment/fanren-audio/release/win)保留固定版本供追溯。两端分别核对原安装包、实时权限、在途和原账，不能用 Mac 桥覆盖 Windows 同名入口，也不能用既有授权启动新件。

- Mac 使用原生负责人 Run 与原 SSH 路径做 probe、check 和有权转发。仅查证或核账不生成音频。
- Windows 在本机受派 Run 读取真实任务身份，按有效受管档案、同版声线证据和实时票据分别校验领用及返工。旧单集脚本、旧票和历史回执均无执行能力。缺 Windows 本机任务身份时保留阻断，禁止借 Mac 身份。
- 保留历史台账和取证数据，按原登记、版次和槽号查账。结果未知先对账，未确认前不重试。回退也只能切回已验证的受管入口。隔离回归分别运行本仓 tests/test_audio_speed_bridge.py 和发布仓库 release/tests/test_win_managed_speed.py。

---

## 以下为历史只读档案

原单集监督脚本装载、启用和回退步骤已退役。仅用于解释既有记录，禁止作为现行命令执行。

### Windows 单集监督脚本的受管绑定

用于已走通音频单票策略的宿主，给一张原卡启用一份确切的监督脚本。宿主发布者负责安装和回退代码、活动配置与审计文件。原卡上有管理授权的 Win 运维成员负责发布和撤销绑定。凡人负责人仍从原卡取得本次登记、单票、调度实窗和同版复核证据。

### 首次装载

1. 在原卡核实小队、现任 Win 运维成员、项目、目标脚本相对路径及完整 SHA-256。通过现有管理 SSH 从实际宿主独立复算摘要；读取本集脚本声明的 Issue UUID，核对冻结集和话轮。使用该集原生产解释器做只读 `Supervisor.profile()` 复验。源文件和候选适用范围固定后，再提交宿主发布。
2. 由该成员在原卡的授权线程用自己的注入 CLI 发一条静默控制备注，保存备注 UUID、父评论 UUID 和创建 Run UUID。原评论使用下列格式；将尖括号内容替换为原件。原始状态为 `revoked`。成功读回成员、原卡、父评论和 Run 后再装载许可配置。

   ```text
   /note

   AUDIO-OPS-EPISODE/1 revoked <Issue UUID> <脚本相对路径> <完整小写 SHA-256>
   ```

3. 复制 Win **现有**单票配置中的 `workspace_id`、`project_id`、`issue_id`、`squad_id`、`operator`、`membership`、`cli`、`server` 和 `key_sha256`。给新绑定补下表字段。管理员保管正式目录、配置和签验密钥文件。Win 运维可读受管客户端和本岗专用配置，对新日志只有读和追加权限。按既有单票日志的 ACL 建新日志并确认权限；新日志从空文件开始。

   | 字段 | 取值与归属 |
   | --- | --- |
   | `control`、`parent`、`origin_run` | 第 2 步核回的原备注、父评论、本人创建 Run。 |
   | `workspace_root`、`continuation`、`sha256` | 已装的实际 Windows 工作区绝对路径和第 1 步核回的相对路径、脚本摘要。脚本解析后的实际位置须在工作区下。 |
   | `ledger` | Win 运维受保护客户端目录中独立的绑定日志绝对路径。保持现有单票日志。 |
   | `key_file` | Win 桥服务专用的既有密钥文件路径，只放在管理员保管的服务侧配置。运维客户端复用已有的注入身份和受管密钥。 |

   运维端清单命名为 `audio-episode-policy.json`，与受保护的 `audio_exact_policy.py` 同目录。服务端可用不同文件名。Mac 只维护可供原 CLI 读回原生备注的投影，字段为 `workspace_id`、`project_id`、`issue_id`、`squad_id`、`operator`、`membership`、`cli`、`server`、`control`、`parent`、`origin_run`、`continuation` 和 `sha256`，其 CLI 与服务地址沿 Mac 原桥设置。 [客户端和签验校验](../scripts/audio_exact_policy.py)
4. Win 活动 `audio-speed-bridge.json` 在原 `episodes` 下仅补 `"<Issue UUID>": {"continuation":"<相对路径>","sha256":"<摘要>"}`，在现有 `private_approval` 下新增 `episode_policy_file`，指向 Win 桥服务侧清单。保持原有 `exact_policy_file`、其他集绑定、保护槽和账本。Mac 活动桥配置在现有 `private_approval` 下新增 `win_episode_policy_file`，指向 Mac 投影。两端安装同一发行的 `audio_speed_bridge.py` 与 `audio_exact_policy.py`；Win 运维客户端安装该发行的 `audio_exact_policy.py`。应用配置用无 BOM 的 UTF-8。 [桥的校验与换手](../scripts/audio_speed_bridge.py)
5. 沿工作区签名入口发布 Win 安装器。在隔离暂存目录准备已审文件，安装器固定候选文件摘要、目标范围和生效前文件摘要。对原 Issue 请求签名，验签后从现有管理员 SSH 执行。对照在途 Run 与活动 Job；有在途就沿旧入口等该动作收尾。加宿主发布锁，按文件复算已审摘要和旧版摘要，保留活动文件 ACL 以及同卷回退副本。先 Win 后 Mac 安装；每端代码和配置以同目录暂存后原子替换，失配立即回读并回退已替换成员。检查 `episodes` 只新增本卡，且原生备注与宿主日志仍处于撤销状态。签发时使用原项目和原 Issue；旧签发脚本仅供[核对当时实现](https://github.com/CF-FE/multica-4-dot/blob/ddda1ca4d5828893203d5039815db302144d711f/deployment/workspace-signing/approve_release.py)。
6. 如需复建空日志，在新宿主用本岗原 Run 对账当前备注及修订。先核部署的脚本字节和配置中的绑定；已为 `published` 时优先原岗撤销、确认两端读回一致，再由本人重新发布。旧签验日志与旧生产账保留。复建采用同一版适配器、解释器和原脚本。

### 本岗发布与验收

在原卡由现任 Win 运维成员执行，使用已部署的解释器和受保护的脚本。下面的 PowerShell 示例沿用原卡 Run 注入的身份。

```powershell
$tool = Join-Path $env:ProgramFiles 'MulticaOps-P005\audio_exact_policy.py'
& $py -I -B $tool status --episode
& $py -I -B $tool publish --episode
& $py -I -B $tool status --episode
```

确认返回的 `binding` 为确切路径和摘要，原生 `revision` 与 `host_revision` 相等且 `active=true`。Win 发布按原生修订号 CAS，仅修改同一控制备注，再向本地签验日志追加。Mac 在原 nonce 期间读取该原生备注并将修订随原票传递，Win 在认领与真实生成前重核同一绑定和修订。并发更新失败或写后回执不明时，读原备注和宿主审计再按当前意图对账。原生状态已更新而宿主缺记录时，本岗重复原操作会补齐该修订，正常重放保持同一修订。

验收时记录初始、发布、同号重放、撤销和恢复发布各自的原生修订与宿主修订。另以执行机的实际监督器确认本集存在，核原票策略范围，验证换槽、换版和旧绑定修订拒绝。复核生产认领与 Job 账无新增。项目负责人收到运维原卡回证后，沿原授权核剩余生产条件。

### 撤销及回退

- **日常停用。** 用本岗 `revoke --episode`，等同一修订在原卡和本机核回 `revoked`、`active=false`。单票仍由对应的原生单票策略控制。对既有 Job 用原只读入口检查结果；生产记录留在原卡和账本。
- **回退宿主和桥代码。** 先完成上述撤销并确认无新票或执行在途。Win 备份与目标文件须在同一卷，Program Files 客户端的回退副本留系统卷，生产桥配置和服务代码的副本留工作区所在卷。分别核目标当前摘要和回退版本，在现有维护窗口恢复原配置与同版代码。Mac 从本机备份恢复对应原桥和配置。回退后 Win 原配置须读回该卡的精确限制与实际阻断；部署前缺少的本集旧绑定应恢复为缺少。如果候选回退版本会重新放开该卡，先由现有有权维护人关原单票，再执行回切。
- **保留审计与恢复。** 活动脚本可切回已核版本，原生控制备注、签验日志、现有账本和结果都保留供对账。安装或回退响应不明时先比对当前哈希、ACL、原卡修订和在途；脚本和配置未齐时继续沿已核闭合的发行处理。探针恢复后再办理后续生产。复用前用原控制核对当时意图与真实修订。

### 实卡证据

CLOU-122 的 11-07 P005 受限绑定由 Win 运维本人操作。原备注状态依次为 `revoked r1 → published r2 → 原操作重放仍 r2 → revoked r3 → published r4`，本机签验修订与各次状态一致。监督器用实际 INT4 环境读到了冻结 v1 和原槽；同轮的 Win 认领与 Job 为 0。首次安装曾在跨卷回退副本处失败，活动文件恢复原摘要；按卷保管回退副本重新验签后通过。实际生产和独审另按原卡核收。 [Win 运维实卡回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a25eca-06af-719d-b951-c4c740b863eb) · [现行单票操作](../decisions/README.md#运维岗位的单票发布与撤销)
