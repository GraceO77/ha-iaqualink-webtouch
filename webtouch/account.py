"""Account-scoped WebTouch access. Only refresh material persists."""

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import httpx
from iaqualink.client import AqualinkAuthState, AqualinkClient
from iaqualink.systems.iaqua.system import IaquaSystem

logging.getLogger("iaqualink").disabled = True
os.umask(0o077)
state = Path("/data/renew.json")


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


class RefreshOnly(AqualinkClient):
    async def login(self):
        raise PermissionError("Sign in again")


def restore():
    d = json.loads(state.read_text())
    c = RefreshOnly(d["username"], "")
    c.auth_state = AqualinkAuthState(d["username"], "", "", "", "", d["refresh"])
    return c


def persist(c):
    if not c.refresh_token:
        raise ValueError
    save(state, {"username": c.username, "refresh": c.refresh_token})


def choose(rows, serial):
    found = [
        r
        for r in rows
        if r.get("device_type") == "iaqua"
        and str(r.get("serial_number", "")).casefold() == serial.casefold()
        and serial
    ]
    if len(found) != 1:
        raise LookupError
    link = found[0].get("touchLink", "")
    if not re.fullmatch("[A-Za-z0-9_-]+", link):
        raise ValueError
    return link


async def enroll(username, password):
    async with AqualinkClient(username, password) as c:
        persist(c)


async def launch(serial, *, check_pumps=False):
    client = restore()
    async with client as c:
        persist(c)
        systems = await c.get_systems()
        persist(c)
        matches = [
            s
            for s in systems.values()
            if isinstance(s, IaquaSystem)
            and (not serial or s.serial.casefold() == serial.casefold())
        ]
        if len(matches) != 1:
            raise LookupError
        if check_pumps:
            response = await matches[0]._send_home_screen_request()
            persist(c)
            home = {}
            for part in response.json()["home_screen"]:
                home.update(part)
            return {key: home.get(key) for key in ("status", "pool_pump", "spa_pump")}
        async with httpx.AsyncClient(
            base_url="https://prm.iaqualink.net/v2/",
            trust_env=False,
            timeout=15,
            follow_redirects=False,
            headers={"Authorization": "Bearer " + c.id_token},
        ) as web:
            r = await web.get(
                "userId", headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
            r.raise_for_status()
            uid = str(r.json()["session_user_id"])
            if not re.fullmatch("[A-Za-z0-9_-]+", uid):
                raise ValueError
            r = await web.get("users/" + uid + "/locations")
            r.raise_for_status()
            link = choose(r.json()["locations"], matches[0].serial)
            return "https://webtouch.iaqualink.net/?" + urlencode(
                {"actionID": link, "idToken": c.id_token}
            )
