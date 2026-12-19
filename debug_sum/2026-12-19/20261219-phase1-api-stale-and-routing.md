# 第一阶段：API 兼容、规则裁剪/空场跳过验证与状态过期判断

2026-12-19（HKT）。当前 A/B 双节点架构保持不变，未修改生产配置、模型、容器或 8098 服务；代码改动在工作区，待审批后部署。

## 改动

1. **合入按规则裁剪推理链**（保留现有遥测）  
   - `server/pipeline/builder.py`：按 `active_rules` 需要的模型集合分组，组内建立独立 `mux → nvinfer → demux`；摄像头仍保留全局 `source_id`。  
   - `server/pipeline/probe.py`：组内 `source_id` 映射回全局编号后再做健康计数、告警判定、取证缓存和遥测 `finish()`。  
   - `server/pipeline/ini_patch.py`：每个分支生成独立 INI 临时文件，避免同名 `pgie_config.txt` 相互覆盖。  
   - `server/alert/vlm_audit.py`：仅对启用了 `no_helmet`/`no_vest` 的摄像头提问对应问题；`audit_rules` 参数保留默认值兼容旧调用方。  
   - 遥测改动保留：代码分组后 `attach_input` 仍使用全局摄像头编号，状态文件字段未变。
2. **状态过期判断（safety-api）**  
   - 新增 `server/api/status.py`：状态文件 `updated_at` 超过 20 秒、缺失或非法即视为过期（与 8098 监控的 20 秒窗口一致），同时考虑 5 秒时钟偏差。  
   - `server/api/nodes.py`、`server/api/control_plane.py`：过期节点 `/healthz.nodes.<node>.pipeline` 返回 `stale`，顶层 `pipeline` 返回 `degraded`；该节点摄像头保留现有字段但 `online=false`、`fps=0`、`last_frame_age_seconds=null`，`last_alert_at` 保留最后已知值。  
   - 未增加或删除任何 API 响应字段；单节点与 A/B 聚合模式均处理。文档同步到 `API-v1.md`、`package/docs/API-v1.md`。
3. **8098 监控**  
   - 未修改 `/home/lsb/server_inspector/inspector.py`，也未改变 `runtime-a/status.json`、`runtime-b/status.json` 的字段结构；遥测 `pipeline_metrics` 继续由 `StatusWriter` 写入。

## 验证

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| safety-api 测试 | 32 项通过（含多节点过期、缺失 `updated_at`、单节点过期） | `logs/2026-12-19/phase1-api-compat/api-tests.log` |
| 检测侧单测 | 78 项通过（规则分组、告警对象一致性、遥测全局编号、probe、VLM、区域、webhook） | `logs/2026-12-19/phase1-api-compat/detector-tests.log` |
| 空场跳过 helmet 告警回归 | 11,457 帧对齐，原版/候选 hit boxes 和 alarm frames 完全一致；helmet 输入 11,457→7,545 帧 | `logs/2026-12-19/helmet-gate/positive-compare/result.txt`；复跑输出 `logs/2026-12-19/phase1-api-compat/helmet-alert-consistency.log` |
| 规则裁剪告警回归 | 单测验证同帧下原版全模型链与分组后每路告警 `ObjectMeta` 完全一致 | `tests/test_rule_routing.py::test_routed_groups_keep_alert_objects_identical` |
| 隔离 GPU2 回放（无网络/无 webhook/无 VLM） | 4 路各 728 帧；c_helmet、c_smoke、c_both 输入告警流 SHA256 原版/候选完全一致；c_vest 候选稳定检出原版完整结果（原版 3/4 次运行偶发漏 1 帧 no_vest 元数据，候选 3/3 一致） | `logs/2026-12-19/phase1-api-compat/replay/{original,candidate}.log` |
| 规则分组 + 遥测联动回放 | 4 路分 3 组，每路 364 帧；metrics matched=1456 dropped=0 p95=313.99ms | `logs/2026-12-19/phase1-api-compat/replay/telemetry_check.log` |
| 当前生产状态只读读取 | a/b 状态均 fresh，节点显示 running，57 路中 45 路 online；字段未变 | `logs/2026-12-19/phase1-api-compat/live-status-read.log` |
| 8098 监控 | `/api/status` 正常返回 0/1 号卡 video、FPS、p95、drop_pct 及告警 | `logs/2026-12-19/phase1-api-compat/monitor-8098-check.log` |

