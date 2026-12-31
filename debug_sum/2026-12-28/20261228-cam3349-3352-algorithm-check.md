# 2026-12-28 cam 3349/3350/3351/3352 告警算法检查

检查时间：2026-12-28 11:08～11:24 HKT。只读检查，未修改配置。

## 结论

- 4 路均已加入 VideoInspector 配置并启用（A 节点 3350/3351/3352，B 节点 3349），每路加载 **intrusion、no_helmet、no_vest、smoking** 4 条规则。
- **明火（fire）没有实际运行**：平台页面显示 `fire enabled=1`，但 VideoInspector 算法目录不含 `fire`，config/runtime 均无 fire 规则；另有的 `fire_smoke_detection_realtime` 容器 `streams.yaml` 也未包含这 4 路流（无 491033~491036），因此 4 路均无明火检测。
- **只有 3351 在线并产出告警**：RTSP 491035 DESCRIBE 返回 200，runtime online、fps≈7.4；11:19:15、11:19:53 各产生 1 条 intrusion 告警（平台 id 78183、78184，dispatchStatus=SUCCESS）。
- **3349/3350/3352 未收到帧**：三路已加载规则但 runtime `online=false`、frames=0；RTSP DESCRIBE 491033/491034/491036 均 5s 超时，疑似 ZLMediaKit 未推流/流未上线，需检查摄像头/网关推流。

## 证据

| cam | 节点 | 配置/规则 | RTSP 探测 | runtime（11:22） | 平台告警 |
| --- | --- | --- | --- | --- | --- |
| 3349 | B | enabled=true；intrusion/no_helmet/no_vest/smoking | 491033 DESCRIBE timeout 5s | offline，frames=0 | 0 |
| 3350 | A | enabled=true；同上 4 条 | 491034 DESCRIBE timeout 5s | offline，frames=0 | 0 |
| 3351 | A | enabled=true；同上 4 条 | 491035 DESCRIBE 200 OK（0.01s） | online，fps≈7.4，frames 持续增长 | intrusion×2（11:19:15、11:19:53，SUCCESS） |
| 3352 | A | enabled=true；同上 4 条 | 491036 DESCRIBE timeout 5s | offline，frames=0 | 0 |

- 配置：`deploy/config.a.yaml` rev87（3350/3351/3352）、`deploy/config.b.yaml` rev79（3349）；启动日志均打印 4 条 `active_rules`，无 fire rule。
- 平台配置：`GET /protal/ai-alarm/config/algorithm/cameras?keyword=<cam>` 4 路均 pushEnabled=true；fire enabled=1 但 engine：3350=VI、3349/3351/3352=None；intrusion/no_helmet/no_vest/smoking 均 enabled=1 engine=VI。
- 平台告警：`GET /protal/ai-alarm/list?cameraKeyword=3351` total=2（均 intrusion SUCCESS）；其余 3 路 total=0。
- 明火容器：`fire_smoke_detection_realtime` 运行中，但 `/home/lsb/fire_smoke_detection/scripts/config/streams.yaml` grep `491033|491034|491035|491036` 无匹配，`camera_map` 无 3349~3352。

## 建议

- 3349/3350/3352：先让现场/网关确认 `rtsp://123.136.1.10:8554/dahua/491033`、`491034`、`491036` 已推流并可拉流。
- 明火：平台“fire”绑定未落到任何检测引擎；需确认明火服务（fire_smoke_detection_realtime）是否应接入这 4 路，或在平台/VI 侧补齐 fire 算法后再验证。
