# 20261214 cam2887 no_helmet 误报（画面明显戴安全帽）排查

## 症状

- 2026-12-14 09:32:16（北京时间，UTC+8）cam 2887 产生 `no_helmet` 报警并推送平台。
- 平台证据图（20261214/2887/643bcf4f97594a5abee2ad49d5da2048.jpg）显示：工人戴黄色硬安全帽，正低头/侧身走向镜头。
- 平台记录 id=69928，已标记 `isFalseAlarm=1`；本地 event_id=`evt_aaacae87549d4cf9a681d8efcd1a4289`。
- 该路 2026-12-14 08:30~09:40 仅此 1 条报警。

## 运行版本与配置

- 节点：A，容器 `safety-detector-a`，镜像 `safety-detector:a-20261125`（本次 09:25 重建），进程 09:26:11 启动。
- 报警前最近配置快照：`deploy/runtime-a/config-history/20261211-083714-rev5.yaml`（09:36 起的 rev6 为事后变更）。
- 相机：`2887`，`rtsp://123.136.1.10:8554/dahua/14197`，`enabled=true`，仅 `no_helmet`，无区域限制。
- helmet 模型：`models/helmet/1107-update/best.pt`，960×960，类别 `head`（违规）/`helmet`（合规）。
- 规则：`no_helmet`，`min_detection_count=8`，`cooldown_seconds=60`，`attribute_threshold=0.5`。
- person：`person_conf_threshold=0.6`。
- VLM：`enabled=true`、`shadow=true`，`no_helmet` 在复核规则内。

## 报警日志（UTC）

来源：`deploy/logs/server-a.2026-12-14_00-09-38_860883.log.gz` 第 8389~8393 行。

```text
2026-12-14T01:32:16.389771+0000 alert camera=Camera 2887 rule=no_helmet class=person conf=0.90
2026-12-14T01:32:16.390637+0000 evidence camera=2887 rule=no_helmet decision_fn=4533 snapshot_fn=4532 delta_fn=1 delta_ms=80.0
2026-12-14T01:32:16.829705+0000 vlm-review camera=Camera 2887 rule=no_helmet verdict=no frames=1 persons=1
2026-12-14T01:32:17.339304+0000 Webhook 推送成功 event_id=evt_aaacae87549d4cf9a681d8efcd1a4289
```

平台 `detectionsJson`：

```json
{"bbox": [1240, 598, 1504, 1074], "class": "person", "confidence": 0.904,
 "attributes": [{"class": "no_helmet", "confidence": 0.683}]}
```

- 0.904 是 person 置信度；0.683 是 `head` 违规属性的置信度，不是 helmet 分类置信度。
- 证据帧与判定帧只差 1 帧 / 80 ms，不是“证据图拿错帧”。

## 复现与关键证据

用生产同一份 `1107-update/best.pt`，对平台证据帧按生产口径（整帧 1920×1080 letterbox 到 960）推理：

```text
1107-update:
  head    0.6531  [1300.7, 593.8, 1418.4, 721.0]
  helmet  0.1769  [1300.7, 593.8, 1418.4, 721.0]

0804（回滚版，原生 640 输入，同一帧）:
  helmet  0.8877  [1301.1, 591.2, 1427.7, 722.5]
```

- 生成引擎 `pgie_config.txt` 的 `pre-cluster-threshold=0.25`；离线复现的 0.177 低于该门槛，生产不会保留这个 helmet 框。即使生产帧略高而被保留，也低于下面的合规覆盖门槛 0.5。
- 合规覆盖要求 `helmet >= 0.5` 且覆盖 head 框面积 >= 50%（`server/pipeline/probe.py` 的 `_COMPLIANT_OVERRIDE_CONF` / `_COMPLIANT_COVER`），0.177（或 0）不可能触发覆盖。
- 同一模型把人物区域放大后再推理，helmet 分数恢复：

```text
person 裁剪 pad=0.2 → helmet 0.620
person 裁剪 pad=0.5 → helmet 0.873
```

说明 1107 对“整帧 960 下头部仅约 60px + 低头/俯视角度”的本类判别退化；0804 在同一整帧上仍是 helmet 0.888。这是模型/尺度敏感问题，不是“画面里没有戴帽”。

VLM 复核复现（宿主 vLLM，同一证据帧、同一 v3 部件问句）：

```text
person=yes, wearing=yes, violated=False
```

与生产日志 `verdict=no` 一致——VLM 已正确判断“戴了安全帽”。

## 状态机口径（是否按目标连续投票）

**不是。** 这条报警来自“摄像头 × 规则”级计数，不是按目标追踪/投票：

