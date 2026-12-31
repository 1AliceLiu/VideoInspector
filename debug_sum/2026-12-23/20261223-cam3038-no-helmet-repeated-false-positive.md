# cam3038 2026-12-22 17:34:54 no_helmet 连续误报排查

记录于 2026-12-23（香港时间）。只读排查，未修改生产配置、模型、容器或平台记录。

## 症状

- 2026-12-22 17:34:54（HKT，日志 UTC 09:34:54.384）cam3038 触发 `no_helmet`，平台 id=76686。
- 随后 17:35:57（id=76687）、17:37:01（id=76688）再次触发 `no_helmet`，间隔约 63s/64s；17:37:12（id=76689）触发 `no_vest`。
- 17:34:54 证据图：被框者为近景侧脸人员，明显戴白色/浅蓝硬质安全帽；person conf 0.916，`no_helmet` 属性 conf 0.736。

## 证据与时间线

| 平台 id | 时间(HKT) | 类型 | person conf / 属性 conf | 证据图内容 |
|---|---|---|---|---|
| 76683 | 17:26:14 | no_helmet | 0.870 / 0.694 | 近景白帽人员，误报 |
| 76684 | 17:28:14 | no_helmet | 0.910 / 0.549 | 近景白帽人员，误报 |
| 76686 | 17:34:54 | no_helmet | 0.916 / 0.736 | 近景白/浅蓝硬帽侧脸，**误报** |
| 76687 | 17:35:57 | no_helmet | 0.863 / 0.804 | 另一名短发/光头橙衣人员，画面确无安全帽 |
| 76688 | 17:37:01 | no_helmet | 0.875 / 0.925 | 同一短发/光头人员，画面确无安全帽 |
| 76689 | 17:37:12 | no_vest | 0.874 / 0.500 | 近景白帽人员运动模糊、仅头肩入画，no_vest 误报 |

日志（`deploy/logs/server-a.2026-12-22_08-31-44_192281.log.gz`）：
- 09:34:54.384 alert camera=3038 rule=no_helmet conf=0.92；09:34:55 Webhook 成功。
- 09:35:57.563 alert conf=0.86；09:36:00 health W=874/900s（zombie=[16]，src16=cam671）。
- 约 09:36:30 health 代价达到 K=900s → 子进程退出；09:36:56.885 safety-pipeline-13 启动（全量重建）；09:37:01.083 cam3038 重启后 4.2s 再次告警，`evidence decision_fn=7 snapshot_fn=2 delta_fn=5 delta_ms=400`。

## 根因

1. 17:34:54 属模型误判：`models/helmet/1107-update/best.pt`（rev79/80 中 `attach: person` 二级 ROI）将白/浅蓝硬质安全帽侧脸判为 `head`（no_helmet 属性 conf 0.736 > `attribute_threshold=0.5`）。合规覆盖需 `helmet≥0.5` 且覆盖 head ≥50%，本例 helmet 分不足未触发。与 `debug_sum/2026-12-21/20261221-cam3283-no-helmet-false-positive.md` 同模型同类白帽/整帧-ROI 误判。
2. 连续触发机制：`__cam__3038__36ea58fb__no_helmet` 配置 `cooldown_seconds=60`、`min_detection_count=8`、`attribute_threshold=0.5`；`_RuleState` 冷却 60s 后重新武装，只要画面持续/再次命中 8 帧即再次告警（17:34:54→17:35:57 间隔 63s 即此机制）。
3. 17:36:56 整条 Node A 管线因 cam671（src16）zombie 累积 W≥900s 被健康看门狗重建，进程内 AlertManager 冷却/计数全部重置；17:37:01 重启后第 8 帧即再次触发，且快照缓存滞后 5 帧/400ms。
4. VLM 复核未生效：`AlertManager._vlm_review_enabled()` 用 `rule_name in vlm.rules`，按路生成规则名 `__cam__3038__...__no_helmet` 不含基础名 `no_helmet`，导致 3038 从未进入 VLM 复核（日志无 `vlm-review camera=3038`）；且 `vlm.shadow=true` 即使运行也只观察不拦截。

## 结论与建议（均未执行）

- 17:34:54 是白帽误报；17:35:57/17:37:01 证据图显示的是另一名确实未戴安全帽的人员，不是同一白帽误报刷屏；若现场确认该人员实际合规，请另核对黑帽/发色样本。
- 需修复按路规则到 VLM 基础规则名的映射；评估 `no_helmet` 开启非 shadow 复核门控。
- 评估 1107-update 对白/浅蓝帽近景侧脸的召回（可对比 0804 或 ROI/输入分辨率），不宜只调大 cooldown 掩盖误报。
- 看门狗整线重建会重置所有告警冷却，属预期副作用，但会放大“短时间连续告警”观感。

## 证据文件

- `cam3038_evt76686_173454_no_helmet.jpg`
- `cam3038_evt76687_173557_no_helmet.jpg`
- `cam3038_evt76688_173701_no_helmet.jpg`
- `cam3038_evt76683_172614_no_helmet.jpg`、`cam3038_evt76684_172814_no_helmet.jpg`
- `cam3038_evt76689_173712_no_vest.jpg`
- 原始日志：`deploy/logs/server-a.2026-12-22_08-31-44_192281.log.gz`；平台 API：`http://192.168.1.24:6034/protal/ai-alarm/list`（记录 id 76679~76702）。

## 未验证项

- 未离线重跑 3038 该帧 `1107-update` 的生产同款 TensorRT 引擎分数；判定基于平台属性 conf 与证据图。
- 未确认 17:35:57/17:37:01 的短发人员现场是否应视为违规（画面无安全帽）。
