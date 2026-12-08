# -*- coding: utf-8 -*-
"""
NOBITA · NB24 Control Center
============================

A premium web control center for the BR Rank Glory engine in this folder.

It imports the real ``main.py`` that ships here (same process, same event
loop), so the dashboard controls the actual bot state:

  * password-protected panel (``ADMIN_PASSWORD``, default ``NB24``)
  * live status, accounts, squads, glory and logs
  * add an account (UID + password) and start / pause / delete workers
  * start every saved account, stop everything
  * zero external web dependencies beyond aiohttp (already required by the bot)

Run:
    python3 webapp.py
Open:
    http://127.0.0.1:20000
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re as _re
import signal
import subprocess
import threading
from collections import deque
import hmac
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from aiohttp import web

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
ASSETS_DIR = WEB_DIR / "assets"

# Make the bot modules importable from any working directory.
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
# Bundled newer protobuf (the *_pb2 modules need runtime_version) wins.
_PYL = APP_DIR / ".pylibs"
if _PYL.is_dir() and str(_PYL) not in sys.path:
    sys.path.insert(0, str(_PYL))

import main as bot  # noqa: E402  (the real engine)

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "20000"))
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "NB24")
AUTOSTART = os.environ.get("NOBITA_AUTOSTART", "0").strip().lower() not in ("0", "false", "no")
SUPPORTED_SERVERS = ("BD", "IND")
SERVER_LABELS = {"BD": "Bangladesh (BD)", "IND": "India (IND)"}


def _norm_server(v) -> str:
    s = str(v or "BD").strip().upper() or "BD"
    return "IND" if s == "IN" else s


COOKIE = "nb_session"
SESSION_DAYS = 7


# ---------------------------------------------------------------------------
# Session secret / signed cookie
# ---------------------------------------------------------------------------

def _load_secret() -> bytes:
    env = os.environ.get("NOBITA_SECRET")
    if env:
        return env.encode("utf-8")
    path = APP_DIR / ".session_secret"
    if path.exists():
        try:
            return bytes.fromhex(path.read_text().strip())
        except Exception:
            pass
    raw = secrets.token_bytes(32)
    path.write_text(raw.hex())
    return raw


SECRET = _load_secret()


def _sign(exp: str) -> str:
    return hmac.new(SECRET, exp.encode(), hashlib.sha256).hexdigest()


def make_session() -> str:
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    return f"{exp}.{_sign(exp)}"


def session_ok(request: web.Request) -> bool:
    raw = request.cookies.get(COOKIE, "")
    try:
        exp_s, sig = raw.split(".", 1)
        exp = int(exp_s)
    except Exception:
        return False
    if exp < time.time():
        return False
    return hmac.compare_digest(sig, _sign(exp_s))


@web.middleware
async def auth_middleware(request: web.Request, handler):
    path = request.path
    protected = path == "/dashboard" or (path.startswith("/api/") and path != "/api/login")
    if protected and not session_ok(request):
        if path.startswith("/api/"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        raise web.HTTPFound("/login")
    return await handler(request)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def page(name: str) -> web.Response:
    return web.Response(
        text=(WEB_DIR / name).read_text(encoding="utf-8"),
        content_type="text/html",
        charset="utf-8",
    )


async def health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "service": "NOBITA NB24"})


async def index(request: web.Request) -> web.Response:
    return page("index.html")


async def login_page(request: web.Request) -> web.Response:
    if session_ok(request):
        raise web.HTTPFound("/dashboard")
    return page("login.html")


async def dashboard(request: web.Request) -> web.Response:
    return page("dashboard.html")


# ---------------------------------------------------------------------------
# Auth API
# ---------------------------------------------------------------------------

async def api_login(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        data = {}
    password = str(data.get("password", ""))
    if not hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode()):
        return web.json_response({"ok": False, "error": "Wrong password"}, status=401)
    resp = web.json_response({"ok": True})
    resp.set_cookie(COOKIE, make_session(), max_age=SESSION_DAYS * 86400,
                    httponly=True, samesite="Lax")
    return resp


async def api_logout(request: web.Request) -> web.Response:
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE)
    return resp


# ---------------------------------------------------------------------------
# Data API
# ---------------------------------------------------------------------------

def _workers_alive() -> int:
    st = bot.bot_state
    return sum(1 for t in st.account_workers.values() if t is not None and not t.done())


async def api_status(request: web.Request) -> web.Response:
    st = bot.bot_state
    accounts = list(st.accounts.values())
    online = sum(
        1 for a in accounts
        if str(a.get("status", "")).upper() in ("ONLINE", "IN_MATCH", "SEARCHING", "IN_TEAM")
    )
    try:
        glory = bot._load_glory()
    except Exception:
        glory = 0
    try:
        with open(getattr(bot, "DEVICES_FILE", APP_DIR / "devices.json"), "r", encoding="utf-8") as f:
            devices = len(json.load(f) or {})
    except Exception:
        devices = 0
    guild_id = ""
    try:
        with open(getattr(bot, "ACCOUNTS_FILE", APP_DIR / "accounts.json"), "r", encoding="utf-8") as f:
            _accs = json.load(f) or []
        _clans = [str(a.get("clan_id")) for a in _accs if isinstance(a, dict) and a.get("clan_id")]
        if _clans:
            guild_id = max(set(_clans), key=_clans.count)
    except Exception:
        guild_id = ""
    server_counts = {"BD": 0, "IND": 0}
    for _a in accounts:
        _r = _norm_server(_a.get("region") or "BD")
        server_counts[_r] = server_counts.get(_r, 0) + 1
    return web.json_response({
        "ok": True,
        "servers": server_counts,
        "supported_servers": list(SUPPORTED_SERVERS),
        "devices": devices,
        "guild_id": guild_id,
        "uptime": int(time.time() - getattr(st, "start_time", time.time())),
        "accounts": len(accounts),
        "online": online,
        "workers": _workers_alive(),
        "matches": getattr(st, "total_matches", 0),
        "matches_started": getattr(st, "matches_started", 0),
        "exp": getattr(st, "total_exp_gained", 0),
        "glory": glory,
        "release": getattr(bot, "RELEASE_VERSION", "OB55"),
        "engine": "NB24 · BR RANK GLORY",
        "python": sys.version.split()[0],
    })


async def api_accounts(request: web.Request) -> web.Response:
    st = bot.bot_state
    out = []
    for uid, a in st.accounts.items():
        out.append({
            "uid": uid,
            "nickname": a.get("nickname") or "NB_" + str(uid)[-4:],
            "region": a.get("region") or "BD",
            "status": str(a.get("status") or "OFFLINE").upper(),
            "level": a.get("level") or 1,
            "matches": a.get("matches") or 0,
            "gained_exp": a.get("gained_exp") or 0,
            "group_id": a.get("group_id") or "",
            "clan_id": a.get("clan_id") or "",
            "paused": bool(st.is_paused(uid)),
        })
    out.sort(key=lambda x: (x["status"] != "ONLINE", x["nickname"].lower()))
    return web.json_response({"ok": True, "accounts": out})


async def api_teams(request: web.Request) -> web.Response:
    try:
        teams = bot.load_all_team_files()
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)
    clean = []
    for t in teams or []:
        accs = t.get("accounts") or []
        clean.append({
            "group_id": t.get("group_id") or "default",
            "region": t.get("region") or "BD",
            "clan_id": t.get("clan_id") or "",
            "accounts": [
                {
                    "uid": a.get("uid"),
                    "nickname": a.get("nickname") or "",
                    "level": a.get("level") or 0,
                }
                for a in accs
            ],
        })
    return web.json_response({"ok": True, "teams": clean})


async def api_logs(request: web.Request) -> web.Response:
    logs = list(getattr(bot.bot_state, "logs", []))[-250:]
    return web.json_response({"ok": True, "logs": logs})


async def api_add_account(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Bad JSON"}, status=400)
    uid = str(data.get("uid", "")).strip()
    password = str(data.get("password", "")).strip()
    region = _norm_server(data.get("server") or data.get("region") or "BD")
    clan = str(data.get("clan_id") or "").strip()
    if not uid or not password:
        return web.json_response({"ok": False, "error": "UID and password are required"}, status=400)
    st = bot.bot_state
    if uid in st.account_workers and st.account_workers[uid] and not st.account_workers[uid].done():
        return web.json_response({"ok": False, "error": "This account is already running"}, status=409)
    task = asyncio.create_task(
        bot.account_loop_guest(uid, password, region_override=region,
                               clan_override=clan or None, group_id="web")
    )
    st.account_workers[uid] = task
    return web.json_response({"ok": True})


async def api_account_action(request: web.Request) -> web.Response:
    uid = request.match_info["uid"]
    action = request.match_info["action"]
    st = bot.bot_state

    if action == "pause":
        st.toggle_pause(uid, True)
        return web.json_response({"ok": True})
    if action == "resume":
        st.toggle_pause(uid, False)
        return web.json_response({"ok": True})
    if action == "delete":
        task = st.account_workers.pop(uid, None)
        if task is not None:
            task.cancel()
        try:
            st.close_writers_for_account(uid)
        except Exception:
            pass
        st.accounts.pop(uid, None)
        st.account_credentials.pop(uid, None)
        st.paused.discard(uid)
        return web.json_response({"ok": True})
    return web.json_response({"ok": False, "error": "Unknown action"}, status=404)


async def api_start_all(request: web.Request) -> web.Response:
    try:
        started = await bot._load_and_start_existing_bots()
    except Exception as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=500)
    return web.json_response({"ok": True, "started": started})


async def api_stop_all(request: web.Request) -> web.Response:
    st = bot.bot_state
    stopped = 0
    for uid, task in list(st.account_workers.items()):
        if task is not None and not task.done():
            task.cancel()
            stopped += 1
        try:
            st.close_writers_for_account(uid)
        except Exception:
            pass
    return web.json_response({"ok": True, "stopped": stopped})


# ---------------------------------------------------------------------------
# Create accounts (file feature: br_engine.auto_generate_accounts)
# + clan join (file feature: main._mini_join_sync)
# ---------------------------------------------------------------------------

_create_task = None


async def _create_and_launch(count: int, clan_id: str = "", region: str = "BD") -> None:
    region = _norm_server(region)
    global _create_task
    before_uids = set()
    try:
        with open(bot.ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            before_uids = {
                str(a.get("uid"))
                for a in (json.load(f) or [])
                if isinstance(a, dict)
            }
    except Exception:
        pass
    try:
        bot.bot_state.log(f"Creating {count} NB account(s) on server {region}...", "info")
        try:
            n = await bot.br_engine.auto_generate_accounts(count, region=region)
        except TypeError:
            n = await bot.br_engine.auto_generate_accounts(count)
        bot.bot_state.log(
            f"Created {n} account(s); launching saved bots...",
            "success" if n else "warning",
        )
        started = await bot._load_and_start_existing_bots()
        bot.bot_state.log(f"Autoload started {started} worker(s)", "success")
        if clan_id:
            try:
                with open(bot.ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                    all_accs = json.load(f) or []
            except Exception:
                all_accs = []
            new_accs = [
                a for a in all_accs
                if isinstance(a, dict) and str(a.get("uid")) not in before_uids
            ]
            for acc in new_accs:
                uid_s = str(acc.get("uid") or "")
                pwd_s = str(acc.get("password") or "")
                if not uid_s or not pwd_s:
                    continue
                bot.bot_state.log(f"Joining guild {clan_id} for {uid_s}...", "info")
                _reg = _norm_server(acc.get("region") or region)
                ok, nick, jerr = await _engine_join(uid_s, pwd_s, _reg, clan_id)
                if not ok and "ALREADY_IN" in str(jerr).upper():
                    ok = True
                if not ok:
                    try:
                        _mok, _mnick = await asyncio.to_thread(
                            bot._mini_join_sync, uid_s, pwd_s, clan_id, _reg
                        )
                        if _mok:
                            ok, nick, jerr = True, _mnick or nick, ""
                    except Exception:
                        pass
                bot.bot_state.log(
                    f"Guild join {uid_s}: ok={ok} nick={nick}" + ("" if ok else f" err={jerr}"),
                    "success" if ok else "warning",
                )
                if ok:
                    acc["clan_id"] = clan_id
                    _mark_clan_joined(uid_s, uid_s, clan_id)
            if new_accs:
                try:
                    with open(bot.ACCOUNTS_FILE, "w", encoding="utf-8") as f:
                        json.dump(all_accs, f, indent=2, ensure_ascii=False)
                except Exception:
                    pass
    except Exception as exc:  # pragma: no cover - safety net
        try:
            bot.bot_state.log(f"Create failed: {exc}", "error")
        except Exception:
            pass
    finally:
        _create_task = None


async def api_create_accounts(request: web.Request) -> web.Response:
    global _create_task
    if _create_task is not None and not _create_task.done():
        return web.json_response({"ok": False, "error": "Creation already running"}, status=409)
    try:
        data = await request.json()
    except Exception:
        data = {}
    try:
        count = int(data.get("count", 4))
    except Exception:
        count = 4
    if count < 1 or count > 12:
        return web.json_response({"ok": False, "error": "Count must be 1-12"}, status=400)
    clan_id = str(data.get("clan_id", "") or "").strip()
    if clan_id and not clan_id.isdigit():
        return web.json_response({"ok": False, "error": "Guild ID must be numbers only"}, status=400)
    server = _norm_server(data.get("server") or data.get("region") or "BD")
    if server not in SUPPORTED_SERVERS:
        return web.json_response({"ok": False, "error": "Server must be BD or IND"}, status=400)
    _create_task = asyncio.create_task(_create_and_launch(count, clan_id, server))
    return web.json_response({"ok": True, "count": count, "clan_id": clan_id, "server": server, "region": server})


async def _engine_join(uid_auth, password, region, clan_id):
    """Login via the engine gateway, then join the guild with the real JWT.

    Returns (ok, nickname, error). This replaces the old external mini-API
    path (bot._mini_join_sync), which failed silently with ok=False.
    """
    try:
        acc = await bot.br_engine.process_account_uid_pass(
            str(uid_auth), str(password), region_hint=_norm_server(region)
        )
    except Exception as exc:
        return False, "", f"login failed: {exc}"
    if acc == "BANNED":
        return False, "", "account is banned"
    if not isinstance(acc, dict) or not acc.get("token"):
        return False, "", "login failed (no token from gateway)"
    try:
        ok, err = await bot.br_engine.join_clan(acc["token"], str(clan_id))
    except Exception as exc:
        return False, str(acc.get("nickname") or ""), f"join request failed: {exc}"
    err_s = str(err or "")
    if not ok and "signature" in err_s.lower():
        try:
            _pp = acc["token"].split('.')[1]
            _pp += '=' * (-len(_pp) % 4)
            _lock = (json.loads(base64.urlsafe_b64decode(_pp)).get('lock_region') or '?').upper()
        except Exception:
            _lock = '?'
        err_s += f" (token region={_lock} mismatch - join BD/IND guilds from a local-IP site like the phone site)"
    return bool(ok), str(acc.get("nickname") or ""), err_s


def _mark_clan_joined(auth_uid, game_id, clan_id):
    """Persist a successful join: accounts.json clan_id (workers auto-join on
    START ALL), the in-memory account card, and the worker dedup set."""
    try:
        with open(bot.ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            all_accs = json.load(f) or []
        changed = False
        for acc in all_accs:
            if isinstance(acc, dict) and str(acc.get("uid")) == str(auth_uid):
                acc["clan_id"] = str(clan_id)
                changed = True
        if changed:
            with open(bot.ACCOUNTS_FILE, "w", encoding="utf-8") as f:
                json.dump(all_accs, f, indent=2, ensure_ascii=False)
    except Exception:
        pass
    try:
        rec = bot.bot_state.accounts.get(str(game_id)) or {}
        if rec:
            rec["clan_id"] = str(clan_id)
    except Exception:
        pass
    # clan_state.json is the worker dedup set of auth_uids already in a clan.
    try:
        cs_path = getattr(bot, "CLAN_STATE_FILE", APP_DIR / "clan_state.json")
        done = []
        try:
            with open(cs_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                done = [str(x) for x in data]
        except Exception:
            done = []
        if str(auth_uid) not in done:
            done.append(str(auth_uid))
        with open(cs_path, "w", encoding="utf-8") as f:
            json.dump(done, f)
    except Exception:
        pass


async def api_join_clan(request: web.Request) -> web.Response:
    uid = str(request.match_info["uid"])
    try:
        data = await request.json()
    except Exception:
        data = {}
    clan_id = str(data.get("clan_id", "")).strip()
    if not clan_id.isdigit():
        return web.json_response({"ok": False, "error": "Clan ID must be numbers only"}, status=400)

    st = bot.bot_state
    try:
        rec = st.accounts.get(uid) or {}
    except Exception:
        rec = {}
    auth_uid = str(rec.get("auth_uid") or uid)
    region = _norm_server(rec.get("region") or "BD")
    nickname = str(rec.get("nickname") or "")
    last_err = ""

    # 1) Online account: join directly with the live worker JWT.
    token = rec.get("token") if isinstance(rec, dict) else None
    if token:
        try:
            ok, err = await bot.br_engine.join_clan(str(token), clan_id)
        except Exception as exc:
            ok, err = False, str(exc)
        last_err = str(err or "")
        if ok or "ALREADY_IN" in last_err.upper():
            _mark_clan_joined(auth_uid, uid, clan_id)
            bot.bot_state.log(f"Clan join for {uid}: ok=True nick={nickname} guild={clan_id}", "success")
            return web.json_response({"ok": True, "joined": True, "nickname": nickname, "clan_id": clan_id})
        # stale token -> fall through to a fresh gateway login

    # 2) Offline / stale token: find the password, login, join with fresh JWT.
    password = None
    try:
        with open(bot.ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            for acc in json.load(f) or []:
                if str(acc.get("uid")) in (auth_uid, uid):
                    password = acc.get("password")
                    region = _norm_server(acc.get("region") or region)
                    break
    except Exception:
        pass
    if not password:
        for key in (auth_uid, uid):
            try:
                cred = st.account_credentials.get(key) or {}
            except Exception:
                cred = {}
            if isinstance(cred, dict) and cred.get("password"):
                password = cred.get("password")
                region = _norm_server(cred.get("region") or region)
                break
    if password:
        bot.bot_state.log(f"Joining clan {clan_id} for {auth_uid}...", "info")
        ok, nick2, err2 = await _engine_join(auth_uid, password, region, clan_id)
        nickname = nick2 or nickname
        if err2:
            last_err = err2
        if ok or "ALREADY_IN" in last_err.upper():
            _mark_clan_joined(auth_uid, uid, clan_id)
            bot.bot_state.log(f"Clan join for {auth_uid}: ok=True nick={nickname} guild={clan_id}", "success")
            return web.json_response({"ok": True, "joined": True, "nickname": nickname, "clan_id": clan_id})
    elif not token:
        return web.json_response(
            {"ok": False, "error": "Account password not found - add the account first"},
            status=404,
        )

    # 3) Last resort: legacy external mini-join API.
    if password:
        try:
            mini_ok, mini_nick = await asyncio.to_thread(
                bot._mini_join_sync, auth_uid, str(password), clan_id, region
            )
        except Exception:
            mini_ok, mini_nick = False, None
        if mini_ok:
            _mark_clan_joined(auth_uid, uid, clan_id)
            bot.bot_state.log(f"Clan join for {auth_uid}: ok=True (mini api) guild={clan_id}", "success")
            return web.json_response({"ok": True, "joined": True, "nickname": mini_nick or nickname, "clan_id": clan_id})

    bot.bot_state.log(f"Clan join for {auth_uid} failed: {last_err}", "warning")
    return web.json_response({
        "ok": False,
        "joined": False,
        "nickname": nickname,
        "clan_id": clan_id,
        "error": f"Guild join failed for {clan_id}: {last_err or 'engine join returned false - check LOGS'}",
    })

# ---------------------------------------------------------------------------
# Terminal control (runs main.py like the NOBITA VIP ULTRA console)
# ---------------------------------------------------------------------------
_ANSI_RE = _re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TERM = {"proc": None, "logs": deque(maxlen=4000), "reader": None, "started_at": 0.0}


def _term_reader(proc):
    try:
        for line in iter(proc.stdout.readline, b""):
            txt = _ANSI_RE.sub("", line.decode("utf-8", errors="replace")).rstrip()
            if txt:
                TERM["logs"].append(f"[{time.strftime('%H:%M:%S')}] {txt}")
    except Exception as exc:
        TERM["logs"].append(f"[term-error] {exc}")
    finally:
        TERM["logs"].append(f"[exit] engine process ended (code {proc.poll()})")


def _term_start():
    p = TERM.get("proc")
    if p and p.poll() is None:
        return True, "already running"
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    _pyl = APP_DIR / ".pylibs"
    if _pyl.is_dir():
        env["PYTHONPATH"] = str(_pyl) + ((os.pathsep + env["PYTHONPATH"]) if env.get("PYTHONPATH") else "")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", "main.py"], cwd=str(APP_DIR),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True, env=env,
        )
    except Exception as exc:
        return False, f"start failed: {exc}"
    TERM["proc"] = proc
    TERM["started_at"] = time.time()
    TERM["logs"].append("[term] NOBITA engine started")
    t = threading.Thread(target=_term_reader, args=(proc,), daemon=True)
    t.start()
    TERM["reader"] = t
    return True, "started"


def _term_stop():
    p = TERM.get("proc")
    if not p or p.poll() is not None:
        return True, "not running"
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except Exception:
        try:
            p.terminate()
        except Exception:
            pass
    TERM["logs"].append("[term] engine stopped")
    return True, "stopped"


def _term_send(text):
    p = TERM.get("proc")
    if not p or p.poll() is not None or not p.stdin:
        return False, "engine not running - press START VIP first"
    try:
        p.stdin.write((str(text) + "\n").encode())
        p.stdin.flush()
        TERM["logs"].append(f"[you] {text}")
        return True, "sent"
    except Exception as exc:
        return False, str(exc)


async def terminal_page(request: web.Request) -> web.Response:
    return page("terminal.html")


async def api_term_start(request: web.Request) -> web.Response:
    ok, msg = _term_start()
    return web.json_response({"ok": ok, "msg": msg})


async def api_term_stop(request: web.Request) -> web.Response:
    ok, msg = _term_stop()
    return web.json_response({"ok": ok, "msg": msg})


async def api_term_input(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        data = {}
    ok, msg = _term_send(str(data.get("text", "")))
    return web.json_response({"ok": ok, "msg": msg})


async def api_term_clear(request: web.Request) -> web.Response:
    TERM["logs"].clear()
    return web.json_response({"ok": True})


async def api_term_output(request: web.Request) -> web.Response:
    p = TERM.get("proc")
    running = bool(p and p.poll() is None)
    up = int(time.time() - TERM["started_at"]) if running else 0
    return web.json_response({
        "ok": True,
        "running": running,
        "pid": p.pid if running else None,
        "uptime": up,
        "output": list(TERM["logs"]),
    })


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

async def _on_startup(app: web.Application) -> None:
    print(f"[nobita] control center ready on http://{HOST}:{PORT}", flush=True)
    print(f"[nobita] engine NB24 · release {getattr(bot, 'RELEASE_VERSION', 'OB55')}", flush=True)
    if AUTOSTART:
        try:
            n = await bot._load_and_start_existing_bots()
            print(f"[nobita] autostart: {n} account worker(s)", flush=True)
        except Exception as exc:
            print(f"[nobita] autostart failed: {exc}", flush=True)


def create_app() -> web.Application:
    app = web.Application(middlewares=[auth_middleware])
    app.on_startup.append(_on_startup)
    app.add_routes([
        web.get("/", index),
        web.get("/healthz", health),
        web.get("/login", login_page),
        web.get("/dashboard", dashboard),
        web.post("/api/login", api_login),
        web.post("/api/logout", api_logout),
        web.get("/api/status", api_status),
        web.get("/api/accounts", api_accounts),
        web.get("/api/teams", api_teams),
        web.get("/api/logs", api_logs),
        web.post("/api/accounts/add", api_add_account),
        web.post("/api/accounts/{uid}/join-clan", api_join_clan),
        web.post("/api/accounts/{uid}/{action}", api_account_action),
        web.post("/api/create-accounts", api_create_accounts),
        web.post("/api/start-all", api_start_all),
        web.post("/api/stop-all", api_stop_all),
        web.get("/terminal", terminal_page),
        web.post("/api/term/start", api_term_start),
        web.post("/api/term/stop", api_term_stop),
        web.post("/api/term/input", api_term_input),
        web.post("/api/term/clear", api_term_clear),
        web.get("/api/term/output", api_term_output),
    ])
    if ASSETS_DIR.is_dir():
        app.router.add_static("/assets", ASSETS_DIR, show_index=False)
    return app


def main() -> None:
    web.run_app(create_app(), host=HOST, port=PORT, print=None)


if __name__ == "__main__":
    main()
