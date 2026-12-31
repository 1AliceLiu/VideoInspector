# 20261221 cam3283 no_helmet 误报（两人均明显戴安全帽）排查

记录于 2026-12-21（香港时间）。仅只读排查，未修改生产配置、模型、容器或通知平台记录。

## 症状

- 2026-12-21 14:09:48（HKT，日志 UTC 06:09:48.815），camera `3283` 触发 `no_helmet` 并推送平台。
- 平台事件 `id=75652`，`eventTime=2026-12-21 14:09:48`，`alert_type=no_helmet`。
- 平台 `detectionsJson` 两个 person：
  - bbox `[1297, 687, 1690, 1076]`，person conf `0.87`，`no_helmet` 属性 conf `0.611`；
  - bbox `[1545, 383, 1920, 1070]`，person conf `0.873`，`no_helmet` 属性 conf `0.623`。
- 平台证据图（`debug_sum/2026-12-21/cam3283_evt75652_140948_no_helmet.jpg`）：两名作业人员均明显佩戴硬质安全帽（橙色、白色）。同一路此前 14:07:24、14:09:24 的 `no_helmet`（id 75640/75649）证据图也均为戴帽人员。

## 运行版本与配置

- 检测容器 `safety-detector-a`，镜像 `safety-detector:a-20261125`；进程 14:09:33 启动（`deploy/logs/server-a.log` 第 2963 行 `startup camera=3283 ...`）。
- `deploy/config.a.yaml` 当前 revision 77：
  - helmet 模型 `models/helmet/1107-update/best.pt`（类别 `head` 违规 / `helmet` 合规，输入 960）；
  - 规则 `__cam__3283__28f80763__no_helmet`：`attribute_threshold=0.5`、`min_detection_count=8`、`cooldown_seconds=60`；
  - `vlm.enabled=true`、`vlm.shadow=true`、`vlm.rules=[smoking, no_helmet, no_vest]`；
  - `VI_HELMET_GATE=1`，`deploy/helmet-gate/libnvdsgst_infer.so` 已挂载。
- 探针合规覆盖（`server/pipeline/probe.py`）：`helmet>=0.5` 且覆盖 `head` 框面积 `>=50%` 时抑制 `head`。

## 证据与复现

日志（`deploy/logs/server-a.log` 第 3600~3603 行）：

```text
2026-12-21T06:09:48.815578+0000 🚨 alert camera=3283 rule=no_helmet class=person conf=0.87
2026-12-21T06:09:48.825438+0000 evidence camera=3283 rule=no_helmet decision_fn=108 snapshot_fn=107 delta_fn=1 delta_ms=120.0
2026-12-21T06:09:50.149696+0000 Webhook 推送成功 (event_id=evt_15d2ec45b7204543b8e037d0438961ad, alert_type=no_helmet)
```

- 该段日志无 `vlm-review camera=3283` 记录；全文件仅 2676/500 等使用基础规则名的路有 VLM 复核日志。
- 用生产同款 `1107-update/best.pt` 对擦除 OSD 红框后的证据帧按 960 推理（离线 FP32/Ultralytics，与生产 FP16 引擎存在小幅数值差异）：

```text
1107 整帧 960:
  head   0.693 [1368, 689, 1605, 974]   # 橙帽人员
  head   0.588 [1537, 376, 1920, 899]   # 白帽人员
  helmet 0.279 [1368, 689, 1605, 974]   # 白帽 helmet 分低于输出门限/合规覆盖门限
1107 按人员裁剪:
  橙帽: helmet 0.748, head 0.154
  白帽: helmet 0.648, head 0.131
0804（回滚版，整帧 640）:
  橙帽: helmet 0.938
  白帽: helmet 0.903
```

- 离线 VLM（同一证据帧、`vlm_review.judge_ppe` 的 `no_helmet` 问句）对两个 bbox 均返回 `('yes', 'yes', False)`，即“真人、戴了安全帽、未违规”。
- 平台同路 14:07:24、14:09:24 两次 `no_helmet` 证据图也均为明显戴帽；14:09:48 与 14:09:51 间隔 3 秒各自独立触发（不同规则状态机）。

## 根因链

1. **1107 模型整帧误判**：在 14:09:48 这一帧把两顶硬质安全帽同时判为 `head`（违规分 0.611/0.623，高于 `attribute_threshold=0.5`），`helmet` 分很低（离线约 0.28/低于 0.1），未达到引擎/合规覆盖阈值。
2. **合规覆盖未生效**：`_match_violation` 要求 `helmet>=0.5` 且覆盖 head 面积≥50%；本例 helmet 分远低于 0.5，无法抑制。
3. **状态机按“摄像头 × 规则”累计**：`no_helmet` 连续命中达到 `min_detection_count=8` 即触发，不按人员轨迹投票；本次画面两人均被给 `head` 属性，更容易累计到 8。
4. **VLM 未拦截（且未运行）**：
   - 配置 `vlm.shadow=true`，即使复核介入也只观察不丢弃；
   - 3283 在 revision 75/76 后 `active_rules` 变为按摄像头生成名 `__cam__3283__...__no_helmet`，而 `AlertManager._vlm_review_enabled()` 直接用 `rule_name in vlm.rules` 与基础名 `no_helmet` 比较，导致 3283 的 VLM 复核根本没有启动（所以日志无 `vlm-review camera=3283`）。
