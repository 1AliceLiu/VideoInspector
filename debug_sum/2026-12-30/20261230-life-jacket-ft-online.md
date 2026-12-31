# 2026-12-30 救生衣 ft 上线 — 16/17 路生效

## 状态

平台侧 15:17 为 16 路增加了 `no_life_jacket` 算法行（缺 3015），平台同步此前因本地无该算法持续返回 422。15:33 本地加入 `model.gies.lifejacket`（uid 8，violation `no_wear`）和基础规则 `no_life_jacket`（cooldown 120s、min_detection_count 8、attribute_threshold 0.65），并绑定 17 路。

## 当前结果

- **16 路生效**：A 8 路（3038, 3079, 2897, 2895, 2766, 2869, 3254, 3283）+ B 8 路（3037, 3077, 2896, 2898, 2866, 2867, 3256, 3257），均直接引用基础规则 `no_life_jacket`；模型/引擎使用预置 ft 产物（engine sha `97af3b0f...`）。
- **3015 未生效**：本地已加入 B 配置并绑定 `no_life_jacket`，但平台侧没有 3015 的 `no_life_jacket` 算法行，且平台同步于 15:34:12 将 3015 `enabled` PATCH 为 false；当前 disabled。
- 平台 15:33:22–15:34:51 顺序 PUT A 8 路成功后，15:36 本地将生成的 per-cam 规则统一改回基础规则；平台之后未再 PUT/PATCH。
- 验证：`GET /v1/algorithms` 已返回 `no_life_jacket`；17 路绑定参数 120/8/0.65；healthz A rev140 / B rev120 running；A online 34/46、B online 35/44；上线后平台 `no_life_jacket` 告警 0 条（尚无真实触发）。
- 证据：`logs/2026-12-30/CHG-20261230-life-jacket-ft-rollout-2/`；文档 `API-v1.md` v1.8-draft。
- 遗留：平台需为 3015 补加 `no_life_jacket` 行并启用该路；真实告警 webhook 链路尚未被实际触发验证。
