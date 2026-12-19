#!/usr/bin/env python3
"""临时监控网页：摄像头 2485 的 DeepStream 出流 / person 框 / harness VLM 判定。

只读运行数据，不建 RTSP 连接、不改检测进程：
  - 每 60s：deploy/runtime-b/status.json + server-b.log 的 health src=32 frames
    输出一次 DeepStream 出流结果（online / fps / last_frame_age / 60s 帧增量）
  - 每 10s：解析 server-b.log 的 harness-vlm 日志，输出 person 框检测与 harness 判定结果
  - 每 10s：探测本机 vLLM /v1/models 是否可达（辅助判断 harness 服务）
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HK_TZ = timezone(timedelta(hours=8))
HEALTH_RE = re.compile(r"health src=\d+ camera=(\S+) frames=(\d+) last_frame=(\S+)")
HARNESS_OK_RE = re.compile(
    r"harness-vlm camera=(?P<cam>.+?) frame=(?P<frame>\d+) p(?P<pidx>\d+) "
    r"det=(?P<det>[\d.]+) -> (?P<verdict>wearing|no_harness) "
    r"\(p_compliant=(?P<pc>[\d.]+), color=(?P<color>[\d.]+), "
    r"style=(?P<style>[\d.]+), (?P<ms>\d+)ms\)"
)
HARNESS_ERR_RE = re.compile(
    r"harness-vlm camera=(?P<cam>.+?) frame=(?P<frame>\d+) p(?P<pidx>\d+) "
    r"(?P<kind>invalid crops|VLM error: .*)"
)
ALERT_RE = re.compile(r"alert camera=(?P<cam>.+?) rule=no_harness\b")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{4}|Z))")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def parse_ts(iso_text: str | None) -> float | None:
    if not iso_text:
        return None
    s = iso_text.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    elif re.search(r"[+-]\d{4}$", s):
        s = s[:-2] + ":" + s[-2:]
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def read_status(path: Path, camera_id: str) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}
    cam = None
    for c in raw.get("cameras") or []:
        if str(c.get("id")) == str(camera_id):
            cam = c
            break
    return {
        "ok": True,
        "pipeline": raw.get("pipeline"),
        "updated_at": raw.get("updated_at"),
        "updated_ts": parse_ts(raw.get("updated_at")),
        "camera": cam,
    }


def check_vlm(url: str) -> tuple[bool, str]:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=3) as resp:
            status = resp.status
            body = resp.read(200).decode("utf-8", errors="replace")
        return 200 <= status < 300, f"HTTP {status} {body[:80]}"
    except Exception as exc:
        return False, repr(exc)


class LogFollower:
    """增量读取日志（JSON line），处理轮转/截断。"""

    def __init__(self, path: Path, initial_tail_bytes: int = 4 * 1024 * 1024):
        self.path = path
        self.initial_tail_bytes = initial_tail_bytes
        self.offset = 0
        self.inode = None
        self._init = False

    def read_new(self) -> list[str]:
        try:
            st = self.path.stat()
        except OSError:
            return []
        if not self._init or st.st_ino != self.inode or st.st_size < self.offset:
            self.inode = st.st_ino
            self.offset = max(0, st.st_size - self.initial_tail_bytes)
            self._init = True
        if st.st_size <= self.offset:
            return []
        try:
            with self.path.open("rb") as fp:
                fp.seek(self.offset)
                data = fp.read()
        except OSError:
            return []
        self.offset += len(data)
        lines = data.decode("utf-8", errors="replace").splitlines()
        return [line for line in lines if line.strip()]


class Monitor:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.follower = LogFollower(Path(args.log), args.initial_tail_bytes)
        self.events: deque = deque(maxlen=4000)
        self.health: deque = deque(maxlen=200)       # (ts, frames, last_frame_token)
        self.last_judged_ever: dict | None = None
        self.last_person_ever: dict | None = None
        self.last_alert_ever: dict | None = None
        self.last_harness_startup: dict | None = None
        self.deepstream_history: deque = deque(maxlen=120)
        self.event_history: deque = deque(maxlen=180)
        self.latest_ds: dict | None = None
        self.latest_person: dict | None = None
        self.latest_harness: dict | None = None
        # 日志按香港日期归档到 logs/YYYY-MM-DD/...；默认 --out 含 {date} 占位符，跨日自动切换。
        self.out_pattern = str(args.out)
        if "{date}" not in self.out_pattern:
            Path(self.out_pattern).parent.mkdir(parents=True, exist_ok=True)
        self._stop = threading.Event()

    # ------------------------------------------------------------ log parsing
    def _parse_line(self, line: str, now: float):
        if not line.startswith("{"):
            return
        try:
            rec = json.loads(line)
            text = rec.get("text")
            if not isinstance(text, str):
                return
            ts = None
            t = rec.get("time") or {}
            if isinstance(t, dict) and isinstance(t.get("timestamp"), (int, float)):
                ts = float(t["timestamp"])
            if ts is None:
                m = TS_RE.match(text)
                ts = parse_ts(m.group(1)) if m else None
            if ts is None:
                ts = now
        except Exception:
            return
        cam_id = str(self.args.camera_id)
        cam_name = self.args.camera_name

        m = HEALTH_RE.search(text)
        if m and m.group(1) == cam_id:
            self.health.append((ts, int(m.group(2)), m.group(3)))
            return

        if "harness-vlm 已启用" in text and "跳过采样" not in text:
            self.last_harness_startup = {"ts": ts, "at": iso(ts), "text": text[:240]}
            return

        m = HARNESS_OK_RE.search(text)
        if m and m.group("cam") == cam_name:
            ev = {
                "ts": ts, "at": iso(ts), "type": "judged",
                "camera": cam_name, "frame": int(m.group("frame")),
                "person": int(m.group("pidx")), "det_conf": float(m.group("det")),
                "verdict": m.group("verdict"),
                "p_compliant": float(m.group("pc")),
                "p_color": float(m.group("color")),
                "p_style": float(m.group("style")),
                "elapsed_ms": int(m.group("ms")),
            }
            self.events.append(ev)
            self.last_person_ever = ev
            self.last_judged_ever = ev
            return

        m = HARNESS_ERR_RE.search(text)
        if m and m.group("cam") == cam_name:
            ev = {
                "ts": ts, "at": iso(ts), "type": "person_error",
                "camera": cam_name, "frame": int(m.group("frame")),
                "person": int(m.group("pidx")), "error": m.group("kind"),
            }
            self.events.append(ev)
            self.last_person_ever = ev
            return

        m = ALERT_RE.search(text)
        if m and m.group("cam") == cam_name:
            ev = {"ts": ts, "at": iso(ts), "type": "alert",
                  "camera": cam_name, "text": text[:200]}
            self.events.append(ev)
            self.last_alert_ever = ev

    def _read_logs(self, now: float):
        for line in self.follower.read_new():
            self._parse_line(line, now)
        cutoff = now - 300
        while self.events and self.events[0]["ts"] < cutoff:
            self.events.popleft()
        while self.health and self.health[0][0] < now - 600:
            self.health.popleft()

    # ------------------------------------------------------------ snapshot helpers
    def _stream_state(self, now: float) -> dict:
        st = read_status(Path(self.args.status), self.args.camera_id)
        cam = st.get("camera") or {}
        updated_ts = st.get("updated_ts")
        status_age = round(now - updated_ts, 1) if updated_ts else None
        online = bool(cam.get("online"))
        age = cam.get("last_frame_age_seconds")
        stream_ok = (
            st.get("ok") and st.get("pipeline") == "running"
            and online and age is not None and float(age) <= 30
            and status_age is not None and status_age <= 20
        )
        return {"status": st, "camera": cam, "status_age": status_age,
                "online": online, "age": age, "stream_ok": stream_ok}

    def _event_snapshot(self, now: float, vlm_ok: bool, vlm_detail: str):
        win = float(self.args.event_interval)
        start = now - win
        recent = [e for e in self.events if e["ts"] >= start]
        person_events = [e for e in recent if e["type"] in ("judged", "person_error")]
        judged = [e for e in recent if e["type"] == "judged"]
        errors = [e for e in recent if e["type"] == "person_error"]
        alerts = [e for e in recent if e["type"] == "alert"]
        stream = self._stream_state(now)

        frames = sorted({e["frame"] for e in person_events})
        det_confs = [e["det_conf"] for e in judged]
        person_state = "ok" if person_events else (
            "stream_offline" if not stream["stream_ok"] else "no_person")
        if person_events:
            person_msg = f"检出 {len(person_events)} 个 person 框（{len(frames)} 帧）"
            if det_confs:
                person_msg += f"，最高 person conf={max(det_confs):.2f}"
        elif not stream["stream_ok"]:
            person_msg = "DeepStream 出流异常，无法判断 person 框"
        else:
            person_msg = "本轮 10s 未检出 person 框（可能画面无人）"
        last_p_ts = self.last_person_ever["ts"] if self.last_person_ever else None
        person = {
            "checked_at": iso(now), "checked_ts": now,
            "window_s": win, "state": person_state,
            "detected": bool(person_events), "persons": len(person_events),
            "frames": len(frames), "errors": len(errors),
            "max_det_conf": round(max(det_confs), 3) if det_confs else None,
            "last_seen_at": iso(last_p_ts),
            "last_seen_age_s": round(now - last_p_ts, 1) if last_p_ts else None,
            "stream_online": stream["online"],
            "stream_age_s": stream["age"],
            "message": person_msg,
            "recent": list(person_events[-5:]),
        }

        wearing = sum(1 for e in judged if e["verdict"] == "wearing")
        no_harness = sum(1 for e in judged if e["verdict"] == "no_harness")
        if not vlm_ok:
            harness_state = "error"
            harness_msg = f"VLM 服务不可达: {vlm_detail}"
        elif judged and not errors:
            harness_state = "ok"
            harness_msg = f"VLM 判定 {len(judged)} 次（wearing={wearing}, no_harness={no_harness}）"
        elif judged and errors:
            harness_state = "warning"
            harness_msg = f"部分判定失败：成功 {len(judged)} 次，错误 {len(errors)} 次"
        elif errors:
            harness_state = "error"
            harness_msg = f"person 有框但 VLM 判定失败 {len(errors)} 次"
        elif not stream["stream_ok"]:
            harness_state = "stream_offline"
            harness_msg = "DeepStream 出流异常，无 person 输入，无法触发 harness 判定"
        else:
            harness_state = "idle"
            harness_msg = "本轮 10s 无 person 输入，VLM 服务正常，等待画面出现人员"
        latest_judged = None
        if self.last_judged_ever:
            latest_judged = dict(self.last_judged_ever)
            latest_judged["age_s"] = round(now - latest_judged["ts"], 1)
        last_alert_ts = self.last_alert_ever["ts"] if self.last_alert_ever else None
        harness = {
            "checked_at": iso(now), "checked_ts": now,
            "window_s": win, "state": harness_state,
            "vlm_ok": vlm_ok, "vlm_detail": vlm_detail,
            "judged": len(judged), "wearing": wearing,
            "no_harness": no_harness, "errors": len(errors),
            "alerts": len(alerts),
            "last_alert_at": iso(last_alert_ts),
            "last_alert_age_s": round(now - last_alert_ts, 1) if last_alert_ts else None,
            "latest_judged": latest_judged,
            "recent": list(judged[-5:]),
            "message": harness_msg,
        }
        return person, harness

    def _deepstream_snapshot(self, now: float) -> dict:
        stream = self._stream_state(now)
        cam = stream["camera"] or {}
        status = stream["status"]
        latest = self.health[-1] if self.health else None
        frames_now = latest[1] if latest else None
        delta = None
        delta_span = None
        if latest:
            target = now - float(self.args.deepstream_interval)
            older = None
            for rec in self.health:
                if rec[0] <= target:
                    older = rec
                else:
                    break
            if older is not None:
                delta = frames_now - older[1]
                delta_span = round(latest[0] - older[0], 1)
        if not stream["stream_ok"]:
            state = "error"
            msg = "出流异常：online={} last_frame_age={} status_age={}".format(
                stream["online"], stream["age"], stream["status_age"])
        elif delta is None:
            state = "warming"
            msg = "已开始分钟统计（累计 frames={}），满 1 分钟给出帧增量".format(frames_now)
        elif delta > 0:
            state = "ok"
            msg = "出流正常：最近约 {:.0f}s 增加 {} 帧".format(
                delta_span or self.args.deepstream_interval, delta)
        else:
            state = "error"
            msg = "出流停滞：最近约 {:.0f}s 帧增量=0".format(
                delta_span or self.args.deepstream_interval)
        return {
            "checked_at": iso(now), "checked_ts": now,
            "state": state,
            "pipeline": status.get("pipeline"),
            "online": stream["online"],
            "fps": cam.get("fps"),
            "last_frame_age_seconds": stream["age"],
            "status_age_seconds": stream["status_age"],
            "frames_total": frames_now,
            "frames_delta": delta,
            "delta_span_seconds": delta_span,
            "last_frame_token": latest[2] if latest else None,
            "message": msg,
        }

    # ------------------------------------------------------------ background loop
    def run_loop(self):
        now = time.time()
        self._read_logs(now)
        next_event = now
        next_ds = now
        while not self._stop.is_set():
            now = time.time()
            try:
                self._read_logs(now)
                if now >= next_event:
                    vlm_ok, vlm_detail = check_vlm(self.args.vlm_url)
                    person, harness = self._event_snapshot(now, vlm_ok, vlm_detail)
                    with self.lock:
                        self.latest_person = person
                        self.latest_harness = harness
                        self.event_history.append({"person": person, "harness": harness})
                    self._append_out({"type": "event", "person": person, "harness": harness})
                    next_event = now + float(self.args.event_interval)
                if now >= next_ds:
                    ds = self._deepstream_snapshot(now)
                    with self.lock:
                        self.latest_ds = ds
                        self.deepstream_history.append(ds)
                    self._append_out({"type": "deepstream", "deepstream": ds})
                    next_ds = now + float(self.args.deepstream_interval)
            except Exception as exc:
                self._append_out({"type": "monitor_error", "at": iso(now), "error": repr(exc)})
            self._stop.wait(1.0)

    def _out_path(self) -> Path:
        date = datetime.now(HK_TZ).strftime("%Y-%m-%d")
        return Path(self.out_pattern.replace("{date}", date))

    def _append_out(self, rec: dict):
        try:
            path = self._out_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def snapshot(self) -> dict:
        now = time.time()
        with self.lock:
            ds = self.latest_ds
            person = self.latest_person
            harness = self.latest_harness
            ds_hist = list(self.deepstream_history)[-20:]
            ev_hist = list(self.event_history)[-30:]
            startup = dict(self.last_harness_startup) if self.last_harness_startup else None
        return {
            "camera_id": self.args.camera_id,
            "camera_name": self.args.camera_name,
            "generated_at": iso(now),
            "generated_ts": now,
            "deepstream_interval_s": self.args.deepstream_interval,
            "event_interval_s": self.args.event_interval,
            "deepstream": {
                "latest": ds,
                "history": [{
                    "at": x["checked_at"], "state": x["state"],
                    "online": x["online"], "fps": x["fps"],
                    "last_frame_age_seconds": x["last_frame_age_seconds"],
                    "frames_total": x["frames_total"],
                    "frames_delta": x["frames_delta"],
                    "message": x["message"],
                } for x in ds_hist],
            },
            "person": person,
            "person_history": [{
                "at": x["person"]["checked_at"], "state": x["person"]["state"],
                "persons": x["person"]["persons"], "frames": x["person"]["frames"],
                "max_det_conf": x["person"]["max_det_conf"],
                "message": x["person"]["message"],
            } for x in ev_hist[-12:]],
            "harness": harness,
            "harness_history": [{
                "at": x["harness"]["checked_at"], "state": x["harness"]["state"],
                "judged": x["harness"]["judged"],
                "wearing": x["harness"]["wearing"],
                "no_harness": x["harness"]["no_harness"],
                "message": x["harness"]["message"],
            } for x in ev_hist[-12:]],
            "harness_startup": startup,
        }

    def stop(self):
        self._stop.set()


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Camera 2485 Harness 监测</title>
<style>
:root{color-scheme:dark}
body{margin:0;background:#0c1117;color:#e6edf3;font:14px/1.5 -apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
header{padding:18px 24px 10px;border-bottom:1px solid #223041}
h1{margin:0;font-size:20px}
.sub{color:#8b98a8;font-size:12px;margin-top:4px}
main{padding:18px 24px;display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(360px,1fr))}
.card{background:#121a24;border:1px solid #233244;border-radius:10px;padding:16px}
.card h2{font-size:16px;margin:0 0 10px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.badge{padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.badge.ok{background:#123b26;color:#66e3a4;border:1px solid #1d6b46}
.badge.error{background:#4a1717;color:#ff8c8c;border:1px solid #8b2b2b}
.badge.warn{background:#45340f;color:#ffd166;border:1px solid #7c5b18}
.badge.idle{background:#243140;color:#aebdcc;border:1px solid #3a4d63}
.kv{display:grid;grid-template-columns:140px 1fr;gap:4px 10px;margin:8px 0}
.kv .k{color:#8b98a8}
.msg{font-size:15px;font-weight:600;margin:6px 0 10px}
.small{color:#8b98a8;font-size:12px}
table{width:100%;border-collapse:collapse;margin-top:10px;font-size:12px}
th,td{padding:5px 6px;border-bottom:1px solid #1d2a38;text-align:left}
th{color:#8b98a8;font-weight:500}
tr:last-child td{border-bottom:none}
code{background:#0a1018;padding:1px 4px;border-radius:4px}
.logbox{max-height:180px;overflow:auto;background:#0a1018;border:1px solid #1e2c3b;border-radius:6px;padding:8px;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap}
footer{padding:10px 24px 24px;color:#8b98a8;font-size:12px}
</style>
</head>
<body>
<header>
<h1>Camera 2485 安全带检测监测</h1>
<div class="sub">第 1 项每 <b>60s</b> 采样；第 2、3 项每 <b>10s</b> 刷新；页面每 10s 自动请求后端。只读现有 DeepStream 管线数据，不新建拉流。</div>
</header>
<main>
  <section class="card" id="ds-card">
    <h2>1. DeepStream 出流 <span id="ds-badge" class="badge idle">等待数据</span></h2>
    <div id="ds-msg" class="msg">-</div>
    <div class="kv" id="ds-kv"></div>
    <div class="small" id="ds-time"></div>
    <table><thead><tr><th>时间(UTC)</th><th>结果</th><th>fps</th><th>帧增量</th><th>last_frame_age</th></tr></thead><tbody id="ds-hist"></tbody></table>
  </section>

  <section class="card" id="person-card">
    <h2>2. Person 框检测 <span id="person-badge" class="badge idle">等待数据</span></h2>
    <div id="person-msg" class="msg">-</div>
    <div class="kv" id="person-kv"></div>
    <div class="small" id="person-time"></div>
    <div class="logbox" id="person-recent">-</div>
  </section>

  <section class="card" id="harness-card">
    <h2>3. Harness 算法判定 <span id="harness-badge" class="badge idle">等待数据</span></h2>
    <div id="harness-msg" class="msg">-</div>
    <div class="kv" id="harness-kv"></div>
    <div class="small" id="harness-time"></div>
    <div class="logbox" id="harness-recent">-</div>
  </section>
</main>
<footer id="footer">-</footer>
<script>
const STATE_LABEL={ok:'正常',error:'异常',warn:'告警',warning:'告警',idle:'待机',no_person:'无 person',stream_offline:'出流异常',warming:'统计中'};
function badge(el,state){el.className='badge '+(state==='ok'?'ok':(state==='error'||state==='stream_offline'?'error':(state==='warning'||state==='warn'?'warn':'idle')));el.textContent=STATE_LABEL[state]||state||'-';}
function kv(el,rows){el.innerHTML=rows.map(([k,v])=>`<div class="k">${k}</div><div>${v??'-'}</div>`).join('');}
function fmtNum(v,d=1){return (v===null||v===undefined||Number.isNaN(Number(v)))?'-':Number(v).toFixed(d);}
function esc(s){return String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function render(data){
  const ds=data.deepstream?.latest||{};
  badge(document.getElementById('ds-badge'),ds.state);
  document.getElementById('ds-msg').textContent=ds.message||'暂无结果';
  kv(document.getElementById('ds-kv'),[
    ['pipeline',ds.pipeline],['online',ds.online],['fps',fmtNum(ds.fps,1)],
    ['last_frame_age',ds.last_frame_age_seconds==null?'-':fmtNum(ds.last_frame_age_seconds,1)+'s'],
    ['60s帧增量',ds.frames_delta==null?'-':ds.frames_delta],['累计frames',ds.frames_total],
    ['status_age',ds.status_age_seconds==null?'-':fmtNum(ds.status_age_seconds,1)+'s'],
  ]);
  document.getElementById('ds-time').textContent='最近检查: '+(ds.checked_at||'-')+'（每60秒一项）';
  document.getElementById('ds-hist').innerHTML=(data.deepstream?.history||[]).slice().reverse().slice(0,10).map(x=>`<tr><td>${esc(x.at)}</td><td>${esc(STATE_LABEL[x.state]||x.state)}</td><td>${fmtNum(x.fps,1)}</td><td>${x.frames_delta??'-'}</td><td>${x.last_frame_age_seconds==null?'-':fmtNum(x.last_frame_age_seconds,1)+'s'}</td></tr>`).join('');

  const p=data.person||{};
  badge(document.getElementById('person-badge'),p.state);
  document.getElementById('person-msg').textContent=p.message||'暂无结果';
  kv(document.getElementById('person-kv'),[
    ['本轮 person 框数',p.persons],['涉及帧数',p.frames],['最高 person conf',p.max_det_conf==null?'-':fmtNum(p.max_det_conf,3)],
    ['本轮错误',p.errors],['最近一次检出',p.last_seen_at?`${p.last_seen_at} (${p.last_seen_age_s}s前)`:'无'],
    ['DeepStream online',p.stream_online],
  ]);
  document.getElementById('person-time').textContent='最近检查: '+(p.checked_at||'-')+'（每10秒一项）';
  document.getElementById('person-recent').textContent=(p.recent||[]).length?p.recent.map(e=>`${e.at} frame=${e.frame} p${e.person} `+(e.type==='judged'?`det=${e.det_conf}`:`error=${e.error}`)).join('\n'):'本轮暂无 person 日志';

  const h=data.harness||{};
  badge(document.getElementById('harness-badge'),h.state);
  document.getElementById('harness-msg').textContent=h.message||'暂无结果';
  const lj=h.latest_judged;
  kv(document.getElementById('harness-kv'),[
    ['本轮判定数',h.judged],['wearing',h.wearing],['no_harness',h.no_harness],
    ['判定错误',h.errors],['VLM服务',h.vlm_ok?'正常':'异常'],
    ['本轮 no_harness 告警',h.alerts],
    ['最近判定',lj?`${lj.verdict} (p_compliant=${lj.p_compliant}, color=${lj.p_color}, style=${lj.p_style}, ${lj.at})`:'暂无'],
  ]);
  document.getElementById('harness-time').textContent='最近检查: '+(h.checked_at||'-')+'（每10秒一项）· VLM: '+(h.vlm_detail||'-');
  document.getElementById('harness-recent').textContent=(h.recent||[]).length?h.recent.map(e=>`${e.at} frame=${e.frame} p${e.person} det=${e.det_conf} -> ${e.verdict} (p_compliant=${e.p_compliant}, color=${e.p_color}, style=${e.p_style}, ${e.elapsed_ms}ms)`).join('\n'):'本轮暂无判定日志';
  document.getElementById('footer').textContent='数据生成: '+(data.generated_at||'-')+' · 摄像头: '+(data.camera_id||'-')+' '+(data.camera_name||'');
}
async function refresh(){
  try{
    const res=await fetch('/api/status',{cache:'no-store'});
    if(!res.ok) throw new Error('HTTP '+res.status);
    render(await res.json());
  }catch(e){
    document.getElementById('footer').textContent='刷新失败: '+e;
  }
}
refresh();
setInterval(refresh,10000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    monitor: Monitor = None

    def do_GET(self):
        if self.path.startswith("/api/status"):
            body = json.dumps(self.monitor.snapshot(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=18084)
    ap.add_argument("--status", default=str(ROOT / "deploy/runtime-b/status.json"))
    ap.add_argument("--log", default=str(ROOT / "deploy/logs/server-b.log"))
    ap.add_argument("--camera-id", default="2485")
    ap.add_argument("--camera-name", default="AI Camera2485")
    ap.add_argument("--vlm-url", default="http://127.0.0.1:8013/v1/models")
    ap.add_argument("--deepstream-interval", type=float, default=60.0)
    ap.add_argument("--event-interval", type=float, default=10.0)
    ap.add_argument("--out", default=str(ROOT / "logs" / "{date}" / "harness-monitor" / "results.jsonl"))
    ap.add_argument("--initial-tail-bytes", type=int, default=4 * 1024 * 1024)
    args = ap.parse_args()

    monitor = Monitor(args)
    Handler.monitor = monitor
    t = threading.Thread(target=monitor.run_loop, daemon=True, name="monitor-loop")
    t.start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"harness monitor listening on http://{args.host}:{args.port}/ "
          f"camera={args.camera_id} status={args.status} log={args.log}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        monitor.stop()
        server.server_close()


if __name__ == "__main__":
    main()
