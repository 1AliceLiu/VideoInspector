# 20261230 cam2636 不出帧 / detector 重连 watcher 缺陷

## 症状
- cam 2636（节点 B，src=10，`rtsp://118.140.234.166:8554/dahua1003141`）在 detector-b 重载后长期 `frames=0 / last_frame=no-frame-yet`，API `online=false`。
- 同一进程内只有少数源（src42/41/39/28 等）每 10s 重试，src10 等源在收到一次 `Bad Request (400)` 后不再重试。

## 根因（代码，已证实）
1. DeepStream `nvurisrcbin` 的 `watch_source_status()` 使用函数内 `static last_reset_time_global` 做全局 3s 限流；44 路源 1s 定时器同相位触发（日志时间戳均 `.19`），先执行的源不断刷新全局时间，后续源每次都被跳过而永久饿死。
2. `watch_source_async_state_change()` 在 `ret == GST_STATE_CHANGE_ASYNC` 判断之前先处理 `state == GST_STATE_NULL`，并把 `source_watch_id` 移除；RTSP 建链慢/瞬时 400 触发 reset 时状态仍为 NULL（ret=ASYNC），watcher 被永久移除直到整条管线重建。

## 修复
- 新增 `deploy/patches/nvurisrcbin-reconnect-retry.patch`，`deploy/Dockerfile` 构建时 patch + 重新编译替换 `libnvdsgst_nvurisrcbin.so`。
- 修改：去掉跨源 `last_reset_time_global`，改用每源 `last_reconnect_time` 节流；reset 入口先更新时间戳；async watcher 先处理 ASYNC，`state==NULL` 时保留 watcher 由 `watch_source_status()` 重试。
- 变更记录：`logs/2026-12-30/CHG-20261230-detector-b-nvurisrc-reconnect/`。

## 验证
- detector-b 重建后 `/healthz`：A rev140 / B rev120 均 running；B online 33-34 路，之前 never 的 1485/2634/2721/880 等经自动重试恢复出帧。
- src10 日志恢复每 10s `WARNING from src10: No data from source since last 10 sec. Trying reconnection`，说明不再饿死。
- 但 2636 仍 `frames=0`：`POST /v1/cameras/2636/probe`（op_20261230_083010_594f15）`reachable=false, ffprobe 超时 10s`；手工向网关发 DESCRIBE 返回 `RTSP/1.0 400 Bad Request`（约 5-10s），同网关 1096/2634 path 立即 200；临时禁用 src10 自动重试后仍 400。**2636 当前阻塞在上游 RTSP/gateway 400，不是检测端不再重试**。

## 回滚
- `docker tag safety-detector:b-rollback-20261230 safety-detector:latest`
- `cd deploy && docker compose --profile split up -d --no-deps --no-build detector-b`

## 遗留 / 未验证
- 节点 A 仍运行旧镜像（`safety-detector:a-20261125`），同一插件缺陷未部署修复。
- 2636 需现场检查摄像头/网关通道 `dahua1003141`；源恢复后检测端会在约 10s 内自动重连。
- C++ 补丁无单测，验证基于编译、镜像加载与生产日志；未对节点 A 做回归。
