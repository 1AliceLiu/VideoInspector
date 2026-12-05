# 告警按目标追踪确认（Per-Track Alert）

- 状态：**方案已修订；仅更新本文档，未改运行代码、未改部署配置、未实测**
- 日期：2026-12-05
- 修订：恢复临界点保护——`H×7 C H` 的第 8 次 H 仍报警；第二个有效 helmet 才清零，unknown 不解除挂起（见 §8）。
- v1 范围：仅 `no_helmet`；其它违规规则及 presence 型区域入侵保持现有状态机。
- 核心语义：**同一目标的有效违规命中达到规则阈值；有效 helmet 通常立即打断，但只剩最后一次确认时，单帧 helmet 按抖动候选处理；unknown 不加分且有硬有效期。**
- 本文中的时间初值是回放起点，不是已验证的生产参数；目标关联、推理新鲜度及性能须通过 §7 验证。

## 1. 背景与目标

当前 `server/alert/manager.py::_RuleState` 按“摄像头 × 规则”维护计数：有违规对象则 +1，无违规对象则 -1，达到 `min_detection_count` 后进入冷却。它不是严格连续帧确认，也不要求命中来自同一人。

当前 no_helmet 的 `min_detection_count=8`、`cooldown_seconds=60`、`attribute_threshold=0.5`。A 的 4 个命中帧与 B 的 4 个命中帧可能被拼成一次报警；A 报警后的摄像头级冷却也可能压制 B。

v1 改为同一轨迹内的时序确认，并约束：

- 不同目标不能拼计数、共享冷却；同一帧多人分别处理，每人每规则至多计一次。
- 同一人的有效 head / helmet 交替（未到临界点）不报警；但只剩最后一次确认时，单帧 helmet 视为抖动候选，不能直接清掉已累计的 `min_hits - 1` 次证据。
- 只追踪到人、只有预测框、缓存标签、没有收到新帧，都不构成新的违规证据。
- 已有命中必须足够新；unknown、LOST、恢复均不能延长旧证据寿命。
- tracker ID 是轨迹标识，不是人员身份的绝对证明；v1 不做跨新 ID 的证据或冷却继承。
- 违规属性和 webhook 仍只输出违规，不新增“helmet 告警”。
- 保留显式配置回退，不因某一目标缺 ID 就混入摄像头级累计。
- 缓存证据图是判定时可取得的最新缓存帧，可能是 N−k；历史出现过 N−1，不代表架构保证固定滞后一帧。

## 2. 观测语义：先解决同帧冲突，再进入计数

### 2.1 对外只输出 violation，内部保留 helmet / unknown 的区别

“只输出违规属性”可以保留；**不采用全局 compliant 候选/连续确认，但保留一个受限的临界抖动保护**：当 `evidence_count == min_hits - 1` 时，单帧 helmet 只记为候选；只有第二个 helmet 观测才清零，中间 unknown 不清挂起；若下一帧是 violation，则直接作为第 `min_hits` 次触发。不能把“没有违规属性”直接等同于“确认戴帽”：它也可能是漏检或遮挡。

probe 在完整汇总同帧检测后，对每个有效 tracked person 的 no_helmet 规则只提交一次内部观测：

| 内部观测 | 证据条件 | `ObjectMeta.attributes` 中的 no_helmet | 计数处理 |
|---|---|---|---|
| `violation` | 新鲜、有效且归属明确的 head；同一头部没有合格 helmet | 有 | 增加 1 |
| `helmet` | 新鲜、有效且明确属于该目标头部的 helmet，包括满足条件的 head/helmet 冲突 | 无 | 通常**立即清零**；若 `evidence_count == min_hits - 1`，单帧只记为抖动候选，第二个 helmet 才清零（unknown 不清挂起）；下一帧 violation 直接触发 |
| `unknown` | 无足够新鲜证据、归属不清、遮挡、仅预测框或检测未执行 | 无 | 不增加，也不刷新证据时效；unknown 本身不清除临界挂起（挂起由第二个 C、gap/age 过期、区域退出、轨迹终止或冷却清理） |

