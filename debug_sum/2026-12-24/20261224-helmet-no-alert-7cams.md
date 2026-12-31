# 2026-12-24 7 路 cam 安全帽未触发告警核查（2662/2664/2720/3019/2721/2686/2772）

只读核查，未修改生产配置、模型或平台数据。时间：2026-12-24 09:00～09:12 HKT。

## 结论

1. **2720、2686、2772 未启用**：当前配置 `enabled: false`，不进检测管线（runtime status 无这三路），因此不可能产生告警。
2. **2662、2664、3019、2721 已启用且在线，但启用时间很短**：2026-12-23 16:58～17:14 HKT 才通过配置 revision 打开（A rev82/83、B rev75/76）；截至 09:10 HKT 约 16 小时，期间本地无任何告警日志。
3. **已启用的 4 路当前没有满足触发条件的违规帧**：安全帽规则要求 `person>=0.6`、`head>=0.5` 且连续 8 帧命中（冷却 60s）。旁路同参数检测（2026-12-24 08:43 起）与前三轮浸泡显示：2664 有检出框但 3 小时仅 7 个违规命中帧（未连续 8 帧）；2720 有约 970 个检测框但 0 个违规命中（均为合规/被覆盖）；2721、3019 近 25 分钟 0 个 helmet 框、0 命中。
4. **历史平台告警曾因未登记未下发**：2664/2720/3019/2721/2686 的 11 条历史 `no_helmet` 记录 `dispatchStatus=UNREGISTERED`、`dispatchAttempts=0`。平台当前已显示这 5 路 `registeredNow=true`（registry 17 `TC_SSSS_C8`，7 路绑定、`pushEnabled=true`），但历史记录仍在 `diagnose/unregistered` 列表，需要平台侧“补推”才会下发；不影响后续新告警。

## 关键证据

- 配置：`deploy/config.a.yaml`（rev83）2662/2664 enabled=true，2720=false；`deploy/config.b.yaml`（rev76）3019/2721 enabled=true，2686/2772=false。启用变更时间见 `deploy/runtime-{a,b}/config-history/` 对应 rev 文件。
- 运行状态（09:10 HKT）：A 2662 online fps 4.3、2664 online fps 14.0，`last_alert_at=null`；B 2721 online fps 11.8、3019 online=false（last_frame_age=41s），`last_alert_at=null`。
- 旁路统计（`temp2/helmet_ad_bypass_run1/per_camera_stats.csv`，08:43～09:10）：2664 frames 11172/persons 1458/A boxes 65/hits 0；2720 frames 5084/persons 5353/boxes 970/hits 0；2721 frames 17357/persons 840/boxes 0；3019 frames 12962/persons 771/boxes 0（当前 offline）。
- 3 小时 A/B/C 浸泡（`temp2/helmet_bc_bypass_run3/per_camera_stats.csv`）：2664 a_hit_frames=7、a_alarms=0；2720/2721/3019/2686 均 0 命中 0 告警。
- 平台：`GET /protal/ai-alarm/config/algorithm/cameras` 7 路均 `no_helmet enabled=1, engine=VI, registryId=17, pushEnabled=true`；`GET /protal/ai-alarm/config/diagnose/unregistered` 仍列 2664(4)/3019(3)/2686(2)/2720(1)/2721(1) 条旧告警且 `registeredNow=true`。
- 平台 2026-11-20～12-23 no_helmet 记录：2664=4、2720=1、3019=3、2721=1、2686=2，全部 UNREGISTERED；2662=0、2772=0。

## 后续动作

- 如需覆盖 2720/2686/2772：在获授权后启用三路（配置/平台同步）并确认上线状态。
- 关注 3019 出流稳定性（核查时刚掉线 41s）。
- 如需补发历史 UNREGISTERED 告警：平台侧执行补推（生产写操作，需授权）。
- 2662/2772 不在既有 58 路旁路验证样本中，尚缺逐帧模型命中证据；若现场确认有未戴帽人员，需另做该路抽样核验。

## 限制

- 旁路 58 路来自 11-20～12-23 有 no_helmet 平台记录的摄像头，不含 2662/2772。
- 仅核查了 25 分钟旁路与消息级日志，未做人工看图核验；不能排除长时段偶发违规或模型漏检。

## 13:38 HKT 复查（警报是否存在 / 是否新增）

只读查询，未修改配置或平台数据。07 路现均已启用且在线（A rev84/B rev78，`no_helmet enabled=1, registryId=17, pushEnabled=true`），runtime `last_alert_at` 均为 `null`。

| cam | 平台告警总数（全历史） | 最新事件 | 下发状态 | 09:10 后新增 |
| --- | --- | --- | --- | --- |
| 2662 | 1 | 2026-12-24 09:28:24（09:28 人工测试告警 id 77457） | SUCCESS | 仅该测试告警 |
| 2664 | 4 | 2026-12-18 15:52:02（id 73717） | 4/4 SUCCESS（10:01 补推） | 无 |
| 2720 | 1 | 2026-12-16 10:31:29（id 71449） | UNREGISTERED | 无 |
| 3019 | 3 | 2026-12-12 16:02:38（id 69692） | 3/3 SUCCESS（10:01 补推） | 无 |
| 2721 | 1 | 2026-12-16 15:41:46（id 71810） | SUCCESS（10:01 补推） | 无 |
| 2686 | 2 | 2026-12-17 17:01:14（id 72674） | 2/2 UNREGISTERED | 无 |
| 2772 | 0 | — | — | 无 |

- **无新真实检测告警产生**：平台 7 路 `no_helmet` 最新事件仍是 2662 的 09:28 人工测试告警；本地 A/B 日志 12-24 全天无这 7 路的告警推送记录。
- 历史补推（10:01，CHG-20261224-repush-alerts-4cams）只更新了 2664/3019/2721 的 `dispatchStatus`，未新增告警记录；2720/2686 的 3 条历史仍 UNREGISTERED（按用户决定未补推）。
- 旁路浸泡 08:43～13:38：2664/2686/2720/2721/3019 四模型均 0 违规命中、0 告警（`helmet_ad_bypass_partial_run1` + `helmet_abcd_bypass_run1`）；2662/2772 不在旁路样本内。
- 平台配置复查：`GET /protal/ai-alarm/config/algorithm/cameras?keyword=<cam>` 7 路均 `no_helmet enabled=1, engine=VI, params min_detection_count=8/attribute_threshold=0.5/cooldown_seconds=60, pushEnabled=true, registryId=17`。

### 13:48 HKT 更正：2720/2686 已补推

- 按用户 13:47 指示，2720 id 71449、2686 id 72674/70104 共 3 条已通过平台 `POST /retry/{id}` 补推成功（dispatchStatus=SUCCESS, attempts=1, lastAt 13:48:10~12）；7 路 12 条历史记录现全部 SUCCESS，2772 无记录。变更记录：`logs/2026-12-24/CHG-20261224-repush-alerts-2720-2686/`。

### 13:53 HKT 重复补推记录

- 按用户 13:48 要求重复补推，平台 `/retry/{id}` 对 SUCCESS 记录返回 HTTP 500 拒绝；改用 `POST /protal/ai-alarm/webhook` 重提 12 条原始 payload（原时间戳/证据图/新 event_id），生成新记录 id 77649、77651~77661，全部 SUCCESS（77660 attempts=2）。
- 7 路现共 24 条记录（12 原记录 + 12 重复下发新记录），全部 SUCCESS；2772 仍无记录。变更记录：`logs/2026-12-24/CHG-20261224-repush-alerts-7cams-repeat/`。
