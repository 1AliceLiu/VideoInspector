# 视频检测开放 API v1（待确认）

> 版本：v1.8-draft
> 日期：2026-12-30
> 状态：根据同事反馈修订，待最终确认
> 说明：本文档只定义对外契约，不包含内部实现细节。
> 当前交付版本 v0.2：已实现摄像头管理、算法绑定、区域限制（zones）与区域入侵（intrusion）、状态查询等接口；classifier 按摄像头 `profile` 暂未开放，详见 `package/README.md`。
> B2 聚合模式：一个 API 合并 `config.a.yaml` / `config.b.yaml`，摄像头带 `node` 与 `algorithm_count`；支持新建摄像头和追加算法，写操作按摄像头自动路由到 A/B。
> 本版同步生产变更：可绑定算法目录包含 `intrusion`（区域入侵，区域由接入方自定义）、`no_harness`（harness 安全带 VLM 直接判定）与 `no_life_jacket`（救生衣识别）；摄像头级阈值字段为每路只读 `conf_threshold`；`smoking.min_detection_count` 为只读。

## 0. 接口总览

| 方法 | 路径 | 用途 | 返回 |
| --- | --- | --- | --- |
| GET | `/v1/algorithms` | 算法目录 | 200 |
| GET | `/v1/cameras` | 摄像头列表 | 200 |
| GET | `/v1/cameras/{id}` | 摄像头详情 | 200 |
| POST | `/v1/cameras` | 新增摄像头 | 202 + operation_id |
| PATCH | `/v1/cameras/{id}` | 修改摄像头 | 202 + operation_id |
| DELETE | `/v1/cameras/{id}` | 删除摄像头 | 202 + operation_id |
| PUT | `/v1/cameras/{id}/algorithms` | 全量替换绑定算法及参数 | 202 + operation_id |
| POST | `/v1/cameras/{id}/algorithms` | 追加算法（保留已有） | 202 + operation_id |
| GET | `/v1/operations/{id}` | 查询变更结果 | 200 |
| GET | `/healthz` | 健康检查 | 200 |
| POST | `/v1/cameras/{id}/probe` | RTSP 探测 | 202 + operation_id |

### 0.1 B2 聚合模式（当前部署）

当前对外地址：`http://118.140.130.26:18081/video-inspector/v1`（HTTP，API Key 鉴权）。

生产环境使用双 GPU 双实例：

- `a` 节点：`config.a.yaml`，`runtime-a`，`safety-detector-a`
- `b` 节点：`config.b.yaml`，`runtime-b`，`safety-detector-b`

一个 API 合并两个节点：

- `GET /v1/cameras` 返回两节点全部摄像头，摄像头对象带 `node` 字段。
- `GET /v1/cameras/{id}` 自动在 A/B 中查找。
- `algorithm_count` 表示该摄像头当前绑定的算法数量。
- `GET /v1/algorithms` 以 A 为读取源；启动时校验 A/B 算法目录一致，不一致 API 拒绝启动。
- 每个节点最多 40 路 enabled 摄像头；超过时新建返回 `409 CAPACITY_EXCEEDED`，启动校验也会拒绝超限配置。
- 写操作按 camera id 自动路由到 A 或 B，只重载目标节点。
- 新建摄像头可传 `node`；省略时自动放到 enabled 摄像头较少的一侧（平局放 `a`）。
- 全局同一时刻只允许一个变更，A/B 写操作串行。
- 跨节点重复 camera id 视为配置错误，API 拒绝启动或返回 `409 DUPLICATE_CAMERA`。
- 可绑定算法以 `GET /v1/algorithms` 为准；当前目录包含 `intrusion`、`no_harness`（harness 安全带检测）、`no_helmet`、`no_life_jacket`（救生衣识别）、`no_vest`、`smoking`。绑定 `harness` 时使用规则 ID `no_harness`。
- 摄像头配置支持可选的 `algorithm_gies: {<算法ID>: <模型GIE名>}`（如 `{"no_helmet": "helmet_frame"}`）做按摄像头 GIE 变体覆盖：绑定/修改该算法时生成的 `__cam__` 规则改用覆盖的 GIE（须与基础模型同类且违规类一致），算法 ID、参数和对外视图不变；未配置时保持默认 GIE。该字段只写在节点配置中，当前 API 写入算法时自动保留。

示例：1195 在 A 节点，当前绑定 `no_helmet`、`no_vest`：

```json
{
  "id": "1195",
  "name": "1195",
  "node": "a",
  "enabled": true,
  "algorithm_count": 2,
  "algorithms": [
    {"id": "no_helmet", "params": {}},
    {"id": "no_vest", "params": {}}
  ]
}
```

## 1. 通用约定

- Base URL：`https://<host>/v1`
- 鉴权：`Authorization: Bearer <API_KEY>`（`/healthz` 除外）
- 编码：`Content-Type: application/json`
- **写操作异步生效**：新增/修改/删除/绑算法返回 `202 Accepted` + `operation_id`，用 `GET /v1/operations/{id}` 查结果。原因是变更要重建检测管线，通常 10~30 秒。
- 参数、权限、容量错误立即返回 `4xx`；管线启动失败在 operation 里返回 `failed` 或 `rolled_back`。
- 同一时刻只允许一个变更生效；并发写返回 `409 OPERATION_IN_PROGRESS`。建议串行调用。
- 写操作支持 `Idempotency-Key` 请求头，相同 key 返回同一个 operation。
- 摄像头 ID 由调用方定义，实例内唯一，`[A-Za-z0-9_-]{1,64}`；会原样出现在 webhook 的 `camera_id`。
- 摄像头可额外携带 ICC 设备编码和通道号；`id` 仍是唯一主键，`device_code`/`channel_no` 用于 ICC 寻址和排障，不要求与 `id` 相同。
- 算法 ID 来自 `GET /v1/algorithms`。
- 本服务按**单租户**部署；如果同事平台要分发给多个下游，由同事平台自行做租户隔离和路由。
- 单节点引擎 batch 上限 64；当前每节点配额 40 路，实际部署按 GPU 余量另定。