`helmet` 是内部穿戴观测，不是新增违规属性或告警类型；无需在 webhook 中输出“合规对象”。这一区分只服务于正确的时序确认与排障。

**同帧 head + 合格 helmet：按 helmet 处理，不输出 no_helmet；非临界时清零待确认累计，临界时只记抖动候选。**不能先把 head 送入 manager 触发，再处理同帧 helmet。

### 2.2 有效检测与归属

- head 的置信度门限沿用该规则的 `attribute_threshold`，当前为 0.5。
- 同一头部同时有 head / helmet 时，沿用 helmet conf ≥ 0.5 且覆盖 head 面积 ≥ 50% 的冲突抑制门限。
- **仅有 helmet、没有 head 也可以输出内部 `helmet`**，前提是能够独立确认它属于该目标头部；不能要求裸头 head 框必然同时存在。
- head 与 helmet 必须关联到同一人的同一头部。手持头盔、旁人的头盔、一个 person 框内落入的旁人 head 不能直接拿来判断本人的穿戴。
- “中心点落在 person 框内”不是多人重叠时充分的归属规则。关联需一对一；存在竞争候选、多个头部或无法消解的归属冲突时输出 unknown，不让同一部件框被多个目标重复使用。
- helmet 不达门限或未覆盖对应 head，不能压制一个归属明确的有效 head；若连归属也不确定，则是 unknown，而非明确违规。
- helmet-only 的头部位置关联方法及空间阈值，须结合现有 person/head/helmet 框制定并用标注回放验证；未验证前不得宣称上述输入契约已实现。

一般单帧有效 helmet 立即打断，避免把矛盾观测解释成持续违规；但当只剩最后一次确认时，单帧 helmet 更像抖动/误检，改为“第二个 helmet 才清零（中间 unknown 不打断）”。代价是临界单帧误检不会再清掉前 7 次证据，须通过回放量化，而不能只凭“已到 7 次”推断 helmet 一定错误。

## 3. 按目标状态与有效期

### 3.1 状态键和阈值

进程内状态键为：

```text
(stream_epoch, source_id, track_id, rule_name)
```

- `stream_epoch` 在流重置、tracker 重置或管线重建时变化，防止帧号或数值 ID 复用。
- `track_id` 为有效的 tracker 原始 ID；`rule_name` 保留内部规则名，包括按摄像头生成的规则。
- no_helmet 规则识别须使用现有基础算法映射，不能只比较内部名称是否恰好等于 `no_helmet`，遗漏 `__cam__...` 规则。
- 确认次数直接使用 `rule.min_detection_count`，当前 no_helmet 为 8；不另加一个全局 `confirm_hits` 覆盖现有配置。
- 按摄像头配置的阈值继续生效。no_vest 的 15、no_harness 的 5、smoking 的 3 等现有阈值不因本方案改变。

### 3.2 证据数量与新鲜度分开约束

采用“有效 hit 数量确认”，不改成固定的墙钟连续 1.5 秒；但**不采用墙钟连续确认，不等于旧证据可以无限保留**。

每个目标规则保存：

- `evidence_count`、`first_hit_at`、`last_hit_at`：本段真实违规证据。
- `last_frame_number`：同一流 epoch 下去重，重复或倒退帧不能再次计数。
- `cooldown_until`：通知冷却，与证据是否清零分开。

时效使用本进程单调时钟：

1. `now - last_hit_at > max_evidence_gap_seconds`：距离最后真实 hit 过久，清零。
2. `now - first_hit_at > max_evidence_age_seconds`：整段累计过旧，清零。
3. 下一观测到达时，**先检查过期，再处理本帧**；没有帧时由现有健康检查/清理节拍驱动同一过期检查。
4. unknown、预测框、LOST 恢复、元数据重复挂载均不得改写真实 hit 的时间。
5. helmet（非临界单帧立即结束；临界需第二个 C 才结束，unknown 不清挂起）、区域退出、已确认轨迹终止会结束待确认累计；均不取消仍有效的通知冷却。

