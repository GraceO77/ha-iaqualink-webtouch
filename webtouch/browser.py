"""One isolated browser per read. Never accept controller write commands."""

import json
import re
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import sync_playwright

HOME = "https://webtouch.iaqualink.net/"
API = "https://prm.iaqualink.net/v2/webtouch/"
ROW = re.compile(
    r"(Filter\s*Pump|Clner/Sp3)\s*((?:[01]\d|2[0-3]):[0-5]\d)\s*((?:[01]\d|2[0-3]):[0-5]\d)\s*(All|Fri|Off|Mon|Tue|Wed|Thu|Sat|Sun|WkEnds|WkDays)",
    re.IGNORECASE,
)
GRID = r"""() => Array.from(document.querySelectorAll('[id^="40_26_0_"]')).filter(e=>/^40_26_0_[0-7]$/.test(e.id)&&e.getClientRects().length&&getComputedStyle(e).visibility==='visible').map(e=>[e.id.slice(-1),e.innerText.trim().replace(/\s+/g,' ')])"""


def parse(grid):
    rows = []
    unknown = 0
    for n, text in grid:
        if n == "0" or not text:
            continue
        m = ROW.fullmatch(text)
        if not m:
            unknown += 1
            continue
        a, b, c, d = m.groups()
        rows.append(
            " ".join(
                [
                    "Filter Pump" if a.lower().startswith("filter") else "Clner/Sp3",
                    b,
                    c,
                    d,
                ]
            )
        )
    complete = sorted(n for n, _ in grid) == list("01234567")
    return {"rows": rows, "unknown": unknown, "slots_complete": complete}


def allowed(data, expected, key):
    return bool(
        key
        and expected
        and isinstance(data, dict)
        and set(data) == {"dt", "actionID", "command"}
        and data["actionID"] == key
        and data["command"] == expected
        and expected in ("1", "2", "6", "17")
        and str(data["dt"]).isdigit()
    )


def read(page, info):
    last = None
    start = time.monotonic()
    for _ in range(50):
        grid = page.evaluate(GRID)
        if grid != last:
            last = grid
            start = time.monotonic()
        if (
            grid
            and time.monotonic() - start > 2
            and parse(grid)["slots_complete"]
            and _ >= 16
        ):
            break
        page.wait_for_timeout(250)
    if not grid or time.monotonic() - start < 2:
        raise ValueError
    info.update(parse(grid))
    info["stage"] = "first page read"


def navigate(page, info, arm):
    for _ in range(120):
        screen = page.evaluate('String(window.currentID || "")')
        if screen.isdigit():
            info["screen"] = screen[:3]
        if screen == "40":
            return read(page, info)
        if screen == "1" and info["stage"] == "waiting for home":
            tri = page.locator('[id="1_24_9"]:visible')
            if (
                tri.count() == 1
                and tri.inner_text().strip().lower()
                in ("schedule", "menu", "schedules")
                and tri.evaluate("e=>String(window.clickID?.[e.id])==='2'")
            ):
                info["stage"] = "opening menu"
                arm("2")
                tri.click(timeout=4000)
                continue
            menu = page.locator(".menu-item.menu:visible")
            if menu.count() == 1 and "&command=2" in (
                menu.get_attribute("onclick") or ""
            ):
                info["stage"] = "opening menu"
                arm("2")
                menu.click(timeout=4000)
        if screen == "15" and info["stage"] != "opening schedule":
            button = page.locator('[id="15_24_0"]:visible')
            if button.count() == 1 and button.inner_text().strip().lower() in (
                "schedule",
                "schedules",
            ):
                info["stage"] = "opening schedule"
                arm("17")
                button.click(timeout=4000)
        page.wait_for_timeout(500)
    raise TimeoutError


def parse_rpm(label, text):
    if label.strip().casefold() != "filter pump":
        return None
    match = re.fullmatch(r"RPM:\s*([0-9]{1,4})", text.strip(), re.IGNORECASE)
    return int(match[1]) if match else None


def read_rpm(page, arm):
    # Only the global Status navigation button on the verified schedule screen.
    button = page.locator('[id="1_24_12"]:visible')
    if button.count() != 1 or not button.evaluate(
        """e=>String(window.currentID)==='40' && e.innerText.trim()==='Status' && String(window.clickID?.[e.id])==='6'"""
    ):
        return None
    arm("6")
    button.click(timeout=3000)
    page.wait_for_function("String(window.currentID)==='91'", timeout=10000)
    previous = None
    for _ in range(12):
        page.wait_for_timeout(500)
        label, text = page.evaluate("""()=>{
        const field=id=>{const el=document.getElementById(id);return el?.getClientRects().length && getComputedStyle(el).visibility==='visible'?el.innerText:''};
        return String(window.currentID)==='91'?[field('91_25_1'),field('91_25_10')]:['',''];}""")
        rpm = parse_rpm(label, text)
        if rpm is not None and rpm == previous:
            return rpm
        previous = rpm
    return None


