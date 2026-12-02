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
