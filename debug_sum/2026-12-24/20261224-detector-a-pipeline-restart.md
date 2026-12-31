# 2026-12-24 detector-a 反复“重启”排查

检查时间：2026-12-24 15:35～15:37 HKT。只读排查，未修改配置、未重启服务。

## 结论

**Docker 容器 `safety-detector-a` 没有重启**（`RestartCount=0`，`StartedAt=2026-12-23 11:45:35 HKT`，已连续运行约 28 小时，`OOMKilled=false`）。

实际发生的是**容器内 pipeline 子进程**被健康看门狗按设计重建：`SourceHealthMonitor` 判定部分 RTSP 源停滞（zombie），累积未覆盖时长 `W=6229s ≥ K=900s`，且距上次重建 `1808s ≥ min_rebuild_interval=1800s`，于 **15:33:59 HKT** 以 `exitcode=2` 触发 `fatal trigger=health reason=stalled-cost`；主进程监督循环随即重建子进程（`pipeline process=safety-pipeline-12 exited code=2, restarting in 24s`），新子进程 **15:34:24 HKT** 启动、runtime `started_at=15:34:26 HKT`。该机制今天已触发 **25 次**（约每 30 分钟一次），detector-b 也在用同一机制重建（最近 15:25 HKT）。

## 证据

| 检查项 | 命令/查询 | 结果 |
| --- | --- | --- |
| 容器状态 | `docker inspect safety-detector-a` | `StartedAt=2026-12-23T03:45:35Z`，`RestartCount=0`，`OOMKilled=false`，`ExitCode=0`，image `safety-detector:a-20261125` |
| 容器内进程 | `docker top safety-detector-a` | supervisor PID 1998120 起于 12-23 11:45:35；pipeline 子进程 PID 3207031 起于 **12-24 15:34:24**（PPID=1998120） |
| 最近触发 | `docker logs safety-detector-a --since 2026-12-24T07:30:00Z` | `15:33:59 HKT`（07:33:59 UTC）`fatal trigger=health reason=stalled-cost process=safety-pipeline-12 ... stalled=[1731,1918,2172,2633,2635,2644,2741,353,1894,1455,2720,2895] never=[1731,1918,2172,1894,2895] zombie=[2633,2635,2644,2741,353,1455,2720] W=6229s K=900s since_rebuild=1808s ... exitcode=2`；下一条 `pipeline process=safety-pipeline-12 exited code=2 (attempt 12), restarting in 24s` |
| 频次 | `docker logs safety-detector-a --since 2026-12-23T16:00:00Z \| grep 'fatal trigger='` | 2026-12-24 00:14～15:33 HKT 共 **25 次**，绝大多数 `since_rebuild≈1800s`（防风暴地板 `min_rebuild_interval=1800` 绑定，所以表现为每约 30 分钟一次） |
| 配置原因 | `deploy/config.a.yaml` `source.health` | `source_stall_seconds=300`、`check_interval=30`、`min_uptime_seconds=120`、`rebuild_cost_seconds=900`、`min_rebuild_interval=1800`、`maintenance_window=16:04 UTC` |
| 当前状态 | `deploy/runtime-a/status.json`（15:36:37） | pipeline running，rev 84，35/41 路 online，`dropped=0`、`p95_ms=176.06` |
| 排除项 | `dmesg -T`、`docker events`、`runtime-a/reload.request` | 无 OOM kill；无容器级事件；`reload.request` 自 09:16 HKT 未再更新，最近重启不是配置重载导致 |

## 根因链

1. detector-a 有 41 路已启用；其中一批 RTSP 源长期无帧（never：1731/1918/2172/1894 等），另有一批源曾出帧后停滞超过 300s（zombie：2633/2635/2644/2741/353/1455/2720 等）。
2. 健康监控每 30s 巡检，按代价模型累积 `W = Σ zombie 停滞秒数`；`zombie` 路数多时很快超过 `K=900`，但 `min_rebuild_interval=1800s` 限制最快每 30 分钟重建一次。
3. 重建以子进程 `exitcode=2` 实现，supervisor 重建子进程；因此从容器外看像“容器重启”，实际容器和 supervisor 一直在运行，代价是每次约 22～27s 的 detector-a 检测空窗（本次 15:33:59 退出 → 15:34:26 启动）。

## 处理与建议

- 本次仅排查，未改生产配置；当前 15:34:26 重建后 pipeline 已恢复，35/41 路在线。
- 若要减少重建：先排查并清理/停用长期无帧的 RTSP 源（1731/1918/2172/1894/353/2644 等），或修复这些源的 RTSP 稳定性；需要调 `health` 参数（如 `min_rebuild_interval`/`rebuild_cost_seconds`）时另行按 CHG 流程授权，单纯调大阈值会延后断流自愈。
- 建议后续将“部分源僵尸”改为单路重建（health.py 已注释的 Phase 2），避免少数坏源拖累整条管线。

## 回滚

不适用（未做任何变更）。
