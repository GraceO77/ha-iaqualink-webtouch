"""Home Assistant app: auth via ingress, read-only WebTouch, MQTT discovery."""

import asyncio
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs

import account
import guard
import httpx
import paho.mqtt.client as mqtt
from schedule import summary

ROOT = "webtouch_bridge"
FIELDS = {
    "rpm": ("Filter pump speed", None),
    "connected": ("WebTouch connection", "connectivity"),
    "authenticated": ("Authentication", None),
    "sync": ("Last successful sync", "timestamp"),
    "filters": ("Filter schedule", None),
    "cleaners": ("Cleaner schedule", None),
    "enabled": ("Cleaner schedule enabled", None),
    "next_start": ("Next cleaner start", "timestamp"),
}
stop = threading.Event()
wake = threading.Event()
lock = threading.Lock()
nonce = secrets.token_urlsafe(32)
status = "Waiting for first read"


configured = False
login_error = None


def configure_login(options):
    """One password attempt per startup, never silently use a different account."""
    global configured, login_error
    username = (options.pop("username", None) or "").strip()
    password = options.pop("password", None) or ""
    configured = bool(username or password)
    login_error = None
    if not configured:
        return
    if not username or not password:
        login_error = "Set both username and password in Configuration, or clear both. Restart the app."
        return
    try:
        asyncio.run(asyncio.wait_for(account.enroll(username, password), 30))
    except Exception:  # noqa: BLE001 - suppress credential-bearing errors
        login_error = (
            "Configuration sign-in failed. Check account and network, then restart."
        )


def discovery(seconds):
    for key, (name, device_class) in FIELDS.items():
        kind = (
            "binary_sensor"
            if key in ("connected", "authenticated", "enabled")
            else "sensor"
        )
        data = {
            "name": name,
            "unique_id": ROOT + "_" + key,
            "device": {
                "identifiers": [ROOT],
                "name": "iAquaLink WebTouch",
                "manufacturer": "Community",
                "model": "Read-only schedule bridge",
            },
            "state_topic": ROOT + "/" + key,
            "availability_topic": ROOT + "/availability",
            "expire_after": seconds + 240,
        }
        if key == "rpm":
            data.update(
                unit_of_measurement="rpm",
                state_class="measurement",
                icon="mdi:pump",
                force_update=True,
            )
        if device_class:
            data["device_class"] = device_class
        yield f"homeassistant/{kind}/{ROOT}/{key}/config", data


def preview_configs():
    device = next(discovery(600))[1]["device"]
    for key, kind, label in [
        ("preview", "switch", "Cleaner preview only"),
        ("duration", "number", "Preview duration"),
        ("guard", "sensor", "Cleaner safety check"),
        ("remaining", "sensor", "Preview remaining"),
        ("finish", "sensor", "Preview finish"),
    ]:
        config = {
            "name": label,
            "device": device,
            "state_topic": guard.PREFIX + key,
            "availability": [
                {"topic": guard.PREFIX + "availability"},
                {"topic": guard.PREFIX + "preview_available"},
            ],
            "availability_mode": "all",
            "unique_id": ROOT + "_" + key,
        }
        if kind in ("number", "switch"):
            config.update(
                command_topic=guard.PREFIX + key + "/set",
                retain=False,
                optimistic=False,
            )
        if kind == "number":
            config.update(
                min=15, max=240, step=1, unit_of_measurement="min", mode="box"
            )
        if key == "remaining":
            config.update(unit_of_measurement="s", device_class="duration")
        if key == "finish":
            config.update(device_class="timestamp")
        yield f"homeassistant/{kind}/{ROOT}/{key}/config", config


def probe(opts):
    if login_error or not lock.acquire(blocking=False):
        return {}
    try:
        return asyncio.run(
            asyncio.wait_for(
                account.launch(
                    opts.get("controller_serial", "").strip(), check_pumps=True
                ),
                10,
            )
        )
    finally:
        lock.release()


