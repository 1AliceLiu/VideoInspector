# 20261224 helmet A/B/C/D 四模型旁路 4 小时浸泡（三种对比）

记录于 2026-12-24（HKT）。只读旁路检测，未修改生产配置/模型/容器/平台记录。

## 目标与结论

- 目标：58 路上次统计 no_helmet 有告警摄像头；新模型 D 与生产 A、B、C 一起同步检测；输出 **A-B / A-C / A-D** 三种报警不一致警告。
- 浸泡：2026-12-24 11:05:33～15:05:33 HKT，14400.2s；容器 `helmet-abcd-bypass` Exit 0；无 ERROR/Traceback。
- 52/58 路有帧；6 路无帧：`720,1168,1731,1894,1912,3038`。
- 累计 5,707,400 帧；检测框 A/B/C/D = 12,194 / 15,604 / 15,313 / 13,526；hit 帧 = 1,801 / 155 / 1,705 / 1,044。
- 模型触发报警（按 cam 计）：A 19 / B 2 / C 17 / D 10。
- 差异告警 **41 条事件**（A-B 21、A-C 30、A-D 23；多对同时命中导致 pair 合计 > 事件数）：
  - 事件类型：`A-B+A-C+A-D` 14、`A-C` 13、`A-D` 7、`A-B+A-C` 3、`A-B+A-D` 2、`A-B` 2
  - A-D（新模型）：23 条中 A 报警/D 未报 16 条，D 报警/A 未报 7 条；涉及 2895(8)、2866(6)、3283(5)、2628(2)、2766(1)、2742(1)
  - A-B：21 条（A only 19 / B only 2）；A-C：30 条（A only 16 / C only 14）
  - 按摄像头差异事件：2895 15、2866 9、3283 8、2742 4、1814 2、2628 2、2766 1
- 41 张标注图全部保存成功，`images_failed=0`；事件时间 11:11:24～14:17:19 HKT。

## 模型与检测链

| 模型 | 来源 | gie | uid |
|---|---|---|---|
| A | `deploy/models/helmet/1107-update/best.pt`（生产基线） | `helmet_a` | 3 |
| B | `...yolo26s_helm_finetune_B_lr3e5_20261223_0842/weights/best.pt` | `helmet_b` | 4 |
| C | `...yolo26s_helm_finetune_C_lr3e5_20261223_0900/weights/best.pt` | `helmet_c` | 5 |
| D | `...yolo26s_helm_finetune_D_lr3e5_20261223_1754/weights/best.pt`（新模型） | `helmet_d` | 6 |

- 链路：生产 `PipelineBuilder`，`RTSP(drop_frame_interval=2) → mux 1920×1080 → person(uid=1) → helmet_a(uid=3) → helmet_b(uid=4) → helmet_c(uid=5) → helmet_d(uid=6)`（四个 helmet 均 `attach: person` 二级 ROI）。
- 四模型在同一帧、同一 person 裁剪上推理；判定复用 `SafetyProbe._match_violation`（head>=0.5；helmet>=0.5 覆盖 head>=50% 合规抑制）与生产同参数 `_RuleState`；每路规则参数按生产配置复制（默认 8 帧/60s；2485 5s；2635/1898 person_conf=0.7；3254 18:00-06:00 时段 person_conf=0.7）。
- 四模型使用 FP16 TensorRT 引擎；A 复用生产 1107 引擎，B/C/D 由生产 `tools/model_build.py` 导出 ONNX 并 trtexec FP16 构建（D 构建日志 `logs/2026-12-24/helmet-ad-bypass/build.log`）。
- 旁路无 Webhook/VLM/预览；未启用 helmet gate；未修改生产。
- 说明：在加入 B/C 前曾短暂运行过 A/D 单对比约 2 小时 20 分，因需求改为三种对比而停止并保留在 `temp2/helmet_ad_bypass_partial_run1/`，不在本报告结果内；本报告为完整重新浸泡 4 小时的三对比结果。

## 验证

- 合成 bare-head 视频端到端冒烟：A/B/C/D 四模型框均出现（uid 3/4/5/6）；A/C/D 报警、B 不报警，输出 `A-B` 差异图，snapshot delta 0；存证 `logs/2026-12-24/helmet-ad-bypass/smoke_ABCD_A-B.jpg`。
- 4 小时浸泡 Exit 0；41 张图 0 失败；日志无 ERROR/Traceback；CPU/GPU2 隔离运行；生产 A/B 状态保持 running（结束时 A 33/41、B 36/42 在线）。
- 证据快照帧差分布：0 帧 15、-1 帧 4、-2 帧 5、-3 帧 13、-4 帧 4；四模型判定本身基于同一帧，快照滞后由捕获支路引起，CSV 已记录 `snapshot_delta_frames`。

## 限制

- 6 路无帧（720,1168,1731,1894,1912,3038）未纳入实时对比；差异集中在 7 路，其余有帧路无触发告警，不能外推长期差异率。
- 状态机冷却相位不同会产生连续差异事件；`diff_alarms.csv` 的 `event_type`/四模型报警列可区分。
- 旁路额外建立 58 路 RTSP 第二连接；长时间运行需关注相机服务端连接资源。
- 新模型 D 与 A 的差异仅代表本 4 小时、本 58 路与生产参数下的报警输出差异，不直接等同于准确率/误报率优劣。

## 证据路径

- 输出：`temp2/helmet_abcd_bypass_run1/{diff_alarms.csv,all_alarms.csv,alarm_images/,summary.json,per_camera_stats.csv,run_meta.json,README.md}`
- 归档：`logs/2026-12-24/helmet-abcd-bypass/`
