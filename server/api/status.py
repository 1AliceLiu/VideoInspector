"""运行状态文件读取与过期判断。

检测进程约每 5 秒刷新 runtime/status.json。文件长时间未更新说明检测进程已
退出、卡死或状态写入异常，不能继续把旧快照当作 running/online。
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

STATUS_MAX_AGE = 20.0
STATUS_FUTURE_SKEW = 5.0


def read_status(path: str | Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def status_fresh(data: dict, now: float | None = None,
                 max_age: float = STATUS_MAX_AGE) -> bool:
    if not isinstance(data, dict):
        return False
    raw = data.get("updated_at")
    if not isinstance(raw, str) or not raw:
        return False
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (time.time() if now is None else now) - ts.timestamp()
    except (ValueError, TypeError, OverflowError):
        return False
    return -STATUS_FUTURE_SKEW <= age <= max_age


def pipeline_state(data: dict, fresh: bool | None = None) -> str:
    if not isinstance(data, dict) or not data:
        return "unknown"
    if fresh is None:
        fresh = status_fresh(data)
    if not fresh:
        return "stale"
    return str(data.get("pipeline") or "unknown")


def camera_status_map(data: dict, fresh: bool | None = None) -> dict[str, dict]:
    """{camera_id: status}；状态过期或管线非 running 时清掉在线/帧率字段。"""
    if fresh is None:
        fresh = status_fresh(data)
    live = fresh and data.get("pipeline") == "running"
    result = {}
    for cam in data.get("cameras") or []:
        if not isinstance(cam, dict) or cam.get("id") is None:
            continue
        item = dict(cam)
        if not live:
            item["online"] = False
            item["fps"] = 0
            item["last_frame_age_seconds"] = None
        result[str(cam["id"])] = item
    return result
