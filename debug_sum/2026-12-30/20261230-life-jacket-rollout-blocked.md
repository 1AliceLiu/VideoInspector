# 2026-12-30 救生衣 ft 上线配置尝试 — 平台同步覆盖，已回滚

## 结论

未能完成 17 路绑定。平台后端 `192.168.1.46` 持续轮询 VideoInspector API，并按平台侧期望算法列表执行 `PUT /v1/cameras/{id}/algorithms`；本地新增的 `no_life_jacket` 绑定在 1–2 分钟内被覆盖移除。另 `2896` 自 12-29 09:07 起约每 30 秒被平台以固定列表 `smoking/no_helmet/no_vest` 覆盖。仅修改本地配置无法稳定生效，已恢复生产配置至基线。

## 已准备（当前未生效，可复用）

- 权重：`deploy/models/lifejacket/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/weights/best.pt`（sha `a6bf8d49...`）
- 引擎/INI：`deploy/generated/lifejacket/lifejacket/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10/`（engine sha `97af3b0f...`，uid=8）
- 两个生产镜像 `safety-detector:a-20261125` / `safety-detector:latest` 在 GPU2 冒烟通过（UID8 加载成功，`no_life_jacket conf=0.88`）。

## 现场与回滚

- 12:11 A 节点写入 rev118→119 后，平台 12:11:46–12:13:06 依次 PUT A 8 路，`no_life_jacket` 被移除（rev120–127）。
- B 节点首次宿主 ConfigStore 写入导致单文件 bind mount inode 分裂，未生效；已恢复内容并重建 `safety-api`、`safety-detector-b` 修复 inode 一致。
- 12:14 A 恢复 baseline（rev127→128）；config.a/b sha256 与 baseline 一致，17 路均无 `no_life_jacket` 绑定；healthz a=128 / b=117 running。
- 本次尝试期间 A/B 发生过重载与 B/API 重建，存在短暂管线重建；当前已恢复生产基线。

## 待解决

平台侧需先支持并绑定救生衣算法 `no_life_jacket`（17 路，基础规则 cooldown=120s / min_detection_count=8 / attribute_threshold=0.65）；同时处理 2896 每 30s 覆盖循环。证据：`logs/2026-12-30/CHG-20261230-life-jacket-ft-rollout/`。
