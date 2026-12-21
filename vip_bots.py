import asyncio
import html
import random
import re
import sqlite3
import time
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, InputMediaAnimation, InputMediaVideo
)
from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)
from telegram.error import TelegramError
import gw_vip

VIP_TEMPLATES = {
    "guard":       ("🛡 Group Guard", "Anti-link, bad-word filter & VIP welcome cards."),
    "giveaway":    ("🗳 Voting Bot", "Create channel vote giveaways with live Vote buttons & Contest Pic."),
    "shop":        ("🛍 Mini Shop", "Browse product catalog & receive live orders."),
    "postbuilder": ("📢 Post Builder", "Build channel posts with colored URL buttons."),
    "secret":      ("🤫 Secret Box", "Anonymous secret links & channel confessions."),
    "form":        ("📝 Form Builder", "Custom Q&A application forms with Approve/Reject."),
    "scheduler":   ("⏰ Auto Scheduler", "Schedule timed or repeating channel posts."),
}

VIP_PAGES = [
    ['guard', 'giveaway', 'shop', 'postbuilder', 'secret', 'form'],
    ['scheduler'],
]

VIP_PREVIEWS = {
    "guard": (
        "• <b>In Groups:</b> Auto-deletes links & bad words from non-admins + welcomes new members with a VIP card & colored button.\n"
        "• <b>For Owner:</b> 1-tap Anti-Link toggle, Bad Words, Welcome Card & Button wizard."
    ),
    "giveaway": (
        "• <b>For Users:</b> Join live giveaways via button or share link and get notified instantly if they win.\n"
        "• <b>For Owner:</b> Button-guided giveaway creator, live entry counter & 1-tap random winner draw."
    ),
    "shop": (
        "• <b>For Users:</b> Browse products with photos & prices and tap Order Now.\n"
        "• <b>For Owner:</b> Step-by-step product wizard & instant Accept / Reject / Reply Buyer buttons."
    ),
    "postbuilder": (
        "• <b>For Users:</b> Clean official bot interface.\n"
        "• <b>For Owner:</b> Add colored URL buttons step-by-step (Green/Blue/Red), preview live & publish to channel."
    ),
    "secret": (
        "• <b>For Users:</b> Get a personal anonymous link for secret messages + submit anonymous channel confessions.\n"
        "• <b>For Owner:</b> Connect a confession channel and Approve/Reject confessions in 1 tap."
    ),
    "form": (
        "• <b>For Users:</b> Answer custom step-by-step questions inside the bot.\n"
        "• <b>For Owner:</b> Add/remove questions via buttons & review applications with Approve / Reject / Reply."
    ),
    "scheduler": (
        "• <b>For Users:</b> Clean official bot interface.\n"
        "• <b>For Owner:</b> Queue Photo/Video/Text posts using quick timer buttons (Once or Auto-Repeat)."
    ),
}

VIP_GUIDES = {
    "guard": (
        "📖 <b>How to Use Group Guard VIP</b>\n\n"
        "1. Add this bot to your group as an <b>Admin</b> with <i>Delete Messages</i> enabled.\n"
        "2. Use the colored buttons in Admin Panel to toggle <b>Anti-Link</b>, manage <b>Bad Words</b>, and set your <b>Welcome Card & Button</b>."
    ),
    "giveaway": (
        "📖 <b>How to Use Giveaway Draw VIP</b>\n\n"
        "1. Tap <b>➕ New Giveaway</b> → send Prize Name → tap the Winner Count button.\n"
        "2. Share the generated link in your channel or group.\n"
        "3. Open <b>📋 Giveaways</b> anytime and tap <b>🎯 Draw Winners</b>."
    ),
    "shop": (
        "📖 <b>How to Use Mini Shop VIP</b>\n\n"
        "1. Tap <b>➕ Add Product</b> and follow the guided buttons (Name → Price → Details → Photo).\n"
        "2. When users tap <b>Order Now</b>, you get instant Accept, Reject & Reply buttons."
    ),
    "postbuilder": (
        "📖 <b>How to Use Post Builder VIP</b>\n\n"
        "1. Add bot as Channel Admin and tap <b>📢 Set Channel</b>.\n"
        "2. Tap <b>✨ New Channel Post</b> → send media/text → tap <b>➕ Add Button</b> to pick labels, links & colors → tap <b>🚀 Publish</b>."
    ),
    "secret": (
        "📖 <b>How to Use Secret Box VIP</b>\n\n"
        "1. Users tap <b>🔗 My Secret Link</b> to get their personal anonymous link.\n"
        "2. Optional: Set a <b>Confession Channel</b> so users can submit anonymous confessions for your 1-tap approval."
    ),
    "form": (
        "📖 <b>How to Use Form Builder VIP</b>\n\n"
        "1. Tap <b>❓ Manage Questions</b> → tap <b>➕ Add Question</b> to build your form.\n"
        "2. Users tap <b>📝 Fill Application Form</b> and you receive Approve / Reject / Reply cards."
    ),
    "scheduler": (
        "📖 <b>How to Use Auto Scheduler VIP</b>\n\n"
        "1. Add bot as Channel Admin and tap <b>📢 Set Channel</b>.\n"
        "2. Tap <b>⏰ Schedule Post</b> → send post → pick timer button → choose Once or Auto-Repeat."
    ),
}

vip_states = {}     # {(bot_id, user_id): state}
vip_drafts = {}     # {(bot_id, user_id): dict}
vip_form_sess = {}  # {(bot_id, user_id): dict}
vip_bg_tasks = {}   # {bot_id: asyncio.Task}

def cbtn(text: str, callback_data: str = None, url: str = None, style: str = None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    if url:
        return InlineKeyboardButton(text, url=url, **kw)
    return InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb: str = "va_panel", extra_row=None):
    rows = [extra_row] if extra_row else []
    rows.append([cbtn("❌ Cancel", callback_data=cb, style="danger")])
    return InlineKeyboardMarkup(rows)

