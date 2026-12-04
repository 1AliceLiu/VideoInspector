# 告警按目标追踪确认（Per-Track Alert）

- 状态：**方案已完善（8 hit + 合规候选确认 + LOST buffer + 临界保护）；未改代码、未改配置、未实测**
- 日期：2026-12-04
- 适用规则：`no_helmet`、`no_vest`、`no_harness`、`smoking` 等按人判定的规则
- **确认条件已定：同一目标累计 8 个“明确违规”观测；连续确认合规才清零，unknown 按帧有限容忍。** 见 §6。

## 1. 背景：当前机制的问题

当前 `server/alert/manager.py::_RuleState` 是：

```text
摄像头 × 规则
```

每个规则一个 `_consecutive_hits` 计数器：

- 本帧有违规属性 → `+1`
- 本帧没有 → `-1`（不是清零，容忍偶发漏检）
- 累计到 `min_detection_count` → 报警，随后进入 `cooldown_seconds`
- 冷却结束后从 0 重新累计

当前 no_helmet 配置：

```yaml
no_helmet:
  cooldown_seconds: 60
  min_detection_count: 8
  attribute_threshold: 0.5
```

这套机制存在的问题：

1. **不是按人累计**：A 命中 4 帧、B 命中 4 帧，也会拼成 8 帧触发；报警不能表达“某个人持续违规”。
2. **摄像头级冷却会吞人**：A 触发后的 60 秒冷却期间，B 连续违规也不会报。
3. **持续性不等于当前帧**：计数器容忍间歇漏检，但并不知道“这 8 帧是不是同一个人”。
4. **误报会累计**：小目标/深色头盔的边界抖动可以凑够 8 帧，导致摄像头级误报。
5. **证据帧滞后**：告警保存的是 `frame_cache` 的 N-1 帧；判定帧是 N，`evidence` 日志会显示 `delta_fn=1`。视觉上可能出现“证据图是 helmet、判定帧是 head”的差异。

## 2. 目标

把告警语义从“这个摄像头最近 8 帧有违规”改成：

> **这个摄像头里的某个具体目标，持续处于违规状态。**

同时必须满足：

- 同一目标累计 8 个“明确违规”观测；连续确认合规才清零，unknown 按帧有限容忍；不同目标不能拼计数。
- 目标连续确认明确合规时，立即打断本次违规确认；单帧 helmet 候选不清零。
- 目标遮挡/漏检/只有追踪预测框时，不增加违规证据；短暂容忍，超时清空。
- 目标离场、轨迹失效、断流后，旧累计不能继承给**另一个目标**；只有同一目标的短时 ID 切换/离场返回，才允许在 TTL 内按时空匹配重关联。
- 冷却按 `目标 × 规则` 维护，不能因为 A 在冷却而吞掉 B。
- 保留可回退开关；tracker 不可用时退回当前行为。

## 3. 核心设计

### 3.1 状态键

```text
(source_id, track_id, rule_name)
```

- `source_id`：摄像头/管线源编号。
- `track_id`：DeepStream `nvtracker` 输出的目标 ID。
- `rule_name`：`no_helmet` / `no_vest` / ...。

不同 target、不同规则的状态完全隔离。

### 3.2 每帧观测：违规 / 合规候选 / 明确合规 / 不确定

probe 对每个 tracked person、每条活跃规则输出 `violation` / `compliant` / `unknown`；manager 再把 `compliant` 分成“单帧合规候选”和“连续确认合规”。

| probe 观测 | manager 判定 | 处理 |
|---|---|---|
| **明确违规**：同一 target 的有效 head（head conf≥0.5，中心在 person 内），且没有合格 helmet 覆盖 | `violation` | 若 `head_grace_frames > 0`，消耗 1 帧宽限，不增加；否则 `evidence_count += 1` |
| **合规候选**：单帧合格 helmet 覆盖该 head（helmet conf≥0.5，覆盖 head≥50%） | `compliant`（候选） | 不增加违规证据；`candidate_count += 1`；**不立即清零**；若 `evidence_count < confirm_hits - 1`，给 1 帧 head 宽限；若已到 7 次，下一帧 head 直接计第 8 次 |
| **明确合规**：连续 `compliant_confirm_hits` 帧合格 helmet | `compliant`（确认） | **清零** evidence/candidate/grace，重新确认 |
| **不确定**：head 漏检、遮挡、只有追踪预测框、分类器无有效输出 | `unknown` | 不增加；连续 unknown 帧超过容忍上限则清零 |