### 1.1 写操作通用响应

```json
{
  "operation_id": "op_20261023_0001",
  "status": "pending"
}
```

### 1.2 错误格式

```json
{
  "error": {
    "code": "CAMERA_EXISTS",
    "message": "camera 1824 already exists",
    "request_id": "req_..."
  }
}
```

常见错误码：

| HTTP | code | 含义 |
| --- | --- | --- |
| 400 | `INVALID_ARGUMENT` | 参数缺失或格式错误 |
| 401 | `UNAUTHORIZED` | API Key 无效 |
| 404 | `NOT_FOUND` | 摄像头或 operation 不存在 |
| 409 | `CAMERA_EXISTS` | 摄像头 ID 重复 |
| 409 | `CAPACITY_EXCEEDED` | 超出摄像头配额 |
| 409 | `OPERATION_IN_PROGRESS` | 已有变更正在生效 |
| 409 | `LAST_CAMERA` | 不能删除最后一个启用中的摄像头 |
| 409 | `DUPLICATE_CAMERA` | 同一 camera id 同时出现在两个节点 |
| 500 | `CONFIG_MISMATCH` | A/B 节点算法目录不一致 |
| 501 | `READ_ONLY` | 服务以只读模式启动（`SAFETY_API_READ_ONLY=1`） |
| 422 | `ALGORITHM_NOT_FOUND` | 算法 ID 不存在 |
| 422 | `INVALID_PARAM` | 算法参数不合法或该算法不支持该参数 |
| 422 | `UNSUPPORTED_PARAM` | 参数格式合法，但当前版本未开放（如 classifier profile） |
| 429 | `RATE_LIMITED` | 请求过于频繁 |
| 503 | `PIPELINE_NOT_READY` | 检测管线未就绪 |

### 1.3 变更流程

```text
写接口 → 202 + operation_id
      → GET /v1/operations/{id} 轮询
      → pending → applying → succeeded
                          └→ failed / rolled_back
```

失败时自动回滚到上一版配置并重启管线，`error` 字段返回原因。

## 2. 算法目录

### `GET /v1/algorithms`

用途：列出当前可绑定的算法、支持按摄像头覆盖的参数及默认值，供平台渲染配置表单。

```json
{
  "items": [
    {
      "id": "intrusion",
      "display_name": "intrusion",
      "kind": "detector",
      "model_version": "person",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 0},
        "min_detection_count": {"type": "integer", "min": 1, "default": 5},
        "zones": {"type": "array", "required": true,
                  "items": {"id": "string",
                            "anchor": {"enum": ["feet", "center"], "default": "feet"},
                            "points": "array of [x, y], 归一化 0~1, >=3 顶点"},
                  "note": "必填：由接入方定义监测区域（归一化多边形，3~32 顶点）；区域外人员不计为入侵"},
        "vacant_frames": {"type": "integer", "min": 1, "default": 50,
                          "note": "离开去抖：区域内连续 N 帧无人才算本次事件结束（按该路处理帧率换算）"}
      }
    },
    {
      "id": "no_harness",
      "display_name": "no_harness",
      "kind": "classifier",
      "model_version": "harness/yolo26m_cls_harness_20260817_0547",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 30},
        "min_detection_count": {"type": "integer", "min": 1, "default": 3},
        "zones": {"type": "array", "required": false,
                  "note": "省略=全图；给出=仅区域内生效"}
      }
    },
    {
      "id": "no_helmet",
      "display_name": "no_helmet",
      "kind": "detector",
      "model_version": "helmet/1107-update",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 60},
        "min_detection_count": {"type": "integer", "min": 1, "default": 8},
        "attribute_threshold": {"type": "number", "min": 0, "max": 1, "default": 0.5},
        "zones": {"type": "array", "required": false,
                  "note": "省略=全图；给出=仅区域内生效"}
      }
    },
    {
      "id": "no_life_jacket",
      "display_name": "no_life_jacket",
      "kind": "detector",
      "model_version": "lifejacket/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 120},
        "min_detection_count": {"type": "integer", "min": 1, "default": 8},
        "attribute_threshold": {"type": "number", "min": 0, "max": 1, "default": 0.65},
        "zones": {"type": "array", "required": false,
                  "note": "省略=全图；给出=仅区域内生效"}
      }
    },
    {
      "id": "no_vest",
      "display_name": "no_vest",
      "kind": "classifier",
      "model_version": "vest/yolo26scls_ppeVest_20261126",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 300},
        "min_detection_count": {"type": "integer", "min": 1, "default": 15},
        "profile": {"type": "string", "enum": ["loose", "normal", "strict"],
                    "default": "normal", "supported": false},
        "zones": {"type": "array", "required": false,
                  "note": "省略=全图；给出=仅区域内生效"}
      }
    },
    {
      "id": "smoking",
      "display_name": "smoking",
      "kind": "detector",
      "model_version": "smoke/yolo26m_smoking_20260707_0224",
      "params_schema": {
        "cooldown_seconds": {"type": "number", "min": 0, "default": 30},
        "min_detection_count": {"type": "integer", "min": 1, "default": 3},
        "attribute_threshold": {"type": "number", "min": 0, "max": 1, "default": 0.75},
        "zones": {"type": "array", "required": false,
                  "note": "省略=全图；给出=仅区域内生效"}
      }
    }
  ]
}
```