两个时间初值暂取 1.0 秒和 5.0 秒，仅用于回放。固定帧数不能固定实际容忍时间；完全无帧时更不会推进帧计数。低 FPS 下能否在有效期内取得足够 hit，必须列入验收，不能宣称降帧永远只会延迟报警而不会影响确认。

### 3.3 最小语义参考

以下代码仅用于说明单个目标规则的计数、去重、过期与冷却顺序，不是运行代码。输入已完成目标归属、区域门控和推理新鲜度检查；helmet / head 同帧冲突也已在 probe 解决。

```python
def new_state():
    return dict(evidence_count=0, first_hit_at=None, last_hit_at=None,
                last_frame_number=-1, cooldown_until=0.0,
                critical_helmet_pending=False)


def reset_evidence(state):
    state.update(evidence_count=0, first_hit_at=None, last_hit_at=None,
                 critical_helmet_pending=False)


def expire_evidence(state, now, max_gap_seconds=1.0, max_age_seconds=5.0):
    if state["evidence_count"] and (
        now - state["last_hit_at"] > max_gap_seconds
        or now - state["first_hit_at"] > max_age_seconds
    ):
        reset_evidence(state)


def advance(state, observation, now, frame_number, min_hits=8,
            cooldown_seconds=60.0, max_gap_seconds=1.0, max_age_seconds=5.0):
    expire_evidence(state, now, max_gap_seconds, max_age_seconds)
    if frame_number <= state["last_frame_number"]:
        return False
    state["last_frame_number"] = frame_number
    if now < state["cooldown_until"]:
        reset_evidence(state)
        return False
    if observation == "helmet":
        if min_hits > 1 and state["evidence_count"] == min_hits - 1:
            # 只剩最后一次确认：单帧 helmet 只作抖动候选；
            # 第二个 helmet 才清零，中间 unknown 不清除挂起
            if state["critical_helmet_pending"]:
                reset_evidence(state)
            else:
                state["critical_helmet_pending"] = True
        else:
            reset_evidence(state)
        return False
    if observation != "violation":
        # unknown 本身不增加、也不清除临界挂起；挂起由第二个 C、gap/age 过期、区域退出、轨迹终止或冷却清理
        return False
    state["critical_helmet_pending"] = False
    if not state["evidence_count"]:
        state["first_hit_at"] = now
    state["last_hit_at"] = now
    state["evidence_count"] += 1
    if state["evidence_count"] < min_hits:
        return False
    state["cooldown_until"] = now + cooldown_seconds
    reset_evidence(state)
    return True
```

`reset_evidence()` 不改变冷却、帧去重记录或轨迹身份。冷却期间继续消费观测、维护目标生命周期和过期状态，但不积累供冷却结束后立即触发的 hit。通知是否已成功投递，沿用现有策略；VLM 拒绝、失败或 webhook 失败不得被误记为已成功通知。

### 3.4 unknown、LOST、恢复与冷却

- 有有效 ID 但只剩预测框，或头部证据缺失：unknown。不再输出该 ID：LOST。这只是可见性区别，二者的证据有效期都由 §3.2 约束。
- 同一 epoch、同一未被终止的轨迹 ID 短暂恢复：先查证据是否过期；没有过期才可继续。恢复本身不增加 hit，也不刷新 `first_hit_at` / `last_hit_at`。
- **新 ID 一律从零开始**；不按 IoU、中心距离或“出现在相同位置”继承 evidence 或 cooldown。
- 确认轨迹终止后，清除违规证据。冷却记录按原键保留至 `cooldown_until`，不能因为证据过期或 LOST 几秒就一起删掉。
- 已无证据、无有效冷却且目标不活跃的状态才可回收。定期清理，记录状态数量与内存占用，避免长期积累。
- 同一轨迹在 60 秒冷却期间返回，仍受其冷却约束；冷却结束后从零重新确认。A 的冷却不影响 B。
- 轨迹 ID 变化或流 epoch 变化后，v1 无法保证识别出“同一物理人返回”，因此不能承诺跨轨迹的人员级 60 秒去重；这不是借用旁人 cooldown 的理由。
- v1 不做不足 8 次的离场补报警，也不增加专用 short-event / exit-alarm 配置。清零和丢失原因保留在常规诊断日志中。