5. **helmet gate 不是本帧原因**：本帧存在 person 检测，gate 不会跳过 helmet 推理；离线 head 分数与生产 `0.611/0.623` 同量级，说明是模型判别错误而非跳帧/证据错位。

## 结论

直接原因是 **`1107-update` helmet 模型在整帧 960 输入下把 3283 的橙/白硬质安全帽误判为 `head`，`helmet` 分数不足以触发合规覆盖**；随后 8 帧确认触发误报。VLM 对同一帧能正确判为“戴帽”，但配置为 shadow 且按摄像头生成规则未命中 VLM 复核分支，未起到兜底作用。

## 建议（均未执行）

1. 先修 `_vlm_review_enabled` 的规则名映射：生成规则 `__cam__...` 应按 `api_meta.generated_rules[rule_name].algorithm` 映射回基础算法名再匹配 `vlm.rules`，否则按路规则永远绕过 VLM 复核。
2. 评估对 `no_helmet` 开启 VLM 非 shadow 门控（或按规则/摄像头灰度），并用历史告警回归误杀率；当前 3283 即使开 `shadow=false` 也因第 1 点不会走复核。
3. 用 3283 等现场近景硬帽样本做 1107 vs 0804 的 A/B（本例 0804 整帧正确），或采用人员裁剪/更大有效分辨率路径；1107 在按人员裁剪后也能正确判 `helmet 0.75/0.65`。
4. 不建议直接降低 `_COMPLIANT_OVERRIDE_CONF` 或提高 `attribute_threshold` 作为唯一修复，需先做真实裸头/戴帽样本回归，避免引入漏报或“低分 helmet 盖掉真实 head”。

## 证据文件

- `debug_sum/2026-12-21/cam3283_evt75652_140948_no_helmet.jpg`：14:09:48 平台证据图（id 75652）。
- `debug_sum/2026-12-21/cam3283_evt75649_140924_no_helmet.jpg`：14:09:24 证据图（id 75649）。
- `debug_sum/2026-12-21/cam3283_evt75640_140724_no_helmet.jpg`：14:07:24 证据图（id 75640）。
- `debug_sum/2026-12-21/cam3283_evt75653_140951_no_vest.jpg`：14:09:51 `no_vest` 证据图（id 75653）。
- 原始日志：`deploy/logs/server-a.log` 第 2963、3600~3608 行；平台记录：`http://192.168.1.24:6034/protal/ai-alarm/list?cameraKeyword=3283`。

## 14:40 复核：helmet 当前仍为整帧检测（非 person 裁剪）

- 临时脚本 `/tmp/opencode/check_helmet_updates.py` 于 14:40:12 扫描：`debug_sum/2026-12-21` 只有本次排查记录（14:35:46）与 4 张证据图，无后续新增/修改；`deploy/logs/server-a.log`、`server-b.log`、`logs/2026-12-21/harness-monitor/results.jsonl` 持续写入。
- `server-a.log` 在 14:40:07 出现一次管线重建（`pipeline started process=safety-pipeline-3`），`inference group` 仍包含 `['helmet', 'person']`，3283 仍在该组；`deploy/runtime-a/revision.json` 仍为 77，`deploy/config.a.yaml` mtime 仍为 13:39，容器镜像 `sha256:76d2b1c5…` 未变。
- 当前代码/配置口径：
  - `deploy/config.a.yaml`：`model.gies.helmet.kind: detector`、`source: models/helmet/1107-update/best.pt`、`uid: 3`、`violation: head`，无 `attach`；
  - `deploy/generated/helmet/helmet/1107-update/pgie_config.txt`：`process-mode=1`（整帧）、`network-type=0`（detector）；
  - `server/pipeline/builder.py` `_add_inference_chain`：helmet 属整帧 detector，与 person 同在整帧链，仅 classifier 或带 `attach` 的 detector 才做二级推理；
  - `server/pipeline/probe.py` `_match_violation`：用整帧 helmet 输出框做中心点落在 person 框内的空间关联，不裁剪 person；
  - `server/alert/vlm_review.py` / `vlm_audit.py` 的 `head_crop`/`crop_person` 仅用于告警后的 VLM 复核/低置信巡检，不参与 helmet 小模型推理。
- 生产容器 `safety-detector-a` 内 `probe.py` 与上述实现一致；本次检查未修改代码/配置/模型。

## 未验证项与限制

- 离线模型推理为 `.pt` FP32/Ultralytics 预处理，生产为 TensorRT FP16 + DeepStream letterbox，数值有少量偏差；但生产 `0.611/0.623` 与离线 `0.693/0.588`（以及 0804 对比）方向一致。
- 未拿到触发前连续 8 帧的逐帧原始 `head/helmet` 分数，仅核对平台记录与证据帧复现。
- 未修改任何生产代码/配置/模型；以上建议需审批与回归后再实施。