def live(page, launch, info):
    u = urlsplit(launch)
    q = parse_qs(u.query)
    token = q["idToken"][0]
    action = q["actionID"][0]
    if (
        u.scheme != "https"
        or u.netloc != "webtouch.iaqualink.net"
        or u.path not in ("", "/")
        or not re.fullmatch("[A-Za-z0-9_.-]+", token)
        or not re.fullmatch("[A-Za-z0-9_-]+", action)
    ):
        raise ValueError
    # Inject launch parameters into the transient page, never into the initial HTTP request.
    path = "/?" + urlencode({"actionID": action, "idToken": token})
    page.add_init_script(
        "if(window===top && location.href==="
        + json.dumps(HOME)
        + ')history.replaceState(null,"",'
        + json.dumps(path)
        + ")"
    )
    state = {"expected": "1"}

    def arm(v):
        state["expected"] = v

    def route(r):
        req = r.request
        url = req.url
        u = urlsplit(url)
        query = parse_qs(u.query, keep_blank_values=True)
        try:
            if req.method == "POST" and url == API + "command":
                cmd = state["expected"]
                key = (
                    page.evaluate(
                        'String(window.masterStart||"")'
                        if cmd == "1"
                        else 'String(window.masterID||"")'
                    )
                    .removeprefix("?actionID=")
                    .replace("$", "")
                    .replace("@", "")
                )
                if allowed(req.post_data_json, cmd, key):
                    arm(None)
                    info["navigation"].append(cmd)
                    return r.continue_()
                info["blocked"] = True
            if (
                req.method == "GET"
                and u.scheme == "https"
                and token not in url
                and not any(k.lower() in ("command", "text") for k in query)
            ):
                static = url.startswith(HOME) and (
                    u.path.startswith("/files/")
                    or url == HOME
                    or u.path.startswith("/_Incapsula_Resource")
                )
                init = url.split("?")[0] == API + "init" and query == {
                    "actionID": [action]
                }
                stream = (
                    url == page.evaluate('String(window.serverConnection||"")')
                    if not static and not init and u.netloc.endswith(".iaqualink.net")
                    else False
                )
                if static or init or stream:
                    return r.continue_(headers={**req.headers, "referer": HOME})
        except Exception:  # noqa: BLE001 - fail closed without exposing request data
            info["guard_error"] = True
        r.abort()

    page.context.route("**/*", route)
    page.context.route_web_socket("**/*", lambda ws: ws.close())

    def observe(res):
        if res.url.startswith(API):
            info.setdefault("http", []).append(res.status)

    page.on("response", observe)
    info["stage"] = "waiting for home"
    page.goto(HOME, wait_until="domcontentloaded", timeout=25000)
    navigate(page, info, arm)
    if (
        info.get("slots_complete")
        and not info.get("unknown")
        and not info.get("blocked")
    ):
        try:
            info["rpm"] = read_rpm(page, arm)
        except Exception:  # noqa: BLE001 - optional status screen; no raw browser errors
            info["rpm"] = None
        finally:
            arm(None)


def launch_browser(pw, sandbox):
    return pw.chromium.launch(
        executable_path="/usr/bin/chromium",
        chromium_sandbox=sandbox,
        args=["--disable-dev-shm-usage"],
    )


if __name__ == "__main__":
    info = {"navigation": []}
    try:
        launch = sys.stdin.readline().strip()
        with sync_playwright() as pw:
            try:
                b = launch_browser(pw, sys.argv[1:] != ["--compatibility"])
            except Exception:  # noqa: BLE001 - never log browser details
                sys.exit(3)
            ctx = b.new_context(service_workers="block", accept_downloads=False)
            live(ctx.new_page(), launch, info)
            ctx.close()
            b.close()
        if (
            not info.get("slots_complete")
            or info.get("unknown")
            or info.get("blocked")
            or info.get("guard_error")
            or not info.get("rows")
            or any(x != 200 for x in info.get("http", []))
        ):
            raise ValueError
        print(json.dumps({"rows": info["rows"], "rpm": info.get("rpm")}))
    except Exception:  # noqa: BLE001 - fail closed without exposing request data
        sys.exit(1)
