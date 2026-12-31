# 2026-12-28 按摄像头 GIE 变体 + cam2662 整帧 helmet detector

记录于 2026-12-28（香港时间）。生产变更记录见
`logs/2026-12-28/CHG-20261228-cam-gie-variant/{change.md,events.jsonl,verification.txt}`。

## 目标

- 2662 使用 12-21 15:15–15:20 更新前拓扑：同一 `1107-update` 权重，整帧 detector（`process-mode=1`），不是二级 person 裁剪 SGIE。
- safety-api 添加 helmet 算法默认仍为二级 SGIE；仅配置了 `algorithm_gies` 的摄像头走变体，算法 ID/参数/对外视图不变。

## 实现

- `server/config.py::validate_config`：校验摄像头可选 `algorithm_gies`（基础算法 ID → 已定义 GIE，必须与基础 GIE 同类且同违规类）。
- `server/api/config_store.py::_set_algorithms`：生成 `__cam__` 规则时应用变体 gie；即使 params 为空也强制生成按路规则，避免落回基础二级 GIE；非法变体返回 422 `INVALID_GIE_VARIANT`。
- `deploy/config.a.yaml`（node A）：新增 `model.gies.helmet_frame`（detector，无 attach，uid 4，同权重）；cam 2662 加 `algorithm_gies: {no_helmet: helmet_frame}`。
- `deploy/generated/helmet_frame/helmet/1107-update/`：复用同权重 ONNX/engine（sha 与 helmet 相同），生成 `pgie_config.txt`（process-mode=1、gie-unique-id=4）。
- `tests/test_gie_variant.py` 覆盖变体生成、默认仍二级、非法变体拒绝、缺 GIE 返回 422；`API-v1.md` 补充说明。
- API 镜像仅用 HEAD server + 本功能 patch 重建（未带入工作区其他未提交改动）；旧镜像保留为 `safety-api:rollback-20261228-gie-variant`。

## 验证

- 单元测试 36 个通过（`unit_tests.log`），`load_config` 校验 config.a/b 通过。
- API 重建健康；`PUT /v1/cameras/2662/algorithms {"algorithms":[{"id":"no_helmet"}]}` 成功（op_20261228_092331_32f22e，rev 88）。
- `deploy/config.a.yaml`：生成规则 `__cam__2662__e6af5948__no_helmet` → gie `helmet_frame`，alert_type no_helmet；cam2662 API 视图仍为算法 id `no_helmet`、参数 60/8/0.5。
- detector-a 重载：`inference group=4 sources=[25] models=['helmet_frame', 'person']`，2662 在线，INI `process-mode=1 gie-unique-id=4`，无 ERROR；B 节点未变（rev 79）。

## 回滚

- 恢复 `baseline/config.a.yaml` 并触发 detector-a reload（cam2662 回到 `helmet` 二级），或按 `change.md` 回滚 API 镜像 tag。
- 未删除 `deploy/generated/helmet_frame/`（未被引用时无害）。

## 遗留/限制

- 未验证 2662 整帧模型的告警准确率；本次只验证拓扑切换和 API/配置链路。2662 当前 `last_alert_at=null`，后续需观察真实告警并按需复跑。
- 未额外重载 detector-b（B 配置和运行进程未改）。
