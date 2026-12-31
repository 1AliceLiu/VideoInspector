# 2026-12-24 cam1876 标注服务请求/输出检查

检查时间：2026-12-24 17:17 HKT。只读检查。

- 服务形态：`temp2/1876` 不是 Docker 容器，而是宿主机 systemd 服务 `helmet-review-1876.service`（PID 1210427，自 2026-11-16 12:06 CST 运行），监听 `127.0.0.1:18760`；另有 `helmet-review-proxy.service` 监听 `0.0.0.0:8088` 转发到 18760，以及 `helmet-review-tunnel`（cloudflared）容器。
- 是否收到请求：**有历史请求，但无近期请求**。`temp2/1876/logs/v1_requests.jsonl` 共 515 条，时间范围 2026-11-09 17:26:24 ～ 2026-11-20 10:13:01；最后一条为 HTTP 200 `single_unclipped_person_assumed_alarm`。日志/缓存/结果文件最后更新均为 2026-11-20 10:13:01，此后无新请求。`/health` 当前 ready、`busy=false`、`processed_images=352`；journal 中 2026-12-24 仅见我们本次的 `GET /health`（及 `/ready`、`/` 404）。
- 容器输出：服务本身无专属容器，输出走 journald（`journalctl -u helmet-review-1876`），自 11-20 起无业务输出；代理服务 journal 无记录。`helmet-review-tunnel` 容器有 cloudflared 运行日志（连接/ DNS 超时告警，如 12-24 04:06、07:50 UTC），不含 HTTP 请求日志，无法据此判断入站请求。
- 结论：服务进程和端口正常，但自 2026-11-20 10:13 起未再收到标注请求；可能是上游未再调用/未再产生 1876 告警，而非进程退出。
