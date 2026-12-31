# 2026-12-30 16:31 HKT 2898 等 cam 推送 alarm-review 核查

只读核查，未修改配置、服务或平台数据。

## 结论

1. **alarm-review 侧没有漏收 20 路项目告警**：平台 10:52 改绑以来项目 20 路共 136 条告警，alarm-review SQLite（`/var/lib/alarm-review/ats_alarms.db`）全部匹配（缺 0）。其中 2898 共 10 条，包含 16:26 的 3 条（79983/79984/79985），均有图。
2. **平台侧确有 11 条 `dispatchStatus=FAILED`、1 条 `PENDING`**：均为“平台调 alarm-review 读超时”，包含 2898 的 79968（no_helmet）、79969（no_life_jacket）。但这些告警实际均已落到 alarm-review；平台状态是超时误标/回写滞后，未造成漏收。
   - FAILED：79887(2869), 79889(2867), 79903(2867), 79904(3254), 79912(2867), 79915(2896), 79923(3038), 79935(3038), 79966(2895), 79968(2898), 79969(2898)。
   - PENDING：79972(2866)。
   - 局部缺证：79915 无本地图；79972 无 source 和图（其余 134 条正常）。
3. **根因（平台→alarm-review 超时）**：`temp/ATS/alarm_review/server.py` 的 callback 处理在返回 200 前同步调用平台 `/list` 补 source（最多 2 轮×3 页×8s）和 `/evidence` 拉图（10s），平台端等待超时约 10s。例：79968 平台 create 16:19:06，两次 dispatch 16:19:15/16:19:28 超时，alarm-review 16:19:31 才完成落库。
4. **当前更严重的问题：告警平台 192.168.1.24:6034 自约 16:28 起不可达**：
   - 16:31:45 本机 ping 192.168.1.24 通，但 TCP 80/6034 连接超时；detector-a/b 容器访问 6034 也失败。
   - detector 日志自 16:29 起持续 webhook 超时（3351/2676/2628/1814/1456 等，见 `deploy/logs/server-a.log`、`server-b.log`）。
   - 期间尚未出现 2898 新告警；若此时 2898 产生告警，会在 detector→平台这一跳失败，不会到达 alarm-review。
   - alarm-review 服务本身正常：`/healthz` HTTP 200，最新事件 16:30:46；确认上报仍可直发 ATS 下游。

## 关键证据

- alarm-review 数据：`/var/lib/alarm-review/ats_alarms.db`（137 行，含 10:52 前遗留 1 条 79692）。
- 事件日志：`logs/2026-12-30/alarm-review-events.jsonl`（16:26:43 最后一条 2898 入库）。
- 平台列表快照（16:30 前通过 `/protal/ai-alarm/list` 查询）：项目 20 路 10:52 后 136 条，SUCCESS 124 / FAILED 11 / PENDING 1，全部能在本地库找到。
- 平台绑定：registry #21 `ATS_ALARM_REVIEW` 启用，20 路 `registryId=21`、`pushEnabled=True`。

## 建议

- 优先恢复/重启 192.168.1.24 告警平台 HTTP 服务并验证 6034 可连；恢复后检查 detector webhook 超时的告警是否由平台侧补收（webhook 当前不重试）。
- 平台恢复后，如需消除 `dispatchStatus=FAILED`，可在平台对超时告警重试；alarm-review 按 alarmId 幂等，不会重复入库。
- 若需长期消除回调超时，应把 alarm-review callback 改为先快速落库/返回 200，再异步补 source/证据图（需变更授权）。
