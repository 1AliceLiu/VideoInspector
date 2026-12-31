# 2026-12-29 cam3038 12-28 no_helmet 误报 ABCD 复检

记录于 2026-12-29（香港时间）。只读平台查询与本地离线推理，未改生产。

## 目标

- 取平台 12-28 cam3038 `no_helmet` 平台标记误报（12 条 / 13 person 框），擦除红框和 `no_helmet` label 后，用 A/B/C/D 四模型按生产 SGIE person-crop 口径复检并对比。

## 方法

- OSD：按 `manager._render_evidence` 几何渲染精确 mask（red rect thickness 4 + no_helmet text scale0.7/th2），膨胀 1px，TELEA radius3 inpaint；只改 mask 内像素（每条 0.54%–0.77%，mask 外改动 0），清理图存无损 PNG。
- 模型：`/tmp/opencode/helmet-abcd-bypass-20261228/deploy/models/helmet/{A,B,C,D}/best.pt`（sha 与 12-28 bypass 一致，A=生产 1107-update）；平台 person bbox 裁剪 → 960 letterbox（114 灰边 bilinear）→ Ultralytics FP16 GPU2 → 生产同口径 `_match_violation`（head>=0.5，helmet>=0.5 覆盖>=50% 抑制）。
- 证据/脚本/结果：`logs/2026-12-29/cam3038-abcd-recheck/{report.md,recheck_abcd.py,abcd_results.json,abcd_recheck.csv,summary.json,clean/,evidence/,clean_contact.jpg,abcd_sgie_contact.jpg,clean_validation.txt}`。

## 结果（SGIE）

| 模型 | 仍报警框 | 清除框 | 仍报警记录 |
|---|---:|---:|---:|
| A | 9/13 | 4/13 | 9/12 |
| B | 0/13 | 13/13 | 0/12 |
| C | 2/13 | 11/13 | 2/12 |
| D | 2/13 | 11/13 | 2/12 |

- B 全部清除；C/D 仅 78670、78679 p2（暗红硬帽被 1107 衍生模型判 head）仍报警；A 在白帽近景 4 条及多数红帽样本仍报，复现生产误报。
- 整帧参考口径 A/B/C/D 均 13/13 不报警，非生产 SGIE 口径，不作主结论。

## 限制

- 离线 `.pt` FP16 而非生产 TRT engine；仅覆盖平台已标误报样本，未评估漏报/召回。
