# 2026-12-23 未穿救生衣 16 路浸泡测试

记录于 2026-12-23（香港时间）。旁路容器只读生产配置运行，未修改生产配置、模型、生产容器或平台记录。

## 目标与结论

- 按用户指定 16 路 cam（`3038 3037 3079 3077 2897 2896 2895 2898 2766 2866 2869 2867 3254 3256 3283 3257`）做未穿救生衣浸泡测试。
- 模型 `/home/lsb/life_jacket/run/lifejacket_yolo26s_20261120_151109/weights/best.pt`（sha256 `062bab8b89f1...`，类别 `notwear/wear`）。
- 复用生产 `PipelineBuilder`：`nvurisrcbin(drop_frame_interval=2) → nvstreammux(1920x1080) → person(uid=1) → lifejacket(uid=3, attach=person) → SafetyProbe._match_violation → _RuleState`。
- 规则统一 `attribute_threshold=0.7`（模型采集文档 notwear 阈值）、`min_detection_count=8`、`cooldown_seconds=60`、person 阈值沿用生产 0.6。
- 旁路容器 `life-jacket-soak` 于 15:12:29 HKT 重启（14:28–15:08 运行已归档至 `logs/2026-12-23/life-jacket-soak/run1-before-preview/`，含 14:54:35 cam3038 `.8774` 告警），GPU2 隔离，1 小时自动停止（16:12:29 HKT）；无 Webhook/VLM/生产写入。
- 实时预览：浸泡测试进程内 `preview_web.py` 直接从主管线 FrameCache 取原始帧，转 640x360@2fps JPEG 提供 MJPEG 页面 `http://192.168.1.25:18197/`（流端口 18198–18201，每 origin 4 路）；不额外拉摄像头 RTSP，不画检测框。15:14 验证 15/16 路流正常，cam 2867 无源数据（生产 B runtime 同状态 offline）。15:44 用户要求结束预览：在容器 netns 对 18197–18201 加 REJECT tcp-reset，页面/流不可访问，浸泡测试继续。

## 输出

主输出在 `temp2/life_jacket-20261223/`：

- `alarm_images/`：每个告警的标注整帧图，文件名含 cam、HKT 时间与 `notwear` 置信度；图上红色粗框 `notwear`、绿色细框 `wear`、白色 `person`，顶栏列模型置信度/阈值/hits。
- `alarms.csv`：告警事件与模型置信度（notwear_conf、person_conf、帧内最大 notwear/wear、阈值、person/violation 框、lifejacket 全框 JSON、图片路径）。
- `summary.json`、`per_camera_stats.csv`、`run_meta.json`、`run.log`：每 10s 刷新运行统计。

## 验证

- 模型构建：GPU2 隔离 `tools/model_build.py`，person 复用生产 FP16 引擎，lifejacket pt→ONNX→TRT FP16（动态 batch 1..64, 640）通过；日志 `logs/2026-12-23/life-jacket-soak/build.log`、`artifacts.sha256`。
- 合成视频端到端：`uid_counts={1:4, 3:4}`，单帧 `notwear_conf=0.8975` 触发告警，`snapshot_delta_frames=0`；证据 `logs/2026-12-23/life-jacket-soak/smoke_notwear_0.897.jpg`。
- 实流初检（14:28:43 HKT，36s）：16/16 路有帧、5,643 帧，person 高置信 27、lifejacket 框 359（notwear 8 / wear 351），尚无连续 8 帧命中告警（hit_frames=0）；GPU2 约 24.8/46GB。
- 早先 6 分钟运行（14:21–14:27）曾见 337 高置信 person、2,858 lifejacket 框（notwear 88 / wear 2,770）、hit_frames=4，未达连续 8 帧触发；重启后统计 `max_notwear_conf` 改为记录模型原始 notwear 最大置信度（非仅命中帧）。

## 限制与后续

- 当前阈值/连续帧下 alarm 只在满足 8 帧连续命中后生成；`notwear` 零散单帧只计入 `summary.json/per_camera_stats.csv` 的 `notwear_boxes_seen`，不出图。
- 1 小时自动停止后容器退出；可检查 `summary.json` 与 `alarms.csv` 复核，必要时调整阈值后重跑。
- 未验证项：运行结束时告警总量、误报/漏报人工核验需用户看图确认。
