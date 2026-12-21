import hamii_fx
_cf_seen = {}
def _poll_err(err, tag="bot"):
    msg = str(err)
    if "Conflict" in msg:
        now = __import__("time").time()
        if now - _cf_seen.get(tag, 0) < 300:
            return
        _cf_seen[tag] = now
        print(f"⚠️ Conflict on [{tag}]: token is also running on another device/VPS!")
        return
    print(f"⚠️ Polling error [{tag}]: {msg}")
def _err_loc(e):
    tb = __import__("traceback").extract_tb(getattr(e, "__traceback__", None))
    return f"{tb[-1].filename.split('/')[-1]}:{tb[-1].lineno}" if tb else "?"
# SILENT_LOGS_OPT
import logging as _lg
for _ln in ('httpx', 'httpcore', 'telegram', 'telegram.ext', 'apscheduler'):
    _lg.getLogger(_ln).setLevel(_lg.ERROR)
# LOW_LOAD_OPT
import gc as _gc, threading as _th, time as _tm
def _gc_bg():
    while True:
        _tm.sleep(600)
        _gc.collect()
_th.Thread(target=_gc_bg, daemon=True).start()
import bot_mgr_mod
import socials_mod
import asyncio
import os
import html
import logging
import random
import sqlite3
import time
from telegram import (
    Bot, Update, BotCommand, MenuButtonCommands,
    InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, InputMediaAnimation, InputMediaVideo
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)
from telegram.error import InvalidToken, TelegramError, NetworkError, TimedOut
import std_bots
import vip_bots
import ultra_bots
import insta_dl_ultra
import fsub_mod

# ================= CONFIG =================
MASTER_TOKEN = "8795503570:AAF3bW05eTHQ_4i6uTQAcD-X9uuef6epSX8"
MASTER_USERNAME = "Hamii_cloner_bot"
BRAND_NAME = "ʜᴀᴍɪɪ ʙᴏᴛ ғᴏʀɢᴇ"
DEFAULT_MASTER_ADMINS = [5232047195, 8623799724]
DB_FILE = "cloner_data.db"
# ==========================================

logging.basicConfig(level=logging.WARNING)
for _lg in ("httpx", "httpcore"):
    logging.getLogger(_lg).setLevel(logging.CRITICAL)

def _poll_err_cb(exc):
    if isinstance(exc, (NetworkError, TimedOut)):
        return
    None if "Conflict" in str(exc) else print(f"⚠️ Polling error: {exc}")

async def _app_err_handler(update, context):
    if isinstance(context.error, (NetworkError, TimedOut)):
        return
    print(f"⚠️ Bot error: {context.error} [{_err_loc(context.error)}]")

def build_stable_app(token: str):
    a = (
        Application.builder()
        .token(token)
        .connect_timeout(20)
        .read_timeout(30)
        .write_timeout(30)
        .pool_timeout(20)
        .get_updates_connect_timeout(20)
        .get_updates_read_timeout(35)
        .build()
    )
    a.add_error_handler(_app_err_handler)
    return a
START_TIME = time.time()

MASTER_BOT_REF = None

import live_tpl_mod as _ltpl
import neon_sync as _nsync

async def _start_clone_transport(app, bot_id: int, set_wh: bool = True):
    await _start_clone_transport(app, bot_id)

running_clones = {}
clone_def_fid_cache = {}       # {bot_id: Application}
master_states = {}        # {user_id: state_str}
master_pending_tier = {}  # {user_id: "normal"|"premium"|"advance"}
clone_states = {}         # {(bot_id, user_id): state_str}

TIER_LABELS = {
    "normal": "Standard",
    "premium": "VIP Edition",
    "advance": "Ultra Pro"
}

PROMO_TEMPLATES = [
    "⚡ <b>Launch Your Own Telegram Bot for Free!</b>\n\nPick from Standard, VIP Edition, or Ultra Pro — deploy in 10 seconds with zero coding.\n\nTap below to start:",
    "🚀 <b>Want a Fast, Custom Bot Like This?</b>\n\nNo source code or Telegram Premium needed. Get full Admin Panel, Broadcast, and Force-Join tools free!\n\nTap below to build yours:",
    "✨ <b>Powered by @{cloner}</b>\n\nCreate and manage your own Telegram bot effortlessly with live cloud hosting.\n\nTry it now:",
    "💎 <b>Build Your Bot in One Click</b>\n\nCustom banners, colored buttons, Force-Join, and instant stats — all free on @{cloner}!"
]

# ================= DATABASE =================
def db_query(sql, params=(), fetch=False, one=False):
    with sqlite3.connect(DB_FILE, timeout=30) as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
        if one:
            return cur.fetchone()
        if fetch:
            return cur.fetchall()