关键约束：

> **不能因为 tracker 还保留着这个人的框，就默认他仍然违规。**
> 否则只是把“摄像头级误报累计”变成“人员级误报累计”。

> **单帧 helmet 可能是误检，不能立刻清掉前面 7 次违规证据。**
> 单帧只算“合规候选”，不直接清零；未到 7 次时给 1 帧 head 宽限，已到 7 次时下一帧 head 直接计第 8 次；连续确认后才清零。
>
> 为什么 7 次时不再给宽限：已经接近确认，单帧 helmet 更可能是误检；这时给宽限会把第 8 次拖后，甚至因为人离场而丢掉，正是要避免的情况。真正戴头盔会连续出现，交给“连续 2 帧确认”处理。

### 3.3 状态机草案（已定：8 个确认 hit + 合规候选确认）

每帧观测（含 unknown）更新 `last_seen_at` / `last_bbox`；进入 LOST 后不再更新。

```text
state = {
  track_id, rule,
  status: VIOLATING | COMPLIANT | UNKNOWN | LOST,
  last_seen_at, last_bbox, # 最后观测时间/框；LOST 重关联用
  last_hit_frame,          # 上一次违规 hit 的处理帧号
  unknown_frames,
  evidence_count,          # 同一 target 的明确违规 hit 数
  compliant_candidate_hits,# 连续合格 helmet 帧数
  head_grace_frames,       # 单帧 helmet 候选后的 1 帧 head 宽限（仅 evidence<7）
  cooldown_until
}
```

每帧：

```python
if now < cooldown_until:
    return  # 该目标该规则冷却中

if observation == violation:
    if head_grace_frames > 0:
        # 单帧 helmet 候选后的第一帧 head 不计数，避免严格交替累计
        head_grace_frames -= 1
        compliant_candidate_hits = 0
        unknown_frames = 0
        return
    if evidence_count > 0 and frame_index - last_hit_frame > max_evidence_gap_frames:
        reset_evidence()       # 活跃目标长时间没有违规命中，清零
    last_hit_frame = frame_index
    unknown_frames = 0
    compliant_candidate_hits = 0
    evidence_count += 1
    if evidence_count >= confirm_hits:   # confirm_hits = 8
        报警
        cooldown_until = now + rule.cooldown_seconds
        reset_evidence()

elif observation == compliant:
    compliant_candidate_hits += 1
    unknown_frames = 0
    if compliant_candidate_hits >= compliant_confirm_hits:  # 建议 2
        reset_evidence()       # 明确合规：清零
        head_grace_frames = 0
    elif evidence_count < confirm_hits - 1:
        head_grace_frames = 1  # 未到临界点：给 1 帧 head 宽限，避免严格交替累计
    else:
        head_grace_frames = 0  # 已 7 次：单帧候选不能挡第 8 次，只有连续确认才清零

else:  # unknown
    unknown_frames += 1
    compliant_candidate_hits = 0
    head_grace_frames = 0
    if unknown_frames > unknown_grace_frames:
        reset_evidence()       # 遮挡/只有预测框，不能续命
```

`reset_evidence()` 将 `evidence_count`、`unknown_frames`、`compliant_candidate_hits`、`head_grace_frames`、`last_hit_frame` 归零；不重置 `cooldown_until`。

建议参数：

- `confirm_hits = 8`（同一 target 的明确违规 hit）
- `compliant_confirm_hits = 2`（连续 2 帧合格 helmet 才算明确合规；避免单帧误检清零）
- `head_grace_frames = 1`（只在 `evidence_count < 7` 时给；到 7 次后单帧 helmet 不再挡下一帧 head）
- `unknown_grace_frames = 6`（按处理帧计数，避免帧率/丢帧导致时间窗口失真）
- `max_evidence_gap_frames = 25`（活跃 target 超过 25 个处理帧没有违规 hit 则清零；约 2s@12.5fps，按现场 FPS 调）
- 规则原有 `cooldown_seconds`（no_helmet 当前 60s）继续使用，但按目标隔离

### 3.4 目标短暂离场 / ID 切换 / 真实离场

