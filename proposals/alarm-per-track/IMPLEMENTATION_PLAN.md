# 按轨迹告警确认：测试与实施方案

- 编制日期：2026-12-05（Asia/Hong_Kong，UTC+08:00）。
- 适用仓库：`C:\Users\admin\Desktop\projects\VideoInspector`。
- 核对基线：`a3782455edd0db975236c28ad6197275476e4f40`；开始整理时工作区无改动。下列行号均对应此基线，实施前须重新核对。
- 依据：[可行性评估与语义修订](README.md)，特别是 §3、§4、§7、§8。结论是**可分层实现，但观测归属、SDK 行为、生命周期、取证与负载规格必须先通过验证**，不代表具备直接上线条件。
- 本次交付：只新增本方案 Markdown；不修改代码、现有测试、原有 proposals 文档、配置或部署，不执行生产变更。文中的拟新增模块、测试、开关和命令均为后续工作，除明确列出的内存核对结果外，不能视为已实现或已通过。

## 1. 目录、源码与现有契约核对

### 1.1 文档位置

整理前 `proposals/` 已有如下目录，因此本方案与原评估同目录保存，不覆盖 README：

```text
proposals/
├── alarm-per-track/
│   └── README.md
├── video-integrity/
│   └── README.md
└── vlm-review/
    ├── README.md
    ├── v3-architecture.md
    └── 现有评估脚本、测试及 patch
```

### 1.2 核对索引