def attach(m, preview):
    dirty = threading.Event()

    def receive(client, userdata, msg):
        if msg.retain or msg.dup or len(msg.payload) > 4:
            return
        rev = preview.request(
            msg.topic.split("/")[-2], msg.payload.decode("ascii", errors="replace")
        )
        if rev:
            threading.Thread(target=preview.check, args=(rev,), daemon=True).start()
        dirty.set()

    def subscribe(client, *_):
        client.subscribe(
            [(guard.PREFIX + k + "/set", 0) for k in ("duration", "preview")]
        )
        dirty.set()

    def disconnected(client, *_):
        preview.schedule([], 0)
        dirty.set()

    m.on_disconnect = disconnected
    m.on_message = receive
    m.on_connect = subscribe
    subscribe(m)
    for topic, data in preview_configs():
        send(m, topic, json.dumps(data), True)
    return dirty


def watch(m, preview, dirty, seconds):
    until = monotonic() + seconds
    last = None
    refresh = 0
    while not wake.is_set() and monotonic() < until:
        dirty.clear()
        if not m.is_connected():
            preview.schedule([], 0)
            raise ConnectionError
        rev = preview.tick()
        if rev:
            preview.check(rev)
        snap = preview.snapshot()
        if snap != last or monotonic() >= refresh:
            for k, v in snap.items():
                send(m, guard.PREFIX + k, v)
            send(m, guard.PREFIX + "preview_available", "online", True)
            refresh = monotonic() + 45
            last = snap
        dirty.wait(1)


def broker():
    r = httpx.get(
        "http://supervisor/services/mqtt",
        headers={"Authorization": "Bearer " + os.environ["SUPERVISOR_TOKEN"]},
        timeout=10,
        trust_env=False,
    )
    r.raise_for_status()
    return r.json()["data"]


def connect(cfg):
    m = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=ROOT)
    if cfg.get("username"):
        m.username_pw_set(cfg["username"], cfg["password"])
    if cfg.get("ssl"):
        m.tls_set()
    m.will_set(ROOT + "/availability", "offline", qos=1, retain=True)
    m.connect(cfg["host"], int(cfg["port"]), 60)
    m.loop_start()
    return m


def send(m, topic, value, retain=False):
    msg = m.publish(topic, value, qos=1, retain=retain)
    msg.wait_for_publish(8)
    if not msg.is_published():
        raise TimeoutError


def publish(m, values, seconds):
    for topic, config in discovery(seconds):
        send(m, topic, json.dumps(config), True)
    for key, value in {"rpm": None, **values}.items():
        send(m, ROOT + "/" + key, value if value is not None else "None")
    send(m, ROOT + "/availability", "online", True)


def fetch(options, preview=None):
    global status
    with lock:
        if login_error:
            status = login_error
            return {"connected": "OFF", "authenticated": "OFF"}
        if not account.state.exists():
            status = "Sign in to begin"
            return {"connected": "OFF", "authenticated": "OFF"}
        try:
            url = asyncio.run(
                asyncio.wait_for(
                    account.launch(options.get("controller_serial", "").strip()), 60
                )
            )
        except Exception as e:  # noqa: BLE001 - fail closed without exposing request data
            status = "Account or controller lookup failed: " + type(e).__name__
            return {"connected": "OFF", "authenticated": "OFF"}
    try:
        args = [sys.executable, "-IB", "/bridge/browser.py"]
        if options.get("chromium_sandbox", True) is False:
            args.append("--compatibility")
        result = subprocess.run(
            args,
            input=url,
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
            user=65534,
            group=65534,
            extra_groups=[],
            env={
                "HOME": "/tmp",
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LANG": "C.UTF-8",
            },
        )
        sample = json.loads(result.stdout)
        rows = sample["rows"]
        data = summary(rows, options["timezone"])
        if preview:
            preview.schedule(rows, options["interval_minutes"] * 60)
        status = "Schedule read succeeded"
        return dict(data, connected="ON", authenticated="ON", rpm=sample.get("rpm"))
    except Exception as e:  # noqa: BLE001 - fail closed without exposing request data
        if isinstance(e, subprocess.CalledProcessError) and e.returncode == 3:
            status = "Browser launch failed. Check sandbox support in Documentation."
        else:
            status = "Schedule unavailable: " + type(e).__name__
        return {"connected": "OFF", "authenticated": "ON"}