`nvtracker` 的目标离开画面、被遮挡、ID 切换时，不能把之前 7 次违规证据直接丢掉，也不能随便继承给另一个新目标。只有 TTL 内同 ID 恢复，或时空匹配到“同一物理目标的短时 ID 切换/离场返回”的新 track 才继承；任意不匹配的新 track 不继承。

- 目标未再被观测 → 不立即删除状态，进入 `LOST`，保留 `evidence_count`、`cooldown_until`、最后 bbox/时间，最长 `lost_track_ttl_seconds`（建议 5s）。
- 在 TTL 内重新观测到该目标（同一 `track_id` 恢复，或出现新 `track_id`）：
  - 同一 ID 直接恢复；新 ID 需空间匹配（与最后 bbox 的 IoU ≥ `reid_iou_threshold`，或中心距离 ≤ `reid_center_ratio × person 高度`），视为同一目标短时离场/ID 切换，**继承 evidence 和 cooldown**；
  - 重置 candidate/head_grace/unknown，继续累计，不要求从头 8 次；
  - 继承时把 `last_hit_frame` 设为当前帧，避免下一次 hit 被 `max_evidence_gap_frames` 清掉；离场时长由 `lost_track_ttl_seconds` 约束；
  - 不做外观 embedding 的 v1 只靠时空匹配，存在串人风险，需记录 re-association 指标。
- 超过 TTL 没有匹配到新 track：
  - 删除状态；
  - 如果 `evidence_count >= short_event_log_threshold`（建议 6），写一条 **short-event 事件日志**，记录 track、最后 bbox、evidence 数，供复查；
  - 这意味着 7 次后离场不会静默清零：先保留并尝试重关联，失败才写 short-event；
  - 默认**不发 webhook**；如确实需要“人走了也报警”，可配置 `exit_alarm_enabled=true` + `exit_confirm_hits`，但会削弱 8 次防抖，需单独评估。
- 如果 tracker 仍输出该目标的预测框，这是 `unknown` 而不是 LOST；超过 `unknown_grace_frames` 按 §3.3 清零。只有 tracker 不再输出该目标时才进入 LOST 缓存，避免把“遮挡但仍在跟踪”当成离场。
- 断流/管线重建：进程内状态会丢失；重建后 track ID 从新开始，不继承旧状态。
- 明确合规后再次违规：从零开始重新确认。

### 3.5 冷却

- 冷却键：`(source_id, track_id, rule_name)`。
- A 的冷却不能阻止 B 报警。
- 同一目标冷却结束后如果仍在违规，重新累计并可在满足条件后再次报警。
- 是否需要额外做摄像头级去重，取决于平台侧事件语义（见 §8）。

## 4. 接入点

### 4.1 引入 nvtracker

在 `server/pipeline/builder.py` 的推理链中，把 `nvtracker` 放在 **person 检测之后、其它 detector/classifier 之前**：

```text
mux → person → nvtracker → helmet / harness / vest / smoke → demux
```

- tracker 跟踪 person 对象；后续 SGIE 仍按 person 框工作。
- 使用 DeepStream 自带 `nvtracker`，不先自写追踪算法。
- 参考：<https://docs.nvidia.com/metropolis/deepstream/8.0/text/DS_plugin_gst-nvtracker.html>
- 需要新增 tracker 配置（`ll-lib-file`、tracker 尺寸、GPU ID 等），并在 A/B 两侧验证 GPU 开销。

### 4.2 ObjectMeta 增加 track_id

当前 `server/metadata.py::ObjectMeta` 没有目标 ID；`server/pipeline/probe.py` 创建 `ObjectMeta` 时也没有传。

建议扩展：

```python
@dataclass(frozen=True)
class ObjectMeta:
    class_name: str
    confidence: float
    bbox: tuple[int, int, int, int]
    attributes: tuple[AttributeMeta, ...] = ()
    track_id: int | None = None          # 新增
    rule_states: tuple[RuleObservation, ...] = ()  # 新增：每规则 violation/compliant/unknown
```

`track_id` 来自 `nvtracker` 写入的 `NvDsObjectMeta.object_id`。tracker 未启用或没有 ID 时为 `None`，退回当前摄像头级逻辑。

### 4.3 probe 输出三态

当前 probe 只把违规属性塞进 `ObjectMeta.attributes`；合规对象被隐藏，unknown 也不上报。按人确认需要 probe 对**每个 tracked person、每条活跃规则**输出一个观测状态：