参数说明：

| 参数 | 适用算法 | 说明 |
| --- | --- | --- |
| `cooldown_seconds` | 全部 | 同一摄像头同一规则的告警冷却秒数；可按摄像头单独设置。实际告警间隔还受 `min_detection_count` 与采样耗时影响，见下方 harness 说明 |
| `min_detection_count` | 全部 | 连续多少帧命中才触发，越大越稳、越迟钝；`no_harness` 为连续 VLM 采样帧命中次数 |
| `attribute_threshold` | detector 类（如 `no_helmet`、`no_life_jacket`、`smoking`） | 违规置信度门限，0~1；`no_life_jacket` 默认 0.65（模型违规类 `no_wear`） |
| `profile` | classifier 类（如 `no_vest`） | 严格程度档位：`loose` / `normal` / `strict`；**v0.2 暂未开放按摄像头配置**；`no_harness`（harness）走 VLM 直接判定，不使用本参数 |
| `zones` | 全部（含 `intrusion`） | 空间作用域：归一化多边形列表。**省略 = 全图判定**；给出 = 仅区域内命中才告警。`intrusion` 必须给出，由接入方/同事平台按摄像头自定义监测区域 |
| `vacant_frames` | 仅 `intrusion` | 离开去抖帧数：区域内连续 N 帧无人才算本次事件结束，等待下一次进入 |

**告警频率（按摄像头调 `cooldown_seconds`）**：

- `cooldown_seconds` 与 `min_detection_count` 均为**按摄像头**可调参数：通过
  `PUT /v1/cameras/{id}/algorithms`（全量）或 `POST /v1/cameras/{id}/algorithms`（追加）写入，
  用 `GET /v1/cameras/{id}` 可读回该路覆盖值；其他摄像头不受影响。
- 示例：给某路 `no_helmet` 设 `cooldown_seconds=5` 后，该路触发后最短冷却 5 秒；实际告警间隔约为
  `cooldown_seconds + min_detection_count / 帧率`（例如 8 帧连续确认，当前约 10fps 时约 5.8 秒/条）。
- harness（`no_harness`）是 VLM 采样判定：每次采样间隔为 `harness.sample_every` 帧（生产默认 12 帧），
  需连续 `min_detection_count` 次采样命中（生产默认 3 次），再加 VLM 推理耗时；因此设
  `cooldown_seconds=5` 时实际间隔仍会明显大于 5 秒（取决于帧率和模型耗时），不是严格固定周期。
- `GET /v1/algorithms` 的 `params_schema.cooldown_seconds` / `min_detection_count` 会返回参数范围、
  默认值及该频率说明；告警频率不是固定周期，人员不在场或未连续命中时不会触发。

**区域（zones）语义**：

- 坐标为**归一化 0~1**（相对画面宽高），可直接用平台标定文件里的 `Points[].X/Y`，
  无需换算；分辨率变化也不需要重标。
- 每个区域 `points` 至少 3 个顶点，**顶点数不限**（自由多边形），但不超过 32；
  顶点顺序须构成不自交的简单多边形，否则返回 `422 INVALID_PARAM`。
- `anchor` 决定「人的哪个点算数」：`feet`（默认，检测框底边中点，即人踩进区域）
  或 `center`（框中心）。
- `id` 建议沿用平台 `RuleId`（如 `r9-1`），命中后会原样出现在告警 payload 的
  `zones` 里，便于与标定侧对齐。
- 同一算法可配多个区域，命中任一即算区域内。
- 可直接传平台标定条目（`RuleId` + `Points: [{X, Y}]`），服务端会统一保存为 `id` + `points: [[x, y]]` 并回显。

**`intrusion`（区域入侵）的告警节奏** —— 与 PPE 类算法不同，请按「事件」而非「电平」理解：

- 系统每帧只判断一件事：「区域内有没有人」。
- **只在「空 → 有人」的跳变时报 1 条**；人持续在场（哪怕 30 分钟）不再重复报。
- 区域内连续 `vacant_frames` 帧无人 → 本次事件结束；之后再次有人进入 → 新的 1 条。
- 区域内同时多人 → 仍算 1 条（本版本不做人员识别/跟踪）。
- `cooldown_seconds` 对 `intrusion` 不是冷却而是「并入窗口」，建议 `0`；
  设 >0 会把窗口内的新一次进入并入上一条，不单独成单。

**`harness`（安全带检测，规则 ID：`no_harness`）说明**：

- 当前生产已接入的 harness 算法通过 Qwen2.5-VL 直接判定（规则 `trigger: vlm`），以
  `alert_type: "no_harness"` 推送告警；`GET /v1/algorithms` 中 `id` 为 `no_harness`，
  `kind` 返回 `classifier` 是模型拓扑历史字段，**不使用** classifier `profile` 或
  `attribute_threshold`。
- 支持按摄像头覆盖 `cooldown_seconds`、`min_detection_count`、`zones`。`min_detection_count`
  表示连续多少个 VLM 采样帧判定为未系安全带才触发；当前生产全局采样间隔 `harness.sample_every=12`
  帧、默认 `min_detection_count=3`（以部署配置为准）。
- 因 VLM 采样和推理有耗时，`cooldown_seconds=5` 只表示最短冷却 5 秒，不代表严格每 5 秒推送一条；
  持续违规时的实际间隔还取决于画面帧率、连续采样命中耗时和 VLM 推理耗时。
- 绑定 `no_harness` 需要部署侧开启 `harness.enabled=true` 且 VLM 服务可用；否则 operation 会失败并回滚。
- 告警 payload 的 `objects[].attributes[].confidence` 为 VLM 违规置信度
  `confidence_no = 1 - p_compliant`；payload 额外携带 `vlm` 结论对象（见 Webhook 章节）。