### 3.5 区域门控

- 只有规则适用区域内的有效观测才参与该目标规则的确认。
- 明确离开适用区域时，清空该规则待确认累计；再次进入从零开始，不继承区域外的违规 hit，冷却仍按原键保留。
- 若同一规则有多个独立告警区域，跨区域移动也不拼接累计；区域切换时重新确认，并保留准确的 zone 信息。
- 不能确认区域归属的预测框不产生违规 hit，按 unknown 的时效处理。
- presence 型区域入侵继续使用现有 `_PresenceState`，不改成按人报警。

## 4. 接入与数据契约

### 4.1 tracker 位置与现有推理的副作用

候选管线为：

```text
mux → person → nvtracker → helmet / harness / vest / smoke → demux
```

使用 DeepStream 自带 nvtracker，不先自写追踪器。新增配置包含 low-level library/config、尺寸、GPU 与目标容量；配置文件及部署挂载必须位于仓库内。

**该插入位置尚不能视为“只多一个 ID”。**tracker 位于上游时，nvinfer 的二级分类器可按 ID 缓存结果；一次推理输出可能在后续帧重复携带。即使 v1 只改 no_helmet 的告警状态，现有 vest/harness 等规则仍可能受影响。

实现前须验证：

- 按实际 SDK 和生成的 INI 明确二级分类器重推理、异步挂载及缓存策略，不能只假设 `interval=0` 就解决一切。
- 不改变模型权重和置信度门限；若无法保证其它规则输入语义不变，就隔离验证管线或调整接入方式，而不是直接上线此候选拓扑。
- tracker-only 对象的检测 `confidence` 可能为 -0.1；现有 person 置信度过滤不能把它静默跳过后又误认为“不存在”。需保留有效轨迹的可见性信息，输出 unknown，不把 tracker_confidence 当成新的 person/head 检测置信度。
- tracker 选型、确认轨迹条件、ID switch、容量及 GPU 开销必须用真实多目标场景测量。

### 4.2 ObjectMeta 与逐规则观测

`ObjectMeta.attributes` 仍只携带违规属性。内部补充 `track_id` 及 no_helmet 的逐规则观测，观测至少能回溯：

- 内部 `rule_name`、`violation | helmet | unknown`、zone。
- source frame number / PTS、对应检测是否在本帧真实执行、证据来自哪个检测帧。
- 冲突抑制、部件归属不明、仅预测、未推理等原因。

这些是内部决策证据，不等于全部扩充 webhook。不能通过“属性列表为空”猜测 helmet；也不能把挂载的缓存标签或重复帧计成多个 hit。每个目标每规则每个新鲜检测帧至多一次有效观测。

### 4.3 ID 有效性与模式切换

- `object_id` 未跟踪时可为 `UNTRACKED_OBJECT_ID = 18446744073709551615`，不只是 None；0 则可以是有效 ID。
- 启用按目标模式时，无效/缺失 ID 的对象不进入 no_helmet 累计，记录健康指标；不能把所有哨兵 ID 当成同一人。
- 不能对单个缺 ID 对象临时启用旧摄像头级累计，否则会重新引入跨人拼数，并与按人路径重复报警。
- `tracking.enabled=false` 时不插入 tracker，整条管线保持旧路径；启用时，no_helmet 只走按目标路径，其它规则保留旧路径。
- tracker 初始化失败、持续不可用时明确报错/暴露健康状态，由显式关闭开关并重启来回退；v1 不静默切换。
- 配置回退、流重置或管线重建时更新 epoch 并清空旧会话状态，不把旧 ID 搬到新管线。

