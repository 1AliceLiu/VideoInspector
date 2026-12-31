# 20261229 救生衣 baseline vs finetune 17 路 4 小时对比浸泡 — 进行中

记录创建：2026-12-29 09:03 HKT。当前状态：**已启动，预计 13:01:21 HKT 自动结束**；结束后补最终结果。

## 运行信息

- 容器：`life-jacket-ab-20261229`（GPU2 隔离，`CUDA_VISIBLE_DEVICES=2`，`--duration 14400`）
- 开始：2026-12-29 09:01:21 HKT；自动停止：约 2026-12-29 13:01:21 HKT
- 输出：`temp2/life_jacket-20261229_base_vs_ft/`（`diff_alarms.csv`、`all_alarms.csv`、`alarm_images/`、`summary.json`、`per_camera_stats.csv`、`run_meta.json`、`run.log`）
- 部署根：`/tmp/opencode/life-jacket-soak-ab-20261229/deploy`
- 摄像头 17 路（用户截图全部）：`3015 3038 3037 3079 3077 2897 2896 2895 2898 2766 2866 2869 2867 3254 3256 3283 3257`
  - `3015` 不在 VideoInspector A/B 生产配置中；本次按用户要求从 `/home/lsb/fire_smoke_detection/scripts/config/streams.yaml` 只读取流（`dahua131040 / Camera-131040`），标记 `node=fire, production_enabled=false, person_conf=0.6`
  - `2766` 使用当前生产 `conf_threshold=0.7`；`3254` 使用 `0.6` 并保留 `18:00-06:00=0.7` 时段配置；其余 0.6
- 模型：
  - baseline：`/home/lsb/life_jacket/run/lifejacket_yolo26s_20261120_151109/weights/best.pt`（`062bab8b...`，`notwear/wear`，uid3）
  - finetune：`/home/lsb/life_jacket/run/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/weights/best.pt`（`a6bf8d49...`，`wear/no_wear`，uid4）
- 链路：生产 `PipelineBuilder`：`RTSP(drop_frame_interval=2) → mux 1920×1080 → person(uid1) → lifejacket_base(uid3) → lifejacket_ft(uid4)`（两者 `attach person`）→ 各自 `SafetyProbe._match_violation(自家 violation 类, 0.7)` → 独立规则状态机（8 帧/60s）。
- 输出口径：`diff_alarms.csv` 仅记录 base/ft 报警不一致事件（`BASE_ONLY`/`FT_ONLY`）；`all_alarms.csv` 记录任一模型报警（含 `BOTH`）；`alarm_images/` 标注两模型框与置信度；`per_camera_stats.csv` 含两模型框数、violation/wear 框数、hit_frames、alarms、帧级 hit 对比及 diff 统计。
- 预备：baseline 引擎由生产 `tools/model_build.py` 在 GPU2 重建（`095d1323...`）；finetune 复用 2026-12-28 引擎（`97af3b0f...`）；person 复用生产引擎（`e5e76da8...`）；无生产配置/容器/Webhook 变更。
- 冒烟：8s 合成视频，uid_counts `{4:5,3:4,1:4}`，base/ft 均报警（`BOTH`，base_conf 0.8818 / ft_conf 0.7939），图像保存成功。

## 启动快照（09:02:21 HKT，60.8s）

- 14/17 路有帧；无帧：`2867, 3283, 3257`（同一时刻生产 A/B runtime 也离线）
- `3015` 已出帧（744 帧），源在线；累计 8,692 帧、高置信 person 1,244（原始 2,812）
- BASE：框 3,303（违规类 318 / wear 2,985），hit_frames 76，alarms 1（cam3038 09:01:25 `BASE_ONLY`）
- FT：框 1,184（违规类 156 / wear 1,028），hit_frames 29，alarms 0
- 帧级 hit：both 29、base_only 47、ft_only 0；diff 告警 1；图片成功 1/失败 0；无 ERROR/Traceback

## 证据路径

- 启动记录/哈希/配置/构建日志/冒烟：`logs/2026-12-29/life-jacket-soak-ab/`
- 脚本：`sandbox/life_jacket_soak/prepare_ab.py`、`sandbox/life_jacket_soak/soak_runner_ab.py`
- 待完成：容器退出后核对 Exit 0/ERROR/图片失败数，统计 17 路最终结果、差异事件与 per-camera 分布，写报告与最终归档。