- `violation`：同一 target 有有效 head（head conf≥attribute_threshold），且无合格 helmet 覆盖；
- `compliant`：同一 target 的 head 被合格 helmet 覆盖（helmet conf≥0.5 且覆盖 head 面积≥50%），或分类器明确输出合规类；manager 会要求连续 `compliant_confirm_hits` 帧才视为“明确合规”，单帧只算候选；
- `unknown`：没有足够证据（head 漏检、遮挡、只有预测框、分类器无输出）。

有效 head / 合格 helmet 必须关联到**同一个 target 的同一个头部**；不能用一个人身上的 helmet 去覆盖另一个人的 head。

这不是只加 `track_id` 就能完成，必须同时改 probe 的观测输出和 AlertManager 的输入契约。

### 4.4 AlertManager 状态机

- 新增 `_TrackRuleState`（或同类）维护 `(track_id, rule_name)` 状态。
- 保留 `_RuleState` 作为 tracker 关闭时的回退路径。
- `AlertManager.handle` 从“只处理 alert_objects”改为“消费每个 tracked person 的逐规则观测”。

### 4.5 告警 payload / 证据

- `objects` 中增加 `track_id`，便于平台/排障按人追溯。
- 证据图仍是 N-1 快照；如果按人报警，建议在证据图上标出触发目标的 track_id/bbox。
- 若要“证据帧=判定帧”，需要改现有 frame cache/取证链路；这是独立改动，不包含在本方案的最小实现里。

## 5. 需要修改的文件/测试（预估）

| 文件 | 改动 |
|---|---|
| `server/metadata.py` | `ObjectMeta` 增加 `track_id`、逐规则观测 |
| `server/pipeline/builder.py` | 推理链插入 `nvtracker`；tracker 配置 |
| `server/pipeline/probe.py` | 读取 `object_id`；输出 violation/compliant/unknown |
| `server/alert/manager.py` | 新增按 track 状态机；保留旧 `_RuleState` 回退 |
| `server/alert/rules.py` | 新增 confirm_hits / compliant_confirm_hits / head_grace_frames / unknown_grace_frames / max_evidence_gap_frames / lost_track_ttl_seconds 等配置校验 |
| `deploy/config.a.yaml`、`config.b.yaml` | tracker 开关、确认参数（默认关闭） |
| `server/alert/webhook.py` | payload 增加 `track_id`（可选/向后兼容） |
| `tests/test_probe_match.py` | 已有 head/helmet 关联测试扩展 |
| `tests/test_zones.py` | `_RuleState` 测试旁新增按 track 状态机测试 |
| `API-v1.md` / `package/README.md` | 如平台消费 `track_id`，同步契约 |
| tracker 配置文件 | 新增并纳入仓库，随镜像/部署持久化 |

## 6. 已确认：8 个确认 hit + 防抖

**决策：采用方案 A（同一目标累计 8 个确认 hit），不采用 B（墙钟连续 1.5 秒）。**

不采用 B 的原因：现场视频会丢帧/降帧，按墙钟“连续 1.5 秒”可能因为没收到帧而永远凑不齐连续违规；按“同一目标的确认 hit 数”更稳，丢帧只会延后确认，不会把真实违规判掉。

语义：

| 同一 target 的本次结果 | 尚未触发的违规累计 |
|---|---|
| **明确违规**：有效 head，且无合格 helmet 覆盖 | 增加 1 |
| **合规候选**：单帧合格 helmet 覆盖该 head | 不清零；未到 7 次时给 1 帧 head 宽限；已到 7 次时下一帧 head 直接计第 8 次 |
| **明确合规**：连续 `compliant_confirm_hits` 帧合格 helmet | **清零**，重新确认 |
| **不确定**：遮挡、漏检、只有追踪预测框 | 不增加；连续 unknown 帧超限后清零 |

### 6.1 有效 head / 合格 helmet 口径

- **有效 head**：`head conf >= attribute_threshold`（当前 0.5），head 框中心在该 target 的 person 框内；必须属于同一 track。
- **合格 helmet**：`helmet conf >= 0.5` 且覆盖该 head 框面积 `>= 50%`（沿用 `_COMPLIANT_OVERRIDE_CONF` / `_COMPLIANT_COVER`）。
- **明确违规**：有效 head 且没有合格 helmet 覆盖该 head。
- **明确合规**：该 head 连续 `compliant_confirm_hits` 帧被合格 helmet 覆盖；单帧只是合规候选，不清零。
- **不确定**：head 漏检、遮挡、只有预测框、分类器无输出，或 head/helmet 关联不足。
- 注意：有效 head 存在，但 helmet 低于阈值/覆盖不足 → 不是“明确合规”，仍按违规；低分 helmet 不能当反证。
- 单帧合格 helmet 也不能当“明确合规”；只有连续确认才清零，避免单帧误检冲掉 7 次证据。