### 4.4 payload、证据图与 VLM

- payload 实际在 `server/alert/manager.py::_send_payload` 组装，`webhook.py` 主要负责发送；不要只改后者。
- 告警 `objects` 只包含本次达到阈值的触发目标，不夹带同帧未确认的人。加入可选 track_id，并携带流 epoch；平台用 camera_id + epoch + track_id 解释轨迹，不把它当跨重启的人员身份。
- tracker ID 是 uint64；内部保留整数，JSON 对外用十进制字符串，避免 JavaScript 安全整数范围造成 ID 丢精度。兼容性须覆盖严格 schema 消费方。
- 记录判定帧、证据缓存帧的 frame number / PTS、实际差值、累计次数与确认起止时间。缓存图不保证固定 N−1，也不会作为图片反向参与 hit 计数。
- 不能把判定帧 N 的 bbox / track_id 直接画到 N−k 图片上并宣称已定位同一人。标框或按人裁剪必须使用该图片同帧的目标映射；没有映射时不伪造匹配。
- no_helmet 的 VLM 若启用，必须复核同一触发目标；取不到可信同帧目标时，标记复核不可用并沿用既有 fail_open/fail_closed 策略，不裁另一个人充当该目标。
- 当前吸烟连拍按固定 bbox 采样、不跟随 ID，v1 不扩展 smoking。将来推广前须先保证每帧裁剪与同一目标关联。
- “证据图严格等于判定帧”仍非 v1 目标，但实际帧差、身份关联失败和复核不可用必须可见。

## 5. 预计实现改动范围

本次只修改本文档；下表是后续实现清单，不代表代码已完成。

| 文件/契约 | 后续改动 |
|---|---|
| `server/metadata.py` | 可选 track_id、内部逐规则观测及新鲜度/区域证据 |
| `server/pipeline/builder.py` | tracker 可控接入；验证 SGIE 缓存/推理节奏及其它规则不回归 |
| `server/pipeline/probe.py` | ID 校验、同帧 helmet 优先、一对一头部归属、三态观测及区域门控 |
| `server/alert/manager.py` | no_helmet 按轨迹确认、过期清理、冷却独立保留、payload 和 VLM 关联 |
| `server/config.py` | tracking 开关、时间边界与 tracker 配置校验 |
| `server/alert/rules.py` | 复用原 min_detection_count / cooldown_seconds，避免另建确认次数来源 |
| `server/api/config_store.py` | 核对现有按摄像头参数、生成规则映射及有效配置展示；v1 不新增确认次数 API |
| `server/pipeline/frame_cache.py` | 缓存帧元信息及同帧目标映射，避免错误画框/裁剪 |
| `deploy/config.a.yaml`、`deploy/config.b.yaml`、tracker 配置 | 默认关闭；配置随仓库及部署持久化，验证后才能改生产 |
| `tests/test_probe_match.py`、`tests/test_zones.py` | 观测、目标隔离、区域、时效、冷却与旧状态机回归 |
| `tests/test_api_package.py`、`tests/test_api_multi.py`、`tests/test_vlm_review.py`、`tests/test_webhook.py` | 参数生效、ID 序列化、目标/证据/VLM 关联及兼容性 |
| API / package 文档 | 对应新增 payload 字段、轨迹作用域与兼容性约定 |

## 6. 配置与行为示例

建议用于离线回放的初值：

```yaml
tracking:
  enabled: false
  shadow: true
  max_evidence_gap_seconds: 1.0
  max_evidence_age_seconds: 5.0

rules:
  no_helmet:
    min_detection_count: 8
    cooldown_seconds: 60
    attribute_threshold: 0.5
```

