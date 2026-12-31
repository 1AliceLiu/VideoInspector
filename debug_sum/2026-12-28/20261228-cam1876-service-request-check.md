# 2026-12-28 cam1876 标注服务请求检查

检查时间：2026-12-28 08:27 HKT。只读检查。

- 进程/端口：`helmet-review-1876.service` active（PID 1950，2026-12-25 05:07 CST 起运行），监听 `127.0.0.1:18760`；`helmet-review-proxy.service`（PID 1953，`:8088`）在监听。`/health` ready、`busy=false`、`processed_images=6`。
- 新请求：**有，共 6 条**，全部 HTTP 200 / code=ok：
  - 2026-12-25 09:11:02 no_detection（1599.8ms）
  - 2026-12-25 10:00:36 single_unclipped_person_assumed_alarm（149.3ms）
  - 2026-12-26 10:26:26 / 10:27:31 / 10:27:54 / 16:21:05 single_unclipped_person_assumed_alarm（75.8~86.7ms）
- 日志 `temp2/1876/logs/v1_requests.jsonl` 共 521 条，最新 2026-12-26 16:21:05；journal 中对应 6 次 `POST /v1/annotate HTTP/1.1 200`；12-27～12-28 08:27 无新标注请求（仅本次 `/health` 检查）。
- 代理 journal 在 12-26 16:33:25 有一条客户端 `ConnectionResetError` 异常栈（非 12-26 四次请求时间点）。
- 结论：服务进程和端口正常，12-25～12-26 收到 6 次标注请求并成功处理；12-26 16:21 后暂无新请求。
