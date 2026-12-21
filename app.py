import os, asyncio, threading, collections, requests
from flask import Flask, request, jsonify, render_template_string
from telegram import Update
import neon_sync

app = Flask(__name__)
BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "https://hamii-bot-forge.onrender.com").strip().rstrip("/")
MAX_RAM_CLONES = 25

_LOOP = asyncio.new_event_loop()
threading.Thread(target=lambda: (asyncio.set_event_loop(_LOOP), _LOOP.run_forever()), daemon=True).start()

_BOOT_LOCK = threading.Lock()
_BOOTED = False
_MASTER_APP = None
_CLONE_LRU = collections.OrderedDict()
_CLONE_LOCKS = {}
_SKIP_SET_WH = set()

import cloner, live_tpl_mod, socials_mod, bot_mgr_mod, channel_promo_mod

async def _wh_transport(c_app, bot_id: int, set_wh: bool = True):
    if set_wh and bot_id not in _SKIP_SET_WH:
        wh = f"{BASE_URL}/wh/{bot_id}"
        await c_app.bot.set_webhook(url=wh, allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)

cloner._start_clone_transport = _wh_transport

def _on_tpl_change(add_path=None, del_path=None):
    if add_path: neon_sync.save_file(add_path)
    if del_path: neon_sync.delete_file(del_path)
    neon_sync.save_db_async(cloner.DB_FILE)

async def _init_master():
    global _MASTER_APP
    neon_sync.restore_all(cloner.DB_FILE)
    cloner.init_db()
    tok = os.environ.get("MASTER_TOKEN", "").strip() or cloner.MASTER_TOKEN
    cloner.MASTER_TOKEN = tok
    m_app = cloner.build_stable_app(tok)
    m_app.add_handler(cloner.CommandHandler("start", cloner.m_start))
    m_app.add_handler(cloner.CommandHandler("lab", cloner.m_lab))
    m_app.add_handler(cloner.CommandHandler("setpics", cloner.m_setpics))
    m_app.add_handler(cloner.CommandHandler("cancel", cloner.m_cancel))
    m_app.add_handler(cloner.CallbackQueryHandler(cloner.m_callback))
    m_app.add_handler(cloner.MessageHandler((cloner.filters.TEXT | cloner.filters.PHOTO | cloner.filters.VIDEO | cloner.filters.ANIMATION) & ~cloner.filters.COMMAND, cloner.m_input))

    adm_fn = lambda u: int(u) in (8623799724, 5232047195) or bool(cloner.is_master(u))
    socials_mod.init_socials_db(cloner.DB_FILE)
    socials_mod.attach_socials(m_app, cloner.DB_FILE, adm_fn, cloner.MASTER_USERNAME)
    bot_mgr_mod.init_bot_mgr_db(cloner.DB_FILE)
    bot_mgr_mod.attach_bot_mgr(m_app, cloner.DB_FILE, adm_fn, vars(cloner))
    channel_promo_mod.attach_promo_hub(m_app, cloner.DB_FILE, adm_fn)
    live_tpl_mod.attach_live_tpl_admin(m_app, cloner.DB_FILE, adm_fn, on_change=_on_tpl_change)

    await m_app.initialize()
    me = await m_app.bot.get_me()
    cloner.MASTER_USERNAME = me.username
    cloner.MASTER_BOT_REF = m_app.bot
    await m_app.start()
    await m_app.bot.set_webhook(
        url=f"{BASE_URL}/master_wh",
        allowed_updates=["message", "channel_post", "callback_query", "chat_join_request", "my_chat_member", "chat_member"],
        drop_pending_updates=False
    )
    _MASTER_APP = m_app
    print(f"✅ Master Bot Webhook Live: @{me.username}")

def _sync_existing_webhooks():
    rows = cloner.db_query("SELECT bot_id, token FROM clones", fetch=True) or []
    for bid, tok in rows:
        try:
            requests.post(f"https://api.telegram.org/bot{tok}/setWebhook",
                          json={"url": f"{BASE_URL}/wh/{bid}"}, timeout=10)
        except Exception:
            pass

_BOOT_ERR = ""
def _bg_boot():
    global _BOOTED, _BOOT_ERR
    try:
        asyncio.run_coroutine_threadsafe(_init_master(), _LOOP).result(timeout=45)
        threading.Thread(target=_sync_existing_webhooks, daemon=True).start()
        neon_sync.start_auto_sync(cloner.DB_FILE, 30)
        _BOOTED = True
    except Exception as e:
        _BOOT_ERR = str(e)
        print("BOOT ERROR:", e)

