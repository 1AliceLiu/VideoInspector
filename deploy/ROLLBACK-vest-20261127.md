# no_vest 模型切换与回滚（2026-11-27）

## 当前生产

- 新模型：`deploy/models/vest/yolo26scls_ppeVest_20261126/E3_yolo26s-cls_448px_s20261117_E2_conservative_nosuit_black_hard_20261126_122808_deploy.pt`
- 新引擎：`deploy/generated/vest_cls/vest/yolo26scls_ppeVest_20261126/best_dyn_fp16.engine`
- A/B 配置的 `model.gies.vest_cls.source` 都已指向新模型。
- 引擎在物理 GPU2 旁路编译，未占用生产 GPU0/1。

## 回滚

配置回滚包：

```text
deploy/models/vest/vest-switch-20261127/
```

执行：

```bash
cd /home/pzq/projects/VideoInspector/deploy
./models/vest/vest-switch-20261127/switch.sh rollback
# 顺序重启 A/B（先 A 后 B）
docker compose --env-file .env --profile split restart detector-a
sleep 45
docker compose --env-file .env --profile split restart detector-b
```

旧模型/旧引擎保持原位：

- 旧模型：`deploy/models/vest/E3_yolo26s-cls_448px_s20261117_E2_conservative_nosuit_black_20261118_105021/weights/E3_yolo26s-cls_448px_s20261117_E2_conservative_nosuit_black_deploy.pt`
- 旧引擎：`deploy/generated/vest_cls/vest/E3_yolo26s-cls_448px_s20261117_E2_conservative_nosuit_black_20261118_105021/best_dyn_fp16.engine`

回滚不需要重新编译引擎。

## 验证

```bash
docker logs --tail 120 safety-detector-a | grep -E "模型 vest_cls|best_dyn_fp16|deserialized trt engine"
docker logs --tail 120 safety-detector-b | grep -E "模型 vest_cls|best_dyn_fp16|deserialized trt engine"
```

回滚后应看到旧目录：

```text
/app/deploy/generated/vest_cls/vest/E3_yolo26s-cls_448px_s20261117_E2_conservative_nosuit_black_20261118_105021/best_dyn_fp16.engine
```

## 提交锚点

- 代码/API：`5d65265`、`311d274`、`9f3dbdb`
- 生产配置切到新模型：`b18211d`