- enabled=false 优先于 shadow；真正执行按轨迹旁路时需 enabled=true。
- 时限必须是有限正数，max_age 不小于 max_gap；其它计数、阈值继续走原有规则校验。
- 临界保护固定为“第二个 helmet 观测才清零（unknown 不打断挂起）”，不新增 compliant_confirm_hits / head_grace_frames 配置；也不增加跨 ID bbox 重关联或离场补报参数。
- 时间初值须与现场最低有效检测 FPS、确认延迟一起标定；不得直接当作生产承诺。

令 H=有效违规、C=有效 helmet、U=unknown；下面均假设同一轨迹、无冷却，且证据未过期。C 在 `evidence_count == min_hits - 1` 时不能单独清零，只有第二个 C（U 不打断挂起）才清零，期间出现 H 直接触发第 `min_hits` 次：

| 输入 | 预期 |
|---|---|
| A 的 H×4 + B 的 H×4 | 两人各为 4，不报警 |
| H×8 | 第 8 次确认触发，随后进入该目标规则的冷却 |
| H C H C… | 每次 C 清零，不报警 |
| H×6 C H | 6 → 0（未到临界，C 仍清零）→ 1，不报警 |
| H×7 C H | 7 → 7（单帧 C 记为抖动候选）→ 8，第 8 个违规 hit（序列第 9 帧）触发报警 |
| H×7 C C H | 7 → 7 → 0（第二个 C 清零）→ 1，不报警 |
| H×7 C U H | 7 → 7（C 挂起）→ 7（U 保留挂起、不加分）→ 8，仍报警 |
| H×7 C U C H | 7 → 7（挂起）→ 7（U 保留）→ 0（第二个 C）→ 1，不报警 |
| H C U H C U… | C 已清零，U 不能恢复旧累计，不报警 |
| H×7 U H | 只有同时满足 gap / age 边界才会成为第 8 次，否则从 1 开始 |
| H×7 后长时间无帧，再来 H | 先清过期证据，本次为 1，不报警 |
| A 的 H×7 后 B 以新 ID 出现在同位置 | B 从 0 开始，本次最多为 1，不继承 |
| 同一 ID 在冷却期间离场后返回 | 冷却记录仍在，不提前重报 |
| 同帧有效 head + 合格 helmet | 只提交 C，不输出 no_helmet，不触发 |

## 7. 验证计划

### 7.1 文档内语义自检

以下断言可与 §3.3 的 Python 参考一并执行；只验证文档的计数语义，不代表 DeepStream 集成已通过。

```python
def simulate(sequence):
    state = new_state()
    alerts = []
    for frame_number, observation in enumerate(sequence, 1):
        if advance(state, observation, frame_number / 10, frame_number):
            alerts.append(frame_number)
    return state, alerts


assert simulate(["violation"] * 8)[1] == [8]
assert simulate(["violation", "helmet"] * 20)[1] == []
assert simulate(["violation"] * 6 + ["helmet", "violation"])[1] == []
assert simulate(["violation"] * 6 + ["helmet", "violation"])[0]["evidence_count"] == 1
assert simulate(["violation"] * 7 + ["helmet", "violation"])[1] == [9]
assert simulate(["violation"] * 7 + ["helmet", "helmet", "violation"])[1] == []
assert simulate(["violation"] * 7 + ["helmet", "unknown", "violation"])[1] == [10]
assert simulate(["violation"] * 7 + ["helmet", "unknown", "helmet", "violation"])[1] == []
assert simulate(["violation"] * 7 + ["helmet"] + ["unknown"] * 20)[1] == []
assert simulate(["violation", "helmet", "unknown"] * 20)[1] == []

state, alerts = simulate(["violation"] * 7 + ["helmet", "unknown"])
assert alerts == []
assert state["evidence_count"] == 7
assert state["critical_helmet_pending"] is True

state, _ = simulate(["violation"] * 7)
assert not advance(state, "violation", 10.0, 8)
assert state["evidence_count"] == 1

state = new_state()
assert not advance(state, "violation", 0.0, 1)
assert not advance(state, "violation", 0.1, 1)
assert state["evidence_count"] == 1
```

