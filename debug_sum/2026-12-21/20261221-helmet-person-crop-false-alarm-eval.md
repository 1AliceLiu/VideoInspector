# 20261221 helmet 改 person 裁剪后识别：12-01 至 12-21 平台 no_helmet 误报记录离线评估

记录于 2026-12-21（香港时间）。只读评估，未修改生产配置、模型、容器或平台数据。

## 数据范围

- 平台查询：`GET http://192.168.1.24:6034/protal/ai-alarm/list`
  - `alarmType=no_helmet`，`startTime=2026-12-01 00:00:00`，`endTime=2026-12-21 23:59:59`
  - 共 6,455 条 `no_helmet` 记录，其中平台标记 `isFalseAlarm=1` 的**误报记录 63 条**（涉及 16 路摄像头，69 个报警 person 框；6 条记录含 2 个 person，其余各 1 个）。
  - 原始平台记录缓存：`temp/helmet-crop-eval-20261221/records_no_helmet_dec01_now.json`、`false_alarms_63.json`。
  - 63 张平台证据图已下载到 `temp/helmet-crop-eval-20261221/evidence/`（51 MB）。

## 离线修改与判定口径

- 修改方向：**先由 person 框裁剪，再由 helmet 1107 模型对该 person 裁剪图判定**（对应 DeepStream 二级 detector `process-mode=2, operate-on-gie-id=1`，即 `model.gies.helmet.attach: person`）。
- 已做不改生产文件的离线验证：
  - 在 `deploy/config.a.yaml` 内存副本中给 `helmet` 增加 `attach: person`，`validate_config` 通过；`parse_gies` 得到 `is_secondary=True`，`config_path=generated/helmet/helmet/1107-update/sgie_config.txt`。
  - 按 `tools/templates/sgie_detector_config.ini.tpl` 生成离线预览 `temp/helmet-crop-eval-20261221/offline_helmet_sgie_config.txt`（`process-mode=2`、`operate-on-gie-id=1`）。
- 评估脚本：`temp/helmet-crop-eval-20261221/eval_person_crop.py`（副本：`debug_sum/2026-12-21/helmet-crop-eval/`）。
  - 平台证据图上的 OSD 红框/标签用局部 inpainting 擦除，近似还原原始帧（不画绿框）。
  - 对每个报警 person 框按原图坐标裁剪 → 等比 letterbox 到 960×960（灰色填充）→ 生产同款 `deploy/models/helmet/1107-update/best.pt` 推理（GPU2，离线 FP32/Ultralytics，与生产 TensorRT FP16 有数值差异）。
  - 违规判定复刻 `SafetyProbe._match_violation`：`head >= 0.5`，且若存在 `helmet >= 0.5` 并覆盖 head 框面积 ≥ 50% 则按合规抑制。
  - 另用 `deploy/models/person/yolo26n.pt` 在擦除 OSD 后重新检测全部 person 再裁剪，作为 person 框来源敏感性检查。
  - `match_violation` 与模板预览未写入任何生产配置/产物。

## 结果（以平台 `isFalseAlarm=1` 为真值）

| 指标 | 结果 |
|---|---:|
| 平台标记 no_helmet 误报记录 | 63 条 |
| 修改版（person 裁剪 + 1107）仍会报警（未消除） | **7 / 63 = 11.1%** |
| 修改版正确抑制（判为未违规） | **56 / 63 = 88.9%** |
| 记录内报警 person 框级：正确清除 | **62 / 69 = 89.9%**（7 个框仍报） |
| 整帧基线（同清理帧、同离线权重）仍会报警 | 52 / 63 = 82.5%（11 条因清理/离线精度未复现平台报警） |
| 在整帧基线可复现的 52 条中，修改版正确抑制 | 45 / 52 = 86.5%（7 条仍报） |
| 敏感性：person 重检测 + 裁剪 | 56 / 63 = 88.9%（仍报 7 条，但与平台框版本有 4 条互换：70753/64166 新增仍报，62484/62473 被清除） |

按摄像头（修改版）：

| 摄像头 | 误报数 | 修改版仍报警 | 正确抑制 |
|---|---:|---:|---:|
| 2887 | 21 | 3 | 18 |
| 1454 | 17 | 2 | 15 |
| 1453 | 6 | 0 | 6 |
| 1817 | 3 | 0 | 3 |
| 3283 | 3 | 0 | 3 |
| 2057 | 2 | 0 | 2 |
| 2633 | 2 | 1 | 1 |
| 1894 | 1 | 1 | 0 |
| 其余 8 路（1443/1450/1824/2644/2674/2741/2742/496） | 各 1 | 0 | 各 1 |

### 修改版仍报警的 7 条