_BOOT_STARTED = False
def ensure_boot():
    global _BOOT_STARTED
    if _BOOT_STARTED: return
    with _BOOT_LOCK:
        if _BOOT_STARTED: return
        _BOOT_STARTED = True
        threading.Thread(target=_bg_boot, daemon=True).start()

async def _ensure_clone_app(bid: int):
    if bid in cloner.running_clones:
        _CLONE_LRU.pop(bid, None)
        _CLONE_LRU[bid] = True
        return cloner.running_clones[bid]
    lock = _CLONE_LOCKS.setdefault(bid, asyncio.Lock())
    async with lock:
        if bid in cloner.running_clones:
            return cloner.running_clones[bid]
        row = cloner.db_query("SELECT token, owner_id FROM clones WHERE bot_id=?", (bid,), one=True)
        if not row: return None
        tok, oid = row
        _SKIP_SET_WH.add(bid)
        try:
            await cloner.start_clone_bot(tok, bid, oid)
        finally:
            _SKIP_SET_WH.discard(bid)
        _CLONE_LRU[bid] = True
        while len(_CLONE_LRU) > MAX_RAM_CLONES:
            old_bid, _ = _CLONE_LRU.popitem(last=False)
            old_app = cloner.running_clones.pop(old_bid, None)
            if old_app:
                try:
                    await old_app.stop(); await old_app.shutdown()
                except Exception:
                    pass
        return cloner.running_clones.get(bid)

async def _handle_master(data: dict):
    try:
        if _MASTER_APP:
            upd = Update.de_json(data, _MASTER_APP.bot)
            await _MASTER_APP.process_update(upd)
    except Exception as e:
        print("Master WH err:", e)

async def _handle_clone(bid: int, data: dict):
    try:
        c_app = await _ensure_clone_app(bid)
        if c_app:
            upd = Update.de_json(data, c_app.bot)
            await c_app.process_update(upd)
    except Exception as e:
        print(f"Clone {bid} WH err:", e)

HTML = """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HAMII X BOTS — Engine</title><style>
body{background:#09040f;color:#f3e8ff;font-family:system-ui;padding:20px;margin:0}
.c{max-width:540px;margin:20px auto;background:#140b24;border:1px solid #6d28d9;border-radius:16px;padding:20px}
h1{color:#c084fc;margin:0 0 8px}.g{color:#fbbf24}.ok{color:#4ade80;font-weight:700}
p{color:#c4b5fd;font-size:.9rem;line-height:1.6}
</style></head><body><div class="c">
<h1>⚡ HAMII <span class="g">X BOTS</span></h1>
<p>Engine: <span class="ok">FULL 32-MODULE WEBHOOK ENGINE</span><br>
Storage: <span class="ok">{{db}}</span><br>
Master Bot: <b>@{{master}}</b><br>
Cloned Bots Saved: <b>{{clones}}</b> • Active in RAM: <b>{{ram}}</b><br>
Custom Templates: <b>{{ctpls}}</b></p>
<p>Sab kuch seedha Telegram Master Bot se manage hoga — naya bot add karne ke liye bot mein <b>/addbot</b> bhejo.</p>
</div></body></html>"""

@app.route("/")
def home():
    ensure_boot()
    cnt = cloner.db_query("SELECT COUNT(*) FROM clones", one=True)[0]
    ct = cloner.db_query("SELECT COUNT(*) FROM custom_templates", one=True)[0]
    return render_template_string(HTML, db="CLOUD (PERMANENT)" if neon_sync.USE_PG else "LOCAL TEMP",
                                  master=cloner.MASTER_USERNAME, clones=cnt, ram=len(cloner.running_clones), ctpls=ct)

@app.route("/boot_status")
def boot_status():
    return jsonify({
        "booted": _BOOTED,
        "started": _BOOT_STARTED,
        "err": _BOOT_ERR,
        "master": cloner.MASTER_USERNAME,
        "ram_clones": len(cloner.running_clones),
    })

@app.route("/ping")
def ping():
    ensure_boot()
    return ("OK" if _BOOTED else ("ERR: " + _BOOT_ERR if _BOOT_ERR else "BOOTING")), 200

@app.route("/master_wh", methods=["POST"])
def master_wh():
    ensure_boot()
    data = request.get_json(silent=True)
    if data: asyncio.run_coroutine_threadsafe(_handle_master(data), _LOOP)
    return "OK", 200

@app.route("/wh/<int:bid>", methods=["POST"])
def clone_wh(bid):
    ensure_boot()
    data = request.get_json(silent=True)
    if data: asyncio.run_coroutine_threadsafe(_handle_clone(bid, data), _LOOP)
    return "OK", 200

ensure_boot() if os.environ.get("RENDER") else None
