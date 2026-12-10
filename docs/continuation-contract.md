# 首次续制合同的原批准读回

适用于已采用首件、下一正常对白需单独绑定续制声线的情况。用原卡唯一请求号与项目负责人冻结的原请示读 Decision Service。续制以 `audio.continuation-contract` 描述业务场景。角色、台本、版本、整轮范围、次数和验收标准跟随原请示。定点返工继续用原 `audio.targeted-rework` 的登记与消费。

## 核对并生成正式登记输入

负责人在原请求下冻结一条原生请示。新续制请示正文保留供批准人阅读的范围，另留独立行 `FANREN-AUDIO-CONTINUATION/1` 便于识别。采用早于该标记的原请示时，维护者先核原贴业务意图，再用 `--prior-scope-sha` 提供原始正文字节的 SHA-256。两种情况都直接读取服务端原评论、原请求和发起 Run。

```sh
python3 -B scripts/audio_continuation_contract.py \
  --workspace "$WORKSPACE_ID" --issue "$ISSUE_ID" \
  --request "$ORIGINAL_REQUEST_COMMENT_ID" --proposal "$FROZEN_PROPOSAL_COMMENT_ID" \
  --web-origin "$ORIGINAL_WEB_ORIGIN"
```

工具的 `approval_input` 是现有 `open_approval_request` 所需的项目 ID、同一请求号、原提案链接和完整冻结范围。由原经办先用自己的项目身份查原号。若回执 `not_found`，且原授权允许开单，由具备 `approval_open` 的原经办用该输入登记同号。服务记录真实的 `opened_at`。工具额外保留原请求和原冻结提案的天然时间，不把这些历史时间填入服务的登记时点。结果不明先按原号 GET；同号范围冲突时跟原记录核对。

## 复用已经发过的私聊答复

G8 使用具名审批核证连接，从原会话读出实际答复人与内容，核私聊答复确实针对这份已冻结的同范围提案。ChatGPT 私聊、原卡提案和当前登记保留各自真实的时间。若真实答复给在原卡冻结提案之后、服务补登之前，服务可先登记同号，再由获权核证者用原 `reply_ref` 办既有答复；`attested_at` 明确是本次核证时间。原私聊未核、先于原冻结或范围不一致时保留相应缺项，先核可复用的原件。多个来源不能指向同一次额度时让原经办对账后再推进。

用同样的命令加 `--receipt "$ACTUAL_GET_RECEIPT" --approver "$APPROVER_ID" --attestor "$ATTESTOR_ID"`。历史回件同时带 `--prior-scope-sha` 和 `--reply-ref "$ORIGINAL_REPLY_REF"`。回执文件来自已授权的 Decision Service GET，只作为核对输入，由本地原经办保管。

- `approval_record_missing` 表示服务对本项目同号返回 `not_found`。`approval_pending` 表示已登记，等待核证。
- `receipt_readable` 表示项目、原号、链接、冻结范围、具名批准人、核证身份、原答复引用与服务时序相符。原经办用同一批准回到单集现有的声线绑定与实窗流程。
- 宿主仍需核实际冻结台本、目标槽、生产参数与既有认领。仅一槽获批时只允许该代表槽。缺实施绑定时记录宿主具体缺项；尚未正式交窗时保留合同读回；立项选声和其他槽沿各自范围。
- 工具只生成可登记参数和比较真实读回，绑定、取票、认领及成品分别以原宿主和原卡凭据为准。

以 11-08 P005 为例，P002 原采用只覆盖首件，P005 仍需续制合同，且 Win 续制适配仍需要单独绑定该代表槽。现场读取的现有 `cast-first` 声线凭证只能用于当时覆盖的首件。在同号登记和 G8 核证读回后，负责人仍应从正式单集入口核绑定。CLOU-123 原卡记录了这一边界。