### 6.2 行为示例

- `head → helmet → head → helmet...`：从 0 开始，单帧 helmet 只是候选；在 evidence<7 时给 1 帧 head 宽限，head 不累计 → **不报警**。
- `head × 7 → helmet（单帧）→ head`：`evidence: 7 → 7（helmet 候选）→ 8（head）→ 报警`。helmet 是候选，不清零；已到 7 次，单帧候选不再给宽限。单帧 helmet 误检不会把前 7 次冲掉。
- `head × 7 → helmet × 2 → head`：`evidence: 7 → 7（候选）→ 0（连续 2 帧确认）→ 1`；下一帧 head 只有 1 次 → 不报警。
- `head × 7 → helmet（单帧）→ head → helmet...`：第 8 个 head 已经触发；后续 helmet 不能撤销已发生的报警。只有“连续 2 帧 helmet”能在触发前清零。
- 同一 target 累计 8 个明确违规 hit（且不处于 helmet 候选宽限）：报警。
- 7 hit + unknown（≤6 帧）+ 1 hit：第 8 次报警；unknown 不增加证据。
- 7 hit + unknown（>6 帧）：清零，之后重新凑 8 次。
- `head × 7 → 走出画面`：进入 LOST，保留 5s；5s 内同 ID 恢复或同位置/高 IoU 的新 track 可继承 evidence，继续凑第 8 次；超过 5s 未回来则写 short-event 日志，默认不推 webhook。
- 视频丢帧：丢帧不产生 hit；活跃目标只在超过 `max_evidence_gap_frames` 个处理帧没有 violation 时清零；LOST 期间由 `lost_track_ttl_seconds` 管理；不要求墙钟连续。

### 6.3 建议初始参数

```yaml
tracking:
  enabled: false
  shadow: true
  confirm_hits: 8
  compliant_confirm_hits: 2
  head_grace_frames: 1
  unknown_grace_frames: 6
  max_evidence_gap_frames: 25
  lost_track_ttl_seconds: 5.0
  reid_iou_threshold: 0.3
  reid_center_ratio: 0.5
  short_event_log_threshold: 6
  exit_alarm_enabled: false
  exit_confirm_hits: 7
```

- `confirm_hits=8` 与当前阈值一致，但计数单位从“摄像头帧”改为“同一 target 的明确违规 hit”。
- `compliant_confirm_hits=2` 避免单帧 helmet 误检清掉 7 次证据；连续头盔才确认合规。
- `head_grace_frames=1` 只在 evidence<7 时给；让 `head→helmet→head→helmet` 从 0 开始不累计，同时 `head×7→helmet→head` 不给宽限，下一帧 head 直接是第 8 次。
- `unknown_grace_frames=6` 用帧数而不是秒，避免 FPS 波动/丢帧导致容忍时间不可控。
- `max_evidence_gap_frames=25` 限制活跃 target 的稀疏命中累计（按处理帧计数，约 2s@12.5fps，按现场 FPS 调）；LOST 目标没有帧可计数，才改用 `lost_track_ttl_seconds=5.0` 作为缓存上限。
- 不再使用 `max_evidence_age_seconds=5.0`：7 次后离场进入 LOST 缓存，不会被硬年龄直接清掉；只有重关联失败/超过 TTL 才结束并写 short-event。
- `short_event_log_threshold=6`：离场时至少 6 次证据才留 short-event，避免每个短轨迹都写日志。
- `exit_alarm_enabled=false`：默认离场只写日志；开启后 `evidence_count >= exit_confirm_hits`（建议 7）才补发一条 webhook，这会改变“必须 8 次”的防抖语义，需单独评估。
- 规则原有 `cooldown_seconds` 按 `(track_id, rule)` 使用；A 冷却不吞 B。

## 7. 验证计划

### 7.1 单元测试

必须覆盖：

