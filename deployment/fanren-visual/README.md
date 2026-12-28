# fanren-visual 受管写入端

唯一专业入口见 [视觉岗操作页](../../skills/fanren-visual/references/managed-images.md)。服务只在视觉 Mac 运行，单进程串行处理本机 Unix socket。不要将密钥放到岗位环境、命令参数、仓库或回执。不要向 Run 开放管理员、服务账号、SSH 运维身份或读取中转件的权限。

## 安装与核对

本机初装脚本 install.command 要求在受信任且复核过的工作树运行。核脚本中固定的 Mac Python 3.11.15、Pillow、Guard 证书和端点、服务标识及权限。仅在授权迁移时使用一次性的原主机 root 私有凭据中转，核实落地一致即清理中转件。脚本不适合重复安装或密钥轮换。平台卡映射只从同级 multica-platform 与官方远端 main 一致的已推送提交读取 deployment/fanren-visual/cards.json，安装为服务根目录的 root:wheel 0644 文件，不读项目自带映射。服务账号 _fanrenvisual 无登录 shell，私有目录为 /Library/Application Support/FanrenVisual。运行时和程序归 root 所有，密钥为专户 0400，回执目录为专户 0700。升级停服务后从同版替换程序，保留密钥与原号账本，核摘要再启动。回退保持停令，停对应 LaunchDaemon，保留账本，不重放。

- 用 launchctl print system/com.cf-fe.fanren-visual 和 socket 核运行。比对 bin 下三个视觉模块与同级仓库 [workflow-by-multica 定版 Guard](https://github.com/CF-FE/workflow-by-multica/blob/3d42f2682020329f6ae1bbda6ac3afdf026c8063/authorization/guard_writer.py)（`../workflow-by-multica/authorization/guard_writer.py`，由登录用户按固定提交从本地 Git 对象库取件，不跟随工作树。安装前后均校验 SHA-256）。API 经本机 127.0.0.1:7897 CONNECT，校验证书及目标 api.openai.com，失败不直连。Guard 单走受管内网和固定证书。
- 独立检查拒绝假身份、原卡实岗读取、错卡拒绝、单一原生绑定、撤销、同号恢复及异常不重发。离线测试、模型可见、原生绑定分别记证。原生批准与独审均在原卡完成，操作身份以 Guard 实时返回为准。服务不会代发提问、代批或变更业务状态。
- 默认没有 enabled。仅有权维护者按卡解除对应停令后在服务根目录维护 root 拥有且不可由岗位或服务写入的 enabled，单行已登记卡号。登记表来自平台仓 deployment/fanren-visual/cards.json，由管理员核对工作区、项目、执行岗、卡号、原卡 UUID 与资源，在服务目录原子安装为 root 所有、0644。登记表不能包含额度、审批或放行状态。新件核任责、业务授权和原件，更新映射时保留历史原号。移走 enabled 停止后续发送，同时在原生 Guard 撤销未用授权。已发送项先查原号。
- 留存 receipts 下的原号回执。独立核对发送前后、Guard report、模型 request_id 与 token 明细。服务在发送前留位，故障后不得自动重试。未知消耗另列，不能从账本缺项推断未发生。

## 质量岗复验

在权威仓同版执行 `python3 -B deployment/fanren-visual/review_copy.py <质量岗专用新目录>`。只投递第 4 节验图要求和 cover.py 原核验分支，源码摘要变化须先重新审查。质量岗核摘要后对原卡实取件独立运行 `python -B <专用目录>/cover.py illustration-check --spec scene.json --package ill-r1`。保留简报相对路径所指的单交原图，不能拿待验包内的图充当外部依据。临时副本换错图应拒绝。实看、验层、判断可编辑范围与签收分开留证，不运行附件脚本。

升级到 0.3.1 时，先关闭写入并核对两个已完结的原始回执。对没有 agent 字段的历史记录，仅在核实原执行者后将其原生 UUID 固定为服务目录下的 legacy-owner（root:wheel 0644）。缺失或换岗时拒绝读取，不修改历史回执。不得用当前请求的身份补写历史。
