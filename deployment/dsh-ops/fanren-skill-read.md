# Win DSH 从 GitHub 读取凡人 Skill

新件固定 CF-FE/fanren-work 已核验的完整提交，路径取根目录下 `skills/<包名>`。旧缓存和在途件继续按原卡核版，切换维护来源不代表运行时已升级。

适用 cloud-work 的音频制作、产物处理、Win 质量审查员与隔离质量审核员。工作区 MCP `fanren-repo`（`69d1f366-dcb7-4c67-86c3-2f7ec333e542`）仅分配这四岗，使用 stdio，按 Run 启动。保留 DSH 的仓库 MCP 规则，不要求岗位使用 Git、SSH、HTTP 或共享 Skill。

凡人项目的音频工具和 `fanren-audio` 长期配给 Win 音频制作岗。原卡指定受管安装版时，直接使用[本机已核版本](../fanren-audio/host416.md)，制作入口仅本岗本人调用。质量岗使用同版验收入口。按件核定原料、版本、交付与专项授权，停用临时考核身份不删除岗位工具。以下取包流程仅用于原卡指定仓库取包的情况。

## 岗位调用

用 `read_fanren_skill`，唯一参数 `skill` 取 `fanren-script`、`fanren-audio`、`fanren-visual`、`fanren-subtitle` 或 `fanren-assembly`。先核返回的 `commit` 和 `source` 与原卡选版一致，再核 `access`、`directory` 和逐件 `sha256`。取到程序不授予任何业务动作。

| Win 岗位 | full 完整岗位包 | review 同版验收摘录 |
|---|---|---|
| 音频制作 | 音频（按宿主固定提交核版） | 其他四类 |
| 产物处理 | 字幕和装配，分件任责 | 其他三类 |
| 质量审查员、质量审核员 | 无 | 全部五类 |

编剧、视觉设计师在其他宿主任责。此入口不向任何 Win 岗位发放完整台本或视觉包。所有摘录均从同一提交的完整包验摘要后提取，独审岗不领用生产包或生产权限。旧 0.2.4 音频读本不再下发。

- `full` 在原卡授权内按当前目录的 SKILL.md 执行。用返回的 `python_executable` 及 `-X utf8 -B`，PowerShell 按需设 `[Console]::OutputEncoding=[System.Text.Encoding]::UTF8` 和 `$env:PYTHONUTF8='1'`。音频生产仅限受管安装版。
- `review` 只含各包 SKILL.md 中独验所需章节及核验方法。字幕另附同版 `scripts/check_srt.py`、`locate.py`、`timeline.py`，可独立核三件及受权定位。装配附 `scripts/playback.py`，可预检和离线复核。实际播放必须按原卡本岗获准范围执行，播放失败或输出不明先对账，不重放。音频按[受管整轨核验](../fanren-audio/host416.md)使用 `station.py verify --mp3-sha256` 和独立取得的摘要，单槽按[独听指引](audio-review-instructions.md)用 `review_listen.py`。整轨核验需要所有分件核收，不能替代实听。
- 台本、视觉、音频、字幕和装配的混合程序同时有制作功能，摘录内的命令供核对验法，不分发这些脚本。未部署相应的独验入口时，把未验项和影响交父级解决，不得借用生产身份或将自检视作独验。
- 每次调用按四岗、工作区、原生任务 ID 和宿主目录核验，检查 daemon 目录归属、受管环境、原卡的凡人项目绑定和活动 Run。仅接受宿主固定 CLI 及当次 Run 身份，失联或缺证拒绝。复用旧 workdir 仅适用于同卡同岗质量组长，并核当前 daemon 上下文。隔离审查根限 worktree。
- 副本在本 Run 的 `fanren-skills/<包名>-<access>-<提交前12位>/`。缓存、原件或已交副本不符时停止，保留冲突现场。不要重用其他 Run 的副本。

### 工具受限时