1. A 命中 4 次 + B 命中 4 次 → **不报警**。
2. 同一 track 累计 8 次明确违规 → **只报一次**。
3. `head → helmet → head → helmet...`（从 0 开始）→ 不报警（单帧 helmet 候选 + evidence<7 时的 head 宽限）。
4. `head×7 → helmet（单帧）→ head` → `7 → 7 → 8`，第 8 次 hit 报警；单帧 helmet 不清零。
5. `head×7 → helmet×2 → head` → `7 → 0 → 1`，明确合规清零，之后只有 1 次，不报警。
6. unknown 在 6 帧内不增加、不清零；超过 6 帧清零。
7. 活跃 track 超过 `max_evidence_gap_frames` 个处理帧没有违规 → 清零。
8. track 丢失后在 `lost_track_ttl_seconds` 内同 ID 恢复，或空间匹配的新 track → 继承 evidence 并继续；不匹配的新 track 不继承。
9. track 丢失超过 TTL 且 evidence≥6 → 产生 short-event 日志，默认不推 webhook。
10. A 在冷却中，B 满足条件 → B 正常报警。
11. tracker 没有 `track_id` → 回退到当前 `_RuleState` 行为。
12. 多目标同帧：各自状态独立。
13. evidence=7 时进入合规候选 → 不给 head 宽限；连续两帧 helmet 才清零。

### 7.2 回放/旁路

- 用带多目标交叉、遮挡、进出画面的录像回放。
- 对比“当前摄像头级”与“按 track”两种报警数量、漏报、误报。
- 记录 tracker ID switch/碎片化率，作为是否可上线的门槛。

### 7.3 灰度

1. `tracking.enabled=false`：完全不改变生产行为。
2. `tracking.shadow=true`：按 track 计算但**不发 webhook**，只写日志/对比数据。
3. 单摄像头灰度：确认延迟、GPU 开销、ID switch。
4. 再扩到 A/B 部分摄像头；达到失败阈值即回退开关。

## 8. 其他待决问题

1. **参数调优**：`confirm_hits=8`、`compliant_confirm_hits=2`、`head_grace_frames=1`、`unknown_grace_frames=6`、`max_evidence_gap_frames=25`、`lost_track_ttl_seconds=5.0` 需要用真实录像调。
2. **离场策略**：默认 short-event 只记日志；是否对 evidence≥7 且离场的目标推 webhook（`exit_alarm_enabled`）需要业务确认。
3. **短时 re-association**：只靠 bbox/时间可能串人；是否引入外观 embedding，作为 v2。
4. **Webhook 语义**：一个目标一条告警，还是同一摄像头聚合多目标？平台是否接受 `track_id` 和更频繁的事件？
5. **冷却粒度**：同一目标 60 秒冷却后仍违规，是否再次报警？摄像头级是否还需要额外去重？
6. **规则范围**：先只做 no_helmet，还是一次覆盖 no_vest/no_harness/smoking？smoking 的 “compliant” 语义需要单独定义（没有烟头是否算明确合规）。
7. **Tracker 选型/配置**：NvDCF、IOU 或其它；分辨率、GPU 开销、遮挡表现。
8. **证据帧**：是否继续保持 N-1 快照，还是改为判定帧；按人报警时证据图如何标注 track。
9. **平台兼容**：`objects` 增加 `track_id` 是否影响现有消费方；是否需要 API 版本升级。

## 9. 回退

- 配置级开关：

```yaml
tracking:
  enabled: false
```

- tracker 不启用或 `track_id` 缺失时使用原 `_RuleState`。
- 代码合入后保留旧状态机与旧配置路径；回退不需要数据迁移。
- 生产回退：关闭开关并重启对应 A/B；不涉及模型/引擎重建。

## 10. 非目标

- 本方案不改变模型权重、阈值、预处理。
- 不解决 `nvtracker` 自身的 ID switch 准确率问题，只建立状态隔离和观测。
- 不改变现有证据图 1 帧滞后的实现（可作为后续独立项）。
- 本文档只记录方案；未改代码、未改配置、未实测。

## 11. 参考

- NVIDIA DeepStream `nvtracker`：
  <https://docs.nvidia.com/metropolis/deepstream/8.0/text/DS_plugin_gst-nvtracker.html>
- 当前状态机：`server/alert/manager.py::_RuleState`
- 当前 probe：`server/pipeline/probe.py`
- 当前 ObjectMeta：`server/metadata.py`
