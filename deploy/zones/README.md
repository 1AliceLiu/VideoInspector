# 区域标定文件（intrusion zones）

本目录由临时标定页 `temp/zone-draw-20261214/` 生成：

- `deploy/zones/<cam>/<id>.txt`：每个摄像头、每个区域一个文件；
- `deploy/zones/<cam>/_index.json`：该摄像头的区域索引；
- `deploy/zones/zones.json`：全部摄像头汇总。

单个 txt 格式（归一化坐标 0~1）：

```json
{
  "schema_version": "zone-v1",
  "camera_id": "1817",
  "id": "r9-1",
  "anchor": "feet",
  "points": [[0.2943, 0.3311], [0.4398, 0.3408], [0.5252, 0.6883]]
}
```

约束：3~32 个顶点、简单多边形（不自交）、anchor 为 `feet` 或 `center`、面积大于 0。
这些 txt 是标定输入文件；保存后需由维护人员转成摄像头的 `intrusion` 规则
`zones` 参数并写入 API。运行中的检测服务读取的是配置文件/API 配置，不直接读取本目录。
