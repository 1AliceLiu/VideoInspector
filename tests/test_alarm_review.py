import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "temp" / "ATS"))

from alarm_review.server import Handler, Store  # noqa: E402


class PlatformState:
    def __init__(self):
        self.downstream_posts = []
        self.false_calls = []
        self.lock = threading.Lock()
        self.alarm_id = 101
        self.list_items = []


class MockPlatform(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state: PlatformState = self.server.state
        if self.path.startswith("/protal/ai-alarm/list"):
            self._json({"code": 0, "data": {"list": state.list_items}})
            return
        if self.path.startswith("/protal/ai-alarm/evidence"):
            body = b"\xff\xd8platform-frame\xff\xd9"
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._json({"code": 404}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        state: PlatformState = self.server.state
        if self.path.startswith("/protal/ai-alarm/false-alarm/"):
            with state.lock:
                state.false_calls.append(self.path)
            self._json({"code": 0, "message": "ok"})
            return
        if self.path.startswith("/ATSSSSS/yoloAi/callbackSave"):
            with state.lock:
                state.downstream_posts.append(raw)
            self._json({"status": 200, "res": {"saved": True}})
            return
        self._json({"code": 404}, 404)


@pytest.fixture
def env(tmp_path):
    state = PlatformState()
    mock = ThreadingHTTPServer(("127.0.0.1", 0), MockPlatform)
    mock.state = state
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    base_up = f"http://127.0.0.1:{mock.server_address[1]}"
    platform_api = base_up + "/protal/ai-alarm"
    downstream = base_up + "/ATSSSSS/yoloAi/callbackSave"
    cameras = tmp_path / "cameras.yaml"
    cameras.write_text(
        "project_camera_count: 2\ncameras:\n"
        "- {id: '2766', name: 'Cam 2766', deployed: true}\n"
        "- {id: '2895', name: 'Cam 2895', deployed: true}\n"
        "- {id: '9999', name: 'Cam 9999', deployed: false}\n",
        encoding="utf-8",
    )
    store = Store(tmp_path / "data", cameras, platform_api, downstream, tmp_path / "logs")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.store = store
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def request(path, method="GET", payload=None, raw=None, extra_headers=None):
        data = raw
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode()
        if data is not None:
            headers["Content-Type"] = "application/json"
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    yield {"base": base, "request": request, "state": state,
           "store": store, "tmp_path": tmp_path}
    server.shutdown()
    server.server_close()
    mock.shutdown()
    mock.server_close()


def _callback(alarm_id=101, camera_id="2766", alert_type="no_helmet", **extra):
    payload = {
        "alarmId": alarm_id,
        "cameraId": camera_id,
        "cameraName": "Cam " + camera_id,
        "violationType": alert_type,
        "eventTime": "2026-12-30 10:00:00",
        "framePath": f"20261230/{camera_id}/frame.jpg",
        "frameUrl": "http://platform/protal/ai-alarm-evidence",
    }
    payload.update(extra)
    return payload


def _set_source(env, alarm_id=101, camera_id="2766", alert_type="no_helmet"):
    env["state"].alarm_id = alarm_id
    env["state"].list_items = [{
        "id": alarm_id,
        "cameraId": camera_id,
        "cameraName": "Cam " + camera_id,
        "alarmType": alert_type,
        "eventTime": "2026-12-30 10:00:00",
        "topConfidence": 0.77,
        "framePath": f"20261230/{camera_id}/frame.jpg",
        "rawPayload": json.dumps({
            "event_id": f"evt_src_{alarm_id}", "camera_id": camera_id,
            "alert_type": alert_type, "objects": [],
        }),
    }]


def test_callback_ingest_confirm_false_and_export(env):
    request = env["request"]
    state = env["state"]
    _set_source(env)
    payload = _callback()
    raw = json.dumps(payload).encode()
    status, body = request("/protal/ai-alarm/callback", "POST", raw=raw)
    assert status == 200 and json.loads(body)["message"] == "accepted"
    assert state.downstream_posts == []

    # 幂等重复与 test 探测
    status, body = request("/protal/ai-alarm/callback", "POST", raw=raw)
    assert status == 200 and json.loads(body)["message"] == "duplicate ignored"
    status, body = request("/protal/ai-alarm/callback", "POST",
                           raw=json.dumps({"test": True, "alarmId": -1,
                                           "cameraId": "TEST", "violationType": "water_gap"}).encode())
    assert status == 200 and "test ignored" in json.loads(body)["message"]

    data = json.loads(request("/api/alarms")[1])
    assert data["total"] == 1
    item = data["list"][0]
    assert item["platform_alarm_id"] == 101
    assert item["camera_id"] == "2766"
    assert item["alert_type"] == "no_helmet"
    assert item["event_time"] == "2026-12-30 10:00:00"
    assert item["confidence"] == 0.77
    assert item["has_frame"] is True
    local_id = item["id"]
    status, frame = request(f"/evidence?id={local_id}")
    assert status == 200 and frame == b"\xff\xd8platform-frame\xff\xd9"

    # 确认上报：原样转发平台回调 body 到 ATS 下游
    status, body = request(f"/api/alarms/{local_id}/confirm", "POST", {})
    assert status == 200 and json.loads(body)["status"] == "SUCCESS"
    assert len(state.downstream_posts) == 1
    assert state.downstream_posts[0] == raw
    status, _ = request(f"/api/alarms/{local_id}/confirm", "POST", {})
    assert status == 200 and len(state.downstream_posts) == 1

    # 误报：本地 + 平台 false-alarm
    status, body = request(f"/api/alarms/{local_id}/false-alarm", "POST",
                           {"flag": 1, "remark": "误检"})
    res = json.loads(body)
    assert status == 200 and res["alarm"]["is_false_alarm"] == 1
    assert res["platform_sync"] == 1
    assert any("false-alarm/101" in c and "flag=1" in c for c in state.false_calls)
    status, body = request("/api/export?false_alarm=1&format=json")
    rows = json.loads(body)
    assert len(rows) == 1 and rows[0]["platform_alarm_id"] == 101
    assert Path(rows[0]["frame_file"]).is_file()
    assert Path(rows[0]["raw_file"]).is_file()
    assert Path(rows[0]["callback_file"]).is_file()

    status, body = request(f"/api/alarms/{local_id}/false-alarm", "POST", {"flag": 0})
    assert status == 200 and json.loads(body)["alarm"]["is_false_alarm"] == 0
    assert any("false-alarm/101" in c and "flag=0" in c for c in state.false_calls)


def test_false_before_confirm_marks_platform_and_blocks_confirm(env):
    request = env["request"]
    state = env["state"]
    _set_source(env, alarm_id=102, camera_id="2895", alert_type="smoking")
    payload = _callback(alarm_id=102, camera_id="2895", alert_type="smoking")
    status, _ = request("/protal/ai-alarm/callback", "POST", payload=payload)
    assert status == 200
    item = json.loads(request("/api/alarms")[1])["list"][0]
    status, body = request(f"/api/alarms/{item['id']}/false-alarm", "POST", {"flag": 1})
    assert status == 200 and json.loads(body)["platform_sync"] == 1
    assert any("false-alarm/102" in c for c in state.false_calls)
    status, body = request(f"/api/alarms/{item['id']}/confirm", "POST", {})
    assert status == 409 and state.downstream_posts == []


def test_reject_unknown_camera(env):
    request = env["request"]
    status, body = request("/protal/ai-alarm/callback", "POST",
                           payload=_callback(alarm_id=103, camera_id="9999"))
    assert status == 400
    assert json.loads(request("/api/alarms")[1])["total"] == 0


def test_confirm_failure_can_retry(env, monkeypatch):
    request = env["request"]
    state = env["state"]
    _set_source(env, alarm_id=104)
    status, _ = request("/protal/ai-alarm/callback", "POST", payload=_callback(alarm_id=104))
    assert status == 200
    item = json.loads(request("/api/alarms")[1])["list"][0]

    from alarm_review import server as srv
    real_post = srv.post_json
    calls = {"n": 0}

    def flaky(url, data, timeout=15.0, headers=None):
        if url == env["store"].downstream_webhook:
            calls["n"] += 1
            if calls["n"] == 1:
                return None, b"", "ConnectionRefusedError: test"
        return real_post(url, data, timeout, headers)

    monkeypatch.setattr(srv, "post_json", flaky)
    status, body = request(f"/api/alarms/{item['id']}/confirm", "POST", {})
    assert status == 502 and json.loads(body)["status"] == "FAILED"
    after = json.loads(request("/api/alarms")[1])["list"][0]
    assert after["dispatch_status"] == "FAILED"
    assert "test" in after["dispatch_last_error"]
    status, body = request(f"/api/alarms/{item['id']}/confirm", "POST", {})
    assert status == 200 and json.loads(body)["status"] == "SUCCESS"
    assert len(state.downstream_posts) == 1


def test_basic_auth_and_callback_token(env):
    import base64
    request = env["request"]
    store = env["store"]
    store.auth = "u:p"
    store.callback_token = "secret-token"
    try:
        assert request("/")[0] == 401
        auth = "Basic " + base64.b64encode(b"u:p").decode()
        assert request("/", extra_headers={"Authorization": auth})[0] == 200
        probe = {"test": True, "alarmId": -1, "cameraId": "TEST", "violationType": "water_gap"}
        assert request("/protal/ai-alarm/callback", "POST", payload=probe)[0] == 401
        assert request("/protal/ai-alarm/callback", "POST", payload=probe,
                       extra_headers={"X-Alarm-Review-Token": "secret-token"})[0] == 200
    finally:
        store.auth = None
        store.callback_token = None