隔离回放中的 c_vest 差异是原版在 batch>1 时二级分类器元数据偶发不稳定：原版一次运行在帧 18 漏掉 `no_vest`、另一次包含；候选两次均包含帧 18 且与含帧 18 的原版逐字段一致，没有候选丢失检测结果。该帧远低于 `min_detection_count=15`，样本中未触发告警。

## 临时容器浸泡测试

2026-12-19 14:00–14:05 HKT，GPU2 隔离临时容器 `vi-phase1-soak-5min`：运行候选源码（规则分组 + 遥测 + helmet 空场 gate 插件）16 路虚拟摄像头（10 路 helmet 组含 4 路黑场、3 路 smoking、1 路 vest、2 路 helmet+smoking），`drop_frame_interval=2`，RTSP URL 为本地录像循环（仅在临时副本 builder 增加 `file-loop` 测试属性，未改生产代码），`--network none`，无 webhook/VLM/预览。测试后容器已删除，GPU2 释放。

- 302 秒内 20 次采样：容器全程 `running 0` 重启；16/16 路全程 online；`dropped=0`、`unmatched_events=0` 全程为 0；日志无 Traceback/ERROR/进程重启。
- GPU2：SM 51–84%（平均 69.5%），显存 18.63–18.72 GiB（首分钟后基本平稳，无持续增长），功耗 195–254 W，温度 55–71℃。
- 注意：该负载下 helmet 组最慢路 FPS 4.8–9.8、全路平均 10.6–14.6，按窗口 P95 延迟 660–1161 ms，未达到 500 ms 验收目标；且虚拟录像循环存在加速、GPU2 另有后台进程，不能作为容量通过结论，只证明临时容器未崩溃、未丢帧确认、无显存增长。
- 证据：`logs/2026-12-19/phase1-api-compat/soak-samples.jsonl`、`soak-5min.log`、`soak/soak.yaml`、`soak/test-only-file-loop.patch`。

## 生产部署（CHG-phase1-20261219）

2026-12-19 14:18–14:21 HKT，经用户授权部署到 GPU0/GPU1 与 API：
- `safety-api` 重建为 phase1 镜像（`sha256:6ce14ea3…`），健康检查 running，API 字段集合未变。
- `safety-detector-a`（GPU0）重建为 phase1 镜像（`sha256:76d2b1c5…`）+ `deploy/helmet-gate/active.yaml`（`VI_HELMET_GATE=1` + 仓库内插件 `deploy/helmet-gate/libnvdsgst_infer.so`）。启动日志显示 4 个规则分组；部署后 21/29 路 online（与基线一致），dropped=0，P95≈199 ms。
- `safety-detector-b`（GPU1）同样重建（`sha256:18fd394f…`）；24/28 路 online，dropped=0，P95≈169 ms。
- 部署后 `GET /healthz` 两节点 running；`GET /v1/cameras` 字段为既有字段；8098 `/api/status` 正常；三容器日志无 Traceback/ERROR/exited code；`rollback/rollback.sh --check` 通过。
- 变更记录：`logs/2026-12-19/phase1-api-compat/change.md`、`events.jsonl`、`deployed.txt`。部署命令使用 `-f deploy/docker-compose.yml -f deploy/helmet-gate/active.yaml --profile split up -d --no-build --no-deps --force-recreate` 分别重建。配置文件未改动。

## 回滚基线

部署前基线已保存在 `logs/2026-12-19/phase1-api-compat/rollback/`，包括：

- 当前三个运行镜像的 rollback 标签：`safety-api:rollback-20261219-phase1`、`safety-detector:a-rollback-20261219-phase1`、`safety-detector:b-rollback-20261219-phase1`；
- 从运行容器导出的 `safety-detector`/`safety-api` 源码快照、第一阶段前仓库源码文件及哈希 `baseline/manifest.txt`；
- 具体检查与恢复步骤见 `rollback/README.md`。

当前生产未改动，因此暂不需要实际执行回滚。

## 未执行 / 上线边界

- 未部署到生产：`safety-api`、`safety-detector-a/b` 仍是原运行版本，未启用 `deploy/helmet-gate` 插件覆盖，未重启检测或 API 容器。需确认部署窗口并批准后再更新镜像/源码与重载。
- 规则裁剪与 helmet 空场跳过的真实 RTSP 长时间稳定性、告警召回/误报仍需上线灰度验证；回滚按 `rollback/README.md` 恢复原镜像/源码并确认每路只接入一次。