后续单测还必须覆盖：

1. helmet-only、head-only、同帧双框、低分/覆盖不足 helmet、手持头盔、多人交叉与头部一对一归属。
2. 临界 helmet：H×6 C H 不报警（低计数边界），H×7 C H 报警，H×7 C C H 不报警，H×7 C U H 仍报警，H×7 C U C H 不报警；早期 H C H C 不报警。插入 unknown 不能把本应不报警的早期 H/C 序列变成报警；只有预测框、缓存标签、未执行推理都不得增加 hit。
3. 同一帧重复/倒退、流 epoch 重置、哨兵 ID、None、有效 ID=0、uint64 字符串往返无损。
4. gap / age 的恰好边界与超限；完全无帧、反复 LOST/恢复、unknown 混入，都不能刷新真实 hit 时间。
5. 预测框 unknown 与无输出 LOST 采用相同证据失效边界；轨迹终止不能复活累计。
6. 冷却期间继续维护观测，证据回收不删除有效冷却；A 冷却不压制 B，冷却结束后从零确认。
7. 新 ID 不继承任何旧轨迹累计；对同 ID 错误续接的风险用标注回放评估，不能只靠单测宣称解决。
8. 区域退出/重入/切换不拼数，presence 行为不变；按摄像头 min_detection_count 和生成规则确实生效。
9. 启用/关闭/旁路模式不混跑两套 no_helmet 报警；不影响其它规则的标签新鲜度与阈值。
10. payload 只包含触发目标，缓存帧 bbox/ID 关联正确，VLM 不裁别人，复核不可用与发送失败可追溯。

### 7.2 回放与上线门槛

- 固定标注录像和配置基线，覆盖远小目标、深色头盔、交替检测、helmet-only、遮挡、交叉、离场返回、低 FPS 和卡顿。
- 以“同一目标的违规事件”标注评估误报、漏报和确认延迟；不能把报警数量下降当作准确率提高。
- 标注身份后测 ID switch / 碎片化和错误归属；线上 raw ID 变化次数不能直接当作真实 ID switch 率。
- 记录各路有效检测 FPS、延迟分位数、GPU/显存、状态数量、VLM/发送并发及失败率。
- 上线前固定允许的误报/漏报、延迟、最低 FPS 和资源预算，并据此填写明确的停止/回退阈值；未给出或未达到门槛不得扩大灰度。

### 7.3 旁路、灰度与回退

1. 首先用录像或独立旁路管线启用 tracking + shadow，只产出按轨迹日志，不发送新 webhook。
2. 不将“在原生产链插入 tracker，但不发新 webhook”称为无侵入旁路；SGIE 缓存、bbox 和资源竞争都可能改变旧规则行为。
3. 验证其它规则和取证/VLM 未回归后，才对单摄像头开启新 no_helmet 通知，再逐步扩大 A/B 范围。
4. 达到约定失败阈值立即停止扩大变更；在已有授权范围内关闭 enabled 并重启对应管线，恢复不插 tracker 的旧路径。
5. 回退不涉及模型/引擎重建或数据迁移，但会重置轨迹和进程内告警状态，不能承诺跨重启继续人员冷却。

## 8. 本次修订与取舍

本节取代旧稿相应规则，保留更正原因，避免后续又把旧逻辑作为既定约束实现：

