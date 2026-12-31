# 2026-12-28 微调救生衣模型 16 路 4 小时浸泡测试（run2）

记录于 2026-12-28（香港时间）。旁路容器只读生产配置运行，未修改生产配置、模型、生产容器或平台记录。

## 目标与结论

- 参照 `temp2/life_jacket-20261228` 的同一链路、同一微调模型
  `run/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/weights/best.pt`
  （sha256 `a6bf8d49...`，`0=wear, 1=no_wear`，violation=`no_wear`）对相同 16 路 cam 再做一次 4 小时浸泡测试。
- 复用 09:00 构建的 TensorRT 引擎（lifejacket `97af3b0f...`、person `e5e76da8...`），
  新建独立部署根 `/tmp/opencode/life-jacket-soak-ft-20261228-run2/deploy`；
  规则参数不变：attribute_threshold=0.7、min_detection_count=8、cooldown_seconds=60、
  person_conf_threshold=0.6；无 Webhook/VLM/预览。
- 容器 `life-jacket-soak-ft-run2`（85538df42628）于 13:52:15 HKT 启动，14400s 后自动停止（约 17:52:15 HKT），
  GPU2 隔离；输出 `temp2/life_jacket-20261228_run2/`；前次结果 `temp2/life_jacket-20261228/` 保持不动。

## 初始验证

- 13:53:54 HKT（95.8s）：15/16 路在线（仅 3257 无帧），14,702 帧、2,480 person、
  1,736 个救生衣框（no_wear 440 / wear 1,296）、hit_frames 28、alarms 0。
- 证据：`logs/2026-12-28/life-jacket-soak-run2/{verification.txt,artifacts.sha256,config.yaml,soak_cameras.json}`。

## 输出

`temp2/life_jacket-20261228_run2/`：`summary.json`、`per_camera_stats.csv`、`run_meta.json`、`run.log`、
`alarms.csv`、`alarm_images/`。最终覆盖率和告警数待 17:52 HKT 结束后复核。

## 限制

- 告警准确性未人工看图核验；输出列名 `notwear_conf` 对应本次模型违规类 `no_wear` 置信度。
