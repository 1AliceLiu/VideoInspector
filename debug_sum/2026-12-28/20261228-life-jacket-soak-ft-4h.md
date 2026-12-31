# 2026-12-28 微调救生衣模型 16 路 4 小时浸泡测试

记录于 2026-12-28（香港时间）。旁路容器只读生产配置运行，未修改生产配置、模型、生产容器或平台记录。

## 目标与结论

- 使用微调模型 `run/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/weights/best.pt`
  （sha256 `a6bf8d49...`，类别 `0=wear, 1=no_wear`，violation=`no_wear`）对 16 路 cam 启动 4 小时浸泡测试。
- 首次 GPU2 编译与并行 helmet-build 的 3 个 trtexec 争用，15 分钟无产物；仅停止本次构建容器后改用
  GPU3 重建（同 L20/TRT 指纹），约 9 分钟通过；lifejacket engine sha256 `97af3b0f...`；
  证据 `logs/2026-12-28/life-jacket-soak/build_gpu3.log`、`artifacts.sha256`。
- 链路：生产 `PipelineBuilder`：RTSP(drop_frame_interval=2) → mux 1920x1080 → person(uid1)
  → lifejacket(uid3, attach person) → `SafetyProbe._match_violation(no_wear, 0.7)` → `_RuleState`；
  8 连续帧/60s 冷却，person 阈值 0.6；无 Webhook/VLM/预览。
- 容器 `life-jacket-soak-ft` 于 09:00:04 HKT 启动，14400s（约 13:00:04 自动停止），GPU2 隔离；
  输出 `temp2/life_jacket-20261228/`。

## 验证

- 合成静态图片 smoke：`uid_counts={3:5, 1:4}`，`no_wear` 违规 conf 0.7949、person 0.8823，
  snapshot_delta_frames=0；归档 `logs/2026-12-28/life-jacket-soak/smoke_no_wear_0.795.jpg`。
- 实流初检 09:01:39 HKT（96s）：7/16 路有帧（2766 3254 3077 2896 2897 2895 2866），
  7,276 帧、1,600 高置信 person、1,427 个救生衣框（违规类 638 / wear 789），hit_frames 56、alarms 0。
- 9 路无帧（3038 3037 3079 2898 2869 2867 3256 3283 3257）：同时刻生产 A/B runtime 也显示
  这些路 offline；源重连 120 次/10s 仍在重试；12-24 同类启动缺失后来恢复至 15/16，需关注后续在线率。

## 输出

`temp2/life_jacket-20261228/`：`alarm_images/`、`alarms.csv`、`summary.json`、`per_camera_stats.csv`、
`run_meta.json`、`run.log`。前一日 `temp2/life_jacket-20261224/` 保持不动（31 告警、15/16 路有帧）。

## 限制

- 当前上游/网关或会话竞争导致 9 路无帧，未人为停止其他任务；4 小时最终覆盖率与告警数需结束时复核。
- 告警准确性未人工看图核验；输出列名 `notwear_conf` 对应本次模型违规类 `no_wear` 置信度。
