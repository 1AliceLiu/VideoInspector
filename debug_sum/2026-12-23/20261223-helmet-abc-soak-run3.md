# 20261223 helmet A/B/C no_helmet 旁路持续 3 小时浸泡

记录于 2026-12-23（HKT）。只读旁路检测，未修改生产配置/模型/容器/平台记录。

## 结果摘要

- 浸泡：2026-12-23 16:15:27～19:15:28 HKT，10800.8s；容器 `helmet-bc-bypass-run3` Exit 0；无 ERROR/Traceback。
- 目标：上次统计 58 路 cam；52 路有帧，6 路无帧（`720,1168,1731,1894,1912,2633`）。
- 累计 3,992,198 帧；检测框 A/B/C = 10,448 / 12,745 / 12,453；命中帧 A/B/C = 530 / 243 / 471。
- 模型触发告警次数（按 cam 计）：A 8 / B 5 / C 8。
- 差异告警：**18 条事件**（`diff_a_vs_b=13`、`diff_a_vs_c=10`；事件类型 `A-B` 8、`A-C` 5、`A-B+A-C` 5）；18 张图保存成功，0 失败。
- 按摄像头：
  - `2887`：8 条（A-B 6、A-C 4，其中 2 条同时）
  - `2639`：5 条（A-B 3、A-C 4，其中 2 条同时）
  - `2628`：4 条（A-B 3、A-C 2，其中 1 条同时）
  - `2766`：1 条（A-B）
- 事件时间 16:15:31～18:32:59 HKT；末段约 42 分钟无新差异告警。
- 证据快照帧差分布：0 帧 4 条、-1 帧 1 条、-2 帧 4 条、-3 帧 3 条、-4 帧 6 条（三模型判定仍为同一帧；CSV `snapshot_delta_frames` 已记录）。

## 口径

- 差异警告 = 连续 8 帧 no_helmet 后由生产同参数状态机触发报警时，A 与 B 或 A 与 C 的触发结果不一致；不是单帧检测框差异。
- 同参数：默认 `min_detection_count=8, cooldown_seconds=60, attribute_threshold=0.5`；2485 cooldown=5s；2635/1898 person_conf=0.7。
- 三模型在同一 DeepStream 帧同一 person 裁剪上推理；输出只保留差异告警到 `diff_alarms.csv` 和 `alarm_images/`。

## 限制

- 6 路无帧摄像头未覆盖；差异集中 2887/2639/2628/2766 共 4 路，其余有帧路未触发模型告警，不能据此断定长期无差异。
- 冷却相位不同会产生连续差异事件；证据图快照捕获支路比判定帧滞后最多 4 帧（低帧率路），不影响三模型判定同帧性，但证据图框位置可能略偏；已在 CSV 记录帧差。
- 旁路额外建立 58 路 RTSP 第二连接；生产容器未修改，结束时 A/B 均 running。

## 证据路径

- 输出：`temp2/helmet_bc_bypass_run3/{diff_alarms.csv,all_alarms.csv,alarm_images/,summary.json,per_camera_stats.csv,run_meta.json,README.md}`
- 归档：`logs/2026-12-23/helmet-bc-bypass-run3/`