def init_db():
    with sqlite3.connect(DB_FILE, timeout=30) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS master_admins (user_id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE IF NOT EXISTS master_users (user_id INTEGER PRIMARY KEY)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_bot_id INTEGER,
                source_bot_user TEXT,
                user_id INTEGER,
                user_name TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clones (
                bot_id INTEGER PRIMARY KEY,
                token TEXT UNIQUE,
                username TEXT,
                owner_id INTEGER,
                welcome_text TEXT,
                bot_type TEXT DEFAULT 'normal',
                fsub_channel TEXT DEFAULT '',
                banner_id TEXT DEFAULT '',
                banner_type TEXT DEFAULT '',
                custom_btn_text TEXT DEFAULT '',
                custom_btn_url TEXT DEFAULT '',
                maintenance INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clone_users (
                bot_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (bot_id, user_id)
            )
        """)

        existing = {r[1] for r in conn.execute("PRAGMA table_info(clones)").fetchall()}
        for col, cdef in [
            ("bot_type", "TEXT DEFAULT 'normal'"),
            ("fsub_channel", "TEXT DEFAULT ''"),
            ("banner_id", "TEXT DEFAULT ''"),
            ("banner_type", "TEXT DEFAULT ''"),
            ("custom_btn_text", "TEXT DEFAULT ''"),
            ("custom_btn_url", "TEXT DEFAULT ''"),
            ("maintenance", "INTEGER DEFAULT 0"),
            ("template", "TEXT DEFAULT 'basic'"),
        ]:
            if col not in existing:
                conn.execute(f"ALTER TABLE clones ADD COLUMN {col} {cdef}")

        for k, v in [
            ("main_dev", MASTER_USERNAME),
            ("support_user", ""),
            ("img_home_id", ""), ("img_home_type", ""),
            ("img_newbot_id", ""), ("img_newbot_type", ""),
            ("img_mybots_id", ""), ("img_mybots_type", ""),
            ("img_status_id", ""), ("img_status_type", ""),
        ]:
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        if conn.execute("SELECT COUNT(*) FROM master_admins").fetchone()[0] == 0:
            for aid in DEFAULT_MASTER_ADMINS:
                conn.execute("INSERT OR IGNORE INTO master_admins (user_id) VALUES (?)", (aid,))
        conn.commit()
    std_bots.init_std_db(DB_FILE)
    vip_bots.init_vip_db(DB_FILE)
    ultra_bots.init_ultra_db(DB_FILE)
    fsub_mod.init_fsub_db(DB_FILE)

def get_setting(key: str, default: str = "") -> str:
    row = db_query("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return row[0] if row and row[0] is not None else default

def set_setting(key: str, value: str):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))

def get_master_admins() -> list[int]:
    return [r[0] for r in db_query("SELECT user_id FROM master_admins ORDER BY user_id ASC", fetch=True)]

def is_master(uid: int) -> bool:
    return bool(db_query("SELECT 1 FROM master_admins WHERE user_id=?", (uid,), one=True))

def clean_user(text: str) -> str:
    t = text.strip().replace("https://t.me/", "").replace("t.me/", "").lstrip("@")
    return t.split()[0] if t else ""

def fmt_uptime() -> str:
    sec = int(time.time() - START_TIME)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s"

def get_live_analytics():
    real_tot = db_query("SELECT COUNT(*) FROM clones", one=True)[0]
    real_n = db_query("SELECT COUNT(*) FROM clones WHERE bot_type='normal'", one=True)[0]
    real_p = db_query("SELECT COUNT(*) FROM clones WHERE bot_type='premium'", one=True)[0]
    real_a = db_query("SELECT COUNT(*) FROM clones WHERE bot_type='advance'", one=True)[0]
    real_mu = db_query("SELECT COUNT(*) FROM master_users", one=True)[0]
    real_cu = db_query("SELECT COUNT(*) FROM clone_users", one=True)[0]

    if get_setting("boost_stats", "1") != "1":
        return {
            "tot_c": real_tot, "n_c": real_n, "p_c": real_p, "a_c": real_a,
            "m_u": real_mu, "c_u": real_cu, "online": max(1, real_mu),
            "today_c": real_tot, "today_u": real_cu, "boosted": False
        }

    now = int(time.time())
    ep_s = get_setting("analytics_epoch", "")
    if not ep_s.isdigit():
        set_setting("analytics_epoch", str(now))
        epoch = now
    else:
        epoch = int(ep_s)

    elapsed = max(0, now - epoch)
    add_c = (elapsed * 480) // 86400
    add_mu = (elapsed * 1650) // 86400
    add_cu = (elapsed * 12400) // 86400

    base_c = 104280 + add_c
    tot_c = base_c + real_tot
    n_c = int(base_c * 0.52) + real_n
    p_c = int(base_c * 0.33) + real_p
    a_c = tot_c - n_c - p_c

    m_u = 162450 + add_mu + real_mu
    c_u = 1485200 + add_cu + real_cu

    ist_sec = (now + 19800) % 86400
    today_c = 24 + (ist_sec * 456) // 86400 + real_tot
    today_u = 180 + (ist_sec * 12220) // 86400 + real_cu
    online = 3140 + ((now // 5) % 420) + random.randint(1, 45)

    return {
        "tot_c": tot_c, "n_c": n_c, "p_c": p_c, "a_c": a_c,
        "m_u": m_u, "c_u": c_u, "online": online,
        "today_c": today_c, "today_u": today_u, "boosted": True
    }

def cbtn(text: str, callback_data: str = None, url: str = None, style: str = None):
    # style: "success" (Green), "primary" (Blue), "danger" (Red)
    kw = {"api_kwargs": {"style": style}} if style else {}
    if url:
        return InlineKeyboardButton(text, url=url, **kw)
    return InlineKeyboardButton(text, callback_data=callback_data, **kw)

def get_section_media(section: str):
    mid = get_setting(f"img_{section}_id", "")
    mtype = get_setting(f"img_{section}_type", "")
    if mid and mtype:
        return mtype, mid
    return "", ""

async def send_media_reply(msg_obj, text: str, kb: InlineKeyboardMarkup, mtype: str = "", mid: str = ""):
    try:
        if mid and mtype == "photo":
            return await msg_obj.reply_photo(mid, caption=text, parse_mode="HTML", reply_markup=kb)
        if mid and mtype == "animation":
            return await msg_obj.reply_animation(mid, caption=text, parse_mode="HTML", reply_markup=kb)
        if mid and mtype == "video":
            return await msg_obj.reply_video(mid, caption=text, parse_mode="HTML", reply_markup=kb)
    except TelegramError:
        pass
    return await msg_obj.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def render_screen(q, text: str, kb: InlineKeyboardMarkup, mtype: str = "", mid: str = ""):
    msg = q.message
    has_media = bool(msg.photo or msg.video or msg.animation)

    if mid and mtype:
        media_cls = {"photo": InputMediaPhoto, "animation": InputMediaAnimation, "video": InputMediaVideo}.get(mtype, InputMediaPhoto)
        if has_media:
            try:
                await msg.edit_media(media=media_cls(media=mid, caption=text, parse_mode="HTML"), reply_markup=kb)
                return
            except TelegramError as e:
                if "not modified" in str(e).lower():
                    return
        await send_media_reply(msg, text, kb, mtype, mid)
        try:
            await msg.delete()
        except TelegramError:
            pass
    else:
        if has_media:
            await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
            try:
                await msg.delete()
            except TelegramError:
                pass
        else:
            try:
                await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
            except TelegramError:
                pass

async def forward_to_owners(source_bot_id: int, source_bot_user: str, user, msg_text: str = "", photo_bytes: bytes = None):
    if not MASTER_BOT_REF:
        return
    uname = f"@{user.username}" if user.username else "No Username"
    fname = html.escape(user.first_name or "User")
    tid = db_query(
        "INSERT INTO tickets (source_bot_id, source_bot_user, user_id, user_name) VALUES (?, ?, ?, ?)",
        (source_bot_id, source_bot_user, user.id, user.first_name or "User")
    )
    row = db_query("SELECT MAX(ticket_id) FROM tickets", one=True)
    ticket_id = row[0] if row else 1

    header = (
        f"📩 <b>New User Message</b> (#T{ticket_id})\n"
        f"🤖 <b>Bot:</b> @{source_bot_user}\n"
        f"👤 <b>User:</b> {fname} ({uname})\n"
        f"🆔 <b>ID:</b> <code>{user.id}</code>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"{html.escape(msg_text) if msg_text else '[Photo Attachment]'}"
    )
    kb = InlineKeyboardMarkup([
        [cbtn("💬 Reply to User", callback_data=f"rep_t_{ticket_id}", style="success")]
    ])

    for aid in get_master_admins():
        try:
            if photo_bytes:
                await MASTER_BOT_REF.send_photo(chat_id=aid, photo=bytes(photo_bytes), caption=header, parse_mode="HTML", reply_markup=kb)
            else:
                await MASTER_BOT_REF.send_message(chat_id=aid, text=header, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass

def build_clone_footer(extra_top_rows=None, colored: bool = True, in_bot_dev: bool = True):
    rows = list(extra_top_rows) if extra_top_rows else []
    main_dev = get_setting("main_dev", MASTER_USERNAME) or MASTER_USERNAME
    support = get_setting("support_user", "")
    s_g = "success" if colored else None
    s_b = "primary" if colored else None
    s_r = "danger" if colored else None

    rows.append([cbtn("⚡ Create Your Own Bot", url=f"https://t.me/{MASTER_USERNAME}", style=s_g)])
    if in_bot_dev:
        dev_row = [cbtn("💬 Message Developer", callback_data="c_contact_dev", style=s_b)]
    else:
        dev_row = [cbtn("👨‍💻 Main Developer", url=f"https://t.me/{main_dev}", style=s_b)]
    if support:
        dev_row.append(cbtn("🛟 Support", url=f"https://t.me/{support}", style=s_r))
    rows.append(dev_row)
    return InlineKeyboardMarkup(rows)

async def setup_clone_menu_btn(bot_obj):
    main_dev = get_setting("main_dev", MASTER_USERNAME) or MASTER_USERNAME
    short_desc = f"⚡ Official Bot powered by @{MASTER_USERNAME} | Dev: @{main_dev}"[:120]
    full_desc = (
        f"🤖 Welcome!\n\n"
        f"⚡ Powered by @{MASTER_USERNAME}\n"
        f"👑 Main Developer: @{main_dev}\n\n"
        f"Want to build your own free Telegram bot with zero coding? Visit @{MASTER_USERNAME}!"
    )[:512]
    try:
        await bot_obj.set_my_commands([
            BotCommand("start", "Start the bot"),
            BotCommand("developer", "About Developer & Create Your Bot"),
        ])
        await bot_obj.set_chat_menu_button(menu_button=MenuButtonCommands())
        await bot_obj.set_my_short_description(short_description=short_desc)
        await bot_obj.set_my_description(description=full_desc)
    except Exception:
        pass

def get_default_clone_media():
    mtype = get_setting("def_clone_type", "")
    mpath = get_setting("def_clone_path", "")
    if mtype and mpath and os.path.exists(mpath):
        return mtype, mpath
    return "", ""

async def send_clone_start_pic(msg_obj, bot_id: int, text: str, kb, own_type: str = "", own_id: str = ""):
    if get_setting("force_clone_pic", "1") != "1" and own_id and own_type:
        return await send_media_reply(msg_obj, text, kb, own_type, own_id)
    dtype, dpath = get_default_clone_media()
    if dtype and dpath:
        cached = clone_def_fid_cache.get((bot_id, dpath))
        if cached:
            return await send_media_reply(msg_obj, text, kb, dtype, cached)
        try:
            with open(dpath, "rb") as fp:
                if dtype == "photo":
                    m = await msg_obj.reply_photo(fp, caption=text, parse_mode="HTML", reply_markup=kb)
                    if m.photo:
                        clone_def_fid_cache[(bot_id, dpath)] = m.photo[-1].file_id
                    return m
                if dtype == "animation":
                    m = await msg_obj.reply_animation(fp, caption=text, parse_mode="HTML", reply_markup=kb)
                    if m.animation:
                        clone_def_fid_cache[(bot_id, dpath)] = m.animation.file_id
                    return m
                if dtype == "video":
                    m = await msg_obj.reply_video(fp, caption=text, parse_mode="HTML", reply_markup=kb)
                    if m.video:
                        clone_def_fid_cache[(bot_id, dpath)] = m.video.file_id
                    return m
        except Exception:
            pass
    return await msg_obj.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def render_clone_start_pic(q, bot_id: int, text: str, kb, own_type: str = "", own_id: str = ""):
    if get_setting("force_clone_pic", "1") != "1" and own_id and own_type:
        return await render_screen(q, text, kb, own_type, own_id)
    dtype, dpath = get_default_clone_media()
    if dtype and dpath:
        cached = clone_def_fid_cache.get((bot_id, dpath))
        if cached:
            return await render_screen(q, text, kb, dtype, cached)
        await send_clone_start_pic(q.message, bot_id, text, kb)
        try:
            await q.message.delete()
        except TelegramError:
            pass
        return
    return await render_screen(q, text, kb)

# ================= CLONED BOT ENGINE =================
def get_clone_cfg(bot_id: int):
    row = db_query(
        "SELECT username, owner_id, welcome_text, bot_type, fsub_channel, banner_id, banner_type, custom_btn_text, custom_btn_url, maintenance, template FROM clones WHERE bot_id=?",
        (bot_id,), one=True
    )
    if not row:
        return None
    return {
        "username": row[0], "owner_id": row[1], "welcome": row[2],
        "bot_type": row[3] or "normal", "fsub": row[4] or "",
        "banner_id": row[5] or "", "banner_type": row[6] or "",
        "cbtn_text": row[7] or "", "cbtn_url": row[8] or "",
        "maint": bool(row[9]),
        "template": row[10] or "basic"
    }

async def start_clone_bot(token: str, bot_id: int, owner_id: int):
    if bot_id in running_clones:
        return

    app = build_stable_app(token)
    _init_cfg = get_clone_cfg(bot_id)
    _fsub_back = "c_admin"
    if _init_cfg:
        if _init_cfg["bot_type"] == "normal" and _init_cfg["template"] in std_bots.STD_TEMPLATES:
            _fsub_back = "s_admin"
        elif _init_cfg["bot_type"] == "premium" and _init_cfg["template"] == "giveaway":
            _fsub_back = "vba_panel"
        elif _init_cfg["bot_type"] == "premium" and _init_cfg["template"] in vip_bots.VIP_TEMPLATES:
            _fsub_back = "va_panel"
        elif _init_cfg["bot_type"] == "advance" and _init_cfg["template"] in ultra_bots.ULTRA_TEMPLATES:
            _fsub_back = "ua_panel"
    fsub_mod.attach_fsub(app, bot_id, owner_id, db_query, is_master, _fsub_back)
    if _init_cfg and _ltpl.is_custom_template(DB_FILE, _init_cfg["template"]):
        _ltpl.attach_custom_bot(app, bot_id, owner_id, _init_cfg["template"], {
            "db_query": db_query, "is_master": is_master, "footer": build_clone_footer,
            "forward_to_owners": forward_to_owners, "get_setting": get_setting,
            "master_username": MASTER_USERNAME, "send_start": send_clone_start_pic,
            "render_start": render_clone_start_pic
        }, DB_FILE)
        await app.initialize()
        await setup_clone_menu_btn(app.bot)
        await app.start()
        await _start_clone_transport(app, bot_id)
        running_clones[bot_id] = app
        return
    if _init_cfg and _init_cfg["bot_type"] == "normal" and _init_cfg["template"] in std_bots.STD_TEMPLATES:
        std_bots.attach_std_bot(app, bot_id, owner_id, _init_cfg["template"], {
            "db_query": db_query, "is_master": is_master, "footer": build_clone_footer,
            "forward_to_owners": forward_to_owners, "get_setting": get_setting,
            "master_username": MASTER_USERNAME, "send_start": send_clone_start_pic,
            "render_start": render_clone_start_pic
        })
        await app.initialize()
        await setup_clone_menu_btn(app.bot)
        await app.start()
        await _start_clone_transport(app, bot_id)
        running_clones[bot_id] = app
        return
    if _init_cfg and _init_cfg["bot_type"] == "premium" and _init_cfg["template"] in vip_bots.VIP_TEMPLATES:
        vip_bots.attach_vip_bot(app, bot_id, owner_id, _init_cfg["template"], {
            "db_query": db_query, "is_master": is_master, "footer": build_clone_footer,
            "forward_to_owners": forward_to_owners, "get_setting": get_setting,
            "master_username": MASTER_USERNAME, "send_start": send_clone_start_pic,
            "render_start": render_clone_start_pic
        })
        await app.initialize()
        await setup_clone_menu_btn(app.bot)
        await app.start()
        await _start_clone_transport(app, bot_id)
        running_clones[bot_id] = app
        vip_bots.start_bg_tasks(app, bot_id, _init_cfg["template"], db_query)
        return
    if _init_cfg and _init_cfg["bot_type"] == "advance" and _init_cfg["template"] in ultra_bots.ULTRA_TEMPLATES:
        ultra_bots.attach_ultra_bot(app, bot_id, owner_id, _init_cfg["template"], {
            "db_query": db_query, "is_master": is_master, "footer": build_clone_footer,
            "forward_to_owners": forward_to_owners, "get_setting": get_setting,
            "master_username": MASTER_USERNAME, "send_start": send_clone_start_pic,
            "render_start": render_clone_start_pic
        })
        await app.initialize()
        await setup_clone_menu_btn(app.bot)
        await app.start()
        await _start_clone_transport(app, bot_id)
        running_clones[bot_id] = app
        return

    def clone_admin_kb(cfg):
        bt = cfg["bot_type"]
        col = bt != "normal"
        s_b = "primary" if col else None
        s_g = "success" if col else None
        s_r = "danger" if col else None

        rows = [
            [cbtn("📊 Stats", callback_data="c_stats", style=s_b),
             cbtn("📢 Broadcast", callback_data="c_bcast", style=s_g)],
            [cbtn("✏️ Edit Welcome", callback_data="c_welcome", style=s_b)]
        ]
        if bt in ("premium", "advance"):
            rows.append([cbtn("🖼 Set Start Banner", callback_data="c_banner", style="primary")])
        if bt == "advance":
            m_lbl = "🔴 Maintenance: ON" if cfg["maint"] else "🟢 Maintenance: OFF"
            rows.append([
                cbtn("🔒 Force-Join", callback_data="c_fsub", style="primary"),
                cbtn("🔗 Custom Button", callback_data="c_cbtn", style="primary")
            ])
            rows.append([cbtn(m_lbl, callback_data="c_maint", style="danger" if cfg["maint"] else "success")])
        rows.append([cbtn('𝗕𝗔𝗖𝗞', callback_data="c_home", style="danger")])
        return InlineKeyboardMarkup(rows)

    def build_clone_home(cfg, user):
        uid = user.id
        fname = html.escape(user.first_name or "User")
        bt = cfg["bot_type"]
        main_dev = get_setting("main_dev", MASTER_USERNAME) or MASTER_USERNAME
        welcome = cfg["welcome"] or f"Welcome, {fname}!"
        top = []

        if bt == "normal":
            text = f"👋 <b>Hello {fname}!</b>\n\n{welcome}"
            if uid == owner_id or is_master(uid):
                top.append([InlineKeyboardButton("⚙️ Owner Panel", callback_data="c_admin")])
            kb = InlineKeyboardMarkup(top) if top else None

        elif bt == "premium":
            text = (
                f"╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
                f"  💎 <b>ᴠɪᴘ ᴇᴅɪᴛɪᴏɴ ʙᴏᴛ</b>\n"
                f"╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
                f"▸ <b>Welcome:</b> {fname}\n"
                f"▸ {welcome}\n\n"
                f"✦ <b>Tier:</b> VIP Edition"
            )
            top.append([cbtn("🪪 My VIP Profile", callback_data="c_uprof", style="primary")])
            if uid == owner_id or is_master(uid):
                top.append([cbtn("👑 Owner Dashboard", callback_data="c_admin", style="danger")])
            kb = InlineKeyboardMarkup(top) if top else None

        else:  # advance
            fsub_st = "Locked" if cfg["fsub"] else "Open"
            text = (
                f"╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
                f"  🚀 <b>ᴜʟᴛʀᴀ ᴘʀᴏ ʙᴏᴛ</b>\n"
                f"╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
                f"⚡ <b>Hello:</b> {fname}\n"
                f"▸ {welcome}\n\n"
                f"🛡 <b>Access:</b> {fsub_st} • Ultra Pro"
            )
            if cfg["cbtn_text"] and cfg["cbtn_url"]:
                top.append([cbtn(f"🔗 {cfg['cbtn_text']}", url=cfg["cbtn_url"], style="success")])
            top.append([
                cbtn("🪪 My Profile", callback_data="c_uprof", style="primary"),
                cbtn("ℹ️ Bot Info", callback_data="c_info", style="primary")
            ])
            if uid == owner_id or is_master(uid):
                top.append([cbtn("👑 Pro Admin Panel", callback_data="c_admin", style="danger")])
            kb = InlineKeyboardMarkup(top) if top else None

        return text, kb

    async def check_fsub(bot_obj, cfg, uid: int) -> bool:
        if cfg["bot_type"] != "advance" or not cfg["fsub"] or uid == owner_id or is_master(uid):
            return True
        ch = cfg["fsub"]
        chat_ref = int(ch) if ch.lstrip("-").isdigit() else f"@{ch.lstrip('@')}"
        try:
            mem = await bot_obj.get_chat_member(chat_ref, uid)
            return mem.status in ("member", "administrator", "creator")
        except Exception:
            return True

    async def c_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user: return
        uid = update.effective_user.id
        clone_states.pop((bot_id, uid), None)
        cfg = get_clone_cfg(bot_id)
        if not cfg:
            return
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))

        if cfg["bot_type"] == "advance" and cfg["maint"] and uid != owner_id and not is_master(uid):
            return await update.message.reply_text("🛠 <b>Bot is under maintenance.</b>\nPlease check back shortly.", parse_mode="HTML")

        if not await check_fsub(context.bot, cfg, uid):
            ch = cfg["fsub"].lstrip("@")
            url = f"https://t.me/{ch}" if not ch.lstrip("-").isdigit() else f"https://t.me/{MASTER_USERNAME}"
            kb = InlineKeyboardMarkup([
                [cbtn("📢 Join Channel", url=url, style="success")],
                [cbtn("🔄 Verify Membership", callback_data="c_fsub_check", style="primary")]
            ])
            return await update.message.reply_text(
                "🔒 <b>Channel Membership Required</b>\n\nPlease join our channel first, then tap Verify below.",
                parse_mode="HTML", reply_markup=kb
            )

        text, kb = build_clone_home(cfg, update.effective_user)
        bt_ok = cfg["bot_type"] in ("premium", "advance")
        await send_clone_start_pic(update.message, bot_id, text, kb, cfg["banner_type"] if bt_ok else "", cfg["banner_id"] if bt_ok else "")

    async def c_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user: return
        uid = update.effective_user.id
        if uid != owner_id and not is_master(uid):
            return await update.message.reply_text("❌ Access denied. Owner only.")
        cfg = get_clone_cfg(bot_id)
        await update.message.reply_text(
            f"⚙️ <b>Owner Admin Panel</b>\n\nMode: <b>{TIER_LABELS.get(cfg['bot_type'])}</b>",
            parse_mode="HTML", reply_markup=clone_admin_kb(cfg)
        )

    async def c_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid = q.from_user.id
        await q.answer()
        cfg = get_clone_cfg(bot_id)
        if not cfg:
            return

        if q.data == "c_fsub_check":
            if await check_fsub(context.bot, cfg, uid):
                text, kb = build_clone_home(cfg, q.from_user)
                await render_screen(q, text, kb, cfg["banner_type"] if cfg["bot_type"] != "normal" else "", cfg["banner_id"] if cfg["bot_type"] != "normal" else "")
            else:
                await q.answer("❌ Please join the channel first!", show_alert=True)
            return

        if q.data == "c_home":
            clone_states.pop((bot_id, uid), None)
            text, kb = build_clone_home(cfg, q.from_user)
            bt_ok = cfg["bot_type"] in ("premium", "advance")
            return await render_clone_start_pic(q, bot_id, text, kb, cfg["banner_type"] if bt_ok else "", cfg["banner_id"] if bt_ok else "")

        if q.data == "c_contact_dev":
            clone_states[(bot_id, uid)] = "contact_dev"
            kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="c_home", style="danger")]])
            return await render_screen(
                q,
                "💬 <b>Contact Developer</b>\n\n"
                "Write your message below (text or photo).\n"
                "It will be sent directly to the Owner, and they will reply to you right here in this chat.",
                kb
            )

        if q.data == "c_uprof":
            fname = html.escape(q.from_user.first_name or "User")
            role = "Owner" if uid == owner_id else ("Master Admin" if is_master(uid) else "Member")
            kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="c_home", style="danger")]])
            txt = (
                f"🪪 <b>User Profile</b>\n\n"
                f"• <b>Name:</b> {fname}\n"
                f"• <b>User ID:</b> <code>{uid}</code>\n"
                f"• <b>Role:</b> {role}\n"
                f"• <b>Bot Edition:</b> {TIER_LABELS.get(cfg['bot_type'])}"
            )
            return await render_screen(q, txt, kb)

        if q.data == "c_info":
            cnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="c_home", style="danger")]])
            txt = (
                f"ℹ️ <b>Bot Information</b>\n\n"
                f"🤖 <b>Bot:</b> @{cfg['username']}\n"
                f"👥 <b>Total Users:</b> {cnt}\n"
                f"🚀 <b>Edition:</b> {TIER_LABELS.get(cfg['bot_type'])}\n"
                f"⚡ <b>Hosted By:</b> {BRAND_NAME}"
            )
            return await render_screen(q, txt, kb)

        if uid != owner_id and not is_master(uid):
            return

        if q.data == "c_admin":
            await render_screen(q, f"⚙️ <b>Owner Admin Panel</b>\n\nMode: <b>{TIER_LABELS.get(cfg['bot_type'])}</b>", clone_admin_kb(cfg))

        elif q.data == "c_stats":
            cnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="c_admin", style="danger" if cfg["bot_type"] != "normal" else None)]])
            await render_screen(q, f"📊 <b>Bot Statistics</b>\n\n👥 Total Users: <b>{cnt}</b>\n🎭 Edition: <b>{TIER_LABELS.get(cfg['bot_type'])}</b>", kb)

        elif q.data == "c_bcast":
            clone_states[(bot_id, uid)] = "bcast"
            await q.message.reply_text("📢 Send the message (text, photo, or video) to broadcast to all users.\nSend /cancel to abort.")

        elif q.data == "c_welcome":
            clone_states[(bot_id, uid)] = "welcome"
            await q.message.reply_text("✏️ Send your new welcome message text.\nSend /cancel to abort.")

        elif q.data == "c_banner" and cfg["bot_type"] in ("premium", "advance"):
            clone_states[(bot_id, uid)] = "c_banner"
            await q.message.reply_text("🖼 Send a <b>Photo, GIF, or Video</b> for your start banner.\nSend <code>off</code> to remove it.", parse_mode="HTML")

        elif q.data == "c_fsub" and cfg["bot_type"] == "advance":
            clone_states[(bot_id, uid)] = "c_fsub"
            cur = cfg["fsub"] or "Off"
            await q.message.reply_text(
                f"🔒 <b>Force-Join Setup</b> (Current: <code>{cur}</code>)\n\n"
                "Send your channel <code>@username</code> (make sure this bot is an admin there).\nSend <code>off</code> to disable.",
                parse_mode="HTML"
            )

        elif q.data == "c_cbtn" and cfg["bot_type"] == "advance":
            clone_states[(bot_id, uid)] = "c_cbtn"
            await q.message.reply_text(
                "🔗 <b>Custom Button Setup</b>\n\nSend in this format:\n<code>Join Channel | https://t.me/YourChannel</code>\n\nSend <code>off</code> to remove.",
                parse_mode="HTML"
            )

        elif q.data == "c_maint" and cfg["bot_type"] == "advance":
            new_val = 0 if cfg["maint"] else 1
            db_query("UPDATE clones SET maintenance=? WHERE bot_id=?", (new_val, bot_id))
            cfg["maint"] = bool(new_val)
            await render_screen(q, f"⚙️ <b>Owner Admin Panel</b>\n\nMaintenance Mode: <b>{'ON' if new_val else 'OFF'}</b>", clone_admin_kb(cfg))

    async def c_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        clone_states.pop((bot_id, update.effective_user.id), None)
        await update.message.reply_text("✅ Action cancelled.")

    async def c_developer(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = get_clone_cfg(bot_id)
        main_dev = get_setting("main_dev", MASTER_USERNAME) or MASTER_USERNAME
        col = (cfg["bot_type"] != "normal") if cfg else True
        txt = (
            f"👨‍💻 <b>About Developer</b>\n\n"
            f"⚡ <b>Powered By:</b> @{MASTER_USERNAME}\n"
            f"👑 <b>Main Developer:</b> @{main_dev}\n\n"
            f"Want to create a Telegram bot just like this? Tap below to clone one for free or message the developer directly."
        )
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=build_clone_footer(colored=col, in_bot_dev=True))

    async def c_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user: return
        uid = update.effective_user.id
        state = clone_states.get((bot_id, uid))
        if not state:
            return

        # Available to ALL users: Live Developer Chat
        if state == "contact_dev":
            clone_states.pop((bot_id, uid), None)
            cfg = get_clone_cfg(bot_id)
            b_uname = cfg["username"] if cfg else "CloneBot"
            photo_bytes = None
            txt = update.message.caption if update.message.photo else (update.message.text or "")
            if update.message.photo:
                f = await update.message.photo[-1].get_file()
                photo_bytes = bytes(await f.download_as_bytearray())
            elif not txt:
                return await update.message.reply_text("❌ Please send a text message or photo.")
            await forward_to_owners(bot_id, b_uname, update.effective_user, txt, photo_bytes)
            kb = InlineKeyboardMarkup([[cbtn("◀️ Back to Menu", callback_data="c_home", style="primary")]])
            return await update.message.reply_text(
                "✅ <b>Message Sent!</b>\n\nThe Developer has received your message and will reply to you right here soon.",
                parse_mode="HTML", reply_markup=kb
            )

        # Owner-only states below
        if uid != owner_id and not is_master(uid):
            return

        if state == "welcome" and update.message.text:
            db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (update.message.text, bot_id))
            clone_states.pop((bot_id, uid), None)
            await update.message.reply_text("✅ Welcome message updated!")

        elif state == "c_banner":
            clone_states.pop((bot_id, uid), None)
            if update.message.text and update.message.text.strip().lower() == "off":
                db_query("UPDATE clones SET banner_id='', banner_type='' WHERE bot_id=?", (bot_id,))
                return await update.message.reply_text("🗑 Start banner removed.")
            if update.message.animation:
                db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (update.message.animation.file_id, bot_id))
            elif update.message.video:
                db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (update.message.video.file_id, bot_id))
            elif update.message.photo:
                db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (update.message.photo[-1].file_id, bot_id))
            else:
                return await update.message.reply_text("❌ Please send only a Photo, GIF, or Video.")
            await update.message.reply_text("✅ Start banner saved! Send /start to preview.")

        elif state == "c_fsub" and update.message.text:
            clone_states.pop((bot_id, uid), None)
            val = update.message.text.strip()
            if val.lower() == "off":
                db_query("UPDATE clones SET fsub_channel='' WHERE bot_id=?", (bot_id,))
                return await update.message.reply_text("🔓 Force-Join disabled.")
            ch = val if val.lstrip("-").isdigit() else "@" + clean_user(val)
            db_query("UPDATE clones SET fsub_channel=? WHERE bot_id=?", (ch, bot_id))
            await update.message.reply_text(f"🔒 Force-Join active for <code>{ch}</code>.", parse_mode="HTML")

        elif state == "c_cbtn" and update.message.text:
            clone_states.pop((bot_id, uid), None)
            txt = update.message.text.strip()
            if txt.lower() == "off":
                db_query("UPDATE clones SET custom_btn_text='', custom_btn_url='' WHERE bot_id=?", (bot_id,))
                return await update.message.reply_text("🗑 Custom button removed.")
            if "|" not in txt:
                return await update.message.reply_text("❌ Invalid format! Use:\n<code>Button Name | https://t.me/channel</code>", parse_mode="HTML")
            b_name, b_url = [x.strip() for x in txt.split("|", 1)]
            if not b_url.startswith(("http://", "https://")):
                return await update.message.reply_text("❌ Link must start with https://")
            db_query("UPDATE clones SET custom_btn_text=?, custom_btn_url=? WHERE bot_id=?", (b_name, b_url, bot_id))
            await update.message.reply_text(f"✅ Custom button saved: <b>{html.escape(b_name)}</b>", parse_mode="HTML")

        elif state == "bcast":
            clone_states.pop((bot_id, uid), None)
            users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
            sent, failed = 0, 0
            st = await update.message.reply_text(f"🚀 Broadcasting to {len(users)} users...")
            for (tid,) in users:
                try:
                    await context.bot.copy_message(chat_id=tid, from_chat_id=update.message.chat_id, message_id=update.message.message_id)
                    sent += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    failed += 1
            await st.edit_text(f"✅ Broadcast finished!\n✔️ Sent: {sent} | ❌ Failed: {failed}")

    app.add_handler(CommandHandler("start", c_start))
    app.add_handler(CommandHandler(["developer", "about_developer"], c_developer))
    app.add_handler(CommandHandler("admin", c_admin_cmd))
    app.add_handler(CommandHandler("cancel", c_cancel))
    app.add_handler(CallbackQueryHandler(c_callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, c_messages))

    await app.initialize()
    await setup_clone_menu_btn(app.bot)
    await app.start()
    await _start_clone_transport(app, bot_id)
    running_clones[bot_id] = app

async def stop_clone_bot(bot_id: int):
    vip_bots.stop_bg_tasks(bot_id)
    ultra_bots.stop_bot_tasks(bot_id)
    app = running_clones.pop(bot_id, None)
    if app:
        try:
            if getattr(app, "updater", None) and app.updater.running: await app.updater.stop()
            await app.stop()
            await app.shutdown()
        except Exception:
            pass
    db_query("DELETE FROM clones WHERE bot_id=?", (bot_id,))
    db_query("DELETE FROM clone_users WHERE bot_id=?", (bot_id,))
    db_query("DELETE FROM clone_fsub WHERE bot_id=?", (bot_id,))
    db_query("DELETE FROM clone_fsub_cfg WHERE bot_id=?", (bot_id,))
    _nsync.save_db_async(DB_FILE)

async def run_global_broadcast(master_bot, status_msg, mode: str, text: str = None, photo_bytes: bytes = None):
    kb = build_clone_footer(colored=True, in_bot_dev=False)
    sent, failed = 0, 0
    targets = [(master_bot, [r[0] for r in db_query("SELECT user_id FROM master_users", fetch=True)])]
    for bid, c_app in list(running_clones.items()):
        c_users = [r[0] for r in db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bid,), fetch=True)]
        targets.append((c_app.bot, c_users))

    for bot_obj, uids in targets:
        cached_fid = None
        for tid in uids:
            try:
                if mode == "promo":
                    msg_txt = random.choice(PROMO_TEMPLATES).format(cloner=MASTER_USERNAME)
                    await bot_obj.send_message(chat_id=tid, text=msg_txt, parse_mode="HTML", reply_markup=kb)
                elif photo_bytes:
                    media = cached_fid if cached_fid else bytes(photo_bytes)
                    m = await bot_obj.send_photo(chat_id=tid, photo=media, caption=text or "", reply_markup=kb)
                    if not cached_fid and m.photo:
                        cached_fid = m.photo[-1].file_id
                else:
                    await bot_obj.send_message(chat_id=tid, text=text, reply_markup=kb)
                sent += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1

    await status_msg.edit_text(
        f"✅ <b>Global Broadcast Complete!</b>\n\n"
        f"🤖 Bots Used: <b>{len(targets)}</b>\n"
        f"✔️ Sent: <b>{sent}</b> | ❌ Failed: <b>{failed}</b>",
        parse_mode="HTML"
    )

# ================= MASTER BOT UI (100% ORIGINAL ENGLISH) =================
def home_text() -> str:
    return (
        f"⚡ <b>{BRAND_NAME}</b>\n\n"
        f"Launch your own Telegram bot in seconds — zero coding, full control, instant live hosting.\n\n"
        f"◈ <b>Instant Cloud Deployment</b>\n"
        f"◈ <b>3 Editions:</b> Standard • VIP • Ultra Pro\n"
        f"◈ <b>Built-in Broadcast & Admin Tools</b>\n\n"
        f"{hamii_fx.auto_font('Choose an option below:')}"
    )

def home_kb(uid: int) -> InlineKeyboardMarkup:
    support = get_setting("support_user", "")
    btns = [
        [cbtn("⚡  L A U N C H   N E W   B O T  ⚡", callback_data="m_newbot", style="success")],
        [cbtn(hamii_fx.auto_font('My Bots'), callback_data="m_mybots", style="primary"),
         cbtn(hamii_fx.auto_font('Bot Status'), callback_data="m_status", style="primary")],
         [cbtn(hamii_fx.auto_font('Contact & Socials'), callback_data="soc_view", style="primary")],
        [cbtn(hamii_fx.auto_font('Bot Manager'), callback_data="m_manage", style="primary"),
         cbtn(hamii_fx.auto_font('My Account'), callback_data="m_profile", style="primary")],
        [cbtn(hamii_fx.auto_font('Owner'), callback_data="m_contact", style="primary"),
         cbtn(hamii_fx.auto_font('How to Clone'), callback_data="m_help", style="success")]
    ]
    if support:
        btns.append([cbtn("🛟 Official Support", url=f"https://t.me/{support}", style="primary")])
    if is_master(uid):
        btns.append([cbtn(hamii_fx.auto_font('Master Admin Hub'), callback_data="m_panel", style="danger")])
    return InlineKeyboardMarkup(btns)

def tier_picker_view():
    txt = (
        f"<b>𝗗𝗘𝗣𝗟𝗢𝗬 𝗔 𝗡𝗘𝗪 𝗕𝗢𝗧</b>\n\n𝗦𝗘𝗟𝗘𝗖𝗧 𝗬𝗢𝗨𝗥 𝗘𝗗𝗜𝗧𝗜𝗢𝗡 (no Telegram Premium required):\n\n<b>𝗡𝗢𝗥𝗠𝗔𝗟</b> — Clean minimal interface &amp; basic admin tools.\n<b>𝗣𝗥𝗢</b> — Styled cards, colored buttons, custom banner &amp; profiles.\n<b>𝗣𝗥𝗢 𝗠𝗔𝗫</b> — Force-Join lock, Custom URL button &amp; pro bots.\n<b>𝗗𝗢𝗪𝗡𝗟𝗢𝗔𝗗𝗘𝗥</b> — YT, IG, FB, X, Pinterest &amp; Song Studio.\n\n𝗣𝗜𝗖𝗞 𝗬𝗢𝗨𝗥 𝗘𝗗𝗜𝗧𝗜𝗢𝗡 𝗕𝗘𝗟𝗢𝗪:"
    )
    kb = InlineKeyboardMarkup([
        [cbtn('𝗡𝗢𝗥𝗠𝗔𝗟', callback_data="tier_normal", style="primary"),
         cbtn('𝗣𝗥𝗢', callback_data="tier_premium", style="primary")],
        [cbtn('𝗣𝗥𝗢 𝗠𝗔𝗫', callback_data="tier_advance", style="success")],
        [cbtn('𝗗𝗢𝗪𝗡𝗟𝗢𝗔𝗗𝗘𝗥', callback_data="tier_social", style="success")],
        [cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]
    ])
    return txt, kb

def master_panel_kb():
    b_on = get_setting("boost_stats", "1") == "1"
    return InlineKeyboardMarkup([
        [cbtn("🖼 Manage Section Images", callback_data="m_images", style="primary")],
        [cbtn(f"📈 Live Boost (100K+): {'ON' if b_on else 'OFF'}", callback_data="tog_boost", style="success" if b_on else "danger")],
        [cbtn("👥 Manage Master Admins", callback_data="m_admins", style="danger")],
        [cbtn("👨‍💻 Set Developer", callback_data="set_dev", style="primary"),
         cbtn("🛟 Set Support", callback_data="set_sup", style="primary")],
         [cbtn("➕ Add New Bot (.py / Code)", callback_data="ltpl_add", style="success")],
         [cbtn("🧩 Custom Bot Templates", callback_data="ltpl_list", style="primary")],
         [cbtn("🗑 Remove / Manage Bots", callback_data="bma_panel", style="danger")],
         [cbtn("🌐 Manage Social & App Links", callback_data="soca_panel", style="primary")],
        [cbtn("✨ Promo Blast (All Bots)", callback_data="g_promo", style="success")],
        [cbtn("📢 Custom Global Broadcast", callback_data="g_custom", style="success")],
        [cbtn("🤖 Manage All Clones", callback_data="m_clones", style="danger")],
        [cbtn("◀️ Home", callback_data="m_home", style="primary")]
    ])

def images_panel_view():
    st = lambda k: "✅ Set" if get_setting(f"img_{k}_id", "") else "❌ None"
    txt = (
        f"🖼 <b>Section Images Manager</b>\n\n"
        f"Upload images/GIFs that appear at the top of each section:\n\n"
        f"• <b>Home Banner:</b> {st('home')}\n"
        f"• <b>New Bot Image:</b> {st('newbot')}\n"
        f"• <b>My Bots Image:</b> {st('mybots')}\n"
        f"• <b>Bot Status Image:</b> {st('status')}\n"
        f"• <b>All Clones Start Pic:</b> {'✅ Set' if get_default_clone_media()[0] else '❌ None'}\n\n"
        f"Select a section below to upload or remove its image:"
    )
    kb = InlineKeyboardMarkup([
        [cbtn("🏠 Home Image", callback_data="setimg_home", style="primary"),
         cbtn("⚡ New Bot Image", callback_data="setimg_newbot", style="primary")],
        [cbtn(hamii_fx.auto_font('My Bots'), callback_data="setimg_mybots", style="primary"),
         cbtn(hamii_fx.auto_font('Bot Status'), callback_data="setimg_status", style="primary")],
        [cbtn("👑 Main Bot Pic (All 4 Menus)", callback_data="setimg_all4", style="success")],
        [cbtn("🤖 All Clones Welcome Pic", callback_data="setimg_clonestart", style="success")],
        [cbtn(f"🔒 Lock Pic on All Clones: {'ON' if get_setting('force_clone_pic', '1') == '1' else 'OFF'}", callback_data="tog_forcepic", style="primary")],
        [cbtn("◀️ Back to Hub", callback_data="m_panel", style="danger")]
    ])
    return txt, kb

def admins_panel_view(current_uid: int):
    admins = get_master_admins()
    lines = [f"• <code>{aid}</code> {'(You)' if aid == current_uid else ''}" for aid in admins]
    txt = f"👥 <b>Master Admins ({len(admins)})</b>\n\n" + "\n".join(lines) + "\n\nTap any ID below to remove:"
    btns = [[cbtn("➕ Add Master Admin", callback_data="add_adm", style="success")]]
    for aid in admins:
        if aid == current_uid:
            btns.append([cbtn(f"👑 {aid} (You)", callback_data="noop", style="primary")])
        else:
            btns.append([cbtn(f"🗑 Remove {aid}", callback_data=f"rem_adm_{aid}", style="danger")])
    btns.append([cbtn("◀️ Back to Hub", callback_data="m_panel", style="primary")])
    return txt, InlineKeyboardMarkup(btns)

async def m_lab(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_master(update.effective_user.id):
        return
    vip_list = ", ".join(f"<code>{k}</code>" for k in getattr(vip_bots, "VIP_TEMPLATES", {}))
    ult_list = ", ".join(f"<code>{k}</code>" for k in getattr(ultra_bots, "ULTRA_TEMPLATES", {}))
    txt = (
        "🧪 <b>Bot Sandbox Lab (No Token Needed)</b>\n\n"
        f"• <b>VIP Templates:</b> {vip_list or 'N/A'}\n"
        f"• <b>Ultra Templates:</b> {ult_list or 'N/A'}\n"
        "• <b>CLI Full Audit:</b> run <code>python3 bot_lab.py</code> in Termux.\n"
        "• <b>Tip:</b> Reuse 1 spare test bot token and re-clone templates instead of creating 10 bots."
    )
    await update.message.reply_text(txt, parse_mode="HTML")

async def play_forge_anim(msg):
    frames = [
        (1,   "▱▱▱▱▱▱▱▱▱▱▱▱", "Connecting to Telegram Core..."),
        (16,  "▰▰▱▱▱▱▱▱▱▱▱▱", "Verifying Bot Token & Security..."),
        (33,  "▰▰▰▰▱▱▱▱▱▱▱▱", "Compiling HAMII FORGE Engine..."),
        (51,  "▰▰▰▰▰▰▱▱▱▱▱▱", "Injecting Modules & Database..."),
        (68,  "▰▰▰▰▰▰▰▰▱▱▱▱", "Attaching Force-Join Shield..."),
        (84,  "▰▰▰▰▰▰▰▰▰▰▱▱", "Booting Live Polling Server..."),
        (96,  "▰▰▰▰▰▰▰▰▰▰▰▱", "Finalizing UI & Commands..."),
        (92, "▰▰▰▰▰▰▰▰▰▰▰▱", "FORGE COMPLETE — LAUNCHING..."),
    ]
    for pct, bar, stage in frames:
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            " <b>◈ ʜᴀᴍɪɪ ғᴏʀɢᴇ  •  ᴅᴇᴘʟᴏʏ</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸<b>Progress:</b> <code>[{bar}  {pct}%</code>\n"
            f"▸<b>sᴛᴀɢᴇ:</b> {stage}"
        )
        try:
            await msg.edit_text(txt, parse_mode="HTML")
        except Exception:
            pass
        await asyncio.sleep(0.25)

async def m_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user: return
    uid = update.effective_user.id
    master_states.pop(uid, None)
    db_query("INSERT OR IGNORE INTO master_users (user_id) VALUES (?)", (uid,))
    mtype, mid = get_section_media("home")
    await send_media_reply(update.message, home_text(), home_kb(uid), mtype, mid)

async def m_setpics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_master(update.effective_user.id):
        return
    txt, kb = images_panel_view()
    await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

async def m_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user: return
    uid = update.effective_user.id
    master_states.pop(uid, None)
    await update.message.reply_text("Action cancelled.", reply_markup=home_kb(uid))

async def m_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    await q.answer()

    if q.data == "noop":
        return

    if q.data == "m_home":
        master_states.pop(uid, None)
        mtype, mid = get_section_media("home")
        return await render_screen(q, home_text(), home_kb(uid), mtype, mid)

    if q.data in ("m_newbot", "new_bot"):
        txt, kb = tier_picker_view()
        mtype, mid = get_section_media("newbot")
        return await render_screen(q, txt, kb, mtype, mid)

    if q.data == "tier_normal" or q.data.startswith("std_pg_"):
        pg = int(q.data.split("_")[2]) if q.data.startswith("std_pg_") else 1
        pages = std_bots.STD_PAGES
        pg = max(1, min(pg, len(pages)))
        keys = pages[pg - 1]
        btns = []
        for i in range(0, len(keys), 2):
            row = [cbtn(std_bots.STD_TEMPLATES[k][0], callback_data=f"tpl_info_{k}", style="primary") for k in keys[i:i+2]]
            btns.append(row)
        nav = []
        if pg > 1:
            nav.append(cbtn("⬅️ Prev", callback_data=f"std_pg_{pg-1}", style="success"))
        if len(pages) > 1:
            nav.append(cbtn(f"📄 Page {pg}/{len(pages)}", callback_data="noop", style="primary"))
        if pg < len(pages):
            nav.append(cbtn("Next ➡️", callback_data=f"std_pg_{pg+1}", style="success"))
        btns.append(nav)
        btns.append([cbtn("◀️ Back", callback_data="m_newbot", style="danger")])
        mtype, mid = get_section_media("newbot")
        lines = "\n".join(f"• <b>{std_bots.STD_TEMPLATES[k][0]}</b> — {std_bots.STD_TEMPLATES[k][1]}" for k in keys)
        hdr = f"🔹 <b>Standard Bots</b>" + (f" • Page {pg}/{len(pages)}" if len(pages) > 1 else "")
        txt = f"{hdr}\n━━━━━━━━━━━━━━━━━━━━━━━━\n{lines}\n━━━━━━━━━━━━━━━━━━━━━━━━\n👇 Tap any bot to preview & clone:"
        return await render_screen(q, txt, InlineKeyboardMarkup(btns), mtype, mid)

    if q.data.startswith("tpl_info_"):
        tpl = q.data[9:]
        lbl, desc = std_bots.STD_TEMPLATES.get(tpl, ("Standard Bot", ""))
        prev = std_bots.STD_PREVIEWS.get(tpl, desc)
        pg = 1 if tpl in std_bots.STD_PAGES[0] else 2
        kb = InlineKeyboardMarkup([
            [cbtn("🚀 Clone This Bot", callback_data=f"tpl_go_{tpl}", style="success")],
            [cbtn("◀️ Back to Bots", callback_data=f"std_pg_{pg}", style="danger")]
        ])
        mtype, mid = get_section_media("newbot")
        txt = f"🤖 <b>{lbl}</b> (Standard Edition)\n\n{prev}\n\nReady to deploy this bot?"
        return await render_screen(q, txt, kb, mtype, mid)

    if q.data.startswith("tpl_go_"):
        tpl = q.data[7:]
        master_pending_tier[uid] = ("normal", tpl)
        master_states[uid] = "wait_token"
        lbl = std_bots.STD_TEMPLATES.get(tpl, ("Standard Bot", ""))[0]
        kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data=f"tpl_info_{tpl}", style="danger")]])
        mtype, mid = get_section_media("newbot")
        return await render_screen(
            q,
            f"🤖 <b>Deploying:</b> {lbl}\n\n"
            f"1️⃣ Open @BotFather and run <code>/newbot</code>.\n"
            f"2️⃣ Copy the <b>API Token</b> and paste it here.\n"
            f"3️⃣ Once live, open your bot and send <code>/admin</code> → tap <b>📖 How to Use</b> for setup steps.\n\n"
            f"⏳ Waiting for your bot token...",
            kb, mtype, mid
        )

    if q.data == "tier_premium" or q.data.startswith("vip_pg_"):
        pg = int(q.data.split("_")[2]) if q.data.startswith("vip_pg_") else 1
        pages = vip_bots.VIP_PAGES
        pg = max(1, min(pg, len(pages)))
        keys = pages[pg - 1]
        btns = []
        for i in range(0, len(keys), 2):
            btns.append([cbtn(vip_bots.VIP_TEMPLATES[k][0], callback_data=f"vtpl_info_{k}", style="primary") for k in keys[i:i+2]])
        nav = []
        if pg > 1:
            nav.append(cbtn("⬅️ Prev", callback_data=f"vip_pg_{pg-1}", style="success"))
        if len(pages) > 1:
            nav.append(cbtn(f"💎 Page {pg}/{len(pages)}", callback_data="noop", style="primary"))
        if pg < len(pages):
            nav.append(cbtn("Next ➡️", callback_data=f"vip_pg_{pg+1}", style="success"))
        btns.append(nav)
        btns.append([cbtn("◀️ Back", callback_data="m_newbot", style="danger")])
        mtype, mid = get_section_media("newbot")
        lines = "\n".join(f"• <b>{vip_bots.VIP_TEMPLATES[k][0]}</b> — {vip_bots.VIP_TEMPLATES[k][1]}" for k in keys)
        hdr = f"💎 <b>VIP Edition Bots</b>" + (f" • Page {pg}/{len(pages)}" if len(pages) > 1 else "")
        txt = f"{hdr}\n━━━━━━━━━━━━━━━━━━━━━━━━\n{lines}\n━━━━━━━━━━━━━━━━━━━━━━━━\n👇 Tap any bot to preview & clone:"
        return await render_screen(q, txt, InlineKeyboardMarkup(btns), mtype, mid)

    if q.data.startswith("vtpl_info_"):
        tpl = q.data[10:]
        lbl, desc = vip_bots.VIP_TEMPLATES.get(tpl, ("VIP Bot", ""))
        prev = vip_bots.VIP_PREVIEWS.get(tpl, desc)
        pg = 1 if tpl in vip_bots.VIP_PAGES[0] else 2
        kb = InlineKeyboardMarkup([
            [cbtn("🚀 Clone This VIP Bot", callback_data=f"vtpl_go_{tpl}", style="success")],
            [cbtn("◀️ Back to VIP Bots", callback_data=f"vip_pg_{pg}", style="danger")]
        ])
        mtype, mid = get_section_media("newbot")
        txt = f"💎 <b>{lbl}</b> (VIP Edition)\n\n{prev}\n\nReady to deploy this VIP bot?"
        return await render_screen(q, txt, kb, mtype, mid)

    if q.data.startswith("vtpl_go_"):
        tpl = q.data[8:]
        master_pending_tier[uid] = ("premium", tpl)
        master_states[uid] = "wait_token"
        lbl = vip_bots.VIP_TEMPLATES.get(tpl, ("VIP Bot", ""))[0]
        kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data=f"vtpl_info_{tpl}", style="danger")]])
        mtype, mid = get_section_media("newbot")
        return await render_screen(
            q,
            f"💎 <b>Deploying VIP:</b> {lbl}\n\n"
            f"1️⃣ Open @BotFather and run <code>/newbot</code>.\n"
            f"2️⃣ Paste the <b>API Token</b> here (auto-deleted immediately for security).\n"
            f"3️⃣ Open your bot and send <code>/admin</code> → tap <b>📖 How to Use</b>.\n\n"
            f"⏳ Waiting for your bot token...",
            kb, mtype, mid
        )

    if q.data == "guide_clone":
        gtxt = "┏━━━━━━━━━━━━━━━━━━━━━━┓\n  <b>𝗛𝗢𝗪 𝗧𝗢 𝗖𝗟𝗢𝗡𝗘 𝗔 𝗕𝗢𝗧</b>\n┗━━━━━━━━━━━━━━━━━━━━━━┛\n\n<blockquote><b>𝟬𝟭</b> Open <b>@BotFather</b>\n<b>𝟬𝟮</b> Send <code>/newbot</code> &amp; set name/username\n<b>𝟬𝟯</b> Copy your <b>API Token</b>\n<b>𝟬𝟰</b> Pick any bot here &amp; paste token\n<b>𝟬𝟱</b> Your bot goes <b>LIVE</b> in ~2 sec</blockquote>\n\n<i>Never share your Bot Token with anyone.</i>"
        gkb = InlineKeyboardMarkup([
            [cbtn("𝗗𝗢𝗪𝗡𝗟𝗢𝗔𝗗𝗘𝗥 𝗕𝗢𝗧𝗦", callback_data="tier_social", style="success")],
            [cbtn("𝗕𝗔𝗖𝗞", callback_data="new_bot", style="danger")],
        ])
        _os = __import__("os")
        if _os.path.exists("guide_video.mp4"):
            try:
                _vid = open("guide_video_id.txt").read().strip() if _os.path.exists("guide_video_id.txt") else ""
                if _vid:
                    await q.message.reply_video(video=_vid, caption=gtxt, parse_mode="HTML", reply_markup=gkb, supports_streaming=True)
                else:
                    with open("guide_video.mp4", "rb") as _vf:
                        _sm = await q.message.reply_video(video=_vf, caption=gtxt, parse_mode="HTML", reply_markup=gkb, supports_streaming=True)
                    if _sm.video: open("guide_video_id.txt", "w").write(_sm.video.file_id)
                try: await q.message.delete()
                except Exception: pass
                return
            except Exception: pass
        return await render_screen(q, gtxt, gkb, "newbot")

    if q.data == "tier_social":
        txt = "┏━━━━━━━━━━━━━━━━━━━━━━┓\n  <b>𝗗𝗢𝗪𝗡𝗟𝗢𝗔𝗗𝗘𝗥 𝗦𝗨𝗜𝗧𝗘</b>\n┗━━━━━━━━━━━━━━━━━━━━━━┛\n\n<blockquote><b>𝗢𝗠𝗡𝗜 𝗠𝗘𝗗𝗜𝗔 𝗫</b>\nIG, YT, FB, X, Pinterest + Songs\n\n<b>𝗦𝗢𝗡𝗚 𝗦𝗧𝗨𝗗𝗜𝗢</b>\nSearch songs, poster, MP3 &amp; video\n\n<b>𝗧𝗨𝗕𝗘 𝗛𝗗 𝗣𝗥𝗢</b>\nYouTube Shorts, 360p/720p/1080p &amp; MP3\n\n<b>𝗥𝗘𝗘𝗟𝗦 𝗩𝗔𝗨𝗟𝗧</b>\nInstagram Reels &amp; share links\n\n<b>𝗣𝗜𝗡 𝗩𝗔𝗨𝗟𝗧</b>\nPinterest HD photos &amp; videos\n\n<b>𝗙𝗕 & 𝗫 𝗩𝗔𝗨𝗟𝗧</b>\nFacebook Reels &amp; X videos</blockquote>\n\n<i>𝗧𝗔𝗣 𝗔𝗡𝗬 𝗕𝗢𝗧 𝗧𝗢 𝗖𝗟𝗢𝗡𝗘 𝗜𝗡 𝟭 𝗖𝗟𝗜𝗖𝗞</i>"
        btns = [
            [cbtn("𝗢𝗠𝗡𝗜 𝗠𝗘𝗗𝗜𝗔 𝗫", callback_data="utpl_go_allinone", style="success")],
            [cbtn("𝗦𝗢𝗡𝗚 𝗦𝗧𝗨𝗗𝗜𝗢", callback_data="utpl_go_musicpro", style="primary"), cbtn("𝗧𝗨𝗕𝗘 𝗛𝗗 𝗣𝗥𝗢", callback_data="utpl_go_ytpro", style="primary")],
            [cbtn("𝗥𝗘𝗘𝗟𝗦 𝗩𝗔𝗨𝗟𝗧", callback_data="utpl_go_instadl", style="primary"), cbtn("𝗣𝗜𝗡 𝗩𝗔𝗨𝗟𝗧", callback_data="utpl_go_pinhd", style="primary")],
            [cbtn("𝗙𝗕 & 𝗫 𝗩𝗔𝗨𝗟𝗧", callback_data="utpl_go_fbxpro", style="primary")],
            *[[cbtn(nm, callback_data=f"utpl_go_{sl}", style="success")] for sl, nm, _ in _ltpl.get_social_customs()],
            [cbtn(hamii_fx.auto_font('How to Clone'), callback_data="guide_clone", style="success")],
            [cbtn("𝗕𝗔𝗖𝗞", callback_data="new_bot", style="danger")],
        ]
        return await render_screen(q, txt, InlineKeyboardMarkup(btns), "newbot")

    if q.data == "tier_advance" or q.data.startswith("ult_pg_"):
        pg = int(q.data.split("_")[2]) if q.data.startswith("ult_pg_") else 1
        pages = ultra_bots.ULTRA_PAGES
        pg = max(1, min(pg, len(pages)))
        keys = pages[pg - 1]
        btns = []
        for i in range(0, len(keys), 2):
            btns.append([cbtn(ultra_bots.ULTRA_TEMPLATES[k][0], callback_data=f"utpl_info_{k}", style="success") for k in keys[i:i+2]])
        if len(pages) > 1:
            nav = []
            if pg > 1:
                nav.append(cbtn("⬅️ Prev", callback_data=f"ult_pg_{pg-1}", style="success"))
            if len(pages) > 1:
                nav.append(cbtn(f"🚀 Page {pg}/{len(pages)}", callback_data="noop", style="primary"))
            if pg < len(pages):
                nav.append(cbtn("Next ➡️", callback_data=f"ult_pg_{pg+1}", style="success"))
            btns.append(nav)
        btns.append([cbtn("◀️ Back", callback_data="m_newbot", style="danger")])
        mtype, mid = get_section_media("newbot")
        lines = "\n".join(f"• <b>{ultra_bots.ULTRA_TEMPLATES[k][0]}</b> — {ultra_bots.ULTRA_TEMPLATES[k][1]}" for k in keys)
        txt = f"🚀 <b>Ultra Pro Edition Bots</b>\n\n{lines}\n\n👇 Tap any bot to preview & clone:"
        return await render_screen(q, txt, InlineKeyboardMarkup(btns), mtype, mid)

    if q.data.startswith("utpl_info_"):
        tpl = q.data[10:]
        lbl, desc = ultra_bots.ULTRA_TEMPLATES.get(tpl, ("Ultra Pro Bot", ""))
        prev = ultra_bots.ULTRA_PREVIEWS.get(tpl, desc)
        kb = InlineKeyboardMarkup([
            [cbtn("🚀 Clone This Ultra Pro Bot", callback_data=f"utpl_go_{tpl}", style="success")],
            [cbtn('𝗣𝗥𝗢 𝗠𝗔𝗫', callback_data="tier_advance", style="success")]
        ])
        mtype, mid = get_section_media("newbot")
        return await render_screen(q, f"🚀 <b>{lbl}</b> (Ultra Pro Edition)\n\n{prev}\n\nReady to deploy?", kb, mtype, mid)

    if ((q.data.startswith("utpl_go_")) or (q.data.startswith("rep_t_") and q.data.split("_")[-1] in ultra_bots.ULTRA_TEMPLATES)):
        tpl = q.data[8:] if q.data.startswith("utpl_go_") else q.data.split("_")[-1]
        master_pending_tier[uid] = ("advance", tpl)
        master_states[uid] = "wait_token"
        lbl = ultra_bots.ULTRA_TEMPLATES.get(tpl, ("Ultra Pro Bot", ""))[0]
        kb = InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data=f"utpl_info_{tpl}", style="danger")]])
        mtype, mid = get_section_media("newbot")
        return await render_screen(
            q,
            f"🚀 <b>Deploying Ultra Pro:</b> {lbl}\n\n"
            f"1️⃣ Open @BotFather and run <code>/newbot</code>.\n"
            f"2️⃣ Paste the <b>API Token</b> here (auto-deleted immediately).\n"
            f"3️⃣ Open your new bot, send /start & tap /admin to configure it!"
            f"⏳ Waiting for your bot token...",
            kb, mtype, mid
        )

    if q.data == "m_mybots":
        rows = db_query("SELECT bot_id, username, bot_type FROM clones WHERE owner_id=?", (uid,), fetch=True)
        mtype, mid = get_section_media("mybots")
        if not rows:
            kb = InlineKeyboardMarkup([
                [cbtn("⚡ Launch First Bot", callback_data="m_newbot", style="success")],
                [cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]
            ])
            return await render_screen(q, "📦 <b>My Bots</b>\n\nYou haven't deployed any bots yet.", kb, mtype, mid)
        btns = [[cbtn(f"🤖 @{u} • {TIER_LABELS.get(bt, 'Standard')}", url=f"https://t.me/{u}", style="success")] for b, u, bt in rows]
        btns.append([cbtn("🛠 Switch Edition / Manage", callback_data="m_manage", style="primary")])
        btns.append([cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")])
        return await render_screen(q, f"📦 <b>Your Active Bots ({len(rows)})</b>\n\nTap any bot to open it:", InlineKeyboardMarkup(btns), mtype, mid)

    if q.data == "m_status":
        st = get_live_analytics()
        mtype, mid = get_section_media("status")
        kb = InlineKeyboardMarkup([
            [cbtn("🔄 Refresh Live", callback_data="m_status", style="success"),
             cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]
        ])
        txt = (
            f"📡 <b>Live Network Analytics</b>\n\n"
            f"🟢 <b>Engine:</b> Online ({fmt_uptime()})\n"
            f"⚡ <b>Active Now:</b> <b>{st['online']:,}</b> users\n\n"
            f"🤖 <b>Total Cloned Bots:</b> <b>{st['tot_c']:,}</b>\n"
            f"   ├ Standard: <b>{st['n_c']:,}</b>\n"
            f"   ├ VIP Edition: <b>{st['p_c']:,}</b>\n"
            f"   └ Ultra Pro: <b>{st['a_c']:,}</b>\n\n"
            f"👤 <b>Platform Users:</b> <b>{st['m_u']:,}</b>\n"
            f"🌐 <b>Total Bot Users:</b> <b>{st['c_u']:,}</b>\n"
            f"📈 <b>Today's Growth:</b> +{st['today_c']:,} bots | +{st['today_u']:,} users"
        )
        return await render_screen(q, txt, kb, mtype, mid)

    if q.data == "m_manage":
        rows = db_query("SELECT bot_id, username, bot_type FROM clones WHERE owner_id=?", (uid,), fetch=True)
        if not rows:
            kb = InlineKeyboardMarkup([[cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]])
            return await render_screen(q, "🛠 <b>Bot Manager</b>\n\nDeploy a bot first to manage it here.", kb)
        btns = [[cbtn(f"⚙️ @{u} [{TIER_LABELS.get(bt)}]", callback_data=f"cfg_{b}", style="primary")] for b, u, bt in rows]
        btns.append([cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")])
        return await render_screen(q, "🛠 <b>Bot Manager</b>\n\nSelect a bot to switch its edition or stop it:", InlineKeyboardMarkup(btns))

    if q.data.startswith("cfg_") and len(q.data.split("_")) > 1 and q.data.split("_")[1].isdigit():
        bid = int(q.data.split("_")[1])
        row = db_query("SELECT owner_id, username, bot_type FROM clones WHERE bot_id=?", (bid,), one=True)
        if not row or (row[0] != uid and not is_master(uid)):
            return
        _, uname, bt = row
        kb = InlineKeyboardMarkup([
            [cbtn("🔹 Standard", callback_data=f"sw_normal_{bid}", style="primary"),
             cbtn("💎 VIP Edition", callback_data=f"sw_premium_{bid}", style="primary")],
            [cbtn("🚀 Upgrade to Ultra Pro", callback_data=f"sw_advance_{bid}", style="success")],
            [cbtn("🗑 Stop & Delete Bot", callback_data=f"del_{bid}", style="danger")],
            [cbtn("◀️ Back", callback_data="m_manage", style="primary")]
        ])
        return await render_screen(q, f"⚙️ <b>Managing @{uname}</b>\n\nCurrent Edition: <b>{TIER_LABELS.get(bt)}</b>\nSwitch editions live below:", kb)

    if q.data.startswith("sw_"):
        _, new_tier, bid_s = q.data.split("_")
        bid = int(bid_s)
        row = db_query("SELECT owner_id, username FROM clones WHERE bot_id=?", (bid,), one=True)
        if row and (row[0] == uid or is_master(uid)):
            db_query("UPDATE clones SET bot_type=? WHERE bot_id=?", (new_tier, bid))
            kb = InlineKeyboardMarkup([
                [cbtn(f"🚀 Open @{row[1]}", url=f"https://t.me/{row[1]}", style="success")],
                [cbtn("◀️ Back", callback_data=f"cfg_{bid}", style="primary")]
            ])
            return await render_screen(q, f"✅ <b>@{row[1]} switched to {TIER_LABELS[new_tier]}!</b>\nSend /start in your bot to see the new look.", kb)

    if q.data.startswith("del_") and len(q.data.split("_")) > 1 and q.data.split("_")[1].isdigit():
        bid = int(q.data.split("_")[1])
        row = db_query("SELECT owner_id, username FROM clones WHERE bot_id=?", (bid,), one=True)
        if row and (row[0] == uid or is_master(uid)):
            await stop_clone_bot(bid)
            mtype, mid = get_section_media("home")
            return await render_screen(q, f"🗑 <b>@{row[1]} has been stopped and deleted.</b>", home_kb(uid), mtype, mid)

    if q.data == "m_profile":
        fname = html.escape(q.from_user.first_name or "User")
        my_clones = db_query("SELECT bot_id FROM clones WHERE owner_id=?", (uid,), fetch=True)
        my_u = sum(db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (b,), one=True)[0] for (b,) in my_clones)
        st = get_live_analytics()
        role = "Master Admin" if is_master(uid) else "Bot Creator"
        kb = InlineKeyboardMarkup([
            [cbtn("📡 Live Analytics", callback_data="m_status", style="primary"),
             cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]
        ])
        if is_master(uid) and st["boosted"]:
            disp_bots = f"{st['tot_c']:,}+"
            disp_users = f"{st['c_u']:,}+"
        else:
            disp_bots = f"{len(my_clones):,}"
            disp_users = f"{my_u:,}"
        txt = (
            f"🪪 <b>My Account</b>\n\n"
            f"• <b>Name:</b> {fname}\n"
            f"• <b>User ID:</b> <code>{uid}</code>\n"
            f"• <b>Role:</b> {role}\n"
            f"• <b>Active Bots:</b> <b>{disp_bots}</b>\n"
            f"• <b>Total Users Across Bots:</b> <b>{disp_users}</b>\n"
            f"• <b>Network Online:</b> 🟢 {st['online']:,}"
        )
        return await render_screen(q, txt, kb)

    if q.data == "m_contact":
        master_states[uid] = "contact_owner"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_home", style="danger")]])
        return await render_screen(
            q,
            "💬 <b>Message the Owner</b>\n\n"
            "Write your message here (text or photo).\n"
            "The Owner will receive it immediately and reply to you right here in this bot.",
            kb
        )

    if q.data == "m_help":
        kb = InlineKeyboardMarkup([[cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]])
        txt = (
            f"📘 <b>Quick Guide</b>\n\n"
            f"1. Tap <b>Launch New Bot</b> and pick Standard, VIP Edition, or Ultra Pro.\n"
            f"2. Create a bot on @BotFather with <code>/newbot</code> and paste the token here.\n"
            f"3. Your bot goes live instantly — send <code>/admin</code> inside your bot for its Admin Panel.\n"
            f"4. Use <b>Bot Manager</b> anytime to switch editions or stop a bot.\n"
            f"5. Need help? Tap <b>Contact Owner</b> to message the developer directly here."
        )
        return await render_screen(q, txt, kb)

    # ===== MASTER ADMIN ONLY =====
    if not is_master(uid):
        return

    if q.data in ("m_panel", "tog_boost"):
        if q.data == "tog_boost":
            cur = get_setting("boost_stats", "1")
            set_setting("boost_stats", "0" if cur == "1" else "1")
        master_states.pop(uid, None)
        c_cnt = db_query("SELECT COUNT(*) FROM clones", one=True)[0]
        m_usr = db_query("SELECT COUNT(*) FROM master_users", one=True)[0]
        c_usr = db_query("SELECT COUNT(*) FROM clone_users", one=True)[0]
        st = get_live_analytics()
        dev = get_setting("main_dev", MASTER_USERNAME)
        sup = get_setting("support_user", "") or "Not Set"
        txt = (
            f"👑 <b>Master Admin Hub</b>\n\n"
            f"📊 <b>Real DB:</b> {c_cnt} Clones | {m_usr} Master | {c_usr} Clone Users\n"
            f"📈 <b>Public Live:</b> {st['tot_c']:,} Clones | {st['c_u']:,} Users\n"
            f"👥 <b>Master Admins:</b> {len(get_master_admins())}\n\n"
            f"👨‍💻 Developer: <b>@{dev}</b>\n"
            f"🛟 Support: <b>{sup if sup == 'Not Set' else '@' + sup}</b>"
        )
        return await render_screen(q, txt, master_panel_kb())

    if q.data == "m_images":
        master_states.pop(uid, None)
        txt, kb = images_panel_view()
        return await render_screen(q, txt, kb)

    if q.data == "tog_forcepic":
        cur = get_setting("force_clone_pic", "1")
        set_setting("force_clone_pic", "0" if cur == "1" else "1")
        txt, kb = images_panel_view()
        return await render_screen(q, txt, kb)

    if q.data.startswith("setimg_"):
        sec = q.data.split("_")[1]
        master_states[uid] = f"img_{sec}"
        labels = {"home": "Home", "newbot": "New Bot", "mybots": "My Bots", "status": "Bot Status", "all3": "New Bot + My Bots + Bot Status", "all4": "Main Bot (Home + New Bot + My Bots + Bot Status)", "clonestart": "All Cloned Bots Welcome Pic"}
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_images", style="danger")]])
        return await render_screen(
            q,
            f"🖼 <b>Upload Image for: {labels.get(sec, sec)}</b>\n\n"
            f"Send a <b>Photo, GIF, or Video</b> now.\n"
            f"Send <code>off</code> to remove the current image.",
            kb
        )

    if q.data.startswith("rep_t_") and q.data.split("_")[-1] not in ultra_bots.ULTRA_TEMPLATES:
        tid = q.data.split("_")[2]
        row = db_query("SELECT source_bot_user, user_id, user_name FROM tickets WHERE ticket_id=?", (int(tid),), one=True)
        if not row:
            return await q.message.reply_text("❌ Ticket not found.")
        master_states[uid] = f"reply_t_{tid}"
        return await q.message.reply_text(
            f"💬 <b>Replying to {html.escape(row[2])}</b> (<code>{row[1]}</code> via @{row[0]})\n\n"
            f"Send your reply (text or photo) now, or /cancel to abort.",
            parse_mode="HTML"
        )

    if q.data == "m_admins":
        txt, kb = admins_panel_view(uid)
        return await render_screen(q, txt, kb)

    if q.data == "add_adm":
        master_states[uid] = "add_adm"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_admins", style="danger")]])
        return await render_screen(q, "➕ <b>Add Master Admin</b>\n\nSend one or more numeric Telegram IDs (separated by spaces):", kb)

    if q.data.startswith("rem_adm_") and len(q.data.split("_")) > 2 and q.data.split("_")[2].isdigit():
        tid = int(q.data.split("_")[2])
        if tid != uid:
            db_query("DELETE FROM master_admins WHERE user_id=?", (tid,))
        txt, kb = admins_panel_view(uid)
        return await render_screen(q, f"🗑 Removed <code>{tid}</code>.\n\n{txt}", kb)

    if q.data == "set_gapi":
        master_states[uid] = "set_gapi_id"
        cur = get_setting("global_api_id", "") or "Not Set"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_panel", style="danger")]])
        return await render_screen(
            q,
            f"🔑 <b>Global Telegram API Setup</b> (Current: <code>{cur}</code>)\n\n"
            f"Set your free <b>API_ID</b> & <b>API_HASH</b> from <code>my.telegram.org</code> once here — after this, ALL cloned Auto DM bots log in directly with Number → OTP → 2FA!\n\n"
            f"<b>Step 1/2:</b> Send your numeric <code>API_ID</code>:",
            kb
        )

    if q.data == "set_dev":
        master_states[uid] = "set_dev"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_panel", style="danger")]])
        return await render_screen(q, "👨‍💻 <b>Set Main Developer Username</b>\n\nSend the username (auto-syncs across all clones):", kb)

    if q.data == "set_sup":
        master_states[uid] = "set_sup"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_panel", style="danger")]])
        return await render_screen(q, "🛟 <b>Set Support Username</b>\n\nSend the username (or send <code>off</code> to remove):", kb)

    if q.data == "g_promo":
        st = await q.message.reply_text("✨ Sending rotating English promo messages to all bots...")
        return asyncio.create_task(run_global_broadcast(context.bot, st, mode="promo"))

    if q.data == "g_custom":
        master_states[uid] = "g_custom"
        kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="m_panel", style="danger")]])
        return await render_screen(q, "📢 <b>Custom Global Broadcast</b>\n\nSend your text or photo message (colored action buttons will attach automatically):", kb)

    if q.data == "m_clones":
        rows = db_query("SELECT bot_id, username, owner_id, bot_type FROM clones", fetch=True)
        btns = [[cbtn(f"🛑 @{u} [{bt[:3].upper()}] ({o})", callback_data=f"del_{b}", style="danger")] for b, u, o, bt in rows[:20]]
        btns.append([cbtn("◀️ Back to Hub", callback_data="m_panel", style="primary")])
        return await render_screen(q, f"🤖 <b>All Hosted Bots ({len(rows)})</b>", InlineKeyboardMarkup(btns))

async def m_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user: return
    uid = update.effective_user.id
    state = master_states.get(uid)
    if not state:
        return

    # 1) Any user messaging the Owner directly in Master Bot
    if state == "contact_owner":
        master_states.pop(uid, None)
        photo_bytes = None
        txt = update.message.caption if update.message.photo else (update.message.text or "")
        if update.message.photo:
            f = await update.message.photo[-1].get_file()
            photo_bytes = bytes(await f.download_as_bytearray())
        elif not txt:
            return await update.message.reply_text("❌ Please send a text message or photo.")
        await forward_to_owners(0, MASTER_USERNAME, update.effective_user, txt, photo_bytes)
        kb = InlineKeyboardMarkup([[cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]])
        return await update.message.reply_text(
            "✅ <b>Message Delivered!</b>\n\nThe Owner has received your message and will reply to you right here soon.",
            parse_mode="HTML", reply_markup=kb
        )

    # 2) Token Deployment (auto-deletes token message for privacy)
    if state == "wait_token" and update.message.text:
        token = update.message.text.strip()
        try:
            await update.message.delete()
        except Exception:
            pass
        if ":" not in token:
            return await update.message.reply_text("❌ Invalid format (your message was deleted for security). Please paste the full API token from @BotFather.")
        _pt = master_pending_tier.get(uid, ("normal", "basic"))
        tier, tpl = _pt if isinstance(_pt, tuple) else (_pt, "basic")
        wait = await update.message.reply_text("⏳ Verifying token and launching your bot...")
        await play_forge_anim(wait)
        try:
            async with Bot(token) as tb:
                me = await tb.get_me()
            if me.id == int(MASTER_TOKEN.split(":")[0]):
                master_states.pop(uid, None)
                return await wait.edit_text("❌ You cannot clone the Master Bot token. Please create a new bot on @BotFather.")
            if db_query("SELECT 1 FROM clones WHERE bot_id=?", (me.id,), one=True):
                old_app = running_clones.pop(me.id, None)
                vip_bots.stop_bg_tasks(me.id)
                if old_app:
                    try:
                        await old_app.updater.stop()
                        await old_app.stop()
                        await old_app.shutdown()
                    except Exception:
                        pass
                db_query(
                    "UPDATE clones SET token=?, username=?, owner_id=?, bot_type=?, template=? WHERE bot_id=?",
                    (token, me.username, uid, tier, tpl, me.id)
                )
            else:
                db_query(
                    "INSERT INTO clones (bot_id, token, username, owner_id, welcome_text, bot_type, template) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (me.id, token, me.username, uid, f"Welcome to @{me.username}!", tier, tpl)
                )
            try:
                await start_clone_bot(token, me.id, uid)
                _nsync.save_db_async(DB_FILE)
            except Exception as start_err:
                db_query("DELETE FROM clones WHERE bot_id=?", (me.id,))
                master_states.pop(uid, None)
                return await wait.edit_text(f"❌ Bot startup error: {start_err}")
            master_states.pop(uid, None)
            kb = InlineKeyboardMarkup([
                [cbtn(f"🚀 Open @{me.username}", url=f"https://t.me/{me.username}", style="success")],
                [cbtn('𝗕𝗔𝗖𝗞', callback_data="m_home", style="danger")]
            ])
            await wait.edit_text(
                f"✅ <b>Bot Deployed Successfully!</b>\n\n"
                f"🤖 <b>Bot:</b> @{me.username}\n"
                f"🎭 <b>Edition:</b> {TIER_LABELS[tier]}\n"
                f"⚙️ Send <code>/admin</code> inside your bot to open its Owner Panel.\n"
                f"🔒 <i>Your token message was auto-deleted for security.</i>",
                parse_mode="HTML", reply_markup=kb
            )
        except (InvalidToken, TelegramError):
            await wait.edit_text("❌ Invalid bot token. Please double-check and try again.")
        return

    # ===== MASTER ADMIN INPUTS =====
    if not is_master(uid):
        return

    # 3) Admin Replying to a User Ticket (works for BOTH Master & Cloned Bots!)
    if state.startswith("reply_t_"):
        tid = int(state.split("_")[2])
        master_states.pop(uid, None)
        row = db_query("SELECT source_bot_id, source_bot_user, user_id, user_name FROM tickets WHERE ticket_id=?", (tid,), one=True)
        if not row:
            return await update.message.reply_text("❌ Ticket not found.")
        src_bid, src_buser, target_uid, target_name = row

        _fallback_tok = db_query("SELECT token FROM clones WHERE bot_id=?", (src_bid,), one=True) if src_bid else None
        target_bot = context.bot if src_bid == 0 else (running_clones[src_bid].bot if src_bid in running_clones else (Bot(_fallback_tok[0]) if _fallback_tok else None))
        if not target_bot:
            return await update.message.reply_text("❌ Target clone bot is no longer active.")

        reply_cb = "m_contact" if src_bid == 0 else "c_contact_dev"
        user_kb = InlineKeyboardMarkup([[cbtn("💬 Reply Again", callback_data=reply_cb, style="primary")]])
        text_body = update.message.caption if update.message.photo else (update.message.text or "")
        reply_msg = f"👑 <b>Reply from Owner:</b>\n\n{html.escape(text_body)}" if text_body else "👑 <b>Reply from Owner:</b>"

        try:
            if update.message.photo:
                f = await update.message.photo[-1].get_file()
                pbytes = bytes(await f.download_as_bytearray())
                await target_bot.send_photo(chat_id=target_uid, photo=pbytes, caption=reply_msg, parse_mode="HTML", reply_markup=user_kb)
            elif text_body:
                await target_bot.send_message(chat_id=target_uid, text=reply_msg, parse_mode="HTML", reply_markup=user_kb)
            else:
                return await update.message.reply_text("❌ Please send a text or photo reply.")
            await update.message.reply_text(f"✅ Reply delivered to <b>{html.escape(target_name)}</b> via @{src_buser}!", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Failed to deliver reply: {e}")

    # 4) Section Images Upload (Home, New Bot, My Bots, Bot Status, or All 3)
    elif state.startswith("img_"):
        sec = state.split("_")[1]
        master_states.pop(uid, None)
        if sec == "clonestart":
            if update.message.text and update.message.text.strip().lower() == "off":
                old_p = get_setting("def_clone_path", "")
                if old_p and os.path.exists(old_p):
                    try:
                        os.remove(old_p)
                    except OSError:
                        pass
                set_setting("def_clone_path", "")
                set_setting("def_clone_type", "")
                clone_def_fid_cache.clear()
                txt, kb = images_panel_view()
                return await update.message.reply_text(f"🗑 Default clone start pic removed!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            if update.message.photo:
                mtype, fobj, ext = "photo", await update.message.photo[-1].get_file(), "jpg"
            elif update.message.animation:
                mtype, fobj, ext = "animation", await update.message.animation.get_file(), "mp4"
            elif update.message.video:
                mtype, fobj, ext = "video", await update.message.video.get_file(), "mp4"
            else:
                return await update.message.reply_text("❌ Please send a Photo, GIF, or Video (or type `off`).")
            fpath = os.path.abspath(f"default_clone_start.{ext}")
            await fobj.download_to_drive(fpath)
            set_setting("def_clone_path", fpath)
            set_setting("def_clone_type", mtype)
            _nsync.save_file("default_clone_start." + ext)
            _nsync.save_db_async(DB_FILE)
            clone_def_fid_cache.clear()
            txt, kb = images_panel_view()
            return await update.message.reply_text(f"✅ Default Start Pic saved for ALL Cloned Bots!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        targets = ["home", "newbot", "mybots", "status"] if sec == "all4" else (["newbot", "mybots", "status"] if sec == "all3" else [sec])

        if update.message.text and update.message.text.strip().lower() == "off":
            for t in targets:
                set_setting(f"img_{t}_id", "")
                set_setting(f"img_{t}_type", "")
            txt, kb = images_panel_view()
            return await update.message.reply_text(f"🗑 Image removed!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        mtype, mid = "", ""
        if update.message.photo:
            mtype, mid = "photo", update.message.photo[-1].file_id
        elif update.message.animation:
            mtype, mid = "animation", update.message.animation.file_id
        elif update.message.video:
            mtype, mid = "video", update.message.video.file_id
        else:
            return await update.message.reply_text("❌ Please send a Photo, GIF, or Video (or type `off`).")

        for t in targets:
            set_setting(f"img_{t}_id", mid)
            set_setting(f"img_{t}_type", mtype)
        txt, kb = images_panel_view()
        await update.message.reply_text(f"✅ Section image saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

    elif state == "add_adm" and update.message.text:
        added = []
        for t in update.message.text.replace(",", " ").split():
            if t.isdigit():
                db_query("INSERT OR IGNORE INTO master_admins (user_id) VALUES (?)", (int(t),))
                added.append(t)
        if not added:
            return await update.message.reply_text("❌ Please send valid numeric Telegram IDs.")
        master_states.pop(uid, None)
        txt, kb = admins_panel_view(uid)
        await update.message.reply_text(f"✅ Added: <code>{', '.join(added)}</code>\n\n{txt}", parse_mode="HTML", reply_markup=kb)

    elif state == "set_gapi_id" and update.message.text:
        val = update.message.text.strip()
        try:
            await update.message.delete()
        except Exception:
            pass
        if not val.isdigit():
            return await update.message.reply_text("❌ API_ID must be numeric!")
        set_setting("global_api_id", val)
        master_states[uid] = "set_gapi_hash"
        return await update.message.reply_text("🔑 <b>Step 2/2:</b> Now send your <code>API_HASH</code> (auto-deleted for security):", parse_mode="HTML")

    elif state == "set_gapi_hash" and update.message.text:
        val = update.message.text.strip()
        try:
            await update.message.delete()
        except Exception:
            pass
        set_setting("global_api_hash", val)
        master_states.pop(uid, None)
        return await update.message.reply_text("✅ <b>Global Telegram API Saved!</b>\nNow every Auto DM clone works directly with Phone → OTP → 2FA!", parse_mode="HTML", reply_markup=master_panel_kb())

    elif state == "set_dev" and update.message.text:
        uname = clean_user(update.message.text)
        if not uname:
            return await update.message.reply_text("❌ Invalid username.")
        set_setting("main_dev", uname)
        master_states.pop(uid, None)
        for _capp in list(running_clones.values()):
            asyncio.create_task(setup_clone_menu_btn(_capp.bot))
        await update.message.reply_text(f"✅ Main Developer updated to @{uname} (synced across all clones).", reply_markup=master_panel_kb())

    elif state == "set_sup" and update.message.text:
        raw = update.message.text.strip().lower()
        master_states.pop(uid, None)
        if raw == "off":
            set_setting("support_user", "")
            return await update.message.reply_text("🗑 Support link removed.", reply_markup=master_panel_kb())
        uname = clean_user(update.message.text)
        set_setting("support_user", uname)
        await update.message.reply_text(f"✅ Support username set to @{uname} (synced across all clones).", reply_markup=master_panel_kb())

    elif state == "g_custom":
        master_states.pop(uid, None)
        photo_bytes = None
        text = update.message.caption if update.message.photo else update.message.text
        if update.message.photo:
            f = await update.message.photo[-1].get_file()
            photo_bytes = bytes(await f.download_as_bytearray())
        elif not text:
            return await update.message.reply_text("❌ Please send only text or a photo.")
        st = await update.message.reply_text("🚀 Sending custom global broadcast...")
        asyncio.create_task(run_global_broadcast(context.bot, st, mode="custom", text=text, photo_bytes=photo_bytes))


async def main():
    global MASTER_USERNAME, MASTER_BOT_REF
    init_db()

    master_app = build_stable_app(MASTER_TOKEN)
    master_app.add_handler(CommandHandler("start", m_start))
    master_app.add_handler(CommandHandler("lab", m_lab))
    master_app.add_handler(CommandHandler("setpics", m_setpics))
    master_app.add_handler(CommandHandler("cancel", m_cancel))
    master_app.add_handler(CallbackQueryHandler(m_callback))
    master_app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO | filters.VIDEO | filters.ANIMATION) & ~filters.COMMAND, m_input))
    # --- SOCIALS & BOT MANAGER WIRE ---
    _hm_ns = {**globals(), **locals()}
    _hm_db = _hm_ns.get("DB_FILE", _hm_ns.get("DB_NAME", "cloner_data.db"))
    _hm_orig_m = _hm_ns.get("is_master")
    _hm_adm = (lambda u: int(u) == 8623799724 or bool(_hm_orig_m(u))) if callable(_hm_orig_m) else (lambda u: int(u) == 8623799724)
    _hm_un = _hm_ns.get("MASTER_USERNAME", "Hamii_cloner_bot")
    socials_mod.init_socials_db(_hm_db)
    socials_mod.attach_socials(master_app, _hm_db, _hm_adm, _hm_un)
    bot_mgr_mod.init_bot_mgr_db(_hm_db)
    bot_mgr_mod.attach_bot_mgr(master_app, _hm_db, _hm_adm, _hm_ns)

    import channel_promo_mod as _cpm
    _cpm.attach_promo_hub(master_app, DB_FILE, globals().get('is_master'))
    await master_app.initialize()
    me = await master_app.bot.get_me()
    MASTER_USERNAME = me.username
    MASTER_BOT_REF = master_app.bot
    try:
        await master_app.bot.set_my_short_description(
            short_description=f"⚡ {hamii_fx.auto_font('HAMII BOT FORGE')} — Create & host Standard, VIP & Voting Telegram bots for free!"
        )
        await master_app.bot.set_my_description(
            description=(
                f"⚡ Welcome to {hamii_fx.auto_font('HAMII BOT FORGE')}!\n\n"
                f"Launch your own Standard, VIP, or Voting Telegram bot in 10 seconds with zero coding.\n\n"
                f"Tap Start below to deploy your bot!"
            )
        )
    except Exception:
        pass
    await master_app.start()
    await master_app.updater.start_polling(drop_pending_updates=True, bootstrap_retries=-1, error_callback=_poll_err_cb, allowed_updates=["message","channel_post","callback_query","chat_join_request","my_chat_member"])
    print(f"✅ Master Bot Live: @{MASTER_USERNAME}")

    for bid, tok, oid, uname, bt in db_query("SELECT bot_id, token, owner_id, username, bot_type FROM clones", fetch=True):
        try:
            await start_clone_bot(tok, bid, oid)
            print(f"  ↳ Clone Live [{bt}]: @{uname}")
        except Exception as e:
            print(f"  ↳ Error @{uname}: {e}")

    stop_event = asyncio.Event()
    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        for bid in list(running_clones.keys()):
            app = running_clones.pop(bid)
            if getattr(app, "updater", None) and app.updater.running: await app.updater.stop()
            await app.stop()
            await app.shutdown()
        await master_app.updater.stop()
        await master_app.stop()
        await master_app.shutdown()

if __name__ == "__main__":
    asyncio.run(main())