| 核对对象 | 基线入口与行号 | 已证实的现状及实施约束 |
| --- | --- | --- |
| 旧 violation 状态机 | [manager.py:37](../../server/alert/manager.py#L37)、[manager.py:58](../../server/alert/manager.py#L58) | `_RuleState` 按摄像头规则累计；空帧减 1，并非严格连续命中。内部读取 `time.monotonic()`；不能直接拿它充当独立的按轨迹纯状态模块。 |
| presence 状态机 | [manager.py:85](../../server/alert/manager.py#L85)、[manager.py:206](../../server/alert/manager.py#L206) | `_PresenceState` 按区域占用事件工作；保留它及其它规则的 `_RuleState`。 |
| 告警入口与分发 | [manager.py:219](../../server/alert/manager.py#L219)、[manager.py:262](../../server/alert/manager.py#L262)、[manager.py:523](../../server/alert/manager.py#L523) | `handle()` 过滤违规属性，`_trigger()` 调度，`_send_payload()` 组装 payload；只修改 webhook 发送器无法完成逐目标告警。 |
| 探针到 manager | [probe.py:162](../../server/pipeline/probe.py#L162)、[probe.py:284](../../server/pipeline/probe.py#L284)、[probe.py:291](../../server/pipeline/probe.py#L291) | 目前输出 `ObjectMeta`，不携带轨迹 ID/三态观测；缓存三元组解包后调用 `manager.handle()`。 |
| 观测空间匹配 | [probe.py:74](../../server/pipeline/probe.py#L74)、[probe.py:321](../../server/pipeline/probe.py#L321) | helmet 覆盖门限均为 0.5；逐人中心点匹配，无全帧一对一竞争仲裁；结果只有违规置信度或 `None`。 |
| person 过滤 | [probe.py:203](../../server/pipeline/probe.py#L203) | 当前先按 person 检测置信度过滤；接入 tracker 后要区分预测对象和新检测，不能静默丢掉轨迹可见性。 |
| 帧缓存 | [frame_cache.py:88](../../server/pipeline/frame_cache.py#L88)、[frame_cache.py:105](../../server/pipeline/frame_cache.py#L105)、[frame_cache.py:124](../../server/pipeline/frame_cache.py#L124) | `latest_with_meta(source_id)` 返回 `None` 或 `(EvidenceFrame, frame_number, buffer_pts)`；缓存写入是加锁替换，当前没有同帧轨迹映射。 |
| 无帧时的巡检节拍 | [health.py:82](../../server/pipeline/health.py#L82)、[health.py:93](../../server/pipeline/health.py#L93)、[health.py:129](../../server/pipeline/health.py#L129) | probe 调用 `record()`，独立 `source-health` 线程巡检；现有 health 锁只保护其健康数据，不保护新增轨迹状态。 |
| 共享数据与规则 | [metadata.py:30](../../server/metadata.py#L30)、[rules.py:34](../../server/alert/rules.py#L34) | 复用 frozen `ObjectMeta` 与 `RuleConfig`；后者已有确认次数、冷却、区域和对外算法名，不能另建一套阈值来源。 |
| 管线与线程池 | [builder.py:95](../../server/pipeline/builder.py#L95)、[builder.py:219](../../server/pipeline/builder.py#L219) | 当前推理链未插入 tracker；`max_workers=2` 是 webhook 编码池，不是 VLM 全局并发上限。 |
| VLM 与画框 | [manager.py:295](../../server/alert/manager.py#L295)、[manager.py:383](../../server/alert/manager.py#L383)、[manager.py:483](../../server/alert/manager.py#L483) | 触发后新建 VLM daemon 线程；PPE 可重新取 latest 帧并使用触发 bbox；证据画框使用传入对象 bbox，必须补齐同帧同人保证。 |
| SDK 基线 | [Dockerfile:17](../../deploy/Dockerfile#L17)、[README:389](README.md#L389) | Dockerfile 声明 `nvcr.io/nvidia/deepstream:9.0-triton-multiarch`，原评估引用 8.0 文档；这是声明基线与参考版本差异，不能据此声称现场运行镜像已核实。 |

已搜索缓存调用方：`server/pipeline/probe.py:295`、`server/alert/vlm_review.py:201`、`server/alert/vlm_audit.py:102,146`，以及 `tests/test_vlm_review.py:51` 的 fake cache；`proposals/vlm-review/vlm_review.py:72` 和其测试也使用此接口。实现阶段只同步必要的运行调用方与测试；原 proposals 文件保留为历史材料，通过维持兼容契约避免破坏它们。

源码中的“连续帧”“已渲染”“约一帧滞后”等注释不能替代实际数据契约：本方案以函数实现和帧元信息为准，不承诺缓存固定为 N−1。

## 2. 冻结的业务语义与验收不变量

### 2.1 范围与输入

v1 仅改 `no_helmet`。其它 violation 规则、presence 区域入侵、模型权重和业务置信度门限保持原语义。按摄像头生成的 `__cam__...` 规则仍按内部 `rule_name` 隔离状态，通过现有基础算法映射识别 no_helmet，不能只比较内部名称。

状态键固定为 `(stream_epoch, source_id, track_id, rule_name)`。内部 `track_id` 保留整数，外发使用十进制字符串；`0` 是有效 ID，`None` 与未跟踪哨兵 `18446744073709551615` 不能进入计数。不同目标、不同 source、不同规则、不同 epoch 均不得拼证据或借用冷却；新 ID 不继承相同位置旧 ID 的状态。

| 符号 | 内部观测 | 前提与效果 |
| --- | --- | --- |
| H | `violation` | 本帧真实执行检测、新鲜且明确归属于该 tracked person 的有效 head，无同头合格 helmet；最多增加 1 次 hit。 |
| C | `helmet` | 新鲜且明确属于同一人头部的合格 helmet，包括可信 helmet-only；仅作为内部反证，不新增 helmet 告警/违规属性。 |
| U | `unknown` | 未检出、遮挡、仅预测、未执行推理、缓存标签或归属冲突；不增加 hit，不刷新真实 hit 时间。 |

区域外、区域切换、轨迹终止和 source reset 使用明确的生命周期/区域事件；不能全部折成 U，否则会保留本应清掉的累计。同帧 H/C 冲突必须先在观测层归为 C，再进入状态机，不能先触发 H。

### 2.2 临界规则：不得退回任意 helmet 清零

确认阈值读取 `RuleConfig.min_detection_count`，示例为 8；冷却读取 `cooldown_seconds`，示例为 60 秒。以下序列均以同一有效轨迹、无冷却、证据未过期为前提：

| 序列 | 必须得到的结果 |
| --- | --- |
| H×8 | 第 8 帧触发一次，清空待确认累计，进入该目标规则的冷却。 |
| H C H C…；H×6 C H | 早期 C 立即清零；后者结束时计数为 1，不报警。 |
| **H×7 C H（`H*7 C H`）** | 第一个 C 只设置 `critical_helmet_pending`，保留 7 次证据；随后 H 是第 8 个 hit，在序列第 9 帧报警。 |
| H×7 C C H | 第二个有效 C 清零，最后 H 从 1 开始，不报警。 |
| H×7 C U H | U 保留临界挂起，随后 H 在第 10 帧报警。 |
| **H×7 C U C H（`H*7 C U C H`）** | U 不解除挂起，第二个 C 仍清零，最后 H 为 1，不报警。 |
| H×7 U H | 仅在 gap、age 都未超限时触发；否则最后 H 为新一段的第 1 次。 |

临界保护仅在 `min_hits > 1` 且 `evidence_count == min_hits - 1` 时生效；不扩展为所有阶段都需要两帧 C。禁止“任意 C 清零”、U 清除 pending、pending 后跳过下一次 H，以及“无违规属性即 C”这四种替代解释。

### 2.3 时间、去重、生命周期与冷却

1. 使用显式传入的本进程单调时间 `now`，不按墙钟时间或帧计数模拟时长。每次输入先过期，再去重，再处理冷却和 H/C/U。
2. `now - last_hit_at > max_gap` 或 `now - first_hit_at > max_age` 时清空证据和 pending；恰好等于边界不算超限。1.0 秒/5.0 秒仅作回放初值，须按最低有效检测 FPS 标定。
3. 同 epoch 下重复帧、倒退帧不加分；同一个检测帧重复挂载也不加分。U、LOST/恢复、预测框和缓存标签不更新 `first_hit_at/last_hit_at`。
4. 无帧时也须由清理节拍执行相同过期逻辑。短暂 LOST 恢复仅可续接未过期证据；已确认终止不复活累计。
5. 非临界 C 立即清零；临界时第一个有效 C 仅挂起，第二个有效 C 才清零，期间 U 不解除挂起。过期、区域退出/切换和终止也清除待确认证据及 pending，但均不删除仍有效的 `cooldown_until`。冷却期间继续消费生命周期，不预存冷却结束即可触发的 hit。
6. 仅在“无证据、无有效冷却、目标不活跃”时回收整条状态；长时间运行后状态数应随活跃轨迹及有效冷却记录收敛。
7. source/tracker reset 或管线重建切换 epoch，旧 epoch 事件不得污染新会话。v1 不承诺跨 epoch、跨新 ID 的物理人员级 60 秒去重。

## 3. 架构职责边界与最小完整改动

### 3.1 数据方向与状态所有者

```text
DeepStream batch metadata
    ↓
probe：全帧部件归属、冲突仲裁、新鲜度、区域、ID 校验
    ↓ 普通 Python 值 / ObjectMeta / 逐规则三态观测 / frame context
纯 Python 按轨迹状态模块：显式 now，确认、去重、过期、冷却、终止/reset
    ↓ 本次触发目标及判定摘要
AlertManager：调度取证、VLM、payload、webhook
```

`AlertManager` 持有按轨迹模块及其同步边界，在入口适配后调用状态模块，再消费触发结果；不让 probe 和 manager 各维护一份确认状态。逻辑边界是 **probe → 纯 Python 状态模块 → AlertManager 分发**，不是给 probe 增加网络或图像职责。

| 层 | 负责 | 不应承担 |
| --- | --- | --- |
| probe/观测转换 | 收集同帧普通值；一对一归属；将证据变成 H/C/U 及原因；传递帧、epoch、区域和可见性 | 阈值累计、冷却、HTTP、JPEG、VLM；跨帧持有 SDK 元数据包装器。 |
| 新增 `server/alert/track_state.py`（拟定名） | 轨迹状态、transition/expire/end/reset；接收 `now` 和规则参数；返回确定的触发结果 | 导入 DeepStream/`pyservicemaker`、OpenCV、图像缓存、网络；内部读时钟、sleep 或创建线程。 |
| AlertManager 适配/分发 | 复用 `ObjectMeta/RuleConfig`，选择旧/新路径，持有状态锁，冻结触发上下文，执行 I/O 调度 | 通过空属性猜测 C；重新做头部归属；给不同人员复制确认逻辑。 |
| health/管线生命周期 | 提供无帧 tick 和可靠 source reset/EOS 通知 | 未同步地遍历或删除轨迹字典；仅因一次帧号下降就认定新 epoch。 |

### 3.2 后续必须触达的位置

下表是**实施范围清单**，本次不修改这些文件。

| 位置/调用链 | 最小完整改动与同步项 |
| --- | --- |
| 新增纯状态模块及对应纯单测 | 单独放置按轨迹确认逻辑；先迁移 18 条断言，再补键隔离、时间、区域和生命周期测试，不抽象成通用规则引擎。 |
| `server/metadata.py` | 在现有 `ObjectMeta` 上兼容性增加可选 ID 与内部逐规则观测；保留既有位置参数及默认值、frozen/tuple 语义；帧级上下文只传一次。既有 attributes 仍只含违规。 |
| `server/pipeline/probe.py` | 用全帧归属结果构建三态，保留有效轨迹的 U；完成新鲜度和生命周期输入，不直接把 `_match_violation()` 的 `float/None` 改义后影响所有规则。 |
| `server/alert/manager.py` | 新模式下 no_helmet 只走按轨迹模块；保留 `_RuleState/_PresenceState` 及非 no_helmet 路径；旧 `handle()` 调用默认兼容。`_trigger/_send_payload` 只接收本次触发对象，补 epoch/字符串 ID。 |
| `server/pipeline/builder.py`、`server/config.py`、`server/service.py` | 显式 tracking 开关、tracker 接入、时间边界校验、生命周期注册/注销、清理回调；复用现有规则阈值和按摄像头基础算法映射。 |
| `server/pipeline/health.py` | 接入受同一状态锁保护的 expire/tick；不改变现有停滞升级语义，不把 stall 自动等同 tracker reset。 |
| `server/pipeline/frame_cache.py` 与取证/VLM 调用方 | 增加可信的同帧目标映射及读取方式；保持原三元组接口。同步 `vlm_review/vlm_audit` 运行调用及 fake cache，覆盖缺图/映射失败。 |
| `deploy/config.a.yaml`、`deploy/config.b.yaml`、所需 tracker 配置 | 默认关闭，配置文件和挂载真实路径在仓库内；保留旧路径回退。Dockerfile 9.0 作为联调基线，本功能不顺带升级 SDK/模型/引擎。 |
| 现有测试、fixtures、导出与文档 | `test_probe_match/test_zones/test_vlm_review/test_vlm_audit/test_webhook/test_api_package/test_api_multi` 按影响同步；固定标注片段和脱敏 fixture；核对 API 生成规则、严格 payload schema 和交付包配置，不新增确认次数 API。 |

### 3.3 缓存接口保护

`latest_with_meta()` 必须继续返回 `None` 或 **恰好三个元素** `(EvidenceFrame, frame_number, buffer_pts)`；不得直接追加 epoch/targets 成为四元组。`latest()` 仍返回原帧句柄或 `None`。

同帧目标映射采用新增读取接口/内部记录承载，原接口做兼容投影。新接口须一次原子读出帧句柄及与其绑定的 `(epoch, source_id, frame_number, pts, targets)`，不能分别取 latest 图和 latest 映射再拼装。所需缓存保留量先测量并设边界，不以“严格同步”为由无限存图。

新增契约测试至少包含：旧三元组直接解包、位置索引、无缓存 `None`、旧 fake cache、跨 source/epoch、写入期间持有旧快照仍有效；新接口读取时帧与目标映射一致。U/临界 pending 等状态永远不从证据图片反向计算。

## 4. 接入前置规格清单与停止条件

每项在联调前形成可执行规格、最小 fixture、验收记录和负责人；未关闭的规格缺口保持为阻塞条件，不靠默认猜测补齐。

### 4.1 头部归属与多人竞争拒绝

- 固定输入坐标系、head/helmet label、阈值和头部候选空间范围；明确 helmet-only 的独立头部定位条件，手持头盔与落入 person 框的旁人头部必须可拒绝。
- 先汇总整帧所有 person/head/helmet 的候选关系，再执行一对一分配；同一个部件不能给两个 person 使用。多人竞争、一个 person 多个头部或无法消解的平局，对受影响目标输出 U 和明确原因，不按遍历顺序抢占。
- head/helmet 同头冲突沿用 `helmet_conf >= 0.5` 且覆盖 head 面积 `>= 0.5` 的既有门限；低分/覆盖不足的 helmet 不压掉归属明确的 head。归属已不明确时不能强行输出 H。
- 对阈值恰好边界、多人重叠、交叉、远小目标、手持帽和 helmet-only 做标注回放。未经验证，不把“中心落在 person 内”或任意新头部比例当作生产规则。

**准入证据**：人工标注与归属结果对照、竞争拒绝率、错误共享部件数为 0；失败时先修观测契约，不靠提高 min_hits 掩盖。

### 4.2 DeepStream 9.0 与 nvinfer 缓存影响

- 固定实际 image digest、DeepStream/`pyservicemaker`/GStreamer/CUDA/TensorRT 版本，记录生成 INI、模型/引擎哈希和 tracker library/config；不能只记录 Docker tag。
- Dockerfile 声明 9.0，而原 README 的参考链接是 8.0。8.0 nvinfer 文档描述了基于对象 ID 的二级分类缓存；该资料只作为风险依据，实际 9.0 镜像中的字段、绑定和行为必须离线实测。[NVIDIA nvinfer 8.0](https://docs.nvidia.com/metropolis/deepstream/8.0/text/DS_plugin_gst-nvinfer.html)
- 候选拓扑 `mux → person → nvtracker → helmet/harness/vest/smoke → demux` 会改变上游 ID 条件；逐项核对实际 GIE 的 detector/classifier 类型、`interval`、重推理间隔、`classifier-async-mode`、挂载帧与真实推理帧。不能只凭 `interval=0` 宣称每帧都是新证据。
- 对 tracker 预测对象保留可见性并输出 U；不将 tracker confidence 当 detector confidence。9.0 ObjectMeta 文档说明 tracker-only 对象的 detection confidence 可为 -0.1，但 C API 文档并不保证当前 Python 绑定暴露全部所需字段。[NVIDIA ObjectMeta 9.0](https://docs.nvidia.com/metropolis/deepstream/9.0/sdk-api/struct__NvDsObjectMeta.html)
- 缓存分类标签和异步附着结果不按新帧重复加 hit；no_vest/no_harness/smoking/presence 必须与未插 tracker 基线对比，不能以“只改 no_helmet 状态机”免除其输入回归。

**准入证据**：9.0 版本清单、逐帧推理新鲜度样本、插 tracker 前后其它规则对照、tracker 容量/ID switch/GPU 代价。新鲜度无法证明或其它规则语义变化未解决时停止主链接入。

### 4.3 轨迹生命周期、epoch 重置与 EOS

- 明确 tentative/confirmed/LOST/terminated 的实际 SDK 来源；不把“本帧没输出”直接视为永久终止，也不靠一直保留字典替代生命周期。
- 固定 source 重连、tracker reset、配置模式切换、管线重建和 source EOS 的事件入口及先后顺序；实施前验证 9.0 Service Maker 能否可靠取得这些事件，不能假设绑定已有接口。
- reset 原子更新该 source 的 epoch、清理旧会话证据/去重/缓存映射，再允许新帧进入。进程重建后的 epoch 不能与上一进程外发标识冲突；旧回调、旧缓存和已排队任务携带旧 epoch，不能当作新会话结果。
- EOS 终止对应 source 的活跃轨迹、清除待确认并使后续旧帧失效；重开 source 建立新 epoch。普通断帧只驱动过期；只有可靠 reset 事件才提升 epoch，乱序帧不能借此绕过去重。
- 同 epoch 的确认终止清证据、保留有效冷却；规格须保证 tracker 数值 ID 在该 epoch 内不被错误复用，无法保证时先制定会话隔离办法，不以 bbox 继承补救。
- 定义清理周期及最大清理延迟，保证无帧也能过期；定期记录活跃状态数、冷却记录数和内存峰值，验证空闲后可回收。

**准入证据**：高帧号→重连→低帧号、EOS→重开、同 ID 复用、旧 epoch 延迟输入的事件时间线。任何重连后持续拒帧或旧证据复活均阻断灰度。

### 4.4 probe 与 health 线程状态同步

- `handle/expire/end/reset` 对同一摄像头使用同一把状态锁，覆盖字典枚举、计数/pending、冷却、epoch 切换和清理；纯状态模块本身不创建线程。
- health 先取得所需健康快照并释放自身锁，再调用 manager 的短状态操作；不嵌套 health、cache、manager 锁。状态锁内不做 GPU 拷贝、JPEG、网络、VLM 或等待 future。
- 触发时冻结对象、规则、epoch、判定帧和证据引用，释放状态锁后调度 I/O。若多个流回调并发到同一 source，仍经相同同步入口。
- 用受控 barrier/event 验证“第 8 次 H 与过期竞争”“reset 与新帧竞争”“清理与观测竞争”；断言不重复触发、不漏过期、不出现遍历异常和跨 epoch 写入。测试使用可控 now，不靠反复 sleep 碰概率。

**准入证据**：确定的线程调度测试及重复运行输出；实际流线程持锁耗时进入性能记录。现有 health 锁不能作为新增共享状态安全的证明。

### 4.5 同帧同人取证映射

- 每个触发记录包含判定 `(epoch, source, fn, pts, track_id)`、确认次数、起止 hit 时间和 zone；证据记录另含其自身的帧元信息与目标映射。
- 对 N−k 缓存帧，只能使用该帧中同 epoch/track 的 bbox 画框、裁剪；不得把 N 帧 bbox 直接画到另一帧上。无可信映射时明确标记定位/复核不可用，按既有缺证据与 fail_open/fail_closed 策略处理，不裁旁人。
- no_helmet 的 PPE VLM 当前可能重新读取 `latest()`（manager.py:384–391），因此不能只修输出截图；送入 VLM 的像素、bbox、track 也须绑定同帧。冻结触发上下文后不能再次偷换 latest 图。
- 验证运动、交叉、缓存滞后、source 重连、缺图、裁剪越界、多目标同帧分别触发；记录实际帧差和映射失败率。payload 只含达到阈值者，不夹带同帧未确认的人。
- smoking 固定 bbox 连拍（`vlm_review.py:189–209`）不在本次推广范围；保留现状回归，不顺带实现跨帧跟踪裁剪。

**准入证据**：可回看的原图/映射/输出图对照及自动断言；错人取证为硬失败，报警数量减少不能抵消。

### 4.6 VLM 并发预算与过载处理

- 逐目标冷却会放大同时触发数。当前 `_trigger()` 每次建 VLM daemon 线程（manager.py:295–301）；编码池的两个 worker 不能限制这些线程。PPE `judge_ppe()` 一人包含两次顺序问答（`vlm_review.py:132–143`），须按实际请求量计算预算。
- 实施前固定全实例/单 source 同时复核数、待处理上限、任务总 deadline、单请求超时、请求率、图像内存与显存预算；与 `vlm_audit` 巡检共享下游容量。具体数值由离线压测确定，未填数字不得进入灰度。
- 最小实现使用有界复核执行资源及非阻塞准入；禁止无界建线程、无界排队或阻塞 probe。排队过期、队列满、超时和复核不可用必须有不同原因指标。
- 过载时将本次复核标为 unavailable/skipped，沿用该规则有效的 fail_open/fail_closed：fail_open 按已有语义发送未获复核确认的告警，fail_closed 抑制并保留诊断。不得伪造 VLM pass，也不得把其它人的结果借给本目标。
- 状态机在达到阈值时进入决策冷却；VLM 拒绝、过载或 webhook 失败不等于投递成功。分别记录 decision/review/delivery，不用后台失败回写共享累计触发重复风暴；重试沿用既有发送策略。
- 区分 tracking shadow 与现有 `vlm.shadow`：后者对非 score-gate 规则仍会照常推送，不是“完全不发 webhook”的旁路开关（manager.py:340–345）。

**准入证据**：多人同时第 8 次 H、慢 VLM、下游不可达、审核/巡检并发的压测，证明队列/线程/内存有界、deadline 生效、probe 不阻塞且过载策略可追溯。

## 5. 已复现的三个接入陷阱

以下为本次整理时的**内存最小复现**，没有改源码。前两项执行从当前 `probe.py` AST 提取的原 `_cover_ratio/_match_violation`；第三项执行 README 参考状态机。它们证明局部缺口，不代表已运行完整 DeepStream 探针或重连现场。

| 编号 | 最小输入/动作 | 实际输出 | 原因与后续验收 |
| --- | --- | --- | --- |
| T1：重叠 person 共用 head | person A=`(100,100,100,300)`、B=`(120,100,100,300)`，格式为 left/top/width/height；唯一 head conf=0.8、xyxy=`(150,110,170,150)`；分别调用当前匹配函数，阈值 0.5 | `[0.8, 0.8]` | 两个人独立取同一中心点；当前函数无全帧竞争仲裁。新层面对未消解竞争双方都给 U，不能给两个 track 各加 H。 |
| T2：合规反证与漏检合并 | A 输入仅 helmet conf=0.9、xyxy=`(150,110,170,150)`；另一次输入空列表，违规 label 均为 head | `(None, None)` | `float/None` 无法表达 C/U。可信 helmet-only 应是 C，未检出是 U；不能从当前空属性列表恢复丢失的信息。 |
| T3：未换 epoch 的低帧号被拒 | README 状态先接收 frame=100 的 H，随后以递增 now 输入 frame=1、2、3；再以全新状态输入 frame=1 | 旧状态计数仍为 1、`last_frame_number=100`；全新状态接受 frame=1、计数为 1 | 参考去重条件 `frame_number <= last_frame_number` 必须配合可靠 epoch 切换。重连后低帧号若一直不超过 100 就一直被拒；不是当前运行代码已经实现 epoch 或已发生生产故障的证明。 |

这三个复现必须转换成后续观测层/生命周期回归用例，不能用“文档已说明”替代修复验收。

## 6. 分层 TDD 测试方案

### 6.1 第一层：纯状态机

测试只导入纯状态模块和必要的纯数据契约，标准库 `unittest` 即可；不导入 `manager.py/probe.py/frame_cache.py`，不以 mock DeepStream 全栈来实现“纯”。全部时间由测试显式传入，不访问真实时钟、网络或 GPU。

顺序为红灯→最小实现→绿灯→检查 diff。先把 README §3.3 的参考行为迁入新模块，不改旧 `_RuleState/_PresenceState`。以下保留原 §7.1 **18 条断言**的输入和期望，编号对应执行顺序：

| 断言 | 输入或前置状态 | 必须断言 |
| --- | --- | --- |
| A01 | H×8 | alerts=`[8]`。 |
| A02 | `(H C)×20` | alerts=`[]`。 |
| A03 | H×6 C H | alerts=`[]`。 |
| A04 | 同 A03 | `evidence_count == 1`。 |
| A05 | H×7 C H | alerts=`[9]`。 |
| A06 | H×7 C C H | alerts=`[]`。 |
| A07 | H×7 C U H | alerts=`[10]`。 |
| A08 | H×7 C U C H | alerts=`[]`。 |
| A09 | H×7 C U×20 | alerts=`[]`，不能由 U 凑数。 |
| A10 | `(H C U)×20` | alerts=`[]`。 |
| A11 | H×7 C U | alerts=`[]`。 |
| A12 | 同 A11 | `evidence_count == 7`。 |
| A13 | 同 A11 | `critical_helmet_pending is True`。 |
| A14 | H×7 后在 now=10、frame=8 输入 H | 不触发。 |
| A15 | 同 A14 | `evidence_count == 1`。 |
| A16 | 新状态 now=0、frame=1 输入 H | 不触发。 |
| A17 | 同状态 now=0.1、仍 frame=1 输入 H | 不触发。 |
| A18 | 同 A17 | `evidence_count == 1`，重复帧不累计。 |

原始断言块仍以 [README:292](README.md#L292) 为可执行基准；`simulate()` 以 frame/10 显式传 now，min_hits=8、gap=1、age=5、cooldown=60。A09 只断言无报警，不足以证明 U 已正确清理状态，必须补充下列覆盖：

| 补充组 | 测试输入/断言重点 |
| --- | --- |
| 键隔离 | A H×4 + B H×4 都不触发；同 ID 跨 source/rule/epoch 不串；A 冷却不影响 B；新 ID 同位置不继承。 |
| 阈值配置 | min_hits=1、2、8 和摄像头覆盖值；`__cam__` no_helmet 规则生效；不新增全局 confirm_hits。 |
| 临界/反证 | 第二个 C 后 pending 为 false、count=0；H 消耗临界 pending 并触发；低计数插 U 不使 H/C 交替报警。 |
| gap/age | 分别构造恰好等于和刚超过上限；age 用连续短 gap 累积到总龄上限，避免仅测到 gap；now=0 的首 hit 不被误判为空。 |
| 新鲜度/去重 | 重复/倒退帧、同检测结果跨多帧缓存、未推理、仅预测均不加分；U 和恢复不改真实 hit 起止时间。 |
| 无帧与 LOST | tick 无输入时清过期证据/pending；短 LOST 恢复先检查时效；反复恢复不续命；过期清证据仍保留有效冷却。 |
| 生命周期 | 终止、EOS、reset、旧 epoch 延迟事件；高→低帧号切换 epoch 后接受新帧；同 epoch 乱序仍拒绝。 |
| 区域/冷却/回收 | 退出、重入、切区从零确认且冷却不撤销；冷却恰好结束后从零计数；空闲且无冷却才回收，长期 churn 状态有界。 |

#### 五项内存变异保护

对参考实现字符串/AST **仅在内存中各改一处**，每个变体从原始版本重新构造；不写回 README、源码或测试，不新增变异依赖。原版须先通过 18 条，变体须因预期业务断言失败；编译/导入失败不算成功杀死变体。

| 变异 | 内存注入方式 | 应拦截它的断言 | 保护目的 |
| --- | --- | --- | --- |
| M1 `any_helmet_resets` | 让临界保护分支永远不成立，所有 C 都走 reset | A05/A07 | 禁止退回任意 helmet 清零。 |
| M2 `unknown_clears_pending` | 在非 H 分支清除 `critical_helmet_pending` | A08/A13 | 防止 U 解除挂起，破坏 C U C 的第二次 C 语义。 |
| M3 `skip_hit_after_pending` | 有 pending 时跳过下一次 H 并返回不触发 | A05/A07 | 防止“抖动宽限”吞掉本应触发的第 8 次证据。 |
| M4 `disable_expiry` | 去掉 advance 开始处的过期调用 | A14/A15 | 防止无帧后沿用过旧的 7 次证据。 |
| M5 `disable_frame_deduplication` | 去掉 `frame_number <= last_frame_number` 的拒绝分支 | A18 | 防止同一帧重复累计；倒退帧等更完整场景另由补充用例验证。 |

五项均应被杀死；它们不是完整变异覆盖。完整去重场景、时间边界、键隔离、冷却保护仍由上表补充测试独立验证。

### 6.2 第二层：观测转换

先为全帧普通数值→归属/三态转换编写不依赖 SDK 的 fixture 测试；再在 9.0 环境验证 SDK 元数据提取与这些普通值一致。纯转换不持有 SDK 包装器；实际绑定行为不能靠 SimpleNamespace 通过来宣称已证实。

| 场景 | 输入/预期 |
| --- | --- |
| 基本三态 | head-only→H；可信 helmet-only→C；无检测→U；同头 head+合格 helmet→仅 C。 |
| 置信度与覆盖 | 0.5 恰好边界、低分、覆盖不足、退化框；无效 helmet 不压合法 head，不确定归属→U。 |
| 竞争与错位 | T1 两人共用 head、两人共用 helmet、单人多个头、手持帽、旁人部件；无法消解时 U，输入遍历顺序不改变结果。 |
| 新鲜度与 ID | None/哨兵跳过计数，0 有效；tracker-only、未执行检测、缓存标签→U；记录真实检测来源帧且每人每规则每检测帧至多一次。 |
| 区域与生成规则 | 区域退出/重入/切换事件；presence 仍走旧路径；`__cam__` 映射、摄像头独立门限和 active_rules 不串。 |
| SDK 提取 | 9.0 中 object/frame/PTS/ID 的实际类型、可访问字段及生命周期；一次性对象迭代器转换为普通值后再仲裁，不跨帧保存对象包装器。 |

保留 `tests/test_probe_match.py` 的既有匹配回归；拟新增观测测试只针对新 no_helmet 路径。其余 detector 不因新归属策略顺带改义。

### 6.3 第三层：集成回归

| 回归对象 | 所需验证/原有入口 |
| --- | --- |
| AlertManager 分流 | enabled=false 完整旧路径；enabled=true 时 no_helmet 仅新路径；shadow 不发新 webhook；缺 ID 不临时退回摄像头累计；tracker 失败暴露健康错误。 |
| 旧规则与区域 | `_RuleState` 的减 1 衰减和冷却、`_PresenceState` 的占用上升沿/vacant_frames 不变；`tests/test_zones.py`。 |
| 参数和交付包 | 原阈值、生成规则、配置校验、默认关闭和回退；`tests/test_api_package.py/test_api_multi.py`，核对 `server/api/config_store.py` 生成配置链。 |
| payload 与发送 | objects 仅触发者；uint64 字符串无精度损失、epoch 作用域、zone 和无图兼容；严格 schema 消费方；`tests/test_webhook.py`。使用 fake sender，不发送真实通知。 |
| 缓存与取证 | 三元组兼容、快照不可变、同帧 bbox/ID、缺映射不裁他人、epoch 隔离和帧差；不得把 N−k 当固定 N−1。 |
| VLM/巡检 | 同目标输入、拒绝/不可用/fail_open/fail_closed、过载和超时；保留 smoking score-gate 与 shadow 语义；`tests/test_vlm_review.py/test_vlm_audit.py`。 |
| 并发/生命周期 | probe 与 tick/reset 交错、EOS 后重开、清理与触发竞争；重复告警为 0，旧 epoch 污染为 0，锁内无 I/O。 |
| 录像与硬件 | 固定标注集，比较未插 tracker 和 9.0 新链路；量化其它规则新鲜度、确认延迟、误报/漏报、真实 ID switch、有效 FPS、GPU/显存和状态内存。 |

测试命令使用现有 unittest 约定；下列命令为实施阶段入口，**本次未运行整套单测**：

```powershell
# 新增纯状态测试后，在无 DeepStream/OpenCV 的环境也必须可运行
python -B -m unittest discover -s tests -p 'test_track_state.py' -v

# 补齐新观测测试后执行；SDK 适配部分在匹配的 9.0 环境运行
python -B -m unittest discover -s tests -p 'test_track_observation.py' -v
python -B -m unittest tests.test_probe_match -v

# 环境依赖齐备后做完整回归，并逐项核对失败/跳过而非只看退出码
python -B -m unittest discover -s tests -p 'test_*.py' -v
```

`test_track_state.py/test_track_observation.py` 是拟新增名称，当前仓库不存在；其创建与任何现有测试修改均留待实施阶段。

## 7. 推荐实施、独立复查与灰度顺序

| 顺序 | 工作与交付 | 进入下一步的门槛 |
| --- | --- | --- |
| 1. 纯状态机 TDD | 单独状态模块；18 条原始断言、5 项内存变异、补充边界测试；显式 now；旧状态类不改 | CPU 无 SDK/图像/网络环境可运行；所有纯测试通过，5/5 变体被业务断言拦截。 |
| 2. 观测归属验证 | 固定竞争拒绝与 helmet-only 规格；普通值 fixture；三态、freshness、区域/ID 契约 | T1/T2 转为回归；无一头多用；歧义按 U；标注集上的错误归属可量化。 |
| 3. DeepStream 9.0 离线联调 | 固定镜像 digest 和生成配置；接入 tracker、生命周期/epoch/EOS、tick/锁；重连和缓存实验 | T3 回归通过；freshness 可证；其它规则与旧链对比通过；性能预算有实测结果。 |
| 4. 取证/VLM 回归 | 同帧映射、三元组兼容、目标级 payload、有界 VLM 与失败策略、fake webhook | 无错人取证；uint64/epoch/schema 兼容；过载有界且热路径不阻塞；相关单测和回放通过。 |
| 5. 独立 shadow | 使用录像或独立旁路管线运行 tracking shadow，独立状态，只出诊断；冻结对比集和统计窗口 | 不发送新 webhook；独立复查完成；误报/漏报、延迟、FPS、GPU、VLM 和内存门槛已填写并达到。 |
| 6. 单摄像头灰度 | 在具体变更授权下只开启指定摄像头的新 no_helmet 通知；观察后再申请/沿用有效范围扩大 | 读回有效配置与版本、业务采样验收、无硬失败；达到停止线即停止扩大，并按授权回退。 |

实施阶段涉及并发和跨模块契约，按 AGENTS.md §8.2 安排另一个 agent 独立复查。交给复查者需求、实际 diff、原始测试/回放输出，要求自行核验状态同步、旧调用方、缓存三元组、同帧目标和回退路径；主执行者处理发现后再验收。本次是单文档整理，未安排独立代码复查，以源码/调用方核对和内存自检作为本次检查。

独立 shadow 不等于“在原生产链插 tracker 后不发新 webhook”：tracker 会影响二级分类缓存、bbox 和共享 GPU 资源。旁路仍须限定资源预算；`enabled=false` 优先于 shadow，真正追踪旁路需 enabled=true 且 shadow=true。该 tracking 开关尚待实现，不能将现有 `vlm.shadow` 当作替代。

## 8. 灰度指标、停止线、回退与实施留痕

### 8.1 必须在上线前填定的门槛

| 指标 | 统计口径与准入要求 | 停止/回退条件 |
| --- | --- | --- |
| 语义正确性 | 18 条断言、5 项变异和补充用例全部通过 | 任一临界规则、键隔离、epoch/冷却用例失败，禁止上线。 |
| 身份/取证 | 标注身份事件；共享部件双计数、跨人裁剪、跨 epoch 污染为 0 | 发现任一硬错误即停止扩大并调查。 |
| 误报/漏报 | 固定“同一目标违规事件”标注、样本量和统计窗口；实施负责人填写允许阈值 | 任一超出约定阈值；不能用报警总数下降替代准确率。 |
| 确认与处理延迟 | 有效 H 到触发、触发到复核/发送的 P50/P95/P99；填写容许上限 | 超过约定上限或低 FPS 下持续无法确认。 |
| 吞吐/资源 | 每路有效检测 FPS 下限、GPU/显存、CPU、状态/缓存内存峰值与长跑趋势 | 低于 FPS 下限、资源超限、状态不回收或干扰其它规则。 |
| VLM/通知 | 复核并发、排队/任务龄、不可用/过载/发送失败率；填写数值预算 | 线程/队列越界、probe 被阻塞或失败率超预算。 |

尚未填写或未达到的数值门槛均视为灰度前置条件未完成。固定最低有效检测 FPS 与 gap/age 的联合可达性；不能承诺降帧只影响延迟、不影响能否确认。

### 8.2 回退步骤与限制

1. 上线前保存基线 image digest、配置内容与哈希、生成 INI、模型/引擎哈希、tracker 配置、目标摄像头和有效变更范围；备份在仓库内受限目录，凭据不入 Git。
2. 失败时停止扩大灰度；在既有回退授权和基线未被他人修改的前提下，恢复 tracking.enabled=false 的旧配置并重启对应管线，确保恢复为**不插 tracker**的旧链，而非仅停止新通知。
3. 读回镜像/配置与实际拓扑，验证旧规则、帧输出、健康状态和通知路径；核对其它摄像头未受非预期影响。
4. 本功能不计划数据迁移或模型/引擎重建；如实施发现需要这类变更，先分离范围并明确恢复方案。回退会清空进程内轨迹和告警状态，不能恢复跨重启人员冷却，也不能撤回已发 webhook。

### 8.3 后续执行的证据位置

后续实施日志、测试原始输出、脱敏 diff、回放指标和 JSONL 事件统一放在项目根 `logs/` 下的本次 change_id 子目录；故障处理摘要按项目规则放在根 `debug_sum/`。记录真实发生的 prepared/approved/applied/verified/rolled_back 事件及时间/时区、执行者、版本、结果和证据引用，不预填已通过。

tracker 配置、模型/插件、设备配置入口和持久化挂载源必须实际位于仓库内，解析真实路径确认没有软链接绕出仓库；按现有 `deploy/config*.yaml` 入口配置，并通过受控重启生效。日志归集位置与现有 Compose 的日志挂载需在实施时核对，本次不改它们。

本次授权仅新增一个 Markdown，因此不创建 logs/debug_sum、旁路脚本、fixture 或额外审计文件；本次核对证据汇总在下一节。

## 9. 本次核对结果与环境限制

### 9.1 实际执行与结果

| 核对 | 实际方法 | 结果/边界 |
| --- | --- | --- |
| 规则与范围 | 读取仓库 `AGENTS.md`，`rg --files` 查找补充规范；读取 proposals 目录与 alarm-per-track README；`git status --short` / `git rev-parse HEAD` | 已确认项目规则、文档归属和源码基线；仅新增本文档。 |
| 源码与调用方 | 带行号读取 manager/frame_cache/health/probe/Dockerfile，并搜索缓存接口、旧状态类、probe/health 调用方；补查 metadata/rules/builder/service/VLM | 已核对 §1 索引和 §3 影响范围，未修改这些文件。 |
| 参考状态机 | `python -B -` 中读取 README 两个 Python 代码块，AST 统计断言后分别 compile/exec，未写临时文件 | 退出码 0；**18/18 断言通过**，仅证明参考语义。 |
| 内存变异 | 本次补充 M5 后，对参考代码分别注入 §6.1 的 M1–M5，重新执行同一断言块 | **5/5 被业务 AssertionError 拦截**；无持久化改动，不是实现模块的测试成绩。 |
| 接入陷阱 | AST 提取原几何函数执行 T1/T2；参考状态机执行 T3 | `[0.8,0.8]`、`(None,None)` 和旧帧号状态拒绝 1/2/3 均已复现；无 SDK/流现场参与。 |
| 本机 SDK 可用性 | `python -B -c "import importlib.util; print(importlib.util.find_spec('pyservicemaker') is not None)"` | 输出 `False`；本机 Python 3.14.6。**探针单测尚未执行**，不列为通过或跳过成功。 |
| SDK 资料 | 核对官方 9.0 文档入口、ObjectMeta 与 8.0 nvinfer 参考 | 只作版本/风险交叉核对，不代表容器内插件或 Service Maker 行为已验证。 |

内存核对原始输出摘要：

```text
README assertions: 18/18 passed
M1_any_helmet_resets: killed by assertion
M2_unknown_clears_pending: killed by assertion
M3_skip_hit_after_pending: killed by assertion
M4_disable_expiry: killed by assertion
M5_disable_frame_deduplication: killed by assertion
T1 overlapping persons / one head: [0.8, 0.8]
T2 helmet-only / no boxes: (None, None)
T3 unchanged epoch/state: frames 1,2,3 rejected after 100; fresh epoch/state accepts frame 1
pyservicemaker_available=False
```

复核 18 条原始断言可从仓库根运行以下只读命令；它不导入探针，不创建字节码文件：

```powershell
@'
from pathlib import Path
import ast
text = Path('proposals/alarm-per-track/README.md').read_text(encoding='utf-8')
blocks = text.split('```python\n')
reference = blocks[1].split('```', 1)[0]
assertions = blocks[2].split('```', 1)[0]
assert sum(isinstance(n, ast.Assert) for n in ast.walk(ast.parse(assertions))) == 18
exec(compile(reference + '\n' + assertions, '<README-reference>', 'exec'), {})
print('README assertions: 18/18 passed')
'@ | python -B -
```

### 9.2 未完成验证与剩余风险

- **未做容器/GPU 现场验证**；未核实运行容器 digest、实际 9.0 绑定、tracker 事件或新鲜度标记、有效 FPS、显存和端到端取证/VLM。
- 本机缺 `pyservicemaker`，未执行依赖探针导入的 `tests.test_probe_match` 及相关 SDK 集成测试；未运行完整测试套件。内存函数复现不能替代这些测试。
- 尚无本方案实现、生产配置变更、实际 shadow 或单摄像头灰度结果；数值性能/质量门槛、头部关联参数和 VLM 并发预算仍须实施阶段填定。
- tracker 同 ID 串人、ID switch、模型持续误判仍可能产生错误；临界单帧 C 被视为抖动可能忽略真实短暂合规，须以标注事件量化其代价。
- 本次只新增文档，不涉及运行服务、端口、数据库或不可逆数据写入；这些现场检查和数据恢复不适用。本方案文件可通过移除本次新增文件撤回，撤回前仍须确认没有后续编辑。

实施前重新核对源码 SHA、行号、实际有效配置、授权和前置清单；基线漂移后不能直接沿用本次结论宣称已验证。
