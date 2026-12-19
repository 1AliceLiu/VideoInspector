# 20261214 cam2635 no_vest 吊臂误报排查

## 症状
- 2026-12-08 14:00:20、14:00:34、14:12:17、14:22:28（本地时间）cam 2635 连续产生 `no_vest` 报警，画面中的吊机吊臂被框成 person。
- 用户提到的 cam 2653 在当前/历史配置和日志中均不存在；以上四个时间点在日志里精确对应 **cam 2635**（`AI Camera2635`，节点 A，RTSP `rtsp://118.140.234.166:8554/dahua1003140`），按 2635 分析。

## 运行版本
- 节点 A 容器：`safety-detector:a-20261125`
- 配置基线：`deploy/runtime-a/config-history/20261208-060027-rev0.yaml`（报警前 7 秒的备份，与报警时配置一致）
- person 模型：`models/person/yolo26n.pt`
- no_vest 分类模型：`models/vest/yolo26scls_ppeVest_20261126/...deploy.pt`
- VLM：Qwen2.5-VL-7B，`vlm.enabled=true`，`vlm.shadow=true`

## 当时的阈值
- `model.person_conf_threshold = 0.6`（全局 person 检测门槛）
- `rules.no_vest.attribute_threshold = 0.8`（写入 vest 分类器的 classifier-threshold）
- `rules.no_vest.min_detection_count = 15`
- `rules.no_vest.cooldown_seconds = 300`
- 2635 的 no_vest 规则未配置 zones，整帧参与判定。

## 报警日志（UTC，对应本地 +8）
| 本地时间 | 日志时间 | person conf | VLM verdict | 推送 event_id |
|---|---|---|---|---|
| 14:00:20 | 06:00:20.335 | 0.61 | no | evt_0da27992c5ad4d368540f65fac7aca00 |
| 14:00:34 | 06:00:34.139 | 0.62 | no | evt_5c2c9a7000b747c8a11a4775bf042127 |
| 14:07:02 | 06:07:02.920 | 0.61 | no | evt_ceb45318636d4dd78e6ac3fb0841651f |
| 14:12:17 | 06:12:17.990 | 0.62 | no | evt_33044c7e7c7b4f3199af77adcedf8223 |
| 14:17:19 | 06:17:19.124 | 0.63 | no | evt_9373ec8613124dcd96458b2ea40400e6 |
| 14:22:28 | 06:22:28.362 | 0.63 | no | evt_c6f97070f0d74c3898b6d09bf3289b41 |

## 根因链
1. person 检测器（yolo26n）把吊臂以 **0.61~0.63** 的置信度判成 person，刚好高于全局门槛 **0.6**（0.61 只高出 0.01）。
2. 2635 的 no_vest 没有区域限制，整帧都参与；静态吊臂连续存在，15 帧确认很容易累计通过，`min_detection_count=15` 无法过滤静态误检。
3. vest 分类器按该 person 框裁躯干图，分类为 `no_vest`（分类器门槛 0.8），生成违规属性并触发报警。日志里的 0.61 是 person 置信度，不是反光衣分类置信度。
4. VLM 二级复核 6 次均返回 `verdict=no`（未确认违规），但 `vlm.shadow=true` 是观察模式：不拦截、payload 也不带 verdict，因此 6 条仍全部推送成功。
5. 14:00:34 那条是特殊重复：14:00:26 的 API 配置变更触发了节点 A 整条管线重载（14:00:29 新进程启动），no_vest 冷却状态被重置，14 秒后对同一吊臂再次报警；此后约每 5 分钟按 300s 冷却 + 15 帧重新触发一次。

## 结论
- 直接原因是 person 模型对吊臂的低置信误检（0.61 仅比 0.6 高 0.01）叠加 no_vest 无区域限制。
- 报警被放大的原因是 VLM 二次复核处于 shadow 观察模式，复核结论 `no` 没有生效。
- 没有本地证据图：webhook 的 `frame_base64` 只发给报警平台，`vlm.audit=false`，本机未落盘；如需逐像素确认吊臂 bbox，需从报警平台按 event_id 取图。

## 建议（未执行，需评估）
1. 最定向：给 2635 的 no_vest 配置区域，排除吊臂所在画面区域（需取一帧标定）。
2. 最快速：将 `person_conf_threshold` 从 0.6 提高到 0.65~0.7；但这是全局参数，需回归其他 60 路的 person 召回。
3. 复核生效：将 `vlm.shadow` 改为 false（会影响 no_helmet/no_vest 全部告警），或仅对 no_vest 增加更安全的门控；需先评估 VLM 误杀。
4. 结构性：给 person 框增加长宽比/面积合理性过滤，或升级 person 模型；当前没有该过滤。
5. 2635 当前仍 enabled 但离线；流恢复后上述静态误报会继续，建议先处理阈值/区域再恢复。

## 未验证项
- 未拿到报警平台原始证据图，吊臂 bbox 的视觉确认未在本机完成。
- VLM 两次子问句的逐项回答（person/wearing）未落日志，只能确认最终 verdict=no。

## 修复（2026-12-14）

- 新增相机级 `person_conf_threshold`，仅 2635 设为 0.7；其他相机继续用全局 0.6。
- 代码改动与回退：`logs/2026-12-14/CHG-20261214-percam-person-threshold/`。
- 已重建 A/B/API 镜像并重启；A 启动日志确认 `person_conf_threshold 相机级覆盖: {'2635': 0.7}`。
- 回归：新镜像内用实际 config.a 喂入 2635 的 0.61/0.62/0.63 person 元数据，全部被过滤；0.70 正常通过；在线相机 500 的 0.61 仍通过（全局 0.6）。
- 限制：2635 仍离线且无本地历史证据帧，未用真实历史图像/流回归；待流恢复后在线复核。