- `server/alert/manager.py` 的 `_RuleState`：本帧只要存在带 `no_helmet` 属性的对象就 `+1`，没有就 `-1`，达到 `min_detection_count=8` 触发，随后 60s 冷却。
- 计数不区分目标身份，也不要求 8 次命中来自同一个人；A 命中 4 帧、B 命中 4 帧可以拼成一次报警。
- `server/metadata.py` 的 `ObjectMeta` 没有 `track_id`，管线也没有插入 `nvtracker`；`proposals/alarm-per-track/README.md` 明确说明当前实现不是按目标确认，且该方案尚未改运行代码。
- VLM 不是投票：它在触发后才做单帧复核，`shadow=true` 时结论只记录、不参与拦截。

因此本例只知道“触发帧画面里有一名戴帽工人”，并不能由现有代码证明前 8 次命中全部来自他。

## 根因链

1. **小模型把安全帽判成 head**：1107 在同一头部框上 `head=0.653`、`helmet=0.177`；平台记录的 0.683 即 head 违规分。该分高于 `attribute_threshold=0.5`，状态机按 `min_detection_count=8` 累计命中后触发。
2. **helmet 分数低于引擎门槛**：离线复现的 0.177 低于 `pre-cluster-threshold=0.25`，该 helmet 框不会进入关联层；即使生产帧略高而保留，也低于 `_COMPLIANT_OVERRIDE_CONF=0.5`。
3. **1107 对该视角/小目标退化**：同一帧 0804（原生 640）给 helmet 0.888；1107 在人物裁剪放大后也能给 0.62~0.87。整帧 960 下头部约 60px，是该模型的高风险区间。
4. **VLM 已识破但 shadow 不拦截**：`vlm-review verdict=no` 表示 VLM 认为未违规（戴帽），但配置 `vlm.shadow=true` 只观察、不丢弃；告警仍于 01:32:17 推送。若 `shadow=false`，这条会在 `_vlm_review` 的 `verdict != expect` 分支被丢弃。

## 结论

- 不是 person 漏检，也不是报警状态机/证据帧错位；person 置信度 0.904，证据帧仅滞后 80ms。
- 直接原因是 **1107 helmet 模型把明显黄色硬帽判成 `head`（离线复现 helmet 分仅 0.177，低于 0.25 引擎门槛）**，叠加合规覆盖阈值 0.5，无法抑制。
- 1107 是模型回归/视角敏感问题；0804 对同一帧正确检出 helmet 0.888。
- 告警最终被推送的直接放大原因是 **VLM shadow 观察模式**：VLM 已给出 `verdict=no`，但没有拦截。

## 建议（均未执行，需评估）

1. **先评估 VLM 门控**：对 `no_helmet` 将 `vlm.shadow` 改为 false（或增加按规则 shadow/gate）。这条会被 VLM 丢弃；但需用历史告警回归 VLM 误杀率，不能全局盲切。
2. **模型 A/B**：用近期 no_helmet 真假样本回归 1107 与 0804；0804 在本例更优，但 1107 上线是为修复旧模型其他硬帽误报，需按路/场景权衡，不能仅凭单例全局回滚。
3. **结构性修复**：让 helmet 模型跑 person 裁剪或更大输入，提升 960 整帧下 ~60px 头部的有效分辨率；需评估 GPU 开销与延迟。
4. **阈值调整需谨慎**：把 `no_helmet.attribute_threshold` 提到 0.7 可过滤本例 0.683，但会损失真实无帽的低分召回；降低 `_COMPLIANT_OVERRIDE_CONF` 到 0.15 也会引入“低分 helmet 盖掉真实 head”的风险。不建议未回归直接改。
5. **训练侧**：把该帧加入 helmet 评测/训练集，补充低头、俯视、小目标黄色硬帽样本。

## 未验证项与限制

- 本地只有平台证据快照，没有 8 个判定帧的逐帧 head/helmet 原始分数；上述 0.653 是离线 `.pt` 复现（FP32/Ultralytics letterbox），生产为 FP16 engine，数值会有小幅差异，但平台 `no_helmet=0.683` 与 head 分类结论一致。
- VLM 复现用的是带 OSD 红框的证据图，生产用未渲染原始帧；两者都得到 `wearing=yes`，结论一致。
- 未对 2887 历史 683 条 no_helmet 做全量真假回归，也未验证 0804 回滚对其他相机的影响。
- 未修改任何生产配置/模型；本记录仅为排查结论。

## 证据文件

- `temp/2887-diag-20261214/evt_69928.jpg`：平台证据图（1920×1080，红框标签 no_helmet）。
- `temp/2887-diag-20261214/evt_69928_clean.jpg`：擦除 OSD 后的近似原图。
- `temp/2887-diag-20261214/event_log.txt`：报警与 VLM/webhook 日志摘录。
- `temp/2887-diag-20261214/model_probe.txt`：1107/0804/裁剪/VLM 复现输出。
- 平台记录：`http://192.168.1.24:6034/protal/ai-alarm/list`（id=69928）。
