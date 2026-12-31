# 2026-12-24 微调救生衣模型 16 路 4 小时浸泡测试

记录于 2026-12-24（香港时间）。旁路容器只读生产配置运行，未修改生产配置、模型、生产容器或平台记录。

## 目标与结论

- 使用 2026-12-23 微调模型 `run/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/weights/best.pt`
  （sha256 `a6bf8d49...`，类别 `0=wear, 1=no_wear`，violation=`no_wear`）对用户指定 16 路 cam 做 4 小时浸泡测试。
- Model 编译（GPU2 隔离）：person 复用生产引擎，lifejacket pt→ONNX→TRT FP16 动态 batch 1..64 通过；
  engine sha256 `52abfab1...`；证据 `logs/2026-12-24/life-jacket-soak/build.log`、`artifacts.sha256`。
- 链路：生产 `PipelineBuilder`：RTSP(drop_frame_interval=2) → mux 1920x1080 → person(uid1)
  → lifejacket(uid3, attach person) → `SafetyProbe._match_violation(no_wear, 0.7)` → `_RuleState`；
  规则 8 连续帧/60s 冷却，person 阈值 0.6；未启用 Webhook/VLM/预览。
- 容器 `life-jacket-soak-ft` 于 08:46:35 HKT 启动，14400s（4 小时，约 12:46:35 自动停止），GPU2 隔离；
  输出 `temp2/life_jacket-20261224/`。

## 验证

- 合成静态图片视频 smoke：`uid_counts={3:5, 1:4}`，`no_wear` 违规 conf 0.7627 触发告警，
  snapshot_delta_frames=0；归档图 `logs/2026-12-24/life-jacket-soak/smoke_no_wear_0.763.jpg`。
- 实流初检 08:48:30 HKT（116s）：9/16 路有帧；11,102 帧、1,713 高置信 person、1,937 个救生衣框
  （违规类 1,145 / wear 792）；hit_frames 471、alarms 2（均 cam 2895：0.7441 @08:46:37、0.8081 @08:47:54）。
- 7 路无帧（3038 3079 2896 2869 2867 3283 3257）：同时刻生产 A/B runtime 也显示这些路 offline，
  且另一并行测试 `helmet-ad-bypass`（08:43 启动，58 路）共用同一上游 RTSP 网关；本容器重连参数
  attempts=120/10s 仍在重试，可能随后恢复。

## 输出

`temp2/life_jacket-20261224/`：`alarm_images/`（红框违规类、绿框 wear、白框 person，顶栏模型哈希/置信度/阈值）、
`alarms.csv`、`summary.json`、`per_camera_stats.csv`、`run_meta.json`、`run.log`。

## 限制

- 4 小时结果需等待结束时复核；当前 7 路无帧受上游/并行拉流影响，未人为停止其他测试。
- 告警准确性未人工看图核验；输出列名沿用 `notwear_conf`，对本次模型对应 `no_wear` 违规置信度。