class Setup(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def do_GET(self):
        if self.client_address[0] != "172.30.32.2":
            return self.send_error(403)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'",
        )
        self.end_headers()
        if configured:
            self.wfile.write(
                f"<!doctype html><title>WebTouch</title><h1>WebTouch</h1><p>{status}</p><p>Sign-in is managed in app Configuration. Restart after changes.</p>".encode()
            )
            return
        self.wfile.write(
            f"""<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>WebTouch</title>
        <style>body{{font:17px system-ui;max-width:29rem;margin:8vh auto;padding:1rem;color:#143453;background:#f3f9fc}}input,button{{display:block;width:100%;padding:.7rem;box-sizing:border-box;font:inherit;margin:.4rem 0 1rem;border:1px solid #628594;border-radius:.5rem}}button{{background:#07566b;color:white}}small{{line-height:1.6}}</style>
        <h1>WebTouch · Read only</h1><p>{status}</p><form method=post><input type=hidden name=csrf value='{nonce}'><label>iAquaLink email<input type=email name=email required autocomplete=username></label><label>Password<input type=password name=password required autocomplete=current-password></label><button>Sign in and read schedules</button></form><small>Use a trusted HTTPS connection. Only your email and a renewal token are saved locally. Reload to check status.</small>""".encode()
        )

    def do_POST(self):
        global status, nonce
        if self.client_address[0] != "172.30.32.2":
            return self.send_error(403)
        if configured:
            return self.send_error(403)
        n = self.headers.get("Content-Length", "")
        if not n.isdigit() or not 0 < int(n) < 8192:
            return self.send_error(400)
        data = parse_qs(self.rfile.read(int(n)).decode("utf8", "replace"))
        if (
            data.get("csrf") != [nonce]
            or not data.get("email")
            or not data.get("password")
        ):
            return self.send_error(403)
        nonce = secrets.token_urlsafe(32)
        try:
            with lock:
                asyncio.run(
                    asyncio.wait_for(
                        account.enroll(data["email"][0].strip(), data["password"][0]),
                        30,
                    )
                )
            status = "Signed in. Reading schedules…"
            wake.set()
        except Exception:  # noqa: BLE001 - fail closed without exposing request data
            status = "Sign-in failed. Check credentials."
        self.send_response(303)
        self.send_header("Location", "./")
        self.end_headers()


def main():
    logging.disable(logging.CRITICAL)
    opts = json.loads(Path("/data/options.json").read_text())
    configure_login(opts)
    if opts.get("chromium_sandbox", True) is False:
        print("Compatibility mode: Chromium sandbox disabled by configuration")
    seconds = max(600, int(opts["interval_minutes"]) * 60)

    def end(*_):
        stop.set()
        wake.set()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    server = HTTPServer(("0.0.0.0", 8099), Setup)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    preview = guard.Preview(opts, lambda: probe(opts))
    m = None
    try:
        while not stop.is_set():
            wake.clear()
            delay = seconds
            try:
                if not m:
                    m = connect(broker())
                    dirty = attach(m, preview)
                send(m, guard.PREFIX + "preview_available", "offline", True)
                values = fetch(opts, preview)
                if values.get("connected") != "ON":
                    preview.schedule([], 0)
                publish(m, values, seconds)
                print(status)
                watch(m, preview, dirty, delay)
                continue
            except Exception as e:  # noqa: BLE001 - fail closed without exposing request data
                print("MQTT unavailable:", type(e).__name__)
                delay = 90
                if m:
                    m.disconnect()
                    m.loop_stop()
                    m = None
            wake.wait(delay)
    finally:
        server.shutdown()
        if m:
            try:
                send(m, guard.PREFIX + "preview_available", "offline", True)
                send(m, ROOT + "/availability", "offline", True)
            finally:
                m.disconnect()
                m.loop_stop()


if __name__ == "__main__":
    main()