- **恢复受限的临界抖动保护**：当 `evidence_count == min_hits - 1` 时，单帧 helmet 只记候选，第二个 helmet 观测才清零（unknown 不打断挂起）；下一帧 violation 直接作为第 `min_hits` 次触发。早期 helmet 仍单帧清零，保持 H C H C… 不报警；不恢复全局“合规候选后跳过一帧 head”的宽限。
- unknown 本身不清除临界候选，也不增加 hit；第二个 C、gap/age 过期、区域退出、轨迹终止或冷却会清除挂起。因此 C U H 仍按第 8 次触发，C U C 仍算第二个 helmet 并清零。
- 同帧冲突先归为 helmet；非临界单帧有效 helmet 立即清零，临界时需第二个 helmet 观测（unknown 不打断）确认；不引入全局连续两帧 compliant 机制。
- helmet-only 不再被定义为必然 unknown；须先实现可信的头部归属。
- hit 数量确认与真实时间过期并存；取消“处理帧数能保证实际时间稳定”的错误解释，恢复也不得伪造最新 hit。
- 删除 bbox/中心距离跨新 ID 继承、short-event 专用阈值与 exit-alarm 分支，避免 v1 在身份不可靠时拼证据或降低确认门槛。
- 证据有效期与冷却生命周期分开；缓存图由固定 N−1 的假设改为实际帧差观测。
- 原稿的所有规则推广、头部关联阈值、tracker 配置和性能结论均未实测，不能因文档写了“已定”就视为通过验证。

## 9. 待验证与后续范围

- helmet-only 头部关联的可执行方法、阈值和数据集；临界单帧 helmet 抖动保护（7 次后单帧 C 不清零、下一 H 直接触发）的误报/漏报取舍，以及第二个 helmet 误检导致 7 次累计被清零、低计数下单帧 helmet 仍会清零的边界。
- 实际 SDK/绑定下的新鲜推理标记、SGIE 缓存策略、tracker 配置及其它规则兼容性。
- gap / age 初值与最低有效 FPS、误报/漏报及确认延迟的联合标定。
- 平台对逐目标通知、uint64 字符串 ID、epoch 与可选证据字段的兼容性。
- 后续若扩展 no_vest/no_harness，需先解决当前读取链路无法可靠取得合规分类输出的问题；不能把无标签当合规。
- 后续若扩展 smoking、跨 ID/跨镜头身份关联、离场补报或证据帧严格同步，分别评估和授权，不塞入 v1。

## 10. 非目标与剩余风险

- 本次不修改运行代码、部署配置、模型权重、门限或预处理，也不执行生产变更。
- v1 不解决 tracker 内部 ID switch、同 ID 串人或模型持续误判；按 ID 隔离不等于真实身份绝对正确。
- 临界单帧 helmet 被当作抖动，可能让“真实短暂合规”被计入违规；这是为不丢第 8 次证据做的取舍。
- 不承诺跨轨迹、跨管线重启的人级去重，也不因少了一次 hit 就补发不足阈值的报警。
- 不把截图再推理的结果当成原判定帧结果，不把“已有追踪框”当成持续违规证据。
- 文档内自检不替代标注回放、DeepStream 实测和现场标定。

## 11. 参考

- NVIDIA nvtracker：<https://docs.nvidia.com/metropolis/deepstream/8.0/text/DS_plugin_gst-nvtracker.html>
- NVIDIA nvinfer（tracker 上游时的二级分类缓存）：<https://docs.nvidia.com/metropolis/deepstream/8.0/text/DS_plugin_gst-nvinfer.html>
- NVIDIA ObjectMeta（未跟踪 ID、检测/追踪置信度）：<https://docs.nvidia.com/metropolis/deepstream/8.0/sdk-api/struct__NvDsObjectMeta.html>
- 当前规则/状态机：`server/alert/rules.py`、`server/alert/manager.py`
- 当前观测/元数据/取证：`server/pipeline/probe.py`、`server/metadata.py`、`server/pipeline/frame_cache.py`
- 当前 VLM：`server/alert/vlm_review.py`
- 现场绑定与 class0-only 记录：`notes/deepstream-metadata-exploration.md`