**救生衣检测（规则 ID：`no_life_jacket`）说明**：

- 检测模型为二级 detector（`attach: person`，在 person 框上检测救生衣），模型类别为
  `0=wear`、`1=no_wear`，违规类为 `no_wear`；`GET /v1/algorithms` 中 `id` 为
  `no_life_jacket`，`kind` 为 `detector`，`model_version` 为
  `lifejacket/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10`。
- 默认参数：`attribute_threshold=0.65`（`no_wear` 置信度门限）、`min_detection_count=8`
  （连续 8 帧命中触发）、`cooldown_seconds=120`（触发后冷却 120 秒）；省略 `zones` 即全图生效。
- 告警 `alert_type` 为 `no_life_jacket`，`objects[].attributes[].class` 同为
  `no_life_jacket`；`attributes[].confidence` 是 detector 输出的 `no_wear` 违规置信度
  （不是 classifier 的固定 0.5 回退值）。当前该规则不经过 VLM 复核，命中后直接进入状态机推送。
- 支持按摄像头覆盖 `cooldown_seconds`、`min_detection_count`、`attribute_threshold` 与 `zones`。
  若某路使用基础规则默认值，可只传 `{"id": "no_life_jacket"}`（空 `params`）直接引用基础规则；
  传入参数时生成该路 `__cam__...__no_life_jacket` 规则。

**classifier 阈值说明**：分类器的阈值目前写死在模型配置里，v0.2 不支持按摄像头传任意数值，也不支持按摄像头选 `profile`；当前只支持 `cooldown_seconds` 和 `min_detection_count` 按摄像头调。`profile` 字段先保留在契约里，下一版再实现。实现时需要增加全局分类器实例，档位越多 GPU 开销越高，建议最多 3 档。

## 3. 摄像头对象

