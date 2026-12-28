# 视觉岗专用 · 无字原画与局部返修

仅凡人视觉设计师本人在 Mac 原生 Run 使用。服务端独立保管密钥。发现图片密钥进入岗位环境，立即停用并报维护。质量岗只看证据与实图，不持生产入口。不要使用通用生图、旧封面领用、同级代画或向模型上传样板。按原卡核素材权利及可发往官方接口的范围。

## 先定镜头再登记
按主文实看样板。提示文件写明景别、主动作、受力、视线、衣料与环境光、焦点和禁画项。按原卡留存文字、原图与版本。仅发送获准的提示及修图所需的底图和蒙版。固定 gpt-image-2.6-sunburst、1280 方、high、每次一张。新版本须重新核权，不自动换模型或重发。

在 Skill 根目录以原卡解释器运行。下列 417 是历史非生产样件的命令示例，请勿重放。新件只用宿主已登记的原卡与资源。登记不解除停令，不代替原生授权，禁止修改本地映射或将其他任务改用示例编号。所有输出目录必须尚不存在。

```sh
python -B scripts/visual_ai.py usage --card 417
python -B scripts/visual_ai.py plan --card 417 --revision r1 --prompt shot.txt --out plan-r1
```

核 plan.json 的模型、用途、提示与输入摘要。用同版 subjects.json 在本卡按原生流程申请 cover.produce，执行一次。原问题获有权者直接答复、执行岗绑定、指定独审在原生 Run 核对并完成后，原岗复核本卡已放行再提交。计划和查账均不触发模型。修图要另备计划，添加下方同一对输入、换修订与提示，单独验权。

```sh
python -B scripts/visual_ai.py submit --card 417 --revision r1 --prompt shot.txt --out take-r1
python -B scripts/visual_ai.py plan --card 417 --revision r2 --prompt fix.txt --base take-r1/original.png --mask region.png --out plan-r2
python -B scripts/visual_ai.py submit --card 417 --revision r2 --prompt fix.txt --base take-r1/original.png --mask region.png --out take-r2
```

蒙版为同尺寸 RGBA PNG，透明处重画、实色处保留，须同时有两区。描述只改哪里及必须保留的动作与光源。蒙版是模型指引，逐一比对区外人物、道具与构图，发生漂移不得当作合格局部修改。

## 回传与恢复
- 原件 original.png 不覆盖。核 1254 方 art.png、320 方 preview.png 和原寸手脸，按主文 illustration 与 illustration-check 交件。保留修前后、蒙版、可编辑源、摘要和用途。说明具体修订解决了什么，实看同尺寸样板后再交质量独验。
- 每次带回 execution、request_id、receipt.json 中 usage 的输入、输出、合计和可用细分。usage 按卡汇总已知消耗，unknown 逐号保留，不能算作零。不得凭次数推算费用。
- 断线、超时或回执不明先按同一组参数将 submit 改为 recover，换空输出目录，仅查原号。仍不明核 Guard 及供应方原请求，禁止重投、换号试探。回读成功也须单独核 Guard 报告和业务交件。
