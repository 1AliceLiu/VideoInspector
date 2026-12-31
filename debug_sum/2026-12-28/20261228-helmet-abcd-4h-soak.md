# 20261228 helmet A/B/C/D 四模型旁路 4 小时浸泡（三种对比）— 进行中

记录创建：2026-12-28 09:10 HKT。当前状态：**已启动，等待约 13:07 HKT 自动结束**；结束后再补最终结果与归档。

## 启动信息

- 容器：`helmet-abcd-bypass-20261228`；GPU2 隔离（`CUDA_VISIBLE_DEVICES=2`）；`--duration 14400`。
- 开始：2026-12-28 09:07:05 HKT；预计自动停止：~13:07:05 HKT。
- 输出：`temp2/helmet_abcd_bypass_20261228_run1/`（运行中持续更新 `summary.json`、`diff_alarms.csv`、`all_alarms.csv`、`alarm_images/`、`per_camera_stats.csv`、`run.log`）。
- 部署根：`/tmp/opencode/helmet-abcd-bypass-20261228/deploy`（此前 `/tmp` 已清理，重建；源权重 SHA256 与 2026-12-24 相同）。
- 模型：A=生产 1107-update（`7955bb18...`）；B=`...B_lr3e5_20261223_0842`（`34baf414...`）；C=`...C_lr3e5_20261223_0900`（`e490f138...`）；D=`...D_lr3e5_20261223_1754`（`99a0e6d4...`）。
- 检测链/参数与 2026-12-24 相同：生产 `PipelineBuilder` person(uid1) + helmet_a/b/c/d(uid3/4/5/6, attach person)，同帧同 person 裁剪；`SafetyProbe._match_violation`；生产同参数状态机（默认 8 帧/60s；2485 5s；2635/1898 person_conf=0.7；3254 18:00-06:00 时段 0.7）。58 路目标 cam 取自 `records_no_helmet_20261120_now.json`，按当前 `deploy/config.a/b.yaml` 解析规则；56 路生产 enabled、2 路 disabled（旁路均启用并记录 `production_enabled`）。
- 引擎：A/person 复用生产引擎；B/C/D 用生产 `tools/model_build.py` 在 GPU2 并行重建 FP16 引擎（日志 `logs/2026-12-28/helmet-abcd-bypass/build_{B,C,D,finalize}.log`）。D 引擎新 SHA256 `5e4ecfc5...`（重建 nondeterministic，权重不变）。
- 冒烟：8s 合成 bare-head 视频，uid 计数 `{6:2,5:2,4:2,3:2,1:2}`，A/C/D 报警、B 不报警，输出 `A-B` 图 1 张、失败 0；存证 `logs/2026-12-28/helmet-abcd-bypass/smoke_ABCD_A-B.jpg`。
- 启动快照（elapsed 157.4s）：51,102 帧；36/58 路有帧；22 路无帧（其中 21 路生产状态亦离线，1898 生产状态 online 但暂未出帧）；差异 0；图片失败 0；无 ERROR/Traceback。
- 运行时注意：启动后 GPU2 约 27GB / 74%（含原有 ~5.5GB）；生产 `safety-detector-a/b` 保持 Up，GPU0/1 未动。

## 证据/归档

- 启动记录与哈希：`logs/2026-12-28/helmet-abcd-bypass/{startup.txt,artifacts.sha256,deploy_config.yaml,build_*.log,smoke_ABCD_A-B.jpg}`
- 配置与脚本：`sandbox/helmet_abcd_bypass/prepare.py`（改为可从生产部署重建）、`bypass_runner.py` 未改。
- 待完成：容器退出后核对 Exit 0/无 ERROR/图片失败数，统计三种对比最终结果，写 `temp2/helmet_abcd_bypass_20261228_run1/README.md` 与本记录最终段，并追加最终归档。
