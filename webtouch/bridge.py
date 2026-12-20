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
from urllib.parse import parse_qs

import account
import httpx
import paho.mqtt.client as mqtt
from schedule import summary

ROOT = "webtouch_bridge"
FIELDS = {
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
        if device_class:
            data["device_class"] = device_class
        yield f"homeassistant/{kind}/{ROOT}/{key}/config", data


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
    for key, value in values.items():
        send(m, ROOT + "/" + key, value if value is not None else "None")
    send(m, ROOT + "/availability", "online", True)


def fetch(options):
    global status
    with lock:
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
        result = subprocess.run(
            [sys.executable, "-IB", "/bridge/browser.py"],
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
        data = summary(json.loads(result.stdout), options["timezone"])
        status = "Schedule read succeeded"
        return dict(data, connected="ON", authenticated="ON")
    except Exception as e:  # noqa: BLE001 - fail closed without exposing request data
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
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(
            f"""<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>WebTouch</title>
        <style>body{{font:17px system-ui;max-width:29rem;margin:8vh auto;padding:1rem;color:#143453;background:#f3f9fc}}input,button{{display:block;width:100%;padding:.7rem;box-sizing:border-box;font:inherit;margin:.4rem 0 1rem;border:1px solid #628594;border-radius:.5rem}}button{{background:#07566b;color:white}}small{{line-height:1.6}}</style>
        <h1>WebTouch · Read only</h1><p>{status}</p><form method=post><input type=hidden name=csrf value='{nonce}'><label>iAquaLink email<input type=email name=email required autocomplete=username></label><label>Password<input type=password name=password required autocomplete=current-password></label><button>Sign in and read schedules</button></form><small>Use a trusted HTTPS connection. Only your email and a renewal token are saved locally. Reload to check status.</small>""".encode()
        )

    def do_POST(self):
        global status, nonce
        if self.client_address[0] != "172.30.32.2":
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
    seconds = max(600, int(opts["interval_minutes"]) * 60)

    def end(*_):
        stop.set()
        wake.set()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    server = HTTPServer(("0.0.0.0", 8099), Setup)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    m = None
    try:
        while not stop.is_set():
            wake.clear()
            delay = seconds
            try:
                if not m:
                    m = connect(broker())
                values = fetch(opts)
                publish(m, values, seconds)
                print(status)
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
                send(m, ROOT + "/availability", "offline", True)
            finally:
                m.disconnect()
                m.loop_stop()


if __name__ == "__main__":
    main()
