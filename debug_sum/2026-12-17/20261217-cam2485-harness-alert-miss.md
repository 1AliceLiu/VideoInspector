# 20261217 cam2485 harness VLM 无警报

## 症状与影响
- cam2485 `no_harness`（VLM 安全带检测）多次判定 `no_harness`，但平台无 `no_harness` 告警，本地无 alert/Webhook 日志。
- 2026-12-17 10:44:03/04/05（北京时间）连续 3 个采样帧（5112/5124/5137）均为 no_harness，仍未触发 `min_detection_count=3`。

## 运行版本
- 节点 B `safety-detector-b`，镜像 `safety-detector:latest` id `1de4506f37ac`（CHG-20261216-add-harness-vlm 部署）。
- 配置：`rules.no_harness trigger=vlm min_detection_count=3 cooldown_seconds=30`，`harness.wear_threshold=0.65`，`sample_every=12`。
- cam2485 位于节点 B，`active_rules=[no_helmet,no_harness]`。

## 证据与根因
- 平台全历史 `no_harness` 2420 条中 cam2485 为 0；12-15~12-17 cam2485 仅 6 条 `no_helmet`。
- 本地 `deploy/logs/server-b*.log*` 共 10 条 cam2485 `harness-vlm ... -> no_harness` 日志，无对应 alert/Webhook。
- 根因：`SafetyProbe` 每帧调用 `AlertManager.handle(objects)`，`AlertManager.handle` 对全部规则（含 `trigger=vlm`）调用 `_RuleState.handle([])`；普通视频帧无 `no_harness` 属性，连续命中计数被逐帧衰减，异步 VLM 采样命中无法累积到 3。
- 已排除：VLM 服务返回 HTTP 200 且判定日志正常；`vlm_harness._finish_frame` 调用 `handle_vlm_frame` 路径存在；单测原有用例未覆盖普通帧穿插场景。

## 阈值核对（0.65 的语义）

- `harness.wear_threshold=0.65` 作用在 `p_compliant`：`p_compliant >= 0.65` 判 `wearing`，否则判 `no_harness`（`server/alert/vlm_harness.py:122`）。
- 10 条日志的 `p_compliant=0.178~0.365`，全部 `< 0.65`，所以全部是有效的 `no_harness` 判定；对应 `confidence_no=1-p_compliant≈0.635~0.822`。
- 只有 frame 2069（12-16 08:11:53，`p_compliant=0.365`）的 `confidence_no≈0.635` 略低于 0.65；当前 VLM 直判路径不按 `confidence_no` 或 `attribute_threshold` 再过滤，若业务要求 `confidence_no>=0.65`，该条需另行判定，不是现有实现。
- 单帧阈值全部满足；报警还需 `min_detection_count=3` 次 VLM 命中。当前生产因普通帧衰减 bug 永远到不了 3；修复部署后 12-17 的命中可累计触发（注意修复版没有时间过期，02:29 的旧命中会保留到 02:42）。

## 修复（已部署）
- `server/alert/manager.py`：`AlertManager.handle` 跳过 `TRIGGER_VLM` 规则，VLM 规则只由 `handle_vlm_frame` 驱动。
- `tests/test_vlm_harness.py`：新增回归测试 `test_normal_pipeline_frames_do_not_decay_vlm_hits`（普通帧穿插 3 次 VLM 命中，第 3 次触发 Webhook）。
- 证据：`logs/2026-12-17/CHG-20261217-fix-vlm-frame-decay/`（code.patch、unit-tests.log、events.jsonl）。

## 验证
- 生产容器临时副本 `/tmp/vi-check`（未修改 `/app`）内定向测试 10/10 通过；全量 `unittest discover` 112/112 通过。
- 2026-12-17 11:01 CST 已重建并部署 `safety-detector:latest`（sha `04a2c685...`）到 `safety-detector-b`；启动日志确认 harness-vlm 与 2485 active_rules 已生效，2485 在线约 9.5fps；尚待下一次真实连续 3 帧 no_harness 在线 Webhook 验证。
- 历史漏推（按修复后日志回放应有 2026-12-17 10:42:58、10:44:04 两条）未持久化原始帧/bbox，无法原样补发。

## 回滚与遗留
- 回滚：重新 tag 旧镜像 id `1de4506f37ac...` 后重建 detector-b；配置未变。
- 待部署后观察 cam2485 真实人员连续 3 次 no_harness 是否产生平台告警；平台证据图/bbox 仍需在线确认。