def init_vip_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS vip_kv (bot_id INTEGER, key TEXT, value TEXT, PRIMARY KEY (bot_id, key))")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_giveaways (
                gw_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, prize TEXT, winners_cnt INTEGER, status TEXT DEFAULT 'open'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_gw_entries (
                gw_id INTEGER, bot_id INTEGER, user_id INTEGER, user_name TEXT,
                PRIMARY KEY (gw_id, user_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_products (
                prod_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, name TEXT, price TEXT, details TEXT, photo_id TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_orders (
                order_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, prod_name TEXT, price TEXT, user_id INTEGER, user_name TEXT, status TEXT DEFAULT 'pending'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_confessions (
                conf_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, user_id INTEGER, text TEXT, status TEXT DEFAULT 'pending'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_forms (
                app_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, user_id INTEGER, user_name TEXT, answers TEXT, status TEXT DEFAULT 'pending'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vip_schedules (
                sched_id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_id INTEGER, chat_id TEXT, media_type TEXT, file_id TEXT,
                text TEXT, run_at INTEGER, repeat_sec INTEGER DEFAULT 0, status TEXT DEFAULT 'pending'
            )
        """)
        conn.commit()
    gw_vip.init_gw_db(db_file)

def kv_get(db_query, bot_id: int, key: str, default: str = "") -> str:
    row = db_query("SELECT value FROM vip_kv WHERE bot_id=? AND key=?", (bot_id, key), one=True)
    return row[0] if row and row[0] is not None else default

def kv_set(db_query, bot_id: int, key: str, val: str):
    db_query("INSERT OR REPLACE INTO vip_kv (bot_id, key, value) VALUES (?, ?, ?)", (bot_id, key, val))

def norm_chat(raw: str) -> str:
    s = raw.strip().replace("https://t.me/", "").replace("t.me/", "")
    return s if s.lstrip("-").isdigit() else "@" + s.lstrip("@").split()[0]

def build_pb_markup(btn_rows):
    if not btn_rows:
        return None
    kb_rows = []
    for row in btn_rows:
        kb_rows.append([cbtn(b["text"], url=b["url"], style=b.get("style")) for b in row])
    return InlineKeyboardMarkup(kb_rows)

def fmt_delay(sec: int) -> str:
    if sec >= 86400:
        d = sec // 86400
        return f"{d} Day{'s' if d > 1 else ''}"
    if sec >= 3600:
        h = sec // 3600
        return f"{h} Hour{'s' if h > 1 else ''}"
    return f"{sec // 60} Min"

async def send_vip_media(msg_obj, text: str, kb, b_type: str = "", b_id: str = ""):
    try:
        if b_id and b_type == "photo":
            return await msg_obj.reply_photo(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
        if b_id and b_type == "animation":
            return await msg_obj.reply_animation(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
        if b_id and b_type == "video":
            return await msg_obj.reply_video(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
    except TelegramError:
        pass
    return await msg_obj.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def render_vip(q, text: str, kb, b_type: str = "", b_id: str = ""):
    msg = q.message
    has_media = bool(msg.photo or msg.video or msg.animation)
    if b_id and b_type:
        mcls = {"photo": InputMediaPhoto, "animation": InputMediaAnimation, "video": InputMediaVideo}.get(b_type, InputMediaPhoto)
        if has_media:
            try:
                await msg.edit_media(media=mcls(media=b_id, caption=text, parse_mode="HTML"), reply_markup=kb)
                return
            except TelegramError as e:
                if "not modified" in str(e).lower():
                    return
        await send_vip_media(msg, text, kb, b_type, b_id)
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

async def _scheduler_loop(bot_obj, bot_id: int, db_query):
    while True:
        try:
            now = int(time.time())
            due = db_query(
                "SELECT sched_id, chat_id, media_type, file_id, text, repeat_sec FROM vip_schedules WHERE bot_id=? AND status='pending' AND run_at<=?",
                (bot_id, now), fetch=True
            )
            for sid, cid, mtype, fid, txt, rep in due:
                target = int(cid) if cid.lstrip("-").isdigit() else cid
                try:
                    if mtype == "photo" and fid:
                        await bot_obj.send_photo(chat_id=target, photo=fid, caption=txt or None)
                    elif mtype == "video" and fid:
                        await bot_obj.send_video(chat_id=target, video=fid, caption=txt or None)
                    elif mtype == "document" and fid:
                        await bot_obj.send_document(chat_id=target, document=fid, caption=txt or None)
                    else:
                        await bot_obj.send_message(chat_id=target, text=txt)
                except Exception:
                    pass
                if rep and rep > 0:
                    db_query("UPDATE vip_schedules SET run_at=? WHERE sched_id=?", (now + rep, sid))
                else:
                    db_query("UPDATE vip_schedules SET status='sent' WHERE sched_id=?", (sid,))
        except asyncio.CancelledError:
            break
        except Exception:
            pass
        await asyncio.sleep(20)

def start_bg_tasks(app, bot_id: int, template: str, db_query):
    if template == "scheduler":
        stop_bg_tasks(bot_id)
        vip_bg_tasks[bot_id] = asyncio.create_task(_scheduler_loop(app.bot, bot_id, db_query))

def stop_bg_tasks(bot_id: int):
    t = vip_bg_tasks.pop(bot_id, None)
    if t and not t.done():
        t.cancel()

def attach_vip_bot(app, bot_id: int, owner_id: int, template: str, helpers: dict):
    if template == 'giveaway':
        return gw_vip.attach_giveaway_bot(app, bot_id, owner_id, helpers)
    db_query = helpers["db_query"]
    is_master = helpers["is_master"]
    footer = helpers["footer"]
    forward_to_owners = helpers["forward_to_owners"]
    get_setting = helpers["get_setting"]
    master_uname = helpers["master_username"]
    send_start = helpers["send_start"]
    render_start = helpers["render_start"]

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_banner():
        row = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (row[0] or "", row[1] or "") if row else ("", "")

    def admin_kb():
        rows = []
        if template == "guard":
            al = kv_get(db_query, bot_id, "antilink", "1") == "1"
            rows.append([
                cbtn(f"🔗 Anti-Link: {'ON' if al else 'OFF'}", callback_data="va_antilink", style="success" if al else "danger"),
                cbtn("🤬 Bad Words", callback_data="va_badwords", style="primary")
            ])
            rows.append([
                cbtn("👋 Group Welcome", callback_data="va_gwel", style="primary"),
                cbtn("🔗 Welcome Button", callback_data="va_gbtn", style="primary")
            ])
        elif template == "giveaway":
            rows.append([
                cbtn("➕ New Giveaway", callback_data="va_newgw", style="success"),
                cbtn("📋 Giveaways", callback_data="va_listgw", style="primary")
            ])
        elif template == "shop":
            rows.append([
                cbtn("➕ Add Product", callback_data="va_addprod", style="success"),
                cbtn("📦 Products", callback_data="va_listprod", style="primary")
            ])
            rows.append([cbtn("🧾 Recent Orders", callback_data="va_orders", style="primary")])
        elif template == "postbuilder":
            rows.append([
                cbtn("✨ New Channel Post", callback_data="va_newpost", style="success"),
                cbtn("📢 Set Channel", callback_data="va_setch", style="primary")
            ])
        elif template == "secret":
            rows.append([cbtn("📢 Confession Channel", callback_data="va_confch", style="success")])
        elif template == "form":
            rows.append([
                cbtn("❓ Manage Questions", callback_data="va_setqs", style="success"),
                cbtn("📋 Applications", callback_data="va_forms", style="primary")
            ])
        elif template == "scheduler":
            rows.append([
                cbtn("⏰ Schedule Post", callback_data="va_newsched", style="success"),
                cbtn("📢 Set Channel", callback_data="va_schedch", style="primary")
            ])
            rows.append([cbtn("📋 Scheduled Queue", callback_data="va_listsched", style="primary")])

        rows.append([
            cbtn("📊 Stats", callback_data="va_stats", style="primary"),
            cbtn("📢 Broadcast", callback_data="va_bcast", style="success")
        ])
        rows.append([
            cbtn("✏️ Welcome Text", callback_data="va_wel", style="primary"),
            cbtn("🖼 Start Banner", callback_data="va_ban", style="primary")
        ])
        rows.append([cbtn("🔒 Force-Join Channels", callback_data="fsub_panel", style="primary")])
        rows.append([
            cbtn("📖 How to Use", callback_data="va_guide", style="primary"),
            cbtn("◀️ Home", callback_data="v_home", style="danger")
        ])
        return InlineKeyboardMarkup(rows)

    def build_home(user):
        uid = user.id
        fname = html.escape(user.first_name or "User")
        row = db_query("SELECT welcome_text FROM clones WHERE bot_id=?", (bot_id,), one=True)
        custom_w = row[0] if row and row[0] else ""
        title = VIP_TEMPLATES.get(template, ("💎 VIP Bot", ""))[0]
        top = []

        defaults = {
            "guard":       "Add me to your group as an Admin to enable Anti-Link, Bad-Word filtering & VIP Welcome cards.",
            "giveaway":    "Join live giveaways below for a chance to win exciting prizes!",
            "shop":        "Welcome to our official store! Browse our catalog and place your order in seconds.",
            "postbuilder": "Welcome! Official VIP channel post & button builder bot.",
            "secret":      "Get your personal link to receive anonymous secret messages, or post an anonymous confession!",
            "form":        "Tap below to submit your application form directly inside this chat.",
            "scheduler":   "Welcome! Official VIP scheduled posting bot."
        }
        body = custom_w if (custom_w and not custom_w.startswith("Welcome to @")) else defaults.get(template, "Welcome!")

        if template == "giveaway":
            top.append([cbtn("🎉 Active Giveaways", callback_data="vu_gws", style="success")])
        elif template == "shop":
            top.append([
                cbtn("🛍 Browse Catalog", callback_data="vu_shop_0", style="success"),
                cbtn("📦 My Orders", callback_data="vu_myord", style="primary")
            ])
        elif template == "secret":
            row_btns = [cbtn("🔗 My Secret Link", callback_data="vu_seclink", style="success")]
            if kv_get(db_query, bot_id, "confess_channel", ""):
                row_btns.append(cbtn("💌 Post Confession", callback_data="vu_confess", style="primary"))
            top.append(row_btns)
        elif template == "form":
            top.append([cbtn("📝 Fill Application Form", callback_data="vu_form", style="success")])

        if is_admin(uid):
            top.append([cbtn("👑 VIP Admin Panel", callback_data="va_panel", style="danger")])

        text = (
            f"╭━━━━━━━━━━━━━━━━━━╮\n"
            f"  ✨ <b>{title}</b>\n"
            f"╰━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Hello, {fname}!</b>\n"
            f"▸ {body}"
        )
        return text, (InlineKeyboardMarkup(top) if top else None)

    def gw_winners_kb():
        return InlineKeyboardMarkup([
            [cbtn("🏆 1 Winner", callback_data="vgw_cnt_1", style="success"),
             cbtn("🏆 2 Winners", callback_data="vgw_cnt_2", style="success"),
             cbtn("🏆 3 Winners", callback_data="vgw_cnt_3", style="success")],
            [cbtn("🏆 5 Winners", callback_data="vgw_cnt_5", style="primary"),
             cbtn("🏆 10 Winners", callback_data="vgw_cnt_10", style="primary"),
             cbtn("✏️ Custom", callback_data="vgw_cnt_custom", style="primary")],
            [cbtn("❌ Cancel", callback_data="va_panel", style="danger")]
        ])

    def shop_price_kb():
        return InlineKeyboardMarkup([
            [cbtn("₹49", callback_data="vsh_pr_₹49", style="success"),
             cbtn("₹99", callback_data="vsh_pr_₹99", style="success"),
             cbtn("₹199", callback_data="vsh_pr_₹199", style="success")],
            [cbtn("₹499", callback_data="vsh_pr_₹499", style="primary"),
             cbtn("₹999", callback_data="vsh_pr_₹999", style="primary"),
             cbtn("🎁 Free", callback_data="vsh_pr_Free", style="primary")],
            [cbtn("✏️ Enter Custom Price", callback_data="vsh_pr_custom", style="primary")],
            [cbtn("❌ Cancel", callback_data="va_panel", style="danger")]
        ])

    def pb_builder_view(uid: int):
        d = vip_drafts.get((bot_id, uid), {})
        brows = d.get("btn_rows", [])
        cnt = sum(len(r) for r in brows)
        lines = []
        for idx, r in enumerate(brows, 1):
            items = " | ".join(html.escape(b["text"]) for b in r)
            lines.append(f"Row {idx}: <b>{items}</b>")
        summary = "\n".join(lines) if lines else "<i>No buttons added yet.</i>"
        txt = (
            f"🔗 <b>Post Button Builder</b>\n\n"
            f"📦 <b>Post Type:</b> {d.get('mtype', 'text').title()}\n"
            f"🔘 <b>Buttons ({cnt}):</b>\n{summary}\n\n"
            f"👇 Add colored buttons, preview, or publish:"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("➕ Add Button", callback_data="vpb_add", style="success"),
             cbtn("👀 Live Preview", callback_data="vpb_prev", style="primary")],
            [cbtn("🚀 Publish Now", callback_data="vpb_pub", style="success"),
             cbtn("🗑 Clear Buttons", callback_data="vpb_clr", style="danger")],
            [cbtn("❌ Discard Post", callback_data="va_panel", style="danger")]
        ])
        return txt, kb

    def sched_delay_kb():
        return InlineKeyboardMarkup([
            [cbtn("⏱ 15 Min", callback_data="vsc_d_900", style="success"),
             cbtn("⏱ 30 Min", callback_data="vsc_d_1800", style="success"),
             cbtn("⏱ 1 Hour", callback_data="vsc_d_3600", style="success")],
            [cbtn("⏱ 3 Hours", callback_data="vsc_d_10800", style="primary"),
             cbtn("⏱ 6 Hours", callback_data="vsc_d_21600", style="primary"),
             cbtn("⏱ 12 Hours", callback_data="vsc_d_43200", style="primary")],
            [cbtn("📅 24 Hours", callback_data="vsc_d_86400", style="primary"),
             cbtn("📅 3 Days", callback_data="vsc_d_259200", style="primary"),
             cbtn("📅 7 Days", callback_data="vsc_d_604800", style="primary")],
            [cbtn("❌ Cancel", callback_data="va_panel", style="danger")]
        ])

    def form_qs_view():
        raw_q = kv_get(db_query, bot_id, "questions", "What is your Name?\nWhat is your Age?\nWhy are you applying?")
        qs = [x.strip() for x in raw_q.splitlines() if x.strip()]
        lines = [f"{i}. {html.escape(q)}" for i, q in enumerate(qs, 1)]
        txt = "❓ <b>Form Questions Manager</b>\n\n" + ("\n".join(lines) if lines else "<i>No questions yet.</i>")
        kb = InlineKeyboardMarkup([
            [cbtn("➕ Add Question", callback_data="vfq_add", style="success"),
             cbtn("🗑 Remove Last", callback_data="vfq_pop", style="danger")],
            [cbtn("🧹 Clear All", callback_data="vfq_clr", style="danger"),
             cbtn("◀️ Back", callback_data="va_panel", style="primary")]
        ])
        return txt, kb

    async def finalize_giveaway(reply_target, bot_username: str, prize: str, wcnt: int, is_cb: bool = False):
        db_query("INSERT INTO vip_giveaways (bot_id, prize, winners_cnt) VALUES (?, ?, ?)", (bot_id, prize, wcnt))
        gwid = db_query("SELECT MAX(gw_id) FROM vip_giveaways WHERE bot_id=?", (bot_id,), one=True)[0]
        link = f"https://t.me/{bot_username}?start=gw_{gwid}"
        txt = (
            f"🎉 <b>Giveaway #{gwid} Live!</b>\n\n"
            f"🎁 <b>Prize:</b> {html.escape(prize)}\n"
            f"🏆 <b>Winners:</b> {wcnt}\n\n"
            f"🔗 <b>Share Link (Tap to Copy):</b>\n<code>{link}</code>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🚀 Open Giveaway", url=link, style="success"),
             cbtn("📋 Manage All", callback_data="va_listgw", style="primary")],
            [cbtn("◀️ Admin Panel", callback_data="va_panel", style="danger")]
        ])
        if is_cb:
            await render_vip(reply_target, txt, kb)
        else:
            await reply_target.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def finalize_product(reply_target, uid: int, photo_id: str = "", is_cb: bool = False):
        d = vip_drafts.pop((bot_id, uid), None)
        vip_states.pop((bot_id, uid), None)
        if not d:
            return
        db_query(
            "INSERT INTO vip_products (bot_id, name, price, details, photo_id) VALUES (?, ?, ?, ?, ?)",
            (bot_id, d["name"], d["price"], d.get("details", "Available now"), photo_id)
        )
        txt = (
            f"✅ <b>Product Added to Catalog!</b>\n\n"
            f"🛍 <b>Name:</b> {html.escape(d['name'])}\n"
            f"💰 <b>Price:</b> {html.escape(d['price'])}\n"
            f"📝 <b>Details:</b> {html.escape(d.get('details', 'Available now'))}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("➕ Add Another", callback_data="va_addprod", style="success"),
             cbtn("🛍 Preview Shop", callback_data="vu_shop_0", style="primary")],
            [cbtn("◀️ Admin Panel", callback_data="va_panel", style="danger")]
        ])
        if is_cb:
            await render_vip(reply_target, txt, kb)
        else:
            await reply_target.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def show_shop_item(q_or_msg, idx: int):
        prods = db_query("SELECT prod_id, name, price, details, photo_id FROM vip_products WHERE bot_id=? ORDER BY prod_id ASC", (bot_id,), fetch=True)
        if not prods:
            return await render_vip(q_or_msg, "🛍 <b>Catalog is currently empty.</b>\nPlease check back soon!", InlineKeyboardMarkup([[cbtn("◀️ Back Home", callback_data="v_home", style="danger")]]))
        idx = idx % len(prods)
        pid, name, price, details, ph = prods[idx]
        txt = (
            f"🛍 <b>{html.escape(name)}</b>  ({idx+1}/{len(prods)})\n\n"
            f"💰 <b>Price:</b> {html.escape(price)}\n"
            f"📝 <b>Details:</b> {html.escape(details)}"
        )
        nav = []
        if len(prods) > 1:
            nav.append(cbtn("⬅️ Prev", callback_data=f"vu_shop_{(idx-1)%len(prods)}", style="primary"))
            nav.append(cbtn("Next ➡️", callback_data=f"vu_shop_{(idx+1)%len(prods)}", style="primary"))
        rows = [[cbtn("🛒 Order Now", callback_data=f"vu_buy_{pid}", style="success")]]
        if nav:
            rows.append(nav)
        rows.append([cbtn("◀️ Home", callback_data="v_home", style="danger")])
        await render_vip(q_or_msg, txt, InlineKeyboardMarkup(rows), "photo" if ph else "", ph or "")

    async def v_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            return
        uid = update.effective_user.id
        vip_states.pop((bot_id, uid), None)
        vip_drafts.pop((bot_id, uid), None)
        vip_form_sess.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        args = context.args or []

        if template == "giveaway" and args and args[0].startswith("gw_") and args[0][3:].isdigit():
            gwid = int(args[0][3:])
            gw = db_query("SELECT prize, winners_cnt, status FROM vip_giveaways WHERE bot_id=? AND gw_id=?", (bot_id, gwid), one=True)
            if not gw:
                return await update.message.reply_text("❌ Giveaway not found.")
            prize, wcnt, st = gw
            cnt = db_query("SELECT COUNT(*) FROM vip_gw_entries WHERE gw_id=?", (gwid,), one=True)[0]
            rows = []
            if st == "open":
                rows.append([cbtn("🎉 Join Giveaway", callback_data=f"vu_joingw_{gwid}", style="success")])
            rows.append([cbtn("◀️ Home", callback_data="v_home", style="danger")])
            return await update.message.reply_text(
                f"🎉 <b>GIVEAWAY #{gwid}</b>\n\n"
                f"🎁 <b>Prize:</b> {html.escape(prize)}\n"
                f"🏆 <b>Winners:</b> {wcnt}\n"
                f"👥 <b>Entries:</b> {cnt}\n"
                f"📌 <b>Status:</b> {st.upper()}",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows)
            )

        if template == "secret" and args and args[0].startswith("s_") and args[0][2:].isdigit():
            target_uid = int(args[0][2:])
            if target_uid == uid:
                return await update.message.reply_text("😅 You can't message yourself! Share your link with friends.")
            vip_states[(bot_id, uid)] = f"sec_send_{target_uid}"
            return await update.message.reply_text(
                "🤫 <b>Send an Anonymous Message</b>\n\nWrite your secret message (or send a photo) below.\n🔒 Your identity stays 100% hidden!",
                parse_mode="HTML", reply_markup=cancel_kb("v_home")
            )

        text, kb = build_home(update.effective_user)
        bt, bid = get_banner()
        await send_start(update.message, bot_id, text, kb, bt, bid)

    async def v_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            return
        if not is_admin(update.effective_user.id):
            return await update.message.reply_text("❌ Access denied. Owner only.")
        title = VIP_TEMPLATES.get(template, ("VIP Bot", ""))[0]
        await update.message.reply_text(f"👑 <b>VIP Admin Panel</b>\n🤖 Mode: <b>{title}</b>", parse_mode="HTML", reply_markup=admin_kb())

    async def v_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        vip_states.pop((bot_id, uid), None)
        vip_drafts.pop((bot_id, uid), None)
        vip_form_sess.pop((bot_id, uid), None)
        await update.message.reply_text("✅ Cancelled.", reply_markup=admin_kb() if is_admin(uid) else None)

    async def v_developer(update: Update, context: ContextTypes.DEFAULT_TYPE):
        main_dev = get_setting("main_dev", master_uname) or master_uname
        txt = (
            f"👨‍💻 <b>About Developer</b>\n\n"
            f"⚡ <b>Powered By:</b> @{master_uname}\n"
            f"👑 <b>Main Developer:</b> @{main_dev}\n\n"
            f"Want to create a VIP Telegram bot just like this? Tap below to clone one for free or message the developer directly."
        )
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def v_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid = q.from_user.id
        await q.answer()
        data = q.data

        if data == "v_home":
            vip_states.pop((bot_id, uid), None)
            vip_drafts.pop((bot_id, uid), None)
            vip_form_sess.pop((bot_id, uid), None)
            text, kb = build_home(q.from_user)
            bt, bid = get_banner()
            return await render_start(q, bot_id, text, kb, bt, bid)

        if data == "c_contact_dev":
            vip_states[(bot_id, uid)] = "contact_dev"
            return await render_vip(q, "💬 <b>Message Developer</b>\n\nWrite your message or send a photo below. The Developer will reply right here.", cancel_kb("v_home"))

        # ---- USER CALLBACKS ----
        if data == "vu_gws" and template == "giveaway":
            rows = db_query("SELECT gw_id, prize, winners_cnt FROM vip_giveaways WHERE bot_id=? AND status='open' ORDER BY gw_id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows:
                return await render_vip(q, "🎉 <b>No active giveaways right now.</b>\nCheck back soon!", InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="v_home", style="danger")]]))
            btns = [[cbtn(f"🎁 Join: {p[:22]} ({w}W)", callback_data=f"vu_joingw_{gid}", style="success")] for gid, p, w in rows]
            btns.append([cbtn("◀️ Home", callback_data="v_home", style="danger")])
            return await render_vip(q, "🎉 <b>Active Giveaways</b>\n\nTap any giveaway below to enter:", InlineKeyboardMarkup(btns))

        if data.startswith("vu_joingw_") and template == "giveaway":
            gwid = int(data.split("_")[2])
            gw = db_query("SELECT prize, status FROM vip_giveaways WHERE bot_id=? AND gw_id=?", (bot_id, gwid), one=True)
            if not gw or gw[1] != "open":
                return await q.answer("❌ This giveaway is closed!", show_alert=True)
            if db_query("SELECT 1 FROM vip_gw_entries WHERE gw_id=? AND user_id=?", (gwid, uid), one=True):
                return await q.answer("✅ You already joined this giveaway!", show_alert=True)
            db_query("INSERT INTO vip_gw_entries (gw_id, bot_id, user_id, user_name) VALUES (?, ?, ?, ?)", (gwid, bot_id, uid, q.from_user.first_name or "User"))
            cnt = db_query("SELECT COUNT(*) FROM vip_gw_entries WHERE gw_id=?", (gwid,), one=True)[0]
            return await render_vip(
                q,
                f"🎉 <b>Entry Confirmed!</b>\n\n🎁 <b>Prize:</b> {html.escape(gw[0])}\n👥 <b>Total Entries:</b> {cnt}\n\nGood luck!",
                InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="v_home", style="danger")]])
            )

        if data.startswith("vu_shop_") and template == "shop":
            return await show_shop_item(q, int(data.split("_")[2]))

        if data.startswith("vu_buy_") and template == "shop":
            pid = int(data.split("_")[2])
            prod = db_query("SELECT name, price FROM vip_products WHERE bot_id=? AND prod_id=?", (bot_id, pid), one=True)
            if not prod:
                return await q.answer("❌ Item unavailable.", show_alert=True)
            pname, price = prod
            fname = q.from_user.first_name or "Buyer"
            db_query("INSERT INTO vip_orders (bot_id, prod_name, price, user_id, user_name) VALUES (?, ?, ?, ?, ?)", (bot_id, pname, price, uid, fname))
            oid = db_query("SELECT MAX(order_id) FROM vip_orders WHERE bot_id=?", (bot_id,), one=True)[0]
            uname = f"@{q.from_user.username}" if q.from_user.username else "No Username"
            okb = InlineKeyboardMarkup([
                [cbtn("✅ Accept", callback_data=f"vo_acc_{oid}", style="success"),
                 cbtn("❌ Reject", callback_data=f"vo_rej_{oid}", style="danger")],
                [cbtn("💬 Reply Buyer", callback_data=f"vo_rep_{oid}", style="primary")]
            ])
            try:
                await context.bot.send_message(
                    chat_id=owner_id,
                    text=f"🛒 <b>New Order #{oid}</b>\n\n📦 <b>Item:</b> {html.escape(pname)}\n💰 <b>Price:</b> {html.escape(price)}\n👤 <b>Buyer:</b> {html.escape(fname)} ({uname}) | <code>{uid}</code>",
                    parse_mode="HTML", reply_markup=okb
                )
            except TelegramError:
                pass
            return await render_vip(
                q,
                f"✅ <b>Order #{oid} Placed!</b>\n\n📦 <b>Item:</b> {html.escape(pname)}\n💰 <b>Price:</b> {html.escape(price)}\n\nThe seller will respond shortly.",
                InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="v_home", style="danger")]])
            )

        if data == "vu_myord" and template == "shop":
            rows = db_query("SELECT order_id, prod_name, price, status FROM vip_orders WHERE bot_id=? AND user_id=? ORDER BY order_id DESC LIMIT 10", (bot_id, uid), fetch=True)
            lines = [f"• <b>#{o}</b> {html.escape(n)} ({html.escape(p)}) — <b>{s.upper()}</b>" for o, n, p, s in rows]
            return await render_vip(q, "📦 <b>My Orders</b>\n\n" + ("\n".join(lines) if lines else "No orders yet."), InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="v_home", style="danger")]]))

        if data == "vu_seclink" and template == "secret":
            link = f"https://t.me/{context.bot.username}?start=s_{uid}"
            return await render_vip(
                q,
                f"🤫 <b>Your Anonymous Secret Link</b>\n\n<code>{link}</code>\n\nShare it anywhere to receive anonymous messages right here!",
                InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="v_home", style="danger")]])
            )

        if data == "vu_confess" and template == "secret":
            vip_states[(bot_id, uid)] = "send_confess"
            return await render_vip(q, "💌 <b>Submit Anonymous Confession</b>\n\nWrite your confession below — your identity stays hidden.", cancel_kb("v_home"))

        if data.startswith("sec_rep_") and template == "secret":
            target_uid = int(data.split("_")[2])
            vip_states[(bot_id, uid)] = f"sec_send_{target_uid}"
            return await q.message.reply_text("🤫 Write your anonymous reply below:", reply_markup=cancel_kb("v_home"))

        if data == "vu_form" and template == "form":
            raw_q = kv_get(db_query, bot_id, "questions", "What is your Name?\nWhat is your Age?\nWhy are you applying?")
            qs = [x.strip() for x in raw_q.splitlines() if x.strip()]
            if not qs:
                return await q.answer("❌ No form questions set yet!", show_alert=True)
            vip_form_sess[(bot_id, uid)] = {"qs": qs, "idx": 0, "ans": []}
            vip_states[(bot_id, uid)] = "filling_form"
            return await render_vip(q, f"📝 <b>Application Form</b> (1/{len(qs)})\n\n<b>Q1:</b> {html.escape(qs[0])}\n\nSend your answer below:", cancel_kb("v_home"))

        # ---- ADMIN ONLY CALLBACKS ----
        if not is_admin(uid):
            return

        if data == "va_panel":
            vip_states.pop((bot_id, uid), None)
            vip_drafts.pop((bot_id, uid), None)
            title = VIP_TEMPLATES.get(template, ("VIP Bot", ""))[0]
            return await render_vip(q, f"👑 <b>VIP Admin Panel</b>\n🤖 Mode: <b>{title}</b>", admin_kb())

        if data == "va_guide":
            return await render_vip(q, VIP_GUIDES.get(template, "Use panel controls."), InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))

        if data == "va_stats":
            cnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
            return await render_vip(q, f"📊 <b>VIP Bot Stats</b>\n\n👥 Total Users: <b>{cnt}</b>", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))

        if data == "va_bcast":
            vip_states[(bot_id, uid)] = "bcast"
            return await render_vip(q, "📢 <b>Broadcast</b>\n\nSend the message (text, photo, or video) to deliver to all users:", cancel_kb())

        if data == "va_wel":
            vip_states[(bot_id, uid)] = "set_wel"
            return await render_vip(q, "✏️ <b>Edit Welcome Text</b>\n\nSend your new Start welcome message:", cancel_kb())

        if data == "va_ban":
            vip_states[(bot_id, uid)] = "set_ban"
            return await render_vip(
                q, "🖼 <b>VIP Start Banner</b>\n\nSend a <b>Photo, GIF, or Video</b> to set as your banner:",
                cancel_kb("va_panel", [cbtn("🗑 Remove Banner", callback_data="va_rmban", style="danger")])
            )

        if data == "va_rmban":
            vip_states.pop((bot_id, uid), None)
            db_query("UPDATE clones SET banner_id='', banner_type='' WHERE bot_id=?", (bot_id,))
            return await render_vip(q, "🗑 Start banner removed.", admin_kb())

        # 1) GUARD WIZARD
        if data == "va_antilink" and template == "guard":
            cur = kv_get(db_query, bot_id, "antilink", "1")
            kv_set(db_query, bot_id, "antilink", "0" if cur == "1" else "1")
            return await render_vip(q, "👑 <b>VIP Admin Panel</b>\n✅ Anti-Link updated!", admin_kb())

        if data == "va_badwords" and template == "guard":
            vip_states[(bot_id, uid)] = "g_badwords"
            cur = kv_get(db_query, bot_id, "badwords", "None")
            return await render_vip(
                q, f"🤬 <b>Bad-Word Filter</b>\nCurrent: <code>{html.escape(cur)}</code>\n\nSend comma-separated words to block:",
                cancel_kb("va_panel", [cbtn("🗑 Clear All Words", callback_data="vg_clrbw", style="danger")])
            )

        if data == "vg_clrbw" and template == "guard":
            vip_states.pop((bot_id, uid), None)
            kv_set(db_query, bot_id, "badwords", "")
            return await render_vip(q, "🗑 Bad-word list cleared.", admin_kb())

        if data == "va_gwel" and template == "guard":
            vip_states[(bot_id, uid)] = "g_wel"
            return await render_vip(q, "👋 <b>Group Welcome Text</b>\n\nSend your welcome message (you can use <code>{name}</code> and <code>{group}</code>):", cancel_kb())

        if data == "va_gbtn" and template == "guard":
            lbl = kv_get(db_query, bot_id, "g_btn_text", "")
            url = kv_get(db_query, bot_id, "g_btn_url", "")
            cur = f"<b>{html.escape(lbl)}</b> → {html.escape(url)}" if lbl else "Not Set"
            kb = InlineKeyboardMarkup([
                [cbtn("➕ Set / Edit Button", callback_data="vg_setbtn", style="success"),
                 cbtn("🗑 Remove", callback_data="vg_rmbtn", style="danger")],
                [cbtn("◀️ Back", callback_data="va_panel", style="primary")]
            ])
            return await render_vip(q, f"🔗 <b>Group Welcome Button</b>\n\nCurrent: {cur}", kb)

        if data == "vg_setbtn" and template == "guard":
            vip_states[(bot_id, uid)] = "g_btn_lbl"
            return await render_vip(q, "🏷 <b>Step 1/3 — Button Text</b>\n\nSend the button label (e.g. <code>Join Main Channel</code>):", cancel_kb("va_gbtn"))

        if data == "vg_rmbtn" and template == "guard":
            kv_set(db_query, bot_id, "g_btn_text", "")
            kv_set(db_query, bot_id, "g_btn_url", "")
            return await render_vip(q, "🗑 Group welcome button removed.", admin_kb())

        if data.startswith("vg_col_") and template == "guard":
            col = data.split("_")[2]
            d = vip_drafts.pop((bot_id, uid), None)
            if d:
                kv_set(db_query, bot_id, "g_btn_text", d["lbl"])
                kv_set(db_query, bot_id, "g_btn_url", d["url"])
                kv_set(db_query, bot_id, "g_btn_style", col)
            return await render_vip(q, "✅ <b>Group Welcome Button Saved!</b>", admin_kb())

        # 2) GIVEAWAY WIZARD (100% BUTTON-GUIDED)
        if data == "va_newgw" and template == "giveaway":
            vip_states[(bot_id, uid)] = "gw_prize"
            return await render_vip(q, "🎁 <b>Step 1/2 — Giveaway Prize</b>\n\nSend the prize name (e.g. <code>1000 UC Pack</code>):", cancel_kb())

        if data.startswith("vgw_cnt_") and template == "giveaway":
            val = data.split("_")[2]
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return await render_vip(q, "❌ Session expired.", admin_kb())
            if val == "custom":
                vip_states[(bot_id, uid)] = "gw_custom_cnt"
                return await render_vip(q, "✏️ <b>Enter Winner Count</b>\n\nSend a number (e.g. <code>4</code>):", cancel_kb())
            vip_drafts.pop((bot_id, uid), None)
            return await finalize_giveaway(q, context.bot.username, d["prize"], int(val), is_cb=True)

        if data == "va_listgw" and template == "giveaway":
            rows = db_query("SELECT gw_id, prize, winners_cnt, status FROM vip_giveaways WHERE bot_id=? ORDER BY gw_id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows:
                return await render_vip(q, "📋 No giveaways yet.", InlineKeyboardMarkup([[cbtn("➕ New Giveaway", callback_data="va_newgw", style="success")], [cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))
            btns = []
            for gid, p, w, st in rows:
                if st == "open":
                    btns.append([cbtn(f"🎯 Draw #{gid}: {p[:18]}", callback_data=f"vgw_draw_{gid}", style="success")])
                else:
                    btns.append([cbtn(f"✅ Closed #{gid}: {p[:18]}", callback_data="va_panel", style="primary")])
            btns.append([cbtn("◀️ Back", callback_data="va_panel", style="danger")])
            return await render_vip(q, "📋 <b>Manage Giveaways</b>\nTap an open giveaway to draw random winners:", InlineKeyboardMarkup(btns))

        if data.startswith("vgw_draw_") and template == "giveaway":
            gwid = int(data.split("_")[2])
            gw = db_query("SELECT prize, winners_cnt, status FROM vip_giveaways WHERE bot_id=? AND gw_id=?", (bot_id, gwid), one=True)
            if not gw or gw[2] != "open":
                return await q.answer("Already drawn!", show_alert=True)
            entries = db_query("SELECT user_id, user_name FROM vip_gw_entries WHERE gw_id=?", (gwid,), fetch=True)
            if not entries:
                return await q.answer("❌ No entries yet!", show_alert=True)
            winners = random.sample(entries, min(gw[1], len(entries)))
            db_query("UPDATE vip_giveaways SET status='closed' WHERE gw_id=?", (gwid,))
            wlines = []
            for i, (wuid, wname) in enumerate(winners, 1):
                wlines.append(f"{i}. <b>{html.escape(wname)}</b> (<code>{wuid}</code>)")
                try:
                    await context.bot.send_message(chat_id=wuid, text=f"🏆 <b>CONGRATULATIONS!</b>\n\nYou won <b>{html.escape(gw[0])}</b> in Giveaway #{gwid}!", parse_mode="HTML")
                except TelegramError:
                    pass
            return await render_vip(
                q,
                f"🏆 <b>Giveaway #{gwid} Winners!</b>\n\n🎁 <b>Prize:</b> {html.escape(gw[0])}\n👥 <b>Total Entries:</b> {len(entries)}\n\n" + "\n".join(wlines),
                InlineKeyboardMarkup([[cbtn("◀️ Back to Panel", callback_data="va_panel", style="danger")]])
            )

        # 3) MINI SHOP WIZARD (100% BUTTON-GUIDED)
        if data == "va_addprod" and template == "shop":
            vip_states[(bot_id, uid)] = "sh_name"
            vip_drafts[(bot_id, uid)] = {}
            return await render_vip(q, "🛍 <b>Step 1/4 — Product Name</b>\n\nSend the item or service name:", cancel_kb())

        if data.startswith("vsh_pr_") and template == "shop":
            val = data[7:]
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return await render_vip(q, "❌ Session expired.", admin_kb())
            if val == "custom":
                vip_states[(bot_id, uid)] = "sh_custom_pr"
                return await render_vip(q, "✏️ <b>Enter Custom Price</b>\n\nSend the price (e.g. <code>₹249</code> or <code>$5</code>):", cancel_kb())
            d["price"] = val
            vip_states[(bot_id, uid)] = "sh_desc"
            return await render_vip(
                q, f"📝 <b>Step 3/4 — Product Description</b>\n🛍 {html.escape(d['name'])} • <b>{html.escape(val)}</b>\n\nSend a short description (or tap Skip):",
                cancel_kb("va_panel", [cbtn("⏭ Skip Description", callback_data="vsh_skipdesc", style="primary")])
            )

        if data == "vsh_skipdesc" and template == "shop":
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return
            d["details"] = "Available now"
            vip_states[(bot_id, uid)] = "sh_photo"
            return await render_vip(
                q, "🖼 <b>Step 4/4 — Product Photo</b>\n\nSend a photo of the product, or tap below to save without a photo:",
                cancel_kb("va_panel", [cbtn("⏭ Save Without Photo", callback_data="vsh_nophoto", style="success")])
            )

        if data == "vsh_nophoto" and template == "shop":
            return await finalize_product(q, uid, "", is_cb=True)

        if data == "va_listprod" and template == "shop":
            rows = db_query("SELECT prod_id, name, price FROM vip_products WHERE bot_id=? ORDER BY prod_id DESC LIMIT 15", (bot_id,), fetch=True)
            btns = [[cbtn(f"🗑 {n[:18]} ({p})", callback_data=f"vdp_{pid}", style="danger")] for pid, n, p in rows]
            btns.append([cbtn("◀️ Back", callback_data="va_panel", style="primary")])
            return await render_vip(q, f"📦 <b>Products ({len(rows)})</b>\nTap any item to delete:", InlineKeyboardMarkup(btns))

        if data.startswith("vdp_") and template == "shop":
            db_query("DELETE FROM vip_products WHERE bot_id=? AND prod_id=?", (bot_id, int(data.split("_")[1])))
            return await render_vip(q, "🗑 Product deleted.", admin_kb())

        if data == "va_orders" and template == "shop":
            rows = db_query("SELECT order_id, prod_name, user_name, status FROM vip_orders WHERE bot_id=? ORDER BY order_id DESC LIMIT 12", (bot_id,), fetch=True)
            lines = [f"• <b>#{o}</b> {html.escape(p)} — {html.escape(u)} [<b>{s.upper()}</b>]" for o, p, u, s in rows]
            return await render_vip(q, "🧾 <b>Recent Orders</b>\n\n" + ("\n".join(lines) if lines else "No orders yet."), InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))

        if data.startswith(("vo_acc_", "vo_rej_", "vo_rep_")) and template == "shop":
            act, oid = data.split("_")[1], int(data.split("_")[2])
            row = db_query("SELECT user_id, prod_name FROM vip_orders WHERE bot_id=? AND order_id=?", (bot_id, oid), one=True)
            if not row:
                return
            buid, pname = row
            if act == "rep":
                vip_states[(bot_id, uid)] = f"rep_user_{buid}"
                return await q.message.reply_text(f"💬 Send your message to buyer <code>{buid}</code> (Order #{oid}):", parse_mode="HTML", reply_markup=cancel_kb())
            new_st = "accepted" if act == "acc" else "rejected"
            db_query("UPDATE vip_orders SET status=? WHERE order_id=?", (new_st, oid))
            try:
                await context.bot.send_message(chat_id=buid, text=f"{'✅' if act == 'acc' else '❌'} <b>Order #{oid} {new_st.title()}!</b> ({html.escape(pname)})", parse_mode="HTML")
            except TelegramError:
                pass
            return await q.message.reply_text(f"✅ Order #{oid} marked <b>{new_st.upper()}</b>.", parse_mode="HTML")

        # 4) POST BUILDER WIZARD (INTERACTIVE COLORED BUTTONS)
        if data == "va_setch" and template == "postbuilder":
            vip_states[(bot_id, uid)] = "pb_ch"
            cur = kv_get(db_query, bot_id, "pub_channel", "Not Set")
            return await render_vip(q, f"📢 <b>Target Channel</b>\nCurrent: <code>{cur}</code>\n\nSend <code>@YourChannel</code> or Channel ID:", cancel_kb())

        if data == "va_newpost" and template == "postbuilder":
            if not kv_get(db_query, bot_id, "pub_channel", ""):
                return await q.answer("⚠️ Tap Set Channel first!", show_alert=True)
            vip_states[(bot_id, uid)] = "pb_media"
            return await render_vip(q, "✨ <b>Step 1 — Post Content</b>\n\nSend the Photo, Video, or Text you want to publish:", cancel_kb())

        if data == "vpb_menu" and template == "postbuilder":
            vip_states.pop((bot_id, uid), None)
            txt, kb = pb_builder_view(uid)
            return await render_vip(q, txt, kb)

        if data == "vpb_add" and template == "postbuilder":
            vip_states[(bot_id, uid)] = "pb_blbl"
            return await render_vip(q, "🏷 <b>New Button — Step 1/3</b>\n\nSend the Button Text (e.g. <code>Join Channel</code>):", cancel_kb("vpb_menu"))

        if data.startswith("vpb_col_") and template == "postbuilder":
            col = data.split("_")[2]
            d = vip_drafts.get((bot_id, uid))
            if not d or "tmp_btn" not in d:
                return
            d["tmp_btn"]["style"] = col
            if not d.get("btn_rows"):
                d["btn_rows"] = [[d.pop("tmp_btn")]]
                txt, kb = pb_builder_view(uid)
                return await render_vip(q, txt, kb)
            kb = InlineKeyboardMarkup([
                [cbtn("⬇️ New Row", callback_data="vpb_pos_new", style="primary"),
                 cbtn("➡️ Same Row", callback_data="vpb_pos_same", style="success")],
                [cbtn("❌ Cancel", callback_data="vpb_menu", style="danger")]
            ])
            return await render_vip(q, "📐 <b>Button Placement</b>\n\nPut this button on a new row or side-by-side on the last row?", kb)

        if data in ("vpb_pos_new", "vpb_pos_same") and template == "postbuilder":
            d = vip_drafts.get((bot_id, uid))
            if not d or "tmp_btn" not in d:
                return
            btn = d.pop("tmp_btn")
            if data == "vpb_pos_same" and d.get("btn_rows"):
                d["btn_rows"][-1].append(btn)
            else:
                d.setdefault("btn_rows", []).append([btn])
            txt, kb = pb_builder_view(uid)
            return await render_vip(q, txt, kb)

        if data == "vpb_clr" and template == "postbuilder":
            d = vip_drafts.get((bot_id, uid))
            if d:
                d["btn_rows"] = []
            txt, kb = pb_builder_view(uid)
            return await render_vip(q, txt, kb)

        if data == "vpb_prev" and template == "postbuilder":
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return
            kb_post = build_pb_markup(d.get("btn_rows", []))
            if d["mtype"] == "photo":
                await q.message.reply_photo(d["fid"], caption=d["text"], reply_markup=kb_post)
            elif d["mtype"] == "video":
                await q.message.reply_video(d["fid"], caption=d["text"], reply_markup=kb_post)
            else:
                await q.message.reply_text(d["text"], reply_markup=kb_post)
            txt, kb = pb_builder_view(uid)
            return await q.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

        if data == "vpb_pub" and template == "postbuilder":
            d = vip_drafts.pop((bot_id, uid), None)
            ch = kv_get(db_query, bot_id, "pub_channel", "")
            if not d or not ch:
                return await render_vip(q, "❌ Draft expired.", admin_kb())
            target = int(ch) if ch.lstrip("-").isdigit() else ch
            kb_post = build_pb_markup(d.get("btn_rows", []))
            try:
                if d["mtype"] == "photo":
                    await context.bot.send_photo(chat_id=target, photo=d["fid"], caption=d["text"], reply_markup=kb_post)
                elif d["mtype"] == "video":
                    await context.bot.send_video(chat_id=target, video=d["fid"], caption=d["text"], reply_markup=kb_post)
                else:
                    await context.bot.send_message(chat_id=target, text=d["text"], reply_markup=kb_post)
                return await render_vip(q, f"🚀 <b>Published to <code>{ch}</code>!</b>", admin_kb())
            except Exception as e:
                return await render_vip(q, f"❌ Publish failed (check bot admin rights): {e}", admin_kb())

        # 5) SECRET CONFESSION ADMIN
        if data == "va_confch" and template == "secret":
            vip_states[(bot_id, uid)] = "set_confch"
            cur = kv_get(db_query, bot_id, "confess_channel", "Off")
            return await render_vip(
                q, f"📢 <b>Confession Channel</b>\nCurrent: <code>{cur}</code>\n\nSend <code>@YourChannel</code> or Channel ID:",
                cancel_kb("va_panel", [cbtn("🗑 Disable Channel", callback_data="vs_rmch", style="danger")])
            )

        if data == "vs_rmch" and template == "secret":
            vip_states.pop((bot_id, uid), None)
            kv_set(db_query, bot_id, "confess_channel", "")
            return await render_vip(q, "🗑 Confession channel disabled.", admin_kb())

        if data.startswith(("vcf_ok_", "vcf_no_")) and template == "secret":
            act, cid = data.split("_")[1], int(data.split("_")[2])
            row = db_query("SELECT text, status FROM vip_confessions WHERE bot_id=? AND conf_id=?", (bot_id, cid), one=True)
            if not row or row[1] != "pending":
                return await q.answer("Already processed!", show_alert=True)
            if act == "no":
                db_query("UPDATE vip_confessions SET status='rejected' WHERE conf_id=?", (cid,))
                return await q.message.edit_text(f"❌ Confession #{cid} rejected.")
            ch = kv_get(db_query, bot_id, "confess_channel", "")
            target = int(ch) if ch.lstrip("-").isdigit() else ch
            try:
                await context.bot.send_message(chat_id=target, text=f"💌 <b>Anonymous Confession #{cid}</b>\n\n{html.escape(row[0])}", parse_mode="HTML")
                db_query("UPDATE vip_confessions SET status='approved' WHERE conf_id=?", (cid,))
                return await q.message.edit_text(f"✅ Confession #{cid} published to {ch}!")
            except Exception as e:
                return await q.message.reply_text(f"❌ Post failed: {e}")

        # 6) FORM BUILDER WIZARD
        if data == "va_setqs" and template == "form":
            vip_states.pop((bot_id, uid), None)
            txt, kb = form_qs_view()
            return await render_vip(q, txt, kb)

        if data == "vfq_add" and template == "form":
            vip_states[(bot_id, uid)] = "add_q"
            return await render_vip(q, "➕ <b>Add Form Question</b>\n\nSend the question text (e.g. <code>What is your Instagram handle?</code>):", cancel_kb("va_setqs"))

        if data == "vfq_pop" and template == "form":
            raw_q = kv_get(db_query, bot_id, "questions", "")
            qs = [x.strip() for x in raw_q.splitlines() if x.strip()]
            if qs:
                qs.pop()
                kv_set(db_query, bot_id, "questions", "\n".join(qs))
            txt, kb = form_qs_view()
            return await render_vip(q, txt, kb)

        if data == "vfq_clr" and template == "form":
            kv_set(db_query, bot_id, "questions", "")
            txt, kb = form_qs_view()
            return await render_vip(q, txt, kb)

        if data == "va_forms" and template == "form":
            rows = db_query("SELECT app_id, user_name, status FROM vip_forms WHERE bot_id=? ORDER BY app_id DESC LIMIT 12", (bot_id,), fetch=True)
            lines = [f"• <b>#{a}</b> {html.escape(u)} — <b>{s.upper()}</b>" for a, u, s in rows]
            return await render_vip(q, "📋 <b>Recent Applications</b>\n\n" + ("\n".join(lines) if lines else "No applications yet."), InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))

        if data.startswith(("vfm_acc_", "vfm_rej_", "vfm_rep_")) and template == "form":
            act, aid = data.split("_")[1], int(data.split("_")[2])
            row = db_query("SELECT user_id FROM vip_forms WHERE bot_id=? AND app_id=?", (bot_id, aid), one=True)
            if not row:
                return
            auid = row[0]
            if act == "rep":
                vip_states[(bot_id, uid)] = f"rep_user_{auid}"
                return await q.message.reply_text(f"💬 Send your message to applicant <code>{auid}</code>:", parse_mode="HTML", reply_markup=cancel_kb())
            st = "approved" if act == "acc" else "rejected"
            db_query("UPDATE vip_forms SET status=? WHERE app_id=?", (st, aid))
            try:
                await context.bot.send_message(chat_id=auid, text=f"{'✅' if act == 'acc' else '❌'} Your Application <b>#{aid}</b> was <b>{st.upper()}</b>!", parse_mode="HTML")
            except TelegramError:
                pass
            return await q.message.reply_text(f"✅ Application #{aid} marked <b>{st.upper()}</b>.", parse_mode="HTML")

        # 7) SCHEDULER WIZARD (100% BUTTON-GUIDED)
        if data == "va_schedch" and template == "scheduler":
            vip_states[(bot_id, uid)] = "sc_ch"
            cur = kv_get(db_query, bot_id, "sched_channel", "Not Set")
            return await render_vip(q, f"📢 <b>Scheduler Channel</b>\nCurrent: <code>{cur}</code>\n\nSend <code>@YourChannel</code> or Channel ID:", cancel_kb())

        if data == "va_newsched" and template == "scheduler":
            if not kv_get(db_query, bot_id, "sched_channel", ""):
                return await q.answer("⚠️ Tap Set Channel first!", show_alert=True)
            vip_states[(bot_id, uid)] = "sc_media"
            return await render_vip(q, "⏰ <b>Step 1/3 — Post Content</b>\n\nSend the Photo, Video, Document, or Text to schedule:", cancel_kb())

        if data.startswith("vsc_d_") and template == "scheduler":
            sec = int(data.split("_")[2])
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return await render_vip(q, "❌ Session expired.", admin_kb())
            d["delay"] = sec
            kb = InlineKeyboardMarkup([
                [cbtn("1️⃣ Post Once", callback_data="vsc_rep_0", style="primary"),
                 cbtn("🔁 Auto-Repeat", callback_data="vsc_rep_1", style="success")],
                [cbtn("❌ Cancel", callback_data="va_panel", style="danger")]
            ])
            return await render_vip(q, f"🔁 <b>Step 3/3 — Repeat Mode</b>\n⏱ Delay: <b>{fmt_delay(sec)}</b>\n\nPost once or repeat automatically?", kb)

        if data in ("vsc_rep_0", "vsc_rep_1") and template == "scheduler":
            d = vip_drafts.pop((bot_id, uid), None)
            ch = kv_get(db_query, bot_id, "sched_channel", "")
            if not d or not ch:
                return await render_vip(q, "❌ Session expired.", admin_kb())
            sec = d["delay"]
            rep = sec if data == "vsc_rep_1" else 0
            db_query(
                "INSERT INTO vip_schedules (bot_id, chat_id, media_type, file_id, text, run_at, repeat_sec) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (bot_id, ch, d["mtype"], d["fid"], d["text"], int(time.time()) + sec, rep)
            )
            return await render_vip(
                q,
                f"✅ <b>Post Scheduled!</b>\n📢 Channel: <code>{ch}</code>\n⏱ Runs in: <b>{fmt_delay(sec)}</b>{' (Repeating 🔁)' if rep else ' (One-Time)'}",
                admin_kb()
            )

        if data == "va_listsched" and template == "scheduler":
            rows = db_query("SELECT sched_id, media_type, run_at, repeat_sec FROM vip_schedules WHERE bot_id=? AND status='pending' ORDER BY run_at ASC LIMIT 12", (bot_id,), fetch=True)
            if not rows:
                return await render_vip(q, "📋 No pending scheduled posts.", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="va_panel", style="danger")]]))
            now = int(time.time())
            btns = [[cbtn(f"🗑 #{s} [{m}] in {max(1,(r-now)//60)}m{' 🔁' if rep else ''}", callback_data=f"vsc_del_{s}", style="danger")] for s, m, r, rep in rows]
            btns.append([cbtn("◀️ Back", callback_data="va_panel", style="primary")])
            return await render_vip(q, f"📋 <b>Scheduled Queue ({len(rows)})</b>\nTap any item to cancel:", InlineKeyboardMarkup(btns))

        if data.startswith("vsc_del_") and template == "scheduler":
            db_query("DELETE FROM vip_schedules WHERE bot_id=? AND sched_id=?", (bot_id, int(data.split("_")[2])))
            return await render_vip(q, "🗑 Scheduled post cancelled.", admin_kb())

    async def v_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user:
            return
        uid = update.effective_user.id
        state = vip_states.get((bot_id, uid))
        if not state:
            return

        # 1) Live Developer Chat
        if state == "contact_dev":
            vip_states.pop((bot_id, uid), None)
            pbytes = None
            txt = msg.caption if msg.photo else (msg.text or "")
            if msg.photo:
                f = await msg.photo[-1].get_file()
                pbytes = bytes(await f.download_as_bytearray())
            elif not txt:
                return await msg.reply_text("❌ Send text or a photo.")
            await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pbytes)
            return await msg.reply_text("✅ <b>Message sent to the Developer!</b> They will reply right here soon.", parse_mode="HTML")

        # 2) Secret Anonymous Message & Confession
        if state.startswith("sec_send_") and template == "secret":
            target_uid = int(state.split("_")[2])
            vip_states.pop((bot_id, uid), None)
            kb = InlineKeyboardMarkup([[cbtn("💬 Reply Anonymously", callback_data=f"sec_rep_{uid}", style="success")]])
            try:
                if msg.photo:
                    await context.bot.send_photo(chat_id=target_uid, photo=msg.photo[-1].file_id, caption=f"🤫 <b>New Anonymous Message:</b>\n\n{html.escape(msg.caption or '')}", parse_mode="HTML", reply_markup=kb)
                elif msg.text:
                    await context.bot.send_message(chat_id=target_uid, text=f"🤫 <b>New Anonymous Message:</b>\n\n{html.escape(msg.text)}", parse_mode="HTML", reply_markup=kb)
                else:
                    return await msg.reply_text("❌ Only text or photo allowed.")
                return await msg.reply_text("✅ <b>Secret message delivered anonymously!</b>", parse_mode="HTML")
            except TelegramError:
                return await msg.reply_text("❌ Could not deliver (user may have blocked the bot).")

        if state == "send_confess" and template == "secret" and msg.text:
            vip_states.pop((bot_id, uid), None)
            db_query("INSERT INTO vip_confessions (bot_id, user_id, text) VALUES (?, ?, ?)", (bot_id, uid, msg.text))
            cid = db_query("SELECT MAX(conf_id) FROM vip_confessions WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([[
                cbtn("✅ Approve & Post", callback_data=f"vcf_ok_{cid}", style="success"),
                cbtn("❌ Reject", callback_data=f"vcf_no_{cid}", style="danger")
            ]])
            try:
                await context.bot.send_message(chat_id=owner_id, text=f"💌 <b>New Confession #{cid}</b>\n\n{html.escape(msg.text)}", parse_mode="HTML", reply_markup=kb)
            except TelegramError:
                pass
            return await msg.reply_text("✅ Confession submitted anonymously for approval!")

        # 3) Form Filling
        if state == "filling_form" and template == "form" and msg.text:
            sess = vip_form_sess.get((bot_id, uid))
            if not sess:
                vip_states.pop((bot_id, uid), None)
                return
            sess["ans"].append(msg.text.strip())
            sess["idx"] += 1
            if sess["idx"] < len(sess["qs"]):
                i = sess["idx"]
                return await msg.reply_text(f"📝 <b>Question {i+1}/{len(sess['qs'])}:</b>\n\n{html.escape(sess['qs'][i])}", parse_mode="HTML", reply_markup=cancel_kb("v_home"))
            vip_states.pop((bot_id, uid), None)
            vip_form_sess.pop((bot_id, uid), None)
            summary = "\n".join(f"<b>Q{i+1}:</b> {html.escape(q)}\n<b>A:</b> {html.escape(a)}" for i, (q, a) in enumerate(zip(sess["qs"], sess["ans"])))
            fname = update.effective_user.first_name or "Applicant"
            db_query("INSERT INTO vip_forms (bot_id, user_id, user_name, answers) VALUES (?, ?, ?, ?)", (bot_id, uid, fname, summary))
            aid = db_query("SELECT MAX(app_id) FROM vip_forms WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([
                [cbtn("✅ Approve", callback_data=f"vfm_acc_{aid}", style="success"),
                 cbtn("❌ Reject", callback_data=f"vfm_rej_{aid}", style="danger")],
                [cbtn("💬 Reply Applicant", callback_data=f"vfm_rep_{aid}", style="primary")]
            ])
            try:
                await context.bot.send_message(chat_id=owner_id, text=f"📝 <b>New Application #{aid}</b>\n👤 {html.escape(fname)} | <code>{uid}</code>\n━━━━━━━━━━\n{summary}", parse_mode="HTML", reply_markup=kb)
            except TelegramError:
                pass
            return await msg.reply_text(f"✅ <b>Application #{aid} Submitted!</b> You'll be notified here once reviewed.", parse_mode="HTML")

        # ---- OWNER ONLY INPUTS ----
        if not is_admin(uid):
            return

        if state == "set_wel" and msg.text:
            vip_states.pop((bot_id, uid), None)
            db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (msg.text, bot_id))
            return await msg.reply_text("✅ Start welcome message updated!", reply_markup=admin_kb())

        if state == "set_ban":
            vip_states.pop((bot_id, uid), None)
            if msg.animation:
                db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
            elif msg.video:
                db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
            elif msg.photo:
                db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            else:
                return await msg.reply_text("❌ Please send a Photo, GIF, or Video.", reply_markup=cancel_kb())
            return await msg.reply_text("✅ VIP Start Banner saved!", reply_markup=admin_kb())

        if state == "bcast":
            vip_states.pop((bot_id, uid), None)
            users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
            sent, failed = 0, 0
            st = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
            for (tid,) in users:
                try:
                    await context.bot.copy_message(chat_id=tid, from_chat_id=msg.chat_id, message_id=msg.message_id)
                    sent += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    failed += 1
            return await st.edit_text(f"✅ Broadcast Done!\n✔️ Sent: {sent} | ❌ Failed: {failed}")

        if state.startswith("rep_user_"):
            tid = int(state.split("_")[2])
            vip_states.pop((bot_id, uid), None)
            try:
                if msg.text:
                    await context.bot.send_message(chat_id=tid, text=f"📩 <b>Message from Owner:</b>\n\n{html.escape(msg.text)}", parse_mode="HTML")
                else:
                    await context.bot.copy_message(chat_id=tid, from_chat_id=msg.chat_id, message_id=msg.message_id)
                return await msg.reply_text("✅ Reply delivered!")
            except Exception as e:
                return await msg.reply_text(f"❌ Failed: {e}")

        # Guard wizard inputs
        if state == "g_badwords" and msg.text:
            vip_states.pop((bot_id, uid), None)
            kv_set(db_query, bot_id, "badwords", msg.text.strip().lower())
            return await msg.reply_text("✅ Bad-word list updated!", reply_markup=admin_kb())

        if state == "g_wel" and msg.text:
            vip_states.pop((bot_id, uid), None)
            kv_set(db_query, bot_id, "g_welcome", msg.text)
            return await msg.reply_text("✅ Group welcome text saved!", reply_markup=admin_kb())

        if state == "g_btn_lbl" and msg.text:
            vip_drafts[(bot_id, uid)] = {"lbl": msg.text.strip()}
            vip_states[(bot_id, uid)] = "g_btn_url"
            return await msg.reply_text("🔗 <b>Step 2/3 — Button Link</b>\n\nSend the full URL (starting with <code>https://</code>):", parse_mode="HTML", reply_markup=cancel_kb("va_gbtn"))

        if state == "g_btn_url" and msg.text:
            url = msg.text.strip()
            if not url.startswith(("http://", "https://")):
                return await msg.reply_text("❌ Link must start with <code>https://</code>", parse_mode="HTML", reply_markup=cancel_kb("va_gbtn"))
            vip_drafts[(bot_id, uid)]["url"] = url
            vip_states.pop((bot_id, uid), None)
            ckb = InlineKeyboardMarkup([
                [cbtn("🟢 Green", callback_data="vg_col_success", style="success"),
                 cbtn("🔵 Blue", callback_data="vg_col_primary", style="primary"),
                 cbtn("🔴 Red", callback_data="vg_col_danger", style="danger")]
            ])
            return await msg.reply_text("🎨 <b>Step 3/3 — Choose Button Color:</b>", parse_mode="HTML", reply_markup=ckb)

        # Giveaway wizard inputs
        if state == "gw_prize" and msg.text:
            vip_drafts[(bot_id, uid)] = {"prize": msg.text.strip()}
            vip_states.pop((bot_id, uid), None)
            return await msg.reply_text(
                f"🏆 <b>Step 2/2 — Select Number of Winners</b>\n🎁 Prize: <b>{html.escape(msg.text.strip())}</b>\n\n👇 Tap a button below:",
                parse_mode="HTML", reply_markup=gw_winners_kb()
            )

        if state == "gw_custom_cnt" and msg.text:
            if not msg.text.strip().isdigit() or int(msg.text.strip()) < 1:
                return await msg.reply_text("❌ Send a valid number (1 or more).", reply_markup=cancel_kb())
            d = vip_drafts.pop((bot_id, uid), None)
            vip_states.pop((bot_id, uid), None)
            if d:
                return await finalize_giveaway(msg, context.bot.username, d["prize"], int(msg.text.strip()), is_cb=False)

        # Shop wizard inputs
        if state == "sh_name" and msg.text:
            vip_drafts[(bot_id, uid)] = {"name": msg.text.strip()}
            vip_states.pop((bot_id, uid), None)
            return await msg.reply_text(
                f"💰 <b>Step 2/4 — Select Price</b>\n🛍 Item: <b>{html.escape(msg.text.strip())}</b>\n\n👇 Pick a price button below:",
                parse_mode="HTML", reply_markup=shop_price_kb()
            )

        if state == "sh_custom_pr" and msg.text:
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return
            d["price"] = msg.text.strip()
            vip_states[(bot_id, uid)] = "sh_desc"
            return await msg.reply_text(
                f"📝 <b>Step 3/4 — Product Description</b>\n🛍 {html.escape(d['name'])} • <b>{html.escape(d['price'])}</b>\n\nSend a short description (or tap Skip):",
                parse_mode="HTML", reply_markup=cancel_kb("va_panel", [cbtn("⏭ Skip Description", callback_data="vsh_skipdesc", style="primary")])
            )

        if state == "sh_desc" and msg.text:
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return
            d["details"] = msg.text.strip()
            vip_states[(bot_id, uid)] = "sh_photo"
            return await msg.reply_text(
                "🖼 <b>Step 4/4 — Product Photo</b>\n\nSend a photo of the product, or tap below to save without a photo:",
                parse_mode="HTML", reply_markup=cancel_kb("va_panel", [cbtn("⏭ Save Without Photo", callback_data="vsh_nophoto", style="success")])
            )

        if state == "sh_photo":
            if msg.photo:
                return await finalize_product(msg, uid, msg.photo[-1].file_id, is_cb=False)
            return await msg.reply_text("❌ Please send a Photo or tap Save Without Photo.", reply_markup=cancel_kb("va_panel", [cbtn("⏭ Save Without Photo", callback_data="vsh_nophoto", style="success")]))

        # Post Builder wizard inputs
        if state == "pb_ch" and msg.text:
            vip_states.pop((bot_id, uid), None)
            ch = norm_chat(msg.text)
            kv_set(db_query, bot_id, "pub_channel", ch)
            return await msg.reply_text(f"✅ Target channel set to <code>{ch}</code>!", parse_mode="HTML", reply_markup=admin_kb())

        if state == "pb_media":
            if msg.photo:
                vip_drafts[(bot_id, uid)] = {"mtype": "photo", "fid": msg.photo[-1].file_id, "text": msg.caption or "", "btn_rows": []}
            elif msg.video:
                vip_drafts[(bot_id, uid)] = {"mtype": "video", "fid": msg.video.file_id, "text": msg.caption or "", "btn_rows": []}
            elif msg.text:
                vip_drafts[(bot_id, uid)] = {"mtype": "text", "fid": "", "text": msg.text, "btn_rows": []}
            else:
                return await msg.reply_text("❌ Send a Photo, Video, or Text.", reply_markup=cancel_kb())
            vip_states.pop((bot_id, uid), None)
            txt, kb = pb_builder_view(uid)
            return await msg.reply_text(txt, parse_mode="HTML", reply_markup=kb)

        if state == "pb_blbl" and msg.text:
            d = vip_drafts.get((bot_id, uid))
            if not d:
                return
            d["tmp_btn"] = {"text": msg.text.strip()}
            vip_states[(bot_id, uid)] = "pb_burl"
            return await msg.reply_text("🔗 <b>New Button — Step 2/3</b>\n\nSend the Button URL (starting with <code>https://</code>):", parse_mode="HTML", reply_markup=cancel_kb("vpb_menu"))

        if state == "pb_burl" and msg.text:
            url = msg.text.strip()
            if not url.startswith(("http://", "https://")):
                return await msg.reply_text("❌ URL must start with <code>https://</code>", parse_mode="HTML", reply_markup=cancel_kb("vpb_menu"))
            d = vip_drafts.get((bot_id, uid))
            if not d or "tmp_btn" not in d:
                return
            d["tmp_btn"]["url"] = url
            vip_states.pop((bot_id, uid), None)
            ckb = InlineKeyboardMarkup([
                [cbtn("🟢 Green", callback_data="vpb_col_success", style="success"),
                 cbtn("🔵 Blue", callback_data="vpb_col_primary", style="primary"),
                 cbtn("🔴 Red", callback_data="vpb_col_danger", style="danger")],
                [cbtn("❌ Cancel", callback_data="vpb_menu", style="danger")]
            ])
            return await msg.reply_text("🎨 <b>New Button — Step 3/3</b>\n\nPick the button color:", parse_mode="HTML", reply_markup=ckb)

        # Secret channel
        if state == "set_confch" and msg.text:
            vip_states.pop((bot_id, uid), None)
            ch = norm_chat(msg.text)
            kv_set(db_query, bot_id, "confess_channel", ch)
            return await msg.reply_text(f"✅ Confession channel set: <code>{ch}</code>", parse_mode="HTML", reply_markup=admin_kb())

        # Form single question add
        if state == "add_q" and msg.text:
            vip_states.pop((bot_id, uid), None)
            raw_q = kv_get(db_query, bot_id, "questions", "")
            qs = [x.strip() for x in raw_q.splitlines() if x.strip()]
            qs.append(msg.text.strip())
            kv_set(db_query, bot_id, "questions", "\n".join(qs))
            txt, kb = form_qs_view()
            return await msg.reply_text(f"✅ Question added!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        # Scheduler wizard inputs
        if state == "sc_ch" and msg.text:
            vip_states.pop((bot_id, uid), None)
            ch = norm_chat(msg.text)
            kv_set(db_query, bot_id, "sched_channel", ch)
            return await msg.reply_text(f"✅ Scheduler channel set to <code>{ch}</code>!", parse_mode="HTML", reply_markup=admin_kb())

        if state == "sc_media":
            if msg.photo:
                vip_drafts[(bot_id, uid)] = {"mtype": "photo", "fid": msg.photo[-1].file_id, "text": msg.caption or ""}
            elif msg.video:
                vip_drafts[(bot_id, uid)] = {"mtype": "video", "fid": msg.video.file_id, "text": msg.caption or ""}
            elif msg.document:
                vip_drafts[(bot_id, uid)] = {"mtype": "document", "fid": msg.document.file_id, "text": msg.caption or ""}
            elif msg.text:
                vip_drafts[(bot_id, uid)] = {"mtype": "text", "fid": "", "text": msg.text}
            else:
                return await msg.reply_text("❌ Send a Photo, Video, Document, or Text.", reply_markup=cancel_kb())
            vip_states.pop((bot_id, uid), None)
            return await msg.reply_text("⏱ <b>Step 2/3 — Select Delay Time</b>\n\n👇 Choose when this post should go live:", parse_mode="HTML", reply_markup=sched_delay_kb())

    # ---- GROUP GUARD HANDLERS ----
    async def v_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not msg.new_chat_members:
            return
        gtitle = html.escape(msg.chat.title or "the Group")
        tpl = kv_get(db_query, bot_id, "g_welcome", "👋 Welcome <b>{name}</b> to <b>{group}</b>!")
        blbl = kv_get(db_query, bot_id, "g_btn_text", "")
        burl = kv_get(db_query, bot_id, "g_btn_url", "")
        bcol = kv_get(db_query, bot_id, "g_btn_style", "success")
        kb = InlineKeyboardMarkup([[cbtn(blbl, url=burl, style=bcol)]]) if (blbl and burl) else None
        bt, bid = get_banner()
        for mem in msg.new_chat_members:
            if mem.is_bot:
                continue
            txt = tpl.replace("{name}", html.escape(mem.first_name or "Friend")).replace("{group}", gtitle)
            await send_vip_media(msg, txt, kb, bt, bid)

    async def v_group_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not msg.from_user or msg.from_user.is_bot:
            return
        uid = msg.from_user.id
        if is_admin(uid):
            return
        try:
            cm = await context.bot.get_chat_member(msg.chat_id, uid)
            if cm.status in ("administrator", "creator"):
                return
        except TelegramError:
            pass

        body = (msg.text or msg.caption or "").lower()
        violated = None

        if kv_get(db_query, bot_id, "antilink", "1") == "1":
            has_ent = any(e.type in ("url", "text_link") for e in (msg.entities or []) + (msg.caption_entities or []))
            if has_ent or re.search(r"(https?://|t\.me/|www\.)", body):
                violated = "Links are not allowed here."

        if not violated:
            bwords = [w.strip() for w in kv_get(db_query, bot_id, "badwords", "").split(",") if w.strip()]
            if any(w in body for w in bwords):
                violated = "Restricted words are not allowed."

        if violated:
            try:
                await msg.delete()
                w = await context.bot.send_message(chat_id=msg.chat_id, text=f"🛡 {html.escape(msg.from_user.first_name or 'User')}: {violated}")
                await asyncio.sleep(5)
                await w.delete()
            except TelegramError:
                pass

    app.add_handler(CommandHandler("start", v_start))
    app.add_handler(CommandHandler(["developer", "about_developer"], v_developer))
    app.add_handler(CommandHandler("admin", v_admin_cmd))
    app.add_handler(CommandHandler("cancel", v_cancel))
    app.add_handler(CallbackQueryHandler(v_callback))
    if template == "guard":
        app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.StatusUpdate.NEW_CHAT_MEMBERS, v_new_members))
        app.add_handler(MessageHandler(filters.ChatType.GROUPS & ~filters.StatusUpdate.ALL, v_group_msg))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.ALL & ~filters.COMMAND, v_messages))