| 平台 id | 摄像头 | 时间（HKT） | 平台 head 分 | 裁剪后 max head / max helmet | 备注 |
|---:|---|---|---:|---|---|
| 72511 | 2633 | 2026-12-17 14:46:53 | 0.649 | 0.832 / 0.000 | 人像疑似裸头/帽型不清 |
| 70681 | 2887 | 2026-12-15 11:44:14 | 0.806 | p0 0.000/0.811（清除）；p1 0.868/0.000（仍报） | 第一人已清除，第二人裸头仍报 |
| 70606 | 1894 | 2026-12-15 10:04:08 | 0.768 | 0.781 / 0.000 | 红色帽型，需人工确认是否硬帽 |
| 68631 | 2887 | 2026-12-10 09:27:50 | 0.758 | 0.675 / 0.283 | 人眼可见橙色硬帽，模型仍残余误判 |
| 64257 | 2887 | 2026-12-03 13:00:34 | 0.729 | 0.785 / 0.940 | 裁剪内 helmet 0.94 与 head 框不覆盖，仍报 |
| 62484 | 1454 | 2026-12-01 09:56:33 | 0.725 | 0.753 / 0.467 | 人眼可见白色硬帽，helmet 分略低 |
| 62473 | 1454 | 2026-12-01 09:44:10 | 0.823 | 0.732 / 0.213 | 人眼可见白色硬帽，模型仍判 head |

残余 7 条证据拼图：`debug_sum/2026-12-21/helmet-crop-eval/still_alert_grid.jpg`（整帧框）；`still_alert_crops.jpg`（擦 OSD 前后裁剪对照）。

补充对照：同一 63 条上，用 0804 模型整帧 640 推理仍报警 15/63（清理帧），0804 裁剪后仍报警 16/63，均差于当前 1107 裁剪方案；因此不建议只回退 0804。

## 结论

- 按当前 1107 模型改为“先 person 裁剪再 helmet”后，平台 12-01 至 12-21 的 63 条 `no_helmet` 误报记录中 **56 条被正确判定为未违规（88.9%）**，相比当前整帧方案能明显减少误报；仍有 **7 条（11.1%）** 残留在裁剪后仍判 `head`（其中部分为白/橙色硬帽的模型残余误判）。
- 这是误报抑制率，不是全量报警准确率：本次只取了平台已标记误报的记录，未评估真实 `no_helmet` 召回率/漏报率；`isFalseAlarm=1` 本身也可能含平台标注口径差异（残余 7 条中部分画面需人工再确认）。

## 生产 FP16 TensorRT 引擎逐条复核（2026-12-21 15:04）

- 使用生产引擎 `deploy/generated/helmet/helmet/1107-update/best_dyn_fp16.engine`，在一次性隔离容器（`--network none --gpus device=2`，镜像 `safety-detector:a-20261125`）中通过 `/usr/bin/trtexec` 对 **全部 69 个 person 裁剪输入**逐条推理；输入为与离线 FP32 评估相同的擦 OSD 后 person 裁剪 → 960×960 letterbox → RGB/255 的 float32 NCHW bin。
- 解析 `output0 1x300x6`，按生产 parser 门限 `conf>=0.25` 过滤，其余 threshold/合规覆盖逻辑同 FP32 评估。
- 结果：**仍报警 7/63（11.1%）、正确抑制 56/63（88.9%）**，与 FP32 完全一致；差异 0 条，逐 person 违规判定也无变化；剩余 7 条 id 完全相同：`72511/70681/70606/68631/64257/62484/62473`。
- 分数差异（双方 ≥0.25 的可比分数）：head 最大差 0.0100、helmet 最大差 0.0083；无任何框在 0.25 parser 门限处跨类翻转。此前输出中 0.20/0.24 的“最大分差”来自 FP32 统计包含 <0.25 低分框而 FP16 解析按生产门槛丢弃，不影响判定。
- 证据：`debug_sum/2026-12-21/helmet-crop-eval/fp16_crop_results.json`、`eval_fp16_crops.py`、`make_inputs.py`、`manifest.json`、`trtexec_fp16.log.gz`。

## 限制

- 精度说明：初期离线评估实际为 **PyTorch/Ultralytics FP32**，非 FP16；原因是 `.pt` 权重本身为 FP32，且所用 ultralytics 8.4.115 已弃用 `half` 参数（警告 `'half' is deprecated...`）；实测同一输入 `half=True` 与 `half=False` 输出完全一致（例如 0.720274/0.255283），模型参数 dtype 仍为 `torch.float32`。已用上述生产 FP16 TensorRT 引擎对 63 条记录/69 个裁剪逐条复核，结论一致（56/63）。
- 平台证据图已叠加 OSD 红框/标签，离线只能近似擦除还原原始帧；清理后整帧基线仅复现 52/63（82.5%）平台报警，离线预处理与生产 DeepStream NVDEC/NV12→RGB/TensorRT 也存在数值差异（历史诊断在边界帧最大约 0.1–0.16）。
- person 框主评估使用平台 `detectionsJson` 中原始报警 person 框（隔离 helmet 阶段变化）；改用 person 模型重检测后的框，总体仍为 56/63 但 4 条记录结果互换，说明 person 框来源会影响个体结果。
- 63 条样本量较小，且未覆盖真阳性误伤；上线前必须对真实裸头样本做召回回归，并在 GPU 上做性能/延迟压测。

## 证据路径

- 脚本与结果：`temp/helmet-crop-eval-20261221/eval_person_crop.py`、`eval_results.json`、`eval_0804_results.json`、`eval_run.log`、`offline_helmet_sgie_config.txt`。
- 归档副本与拼图：`debug_sum/2026-12-21/helmet-crop-eval/`。
- 平台原始记录：`temp/helmet-crop-eval-20261221/records_no_helmet_dec01_now.json`。
- 证据图片缓存：`temp/helmet-crop-eval-20261221/evidence/`。
