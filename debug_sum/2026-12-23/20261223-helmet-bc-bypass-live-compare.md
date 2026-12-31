# 20261223 helmet A/B/C no_helmet 旁路 1 小时浸泡测试

记录于 2026-12-23（HKT）。旁路容器只读检测，未修改生产配置、模型、容器或平台记录。

## 目标与结论

- 目标：上次统计的 58 路 cam（2026-11-20～12-23 平台 no_helmet 有记录）；输出 **A 与 B 或 A 与 C 报警不一致**的警告。
- 模型 A = 生产 1107-update 基线；B = B lr3e5_0842；C = C lr3e5_0900；三模型在同一帧同一 person 裁剪上运行生产链判定。
- 1 小时浸泡完成：2026-12-23 13:51:40～14:51:43 HKT，共 3602.6s；容器 `helmet-bc-bypass` Exit 0；无 ERROR/Traceback。
- 58 路中 53 路有帧，5 路无帧（`720,1168,1731,1894,1912`）；累计 1,375,083 帧。
- 产生差异告警 **5 条**（A-B 4、A-C 2；其中 1 条 `A-B+A-C`），涉及 cam **1814**（3 条）和 **3283**（2 条）；5 张标注图全部保存成功。
- 其余 51 路有帧 cam 无模型告警/差异告警；无差异的模型命中：2628 A 4 帧 / C 2 帧、3038 A 1 帧、3254 A 2 帧，均未达到连续 8 帧。

## 检测链与模型

| 模型 | 来源 | sha256 | gie | uid |
|---|---|---|---|---|
| A | `deploy/models/helmet/1107-update/best.pt`（生产现役） | 生产现役权重 | `helmet_a` | 3 |
| B | `/home/pzq/projects/helmet/runs/detect/yolo26s_helm_finetune_B_lr3e5_20261223_0842/weights/best.pt` | `34baf414c726...` | `helmet_b` | 4 |
| C | `/home/pzq/projects/helmet/runs/detect/yolo26s_helm_finetune_C_lr3e5_20261223_0900/weights/best.pt` | `e490f138837b...` | `helmet_c` | 5 |

- 复用生产 `PipelineBuilder`：`nvurisrcbin(drop_frame_interval=2) → nvstreammux(1920×1080) → person(uid=1) → helmet_a(uid=3) → helmet_b(uid=4) → helmet_c(uid=5)`（均 `attach: person` 二级 ROI）。
- 三模型在同一 batch 同一帧读取 frame metadata，在同一 person 裁图上推理；判定复用 `SafetyProbe._match_violation`（head>=threshold、helmet>=0.5 覆盖 >=50% 合规抑制）和同参数 `_RuleState`（逐路复制生产规则：默认 8 帧/60s，2485 5s；2635/1898 person_conf=0.7）。
- A 复用生产 TensorRT FP16 引擎副本；B/C 用生产 `tools/model_build.py` 导出 ONNX 并 trtexec FP16 构建（max batch 64）。旁路无 Webhook/VLM/预览；未启用 helmet gate（既有回归证明对结果无影响）。

## 1 小时统计

| 项目 | A | B | C |
|---|---:|---:|---:|
| 检测框总数 | 9,624 | 15,397 | 13,494 |
| 违规 hit 帧（含未达确认） | 308 | 210 | 302 |
| 触发告警次数（按 cam 计） | 2 | 2 | 2 |

- 总帧数 1,375,083；有帧摄像头 53/58；无帧 5 路。
- 差异事件：`diff_total=5`；`A-B` 4 条、`A-C` 2 条（1 条事件同时命中两组，故合计 6 pair > 5 事件）。
- 告警/差异仅集中在 1814 与 3283；两路本身为历史已知 no_helmet 误报/难例摄像头。

### 差异事件明细

| 时间 HKT | cam | event_type | A 报警 / conf | B 报警 / conf | C 报警 / conf | 关键 head 置信度 A/B/C | 快照帧差 |
|---|---|---|---|---|---:|---:|
| 14:09:14 | 1814 | A-B+A-C | 1 / 0.8608 | 0 / - | 0 / - | 0.861 / 0.491 / 0.835 | -2 |
| 14:09:14 | 1814 | A-C | 0 / - | 0 / - | 1 / 0.8926 | 0.885 / 0.612 / 0.893 | -3 |
| 14:09:15 | 1814 | A-B | 0 / - | 1 / 0.582 | 0 / - | 0.927 / 0.582 / 0.890 | 0 |
| 14:09:18 | 3283 | A-B | 1 / 0.8853 | 0 / - | 1 / 0.8711 | 0.885 / 0.447 / 0.871 | 0 |
| 14:09:20 | 3283 | A-B | 0 / - | 1 / 0.543 | 0 / - | 0.906 / 0.543 / 0.852 | 0 |

说明：报警状态包含各模型独立状态机（连续 8 帧 + 60s 冷却），同一秒内多个模型依次触发时，后触发模型会因前者进入冷却而出现差异；例如 1814 的 14:09:14～15 连续 3 条差异事件是 A/C/B 冷却相位不同造成的真实输出不一致。

## 验证

- 合成 bare-head 视频端到端：A 报警 0.9482、B 不报警头 0.27/helmet 0.298、C 报警 0.9507，输出 `A-B` 差异图，`snapshot_delta_frames=0`；证据 `logs/2026-12-23/helmet-bc-bypass/smoke_A-B.jpg`。
- 1 小时浸泡容器 Exit 0；5 张差异图均保存成功（`images_failed=0`、`pending_images=0`）；日志无 ERROR/Traceback。
- 生产容器全程未被修改：A/B 状态均 running（结束时 35/38、30/38 在线）；GPU2 隔离运行。
- 结果文件：`temp2/helmet_bc_bypass/diff_alarms.csv`、`all_alarms.csv`、`alarm_images/`、`summary.json`、`per_camera_stats.csv`、`run_meta.json`。

## 限制与风险

- 5 路无帧（720,1168,1731,1894,1912）未纳入实时对比（旁路第二 RTSP 客户端被拒/无流）。
- 样本仅 1 小时、5 条差异均来自 1814/3283，不能外推长期差异率；其余 51 路无差异不代表模型永远一致。
- 差异按“某帧是否存在模型触发告警”比较（含状态机冷却相位）；同帧多模型都报警不写入 diff，只进 all_alarms。
- 1814 两条证据图快照帧比判定帧早 2/3 帧（低帧率下捕获支路滞后），三模型判定本身基于同一帧；CSV `snapshot_delta_frames` 已记录。生产取证也存在同类帧滞后。
- 旁路额外建立 58 路 RTSP 第二连接，部分相机拒绝，长时间运行需关注相机服务端连接资源。