```json
{
  "id": "1824",
  "name": "ZoneC_Outdoor_001",
  "device_code": "ICC-DEVICE-001",
  "channel_no": "1",
  "source_mode": "icc",
  "rtsp_url": "rtsp://user:***@host/stream",
  "conf_threshold": 0.6,
  "enabled": true,
  "node": "a",
  "algorithms": [
    {
      "id": "no_helmet",
      "params": {
        "cooldown_seconds": 10,
        "min_detection_count": 3,
        "attribute_threshold": 0.5
      }
    },
    {
      "id": "no_vest",
      "params": {
        "cooldown_seconds": 600,
        "min_detection_count": 20
      }
    }
  ],
  "algorithm_count": 2,
  "status": {
    "online": true,
    "last_frame_age_seconds": 2,
    "fps": 24.8,
    "last_alert_at": "2026-10-23T02:15:33Z",
    "algorithm_versions": {
      "no_helmet": "2026.08.04",
      "no_vest": "2026.09.04"
    }
  }
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string | 摄像头唯一 ID，由调用方定义 |
| `name` | string | 显示名称 |
| `device_code` | string? | ICC 设备编码，可选 |
| `channel_no` | string? | ICC 通道号，字符串以保留前导零，可选 |
| `source_mode` | string | `direct` / `icc` / `forwarded`，默认 `direct` |
| `rtsp_url` | string? | RTSP 地址；响应中密码脱敏。`direct`/`forwarded` 必填；`icc` 可省略，由后端拼接 |
| `conf_threshold` | number | **每个摄像头独立的** person 置信度阈值（0~1，越大越严）；响应始终返回该路有效值（未单独配置时沿用部署默认，当前默认 0.6）；**只读**：由本地配置维护，API 写入会被忽略 |
| `enabled` | boolean | 是否接入管线 |
| `node` | string | 聚合模式下所属节点：`a` / `b` |
| `algorithms` | object[] | 绑定的算法及按摄像头参数 |
| `algorithm_count` | integer | 当前绑定的算法数量，等于 `algorithms` 长度 |
| `status.online` | boolean | 最近 30 秒内是否有帧 |
| `status.last_frame_age_seconds` | number? | 距最近一帧的秒数；从未出帧为 `null` |
| `status.fps` | number | 状态统计周期（约 5 秒）内的平均帧率；停用或离线为 `0` |
| `status.last_alert_at` | string? | 最近一次告警时间（UTC ISO8601）；无告警为 `null` |
| `status.algorithm_versions` | object | 算法 ID → 当前模型版本，用于排障 |

`last_alert_at` 持久化到状态文件，服务重启后不丢（只在告警触发时写入，不影响检测热路径）。

状态过期：检测进程约每 5 秒刷新 `runtime/status.json`。若文件超过 20 秒未更新、缺少有效 `updated_at` 或管线非 `running`，API 保留现有字段但返回离线值：该节点 `/healthz` 的 `pipeline` 为 `stale`（顶层为 `degraded`），所属摄像头 `status.online=false`、`status.fps=0`、`status.last_frame_age_seconds=null`，`status.last_alert_at` 保留最后已知值。

## 4. 摄像头列表

### `GET /v1/cameras`

Query：`enabled`、`algorithm`、`page`、`page_size`

```json
{
  "items": [
    {
      "id": "1824",
      "name": "ZoneC_Outdoor_001",
      "device_code": "ICC-DEVICE-001",
      "channel_no": "1",
      "source_mode": "icc",
      "rtsp_url": "rtsp://user:***@host/stream",
      "conf_threshold": 0.6,
      "enabled": true,
      "node": "a",
      "algorithms": [
        {
          "id": "no_helmet",
          "params": {
            "cooldown_seconds": 10,
            "min_detection_count": 3,
            "attribute_threshold": 0.5
          }
        }
      ],
      "algorithm_count": 1,
      "status": {
        "online": true,
        "last_frame_age_seconds": 2,
        "fps": 24.8,
        "last_alert_at": "2026-10-23T02:15:33Z",
        "algorithm_versions": {
          "no_helmet": "2026.08.04"
        }
      }
    }
  ],
  "total": 1,
  "max_cameras_per_node": 40
}
```

说明：RTSP 密码脱敏；`status` 是运行期状态，查询本身不影响检测热路径。
顶层 `max_cameras_per_node` 为当前每节点 enabled 摄像头上限（整数），供接入方按真实容量做展示/校验。

## 5. 摄像头详情

### `GET /v1/cameras/{id}`

返回单个摄像头对象，结构同第 3 节；不存在返回 `404 NOT_FOUND`。
聚合模式下自动在 `a` / `b` 节点中查找，并返回 `node`；同一 ID 同时存在于两个节点时返回 `409 DUPLICATE_CAMERA`。

## 6. 新增摄像头

聚合模式下 `POST /v1/cameras` 支持 `node` 字段；省略时自动选择路数较少的一侧。

### `POST /v1/cameras`

```json
{
  "id": "1824",
  "name": "ZoneC_Outdoor_001",
  "device_code": "ICC-DEVICE-001",
  "channel_no": "1",
  "source_mode": "icc",
  "rtsp_url": "rtsp://user:pass@host/stream",
  "conf_threshold": 0.6,
  "enabled": true,
  "node": "a",
  "algorithms": [
    {
      "id": "no_helmet",
      "params": {
        "cooldown_seconds": 10,
        "min_detection_count": 3,
        "attribute_threshold": 0.5
      }
    },
    {
      "id": "no_vest",
      "params": {
        "cooldown_seconds": 600,
        "min_detection_count": 20
      }
    }
  ]
}
```

字段规则：

- `id` 必填，实例内唯一。
- `algorithms` 必填，至少 1 个；`params` 可省略，省略时用算法默认值。
- `source_mode` 省略时：有 `rtsp_url` 视为 `direct`，只有 `device_code` + `channel_no` 视为 `icc`。
- `source_mode=direct` / `forwarded`：`rtsp_url` 必填。
- `source_mode=icc`：`device_code` + `channel_no` 必填；`rtsp_url` 可选，传了则以 `rtsp_url` 为准，否则后端按 ICC 模板拼接。
- `conf_threshold` 为只读字段（由本地配置维护）；API 创建时传入会被忽略，使用部署默认值（当前 0.6）。每个摄像头响应始终返回该路有效的 `conf_threshold`。
- `enabled` 默认 `true`。建议接入新摄像头时先传 `false`，`probe` 通过后再 `PATCH` 启用。
- 聚合模式可传 `"node": "a" | "b"` 指定节点；省略时放到当前 enabled 摄像头较少的一侧（平局放 `a`）。单节点部署忽略该字段。
- 每个节点默认最多 40 路 enabled 摄像头，超出返回 `409 CAPACITY_EXCEEDED`。

响应 `202`：

```json
{
  "operation_id": "op_20261023_0001",
  "status": "pending"
}
```

错误：

- ID 已存在：`409 CAMERA_EXISTS`
- 算法不存在：`422 ALGORITHM_NOT_FOUND`
- 参数不合法：`422 INVALID_PARAM`
- 容量不足：`409 CAPACITY_EXCEEDED`

## 7. 修改摄像头

### `PATCH /v1/cameras/{id}`

```json
{
  "name": "新名称",
  "device_code": "ICC-DEVICE-001",
  "channel_no": "2",
  "source_mode": "forwarded",
  "rtsp_url": "rtsp://...",
  "conf_threshold": 0.6,
  "enabled": true
}
```

字段均可选；不允许修改 `id`。响应 `202`。

说明：

- `enabled:false` 会从管线移除，但保留配置，之后可以重新启用。
- 聚合模式下重新启用摄像头也受每节点 40 路 enabled 上限约束，超出返回 `409 CAPACITY_EXCEEDED`。
- 不能把最后一个 enabled 摄像头停用；请先启用另一路。
- 切换 `source_mode`/`rtsp_url` 会触发重建；建议先 `PATCH enabled:false`，改完 `probe` 通过后再启用。
- 如果把 `source_mode` 改为 `icc`，可以传 `"rtsp_url": null` 清掉旧的直连地址。
- `conf_threshold` / `person_conf_threshold` 为只读字段，API 修改（含传 `null`）会被忽略，响应保留当前有效值。

## 8. 删除摄像头

### `DELETE /v1/cameras/{id}`

响应 `202`。删除后不再拉流；历史配置保留在版本备份中。

## 9. 绑定/替换算法及参数

### `PUT /v1/cameras/{id}/algorithms`

```json
{
  "algorithms": [
    {
      "id": "no_helmet",
      "params": {
        "cooldown_seconds": 10,
        "min_detection_count": 3,
        "attribute_threshold": 0.5
      }
    },
    {
      "id": "smoking",
      "params": {
        "cooldown_seconds": 60,
        "min_detection_count": 5,
        "attribute_threshold": 0.85
      }
    }
  ]
}
```

响应 `202`。

说明：

- **全量替换**，不是追加；调用方要传完整列表。
- 至少 1 个；要停用全部算法请用 `PATCH enabled:false`。
- 解绑算法不会降低 GPU 占用，所有模型仍在对所有摄像头推理。
- 参数省略时用算法目录里的默认值；传了则只覆盖该摄像头的该算法。
- 如果新配置和当前完全一致：仍返回 `202`，但 operation 很快变为 `succeeded`，不写配置、不递增 `config_revision`、不重启管线。

### 追加算法

`POST /v1/cameras/{id}/algorithms`

只追加，不替换。已有算法和参数原样保留，新算法追加到列表末尾。

```json
{
  "algorithms": [
    {
      "id": "smoking",
      "params": {
        "cooldown_seconds": 60,
        "min_detection_count": 5
      }
    }
  ]
}
```

响应 `202`：

```json
{
  "operation_id": "op_20261125_0001",
  "status": "pending",
  "node": "a"
}
```

说明：

- 至少传 1 个算法。
- 参数校验与 `PUT /v1/cameras/{id}/algorithms` 相同。
- 算法已存在返回 `409 ALGORITHM_ALREADY_BOUND`，不会静默覆盖参数；改参数请用 `PUT`。
- 聚合模式下按 camera id 自动写 A 或 B，只重载目标节点。
- operation 完成后重新查询摄像头，`algorithm_count` 和 `algorithms` 会包含新增项。

示例：给 1195 增加抽烟检测：

```http
POST /v1/cameras/1195/algorithms
```

成功后 1195 的 `algorithm_count` 从 2 变为 3。

### 9.1 参数覆盖规则

| 参数 | 覆盖范围 | 备注 |
| --- | --- | --- |
| `cooldown_seconds` | 按摄像头 | 只影响该路告警节奏 |
| `min_detection_count` | 按摄像头 | 复杂场景可调大，减少误报；**`smoking` 的该参数只读**，API 写入会被忽略并保留本地有效值 |
| `attribute_threshold` | 按摄像头，仅 detector 类 | 如 `no_helmet`、`no_life_jacket`、`smoking`；`no_life_jacket` 默认 0.65 |
| `profile` | 按摄像头，仅 classifier 类；v0.2 暂未开放 | `loose` / `normal` / `strict`，下一版实现 |
| `zones` | 按摄像头，全部算法 | 归一化区域列表；省略=全图；`intrusion` 必须给出，见 9.2 |
| `vacant_frames` | 按摄像头，仅 `intrusion` | 离开去抖帧数，见第 2 节 |

约束：

- `cooldown_seconds >= 0`，`min_detection_count >= 1`，`attribute_threshold` 在 `0~1`。
- 不允许传算法目录里没有的参数。
- classifier 的 `profile` 是离散档位，不支持任意数值；每增加一个档位，后端会增加对应模型实例，GPU 开销上升。
- 参数变更会触发管线重建，全流中断时间与第 1 节一致。

### 9.2 区域（zones）

区域是算法的空间作用域：配置了区域的算法，只有**人员脚底中点（`anchor: feet`）落在区域内**时才参与告警；省略 `zones` 则全图判定。

示例 1：区域入侵（`intrusion` 必须带区域），区域来自平台标定条目 `r9-1`，同时保留全图安全帽检测：

```json
{
  "algorithms": [
    {"id": "no_helmet"},
    {"id": "intrusion", "params": {
      "zones": [
        {"id": "r9-1", "anchor": "feet", "points": [
          [0.2943, 0.3311], [0.4398, 0.3408], [0.5252, 0.6883],
          [0.5066, 0.9835], [0.0055, 0.9874], [0.0044, 0.6981]
        ]}
      ],
      "vacant_frames": 50
    }}
  ]
}
```

示例 2：把安全帽检测收窄到区域内（同样的区域写法，挂在 `no_helmet` 上）：

```json
{"algorithms": [{"id": "no_helmet", "params": {"zones": [
  {"id": "r9-1", "points": [[0.29, 0.33], [0.44, 0.34], [0.53, 0.69], [0.51, 0.98], [0.01, 0.99], [0.00, 0.70]]}
]}}]}
```

示例 3：整画面入侵区域（4 个归一化顶点，覆盖整个画面）：

```json
{"algorithms": [
  {"id": "no_helmet", "params": {"cooldown_seconds": 60, "min_detection_count": 8, "attribute_threshold": 0.5}},
  {"id": "intrusion", "params": {"zones": [
    {"id": "z1", "anchor": "feet", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}
  ], "cooldown_seconds": 0, "min_detection_count": 5, "vacant_frames": 50}}
]}
```

示例 4：绑定 harness 安全带检测（`no_harness`），并按摄像头调整告警冷却/连续确认次数（`PUT` 为全量替换，需保留已有算法）：

```json
{"algorithms": [
  {"id": "no_helmet", "params": {"cooldown_seconds": 60, "min_detection_count": 8, "attribute_threshold": 0.5}},
  {"id": "no_harness", "params": {"cooldown_seconds": 5, "min_detection_count": 3}}
]}
```

示例 5：绑定救生衣检测（`no_life_jacket`），按摄像头设置默认参数（`PUT` 为全量替换，需保留已有算法）：

```json
{"algorithms": [
  {"id": "no_helmet", "params": {"cooldown_seconds": 60, "min_detection_count": 8, "attribute_threshold": 0.5}},
  {"id": "no_life_jacket", "params": {"cooldown_seconds": 120, "min_detection_count": 8, "attribute_threshold": 0.65}}
]}
```

若该路使用基础规则默认参数，也可追加时只传空参数：

```json
{"algorithms": [{"id": "no_life_jacket"}]}
```

规则：

- `intrusion` 必须带 `zones`，缺少时返回 `400 CONFIG_INVALID`，不会进入变更流程；区域由同事平台按摄像头定义。
- 区域顶点少于 3 个、坐标不在 0~1、多边形自交或超过 32 个顶点，返回 `422 INVALID_PARAM`，`message` 说明具体原因。
- 响应中的 `zones` 统一为 `{id, anchor, points}` 形态；平台原始的 `RuleId/Points` 写入后也会被转换。
- 更新区域：再次 `PUT` 完整的 `algorithms` 列表（全量替换）。去掉区域：该算法的 `params` 不再带 `zones`（`no_helmet` 会恢复全图判定）。
- `no_harness` 仅在生产部署启用 harness 时可用；`intrusion`、`no_harness` 与 `no_life_jacket` 当前均为可供同事绑定的算法。
- `no_life_jacket` 不要求 `zones`（省略=全图）；`attribute_threshold` 对应模型的 `no_wear` 违规类，默认 `0.65`。

## 10. 查询变更结果

### `GET /v1/operations/{id}`

```json
{
  "operation_id": "op_20261023_0001",
  "action": "create_camera",
  "camera_id": "1824",
  "node": "a",
  "status": "succeeded",
  "config_revision": 42,
  "created_at": "2026-10-23T02:15:33Z",
  "finished_at": "2026-10-23T02:16:01Z",
  "result": null,
  "error": null
}
```

`status`：

| 值 | 含义 |
| --- | --- |
| `pending` | 已受理，等待执行 |
| `applying` | 正在写配置/重启管线 |
| `succeeded` | 已生效 |
| `failed` | 执行失败，已回滚 |
| `rolled_back` | 失败后已恢复到上一版 |

`action`：`create_camera`、`update_camera`、`delete_camera`、`bind_algorithms`、`append_algorithms`、`probe_camera`。

`result`：仅 `probe_camera` 使用，见第 12 节；其他操作为 `null`。

说明：operation 建议保留 7 天（可调）。聚合模式下 operation 带 `node` 字段，表示变更落在 A 还是 B。

## 11. 健康检查

### `GET /healthz`

```json
{
  "status": "ok",
  "pipeline": "running",
  "config_revision": 42,
  "max_cameras_per_node": 40,
  "nodes": {
    "a": {"pipeline": "running", "config_revision": 42},
    "b": {"pipeline": "running", "config_revision": 41}
  }
}
```

聚合模式下 `nodes` 给出各节点状态；任一节点未运行则顶层 `pipeline` 为 `degraded`。不需要鉴权，供平台探活。顶层 `max_cameras_per_node` 为当前每节点 enabled 摄像头上限（整数）。

## 12. RTSP 探测

### `POST /v1/cameras/{id}/probe`

响应 `202`；operation 的 `result` 返回：

```json
{
  "reachable": true,
  "source_mode": "icc",
  "resolved_rtsp_url": "rtsp://user:***@host/stream",
  "resolution": "1920x1080",
  "codec": "h264",
  "fps": 25,
  "latency_ms": 320
}
```

说明：

- 只探测已配置的摄像头，不接受任意 URL，避免 SSRF。
- 推荐接入流程：`POST /v1/cameras` 时 `enabled:false` → `POST /probe` → 确认可达 → `PATCH enabled:true`。
- `resolved_rtsp_url` 会脱敏；ICC 模式下用于确认后端拼接出的地址是否正确。

## 13. Webhook（我们推给同事平台）

- 方法：`POST <同事平台回调地址>`
- Header：`Content-Type: application/json`
- Header：`X-Signature: sha256=<hex>`、`X-Timestamp: <unix_seconds>`
- 签名算法：`HMAC-SHA256(secret, f"{timestamp}.{raw_body}")`；时间戳偏差建议不超过 5 分钟。
- 响应：平台返回任意 `2xx` 视为成功；非 `2xx` 会重试。

Payload：

```json
{
  "event_id": "evt_20261023_0001",
  "schema_version": "1.0",
  "alert_type": "no_vest",
  "camera_id": "1824",
  "camera_name": "ZoneC_Outdoor_001",
  "device_code": "ICC-DEVICE-001",
  "channel_no": "1",
  "timestamp": "2026-10-23T02:15:33.12+00:00",
  "zones": [],
  "objects": [
    {
      "class": "person",
      "confidence": 0.87,
      "bbox": [840, 210, 1020, 760],
      "attributes": [
        {
          "class": "no_vest",
          "confidence": 0.5,
          "bbox": null,
          "zone": null
        }
      ]
    }
  ],
  "frame_base64": "..."
}
```

语义：

- `event_id` 在重试时保持不变，请按它去重。
- 至少一次投递，可能重复；平台侧需要幂等。
- `frame_base64` 默认携带；当前支持全局关闭（`webhook.include_frame: false`），按摄像头关闭下一版支持。
- `device_code`/`channel_no` 没配置时为 `null`。
- `zones` 为本条告警命中的区域 id 列表（沿用标定的 `RuleId`）；**未配置区域的算法恒为 `[]`**，
  表示全图判定。`objects[].attributes[].zone` 为该条属性命中的具体区域，未配区域时为 `null`。
- `alert_type: "intrusion"` 表示一次区域入侵事件：同一事件只推 1 条（人持续在场不重复推），
  区域内多人也只 1 条；请按 `event_id` 建单，勿按条数累计人数。
- `alert_type: "no_harness"` 表示 harness 安全带 VLM 判定告警；payload 额外包含 `vlm` 对象：
  `verdict`（`no_harness`/`wearing`）、`model`、`p_compliant`、`p_color`、`p_color_full`、
  `p_color_torso`、`p_style`、`confidence_no`、`wear_threshold`。该对象仅 VLM 直接判定规则携带，
  `objects[].attributes[].confidence` 取 `confidence_no`（即 `1 - p_compliant`）。
- `alert_type: "no_life_jacket"` 表示未穿救生衣检测告警；`objects` 只包含携带
  `no_life_jacket` 违规属性的 person，`objects[].attributes[].class` 为 `no_life_jacket`，
  `objects[].attributes[].confidence` 为 detector 输出的 `no_wear` 违规置信度；不携带 `vlm` 对象
  （除非该规则另行加入 VLM 复核配置）。

## 14. v1 不包含

- 新算法/新模型上传、编译、上架（走内部审核）。
- classifier 类算法按摄像头传任意阈值或 `profile`（v0.2 只支持 `cooldown_seconds` / `min_detection_count`；`no_harness`/harness 已改为 VLM 直接判定，不是 classifier profile）。
- 非 RTSP 输入（GB28181/WebRTC/推流）；ICC 和转发服务最终都需提供可拉取的 RTSP 地址。
- 单帧图片推理 API（`POST /v1/infer`）。
- 多租户自助开通；本服务单租户，分发由同事平台自己做。

## 15. 请同事确认（可忽略）

> 备注：本节为可选确认项，同事可直接忽略或不回复，不影响现有接口对接与使用；**重点关注第 3 项当前状态说明**。

1. 摄像头 `id` 继续用现有规则即可，还是希望 `id` 直接等于“设备编码_通道号”？我们建议 `id` 保持独立，`device_code`/`channel_no` 作为可选字段。
2. ICC 的 RTSP 地址拼接模板、认证方式能否提供？如果后端不拼，是否统一走转发服务的 `rtsp_url`？
3. classifier 的严格程度用 `loose`/`normal`/`strict` 三档是否够？如果不够，需要几档，是否接受 GPU 开销上升？
   - **当前状态说明：** 这三档目前只是契约预留占位（`params_schema.profile.supported=false`），生产 v0.2 **尚未实现**，传入 `profile` 会返回 `422 UNSUPPORTED_PARAM`，**当前不能有效修改算法阈值**。
   - classifier 阈值目前来自部署配置的全局值：`no_vest` 全局 `attribute_threshold=0.8`；`no_harness`（harness VLM）全局 `harness.wear_threshold=0.65`。API 暂只开放按摄像头调整 `cooldown_seconds`、`min_detection_count`、`zones`；按摄像头的 classifier 数值阈值/`profile` 档位需后续开发实现。
4. Webhook 签名密钥怎么分发？`frame_base64` 是否有大小上限或关闭需求？
5. 单节点引擎 batch 上限 64，当前每节点配额 40；实际单机计划接多少路？是否需要预留扩容空间？
6. `status.online` 按“最近 30 秒内有帧”判定是否合适？`last_alert_at` 默认持久化，是否还需要按算法拆分“每个算法最后告警时间”？
7. 状态查询频率大概多少（用于评估轮询压力）？
8. `probe` 结果里的 `resolution`/`codec`/`fps`/`latency_ms` 是否够用？

## 16. 变更记录

| 日期 | 版本 | 变更 |
| --- | --- | --- |
| 2026-10-23 | v1-draft | 初稿 |
| 2026-10-23 | v1.1-draft | 根据反馈：probe 进 v1；增加 `device_code`/`channel_no`、ICC/转发源、按摄像头参数、状态字段、Webhook 签名与 `event_id`；明确单租户 |
| 2026-10-27 | v1.2-draft | 区域限制（zones）写入契约：区域统一返回 `{id, anchor, points}`，接受平台 `RuleId/Points` 形态；`intrusion` 区域入侵与 `vacant_frames`；告警 `zones` / `attributes[].zone` 字段；交付版本 v0.2 |
| 2026-11-25 | v1.3-draft | B1 A/B 聚合模式：摄像头增加 `node`、`algorithm_count`；`GET /v1/cameras` 合并 A/B；`GET /healthz` 增加 `nodes`；A/B 算法目录一致性校验与每节点 32 路上限 |
| 2026-11-25 | v1.4-draft | B2 写路由：新建摄像头支持 `node` 自动放置；新增 `POST /v1/cameras/{id}/algorithms` 追加算法；写操作按 camera id 路由 A/B，全局串行，operation 带 `node` |
| 2026-12-14 | v1.5-draft | 每节点 enabled 上限由 32 调整为 40（`SAFETY_MAX_CAMERAS_PER_NODE`） |
| 2026-12-14 | v1.6-draft | `GET /healthz` 与 `GET /v1/cameras` 顶层增加 `max_cameras_per_node` 整数字段（`GET /healthz` 与 `GET /v1/cameras` 均已返回，交付文档同步到 40 上限） |
| 2026-12-18 | v1.7-draft | 同步生产开放接口：可绑定算法目录补齐 `intrusion` 与 `no_harness`（harness 安全带 VLM 直接判定）；`intrusion` 监测区域开放由同事平台通过 `params.zones` 自定义（含整画面示例）；摄像头阈值字段由旧名 `person_conf_threshold` 改为每路 `conf_threshold`（响应始终返回有效值）；补充按摄像头调 `cooldown_seconds`/`min_detection_count` 的告警频率说明（`GET /v1/algorithms` 参数 schema 同步带 note）、`no_harness` 的 VLM 参数/采样间隔说明、Webhook `vlm` 字段及 `max_cameras_per_node` 文档同步 |
| 2026-12-30 | v1.8-draft | 新增可绑定算法 `no_life_jacket`（救生衣识别，detector，模型 `lifejacket/lifejacket_yolo26s_ft_20261223_lr5e-5_freeze10`，违规类 `no_wear`；默认 `cooldown_seconds=120`、`min_detection_count=8`、`attribute_threshold=0.65`，全图生效）；同步 `GET /v1/algorithms` 参数 schema、算法说明、绑定示例与 Webhook `no_life_jacket` 告警语义；文档同步 `conf_threshold` 只读与 `smoking.min_detection_count` 只读说明 |
