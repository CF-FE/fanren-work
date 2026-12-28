# 凡人项目授权与历史对账

仅适用原卡已核准的受管身份。历史资格及已用次数不得复活。新件按项目契约和专岗工具逐件核权。

凡人生产逐动作核权。样板意见、代表轮登记、槽位领用、录音、返工、封面领用、整集验收及发布分别核原件。受管写者缺有效身份或绑定即停该步。committed 只证已提交尝试，writer_returned 只证程序已返回。结果不明先核原执行号、Job、产物和原卡，禁改号重做或切旧脚本。

### 样板登记的核验顺序

登记用途由原问题和答复限定，原生账号确认、运维独立比对、主库撤销状态、核验记录与当前许可缺一不可。限定采用只核同版独审及其后负责人的用途、对象、范围和实质异议处置，不能推导正式语速或成品结论。标记与 JSON 可用空格或换行隔开，核摘要须用原字节。评论触发必须用 --parent 本次触发 ID 留注记，顶层身份确认保留实际位置。Guard 核验记录绑定当前变化序号及三份证据。其他新变更出现时停止并核对。回执缺失先查账，登记成功只沿原号读回。

## 正式写入

当前负责人使用已核对的运行目录和当前任务身份。沿现有原件调用，禁止将生产命令当作探针。正式冻结核负责人原帖、附件与制作输入摘要。封面交件、内审、制图、采用分别核权，最终 PNG 须与装配索引一致。整集接受核 `episode.accept` 与 `acceptance_execution`。手工改帖、直调工具和旧包不推定受控。

- Mac 台本用同目录 freeze_script.py plan 或 receipt，参数 --parent、--attachment、--sha、--version，附件在另一分支时加 --attachment-comment。仅 freeze 会提交冻结评论。动作 artifact.freeze，用途 internal_script_freeze。制作前核真实输入版本、清单及冻结摘要，原生手工发帖不能证明已受管。
- Win 在 D:/fanren-workspace/cover-guard 运行 cover_index.py plan 集号 版本 评论UUID 附件UUID。按 cover.adopt 和 episode_cover_only 核原生批准、独审及最终 PNG。apply 会实际写入装配索引。确认写者、索引摘要、原卡和 Guard 回执，不从交件或工具可见性推定正式采用。
- 以上 plan 只生成操作清单。对未绑定的新请求，native_qualification.py question auto 用途 --action 动作 --subjects 已核清单 --terms 独审UUID 明确次数 UTC起点 UTC截止 生成原题。有同范围许可直接复用，明确新增答复后才沿该清单 bind。执行重验，不把其他项目或设备的令牌复制到当前宿主。
- 整集仅 episode_delivery 的 accept 经 episode.accept。历史检查点只读，按 acceptance_execution 对账。工具直调、手工上传及管理员写文件仍须单独核权。

## 旧登记只读对账

[CLOU-121](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) 的 P023 代表轮已登记一次，余量零，只读对账。四槽及 9517ceed 不解禁。保留原账和停令。仅复查原件与回执。录音和发布分别沿其现行入口，不得推定授权。

```bash
guard="$HOME/.config/authorization-guard/qualify.py"
python3 -IB "$guard" --inspect
# 仅在已有执行号时对账
python3 -IB "$guard" --receipt --execution "$EXECUTION_ID"
```

两个只读模式均退出 2，读标准错误的结构化结果。调用失败不推断业务结果。