整轨 verify 需要有效期内、无停令和撤销、全部分件核收齐备。只读查历史件按[质量小队的核验边界](https://github.com/CF-FE/workflow-by-multica/blob/3d42f2682020329f6ae1bbda6ac3afdf026c8063/docs/quality-review-methods.md#v3-独验边界)办理。复核不解停、不重录。独验摘录提供标准，不证明核验程序已可用。

## 宿主维护

源码见 [fanren_skill_read.py](fanren_skill_read.py)。安装目录为 win-work 的 `%USERPROFILE%\.multica\integrations\fanren-skill-read`。MCP 命令采用本机 Python 3.11.15 绝对路径，参数 `-I -B -S` 和安装目录中的脚本绝对路径。不要固定 cwd，使用 Daemon 传入的任务工作树。业务脚本使用同目录下的独立 venv，Pillow 13.0.0、fontTools 4.69.1。未修改系统、DSH 或录音解释器。

仅宿主维护人在核准提交后，使用原 Python 运行 `reader-<完整提交>.py --revision <完整提交> --prepare`。准备程序按本仓固定路径稀疏检出，核五包完整摘要。旧版缓存保留回退。原 MCP 启动路径 `fanren_skill_read.py` 为固定版本入口，核维护版脚本摘要后传入同一提交，不接受调用方设置版本。确认四岗无在途后再原子切换，回退恢复原入口与匹配缓存。

先运行 `python3 -B -m unittest discover -s deployment/dsh-ops -p test_fanren_skill_read.py`。切换后核宿主脚本、真实缓存与 MCP 工具列表。真实岗位的原生凭据、独验工具和使用效果仍需获准的新 Run 验证。

### 维护期发行复验

只从受信平台绑定指定的项目提交取证。先核工作区、仓库和读取器，再用[独立维护导出器](export_fanren_release.py)按 Git 原件构建私有临时快照，调用定版读取器产生五包与独验摘录，最后交由协作仓独立比对。仅在维护机使用，不给岗位增发工具。不可将项目提交中的自报内容当作平台绑定。

从协作仓运行，`PROJECT` 指向平台定版的独立项目检出，`EXPORTER` 指向本次已核的维护工具。若项目主线已前移，另取绑定中的完整提交作为独立检出，保留原工作树。示例使用已核准的外部平台绑定。

```sh
BINDING=../multica-platform/deployment/workspace-prompts/fanren-packages.json
EXPORTER=../fanren-work/deployment/dsh-ops/export_fanren_release.py
python3 -IB scripts/project_packages.py --binding "$BINDING" --root "$PROJECT" --preflight &&
python3 -IB "$EXPORTER" --binding "$BINDING" --root "$PROJECT" |
python3 -IB scripts/project_packages.py --binding "$BINDING" --root "$PROJECT"
```

Git 忽略的本机杂项不进入发行快照。多出未忽略文件、定版文件缺失或内容被改、链接重定向及读取器摘要不匹配时停止。直接在日常工作树调用读取器的 `--release-evidence` 会严格检查目录全部文件，留给干净快照使用。运行时缓存继续按实际文件集合逐件核验，即使多出 `.DS_Store` 也拒绝。验证用 `python3 -B -m unittest discover -s deployment/dsh-ops`。

### 受管单卡目录和接回

[配音岗限时配置](assignment-workspace.json)保留 416、426、427 原绑定和停令。新件按通过核验的 build-assignment 输出追加绑定，禁止复用历史目录。生产包和核验摘录只接受同一提交并分别校验摘要。须与支持数组的启动器配套。仅在核准宿主升级且当前规则仍有效时，按[通用工作区部署要求](https://github.com/CF-FE/workflow-by-multica/blob/main/deployment/dsh-ops/review-workspace.md#限时指定工作目录)随启动器安装。到期不续期，不改变原停令。项目配置本身不授予生产权，不能直接用于其他卡。

核对同版审核交接时，`review_return.py` 从同级 [workflow-by-multica](https://github.com/CF-FE/workflow-by-multica/blob/3d42f2682020329f6ae1bbda6ac3afdf026c8063/deployment/production_cycle/handoff_trace.py) 工作树引用通用交接检查。默认只读。手动补交只限现任负责人原帖明确直委的缺件，先核同版原件、停令及其他线程。团队回件由队长接回，来源不明、已有接手或在途时不补发。
