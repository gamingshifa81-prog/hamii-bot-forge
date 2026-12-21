import asyncio, html, re, sqlite3, time
from urllib.parse import quote
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
gv_states, gv_proof, gv_locks = {}, {}, {}
def _gv_lock(k):
    if k not in gv_locks: gv_locks[k] = asyncio.Lock()
    return gv_locks[k]

_SC = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
)
def sc(t: str) -> str:
    return (t or "").translate(_SC)

AUTO_PHOTO_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
    "  ✦ <b>ᴘʜᴏᴛᴏ ɴᴀᴍᴇ ᴇᴅɪᴛ</b> ✦\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
    "<b>Want this aesthetic photo edited with your name?</b>\n\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Submit Your Name</b> below\n"
    "▸ <b>Step 2:</b> Type &amp; send your name in the bot\n"
    "▸ <b>Step 3:</b> Your custom name edit will be created for you"
    "</blockquote>\n\n"
    "✨ <i>Free custom name edits for everyone — no voting required!</i>\n"
    "👇 <b>Tap below to drop your name:</b>"
)


AUTO_PHOTO_VOTE_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
    "  ✦ <b>ᴘʀᴇᴍɪᴜᴍ ᴘʜᴏᴛᴏ ɢɪᴠᴇᴀᴡᴀʏ</b> ✦\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
    "<b>Want to win this exclusive premium photo edit with your name?</b>\n\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Participate Now</b> below\n"
    "▸ <b>Step 2:</b> Submit your name in the bot\n"
    "▸ <b>Step 3:</b> Share your voting card &amp; collect the most votes"
    "</blockquote>\n\n"
    "🏆 <i>Highest voted participant wins this premium photo edit!</i>\n"
    "👇 <b>Tap below to enter for free:</b>"
)

AUTO_VIDEO_VOTE_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
    "  ✦ <b>ᴠɪᴅᴇᴏ &amp; xᴍʟ ɢɪᴠᴇᴀᴡᴀʏ</b> ✦\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
    "<b>Ready to win this exclusive video edit &amp; XML preset?</b>\n\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Participate Now</b> below\n"
    "▸ <b>Step 2:</b> Submit your name in the bot\n"
    "▸ <b>Step 3:</b> Share your voting card &amp; collect the most votes"
    "</blockquote>\n\n"
    "🏆 <i>Highest voted participant wins the official giveaway!</i>\n"
    "👇 <b>Tap below to enter for free:</b>"
)

AUTO_VIDEO_EDIT_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
    "  ✦ <b>ᴠɪᴅᴇᴏ ɴᴀᴍᴇ ᴇᴅɪᴛ</b> ✦\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
    "<b>Want this video edited with your custom name?</b>\n\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Submit Your Name</b> below\n"
    "▸ <b>Step 2:</b> Enter your name in the bot\n"
    "▸ <b>Step 3:</b> Receive your custom edited video soon"
    "</blockquote>\n\n"
    "✨ <i>Drop your name now — no voting required!</i>\n"
    "👇 <b>Tap below to submit:</b>"
)

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="gv_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def init_giveaway_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS gv_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT 'HAMII GIVEAWAY PRO',
            ch_id TEXT DEFAULT '', ch_title TEXT DEFAULT '',
            ch_user TEXT DEFAULT '', ch_link TEXT DEFAULT '',
            active_ev INTEGER DEFAULT 0, req_join INTEGER DEFAULT 1,
            open_join INTEGER DEFAULT 1, open_vote INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS gv_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER,
            title TEXT DEFAULT 'PHOTO NAME EDIT', media_type TEXT DEFAULT 'photo',
            file_id TEXT DEFAULT '', caption TEXT DEFAULT '',
            ch_msg_id INTEGER DEFAULT 0, vote_enabled INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active', winner_uid INTEGER DEFAULT 0,
            winner_name TEXT DEFAULT '', created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS gv_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER,
            event_id INTEGER, user_id INTEGER, name TEXT,
            username TEXT DEFAULT '', ch_msg_id INTEGER DEFAULT 0,
            votes INTEGER DEFAULT 0, delivered INTEGER DEFAULT 0,
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS gv_votes (
            bot_id INTEGER, event_id INTEGER, entry_id INTEGER, voter_id INTEGER,
            PRIMARY KEY (bot_id, entry_id, voter_id)
        );
        """)
        for tbl, cols in (
            ("gv_events", (("vote_enabled", "INTEGER DEFAULT 0"), ("winner_uid", "INTEGER DEFAULT 0"), ("winner_name", "TEXT DEFAULT ''"))),
            ("gv_entries", (("delivered", "INTEGER DEFAULT 0"),)),
        ):
            ex = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            for col, ddl in cols:
                if col not in ex:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")
        conn.commit()

def _post_url(ch_id: str, ch_user: str, msg_id: int) -> str:
    if not msg_id: return ""
    if ch_user: return f"https://t.me/{ch_user.lstrip('@')}/{msg_id}"
    cid = str(ch_id).replace("-100", "")
    return f"https://t.me/c/{cid}/{msg_id}" if cid.isdigit() else ""

def build_entry_card(ev_title: str, entry_id: int, name: str, votes: int, bot_uname: str, ev_id: int, vote_on: bool = False, closed: bool = False, delivered: bool = False):
    if vote_on:
        st = "🔒 Voting is now closed." if closed else "👇 Tap Vote below to support! (Channel join required)"
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  ✦ <b>{html.escape(sc(ev_title))}</b> ✦\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "<blockquote>"
            f"▸ <b>Participant:</b> {html.escape(name)}\n"
            f"▸ <b>Entry No:</b> <code>#{entry_id}</code>\n"
            f"▸ <b>Total Votes:</b> <code>{votes}</code>"
            "</blockquote>\n\n"
            f"<i>{st}</i>"
        )
        rows = [[cbtn(f"❤️ Vote ({votes})", f"gv_v_{entry_id}", style="success")]]
        if not closed:
            rows.append([cbtn("🚀 Participate Now", url=f"https://t.me/{bot_uname}?start=join_{ev_id}", style="primary")])
        return txt, InlineKeyboardMarkup(rows)

    st_val = "✅ Custom Edit Delivered!" if delivered else "⏳ Queued for Custom Edit"
    txt = (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        f"  ✦ <b>{html.escape(sc(ev_title))}</b> ✦\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
        "<blockquote>"
        f"▸ <b>Name:</b> {html.escape(name)}\n"
        f"▸ <b>Request No:</b> <code>#{entry_id}</code>\n"
        f"▸ <b>Status:</b> {st_val}"
        "</blockquote>\n\n"
        "👇 <i>Want your name edited too? Tap below:</i>"
    )
    rows = [[cbtn("🚀 Submit Your Name", url=f"https://t.me/{bot_uname}?start=join_{ev_id}", style="success")]]
    return txt, InlineKeyboardMarkup(rows)


def build_delivered_card(name: str, entry_id: int, ev_id: int, bot_uname: str, is_vid: bool = False):
    hdr = "ᴄᴜsᴛᴏᴍ ᴠɪᴅᴇᴏ ᴇᴅɪᴛ" if is_vid else "ᴄᴜsᴛᴏᴍ ɴᴀᴍᴇ ᴇᴅɪᴛ"
    txt = (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        f"  ✦ <b>{hdr}</b> ✦\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
        "<blockquote>"
        f"▸ <b>Name:</b> <b>{html.escape(name)}</b>\n"
        f"▸ <b>Request No:</b> <code>#{entry_id}</code>"
        "</blockquote>\n\n"
        "👇 <i>Want your name edited too? Tap below:</i>"
    )
    kb = InlineKeyboardMarkup([[cbtn("🚀 Submit Your Name", url=f"https://t.me/{bot_uname}?start=join_{ev_id}", style="success")]])
    return txt, kb

async def render_gv(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation or msg.document:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError as e:
            if "not modified" in str(e).lower(): return
            try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass

def attach_giveaway_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, ch_id, ch_title, ch_user, ch_link, active_ev, req_join, open_join, open_vote FROM gv_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO gv_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "HAMII GIVEAWAY PRO", "ch_id": "", "ch_title": "", "ch_user": "", "ch_link": "", "ev": 0, "req": 1, "oj": 1, "ov": 1}
        return {"name": r[0] or "HAMII GIVEAWAY PRO", "ch_id": r[1] or "", "ch_title": r[2] or "", "ch_user": r[3] or "", "ch_link": r[4] or "", "ev": int(r[5] or 0), "req": int(r[6] if r[6] is not None else 1), "oj": int(r[7] if r[7] is not None else 1), "ov": int(r[8] if r[8] is not None else 1)}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    async def is_member(bot, cfg: dict, uid: int) -> bool:
        if not cfg["req"] or not cfg["ch_id"]: return True
        try:
            cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
            m = await bot.get_chat_member(cid, uid)
            if m.status in ("left", "kicked"): return False
            if m.status == "restricted" and not getattr(m, "is_member", False): return False
            return True
        except Exception:
            return True

    def home_view(user):
        cfg = get_cfg()
        ev = db_query("SELECT id, title, vote_enabled, status FROM gv_events WHERE bot_id=? AND id=?", (bot_id, cfg["ev"]), one=True) if cfg["ev"] else None
        ev_s = f"🟢 <b>{html.escape(ev[1])}</b> ({'Voting' if ev[2] else 'Name Edit'})" if (ev and ev[3] == "active") else "⚪ No active event right now"
        ch_s = html.escape(cfg["ch_title"] or cfg["ch_user"] or "Not Connected")
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  ✦ <b>{html.escape(sc(cfg['name']))}</b> ✦\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"📢 <b>Channel:</b> {ch_s}\n"
            f"🎁 <b>Active Event:</b> {ev_s}\n\n"
            "👇 <i>Submit your name for custom edits or vote in live video giveaways!</i>\n"
            "⚡ <i>Coded by HAMII FORGE • @hamiitech</i>"
        )
        rows = []
        if ev and ev[3] == "active":
            lbl = "🚀 Participate Now" if ev[2] else "🚀 Submit Your Name"
            rows.append([cbtn(lbl, f"gv_join_{ev[0]}", style="success")])
        if ev and ev[2]:
            rows.append([cbtn("🏆 Live Leaderboard", "gv_top", style="primary"), cbtn("📩 Contact Admin", "c_contact_dev", style="primary")])
        else:
            rows.append([cbtn("📩 Contact Admin", "c_contact_dev", style="primary")])
        if cfg["ch_link"]: rows.append([cbtn("📢 Open Channel", url=cfg["ch_link"], style="primary")])
        if is_admin(user.id): rows.append([cbtn("👑 Admin Panel", "gva_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        ev = db_query("SELECT id, title, vote_enabled, status FROM gv_events WHERE bot_id=? AND id=?", (bot_id, cfg["ev"]), one=True) if cfg["ev"] else None
        ec = db_query("SELECT COUNT(*) FROM gv_entries WHERE bot_id=? AND event_id=?", (bot_id, cfg["ev"]), one=True)[0] if cfg["ev"] else 0
        pd = db_query("SELECT COUNT(*) FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0", (bot_id, cfg["ev"]), one=True)[0] if cfg["ev"] else 0
        vc = db_query("SELECT COUNT(*) FROM gv_votes WHERE bot_id=? AND event_id=?", (bot_id, cfg["ev"]), one=True)[0] if cfg["ev"] else 0
        ch_tag = ("🌐 Public" if cfg["ch_user"] else "🔒 Private") if cfg["ch_id"] else ""
        ch_s = f"{html.escape(cfg['ch_title'] or cfg['ch_id'])} ({ch_tag})" if cfg["ch_id"] else "🔴 Not Connected"
        ev_mode = ("❤️ Voting ON" if ev[2] else "✨ Name Edit (No Vote)") if ev else "None"
        txt = (
            "👑 <b>GIVEAWAY &amp; EDIT PRO — ADMIN</b>\n\n"
            f"📢 <b>Channel:</b> {ch_s}\n"
            f"🔗 <b>Join Link:</b> {'🟢 Set' if cfg['ch_link'] else '🔴 Missing'} | 👥 <b>Users:</b> {uc}\n"
            f"🎁 <b>Event:</b> <code>#{cfg['ev'] or 'None'}</code> ({ev_mode})\n"
            f"🎫 <b>Names:</b> {ec} (⏳ Pending: {pd}) | ❤️ <b>Votes:</b> {vc}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("📢 Connect Channel", "gva_ch", style="primary"), cbtn("🔗 Set Invite Link", "gva_link", style="primary")],
            [cbtn("🎬 Post Photo / Video to Channel", "gva_post_menu", style="success")],
            [cbtn(f"📦 Bulk Upload Edits ({pd})", "gva_bulk", style="success")],
            [cbtn(f"📋 Name Requests ({pd})", "gva_queue", style="primary"), cbtn("🏆 Leaderboard", "gv_top", style="primary")],
            [cbtn("🏁 Announce Winner (Vote)", "gva_win", style="danger"), cbtn("🎁 Send Winner Prize", "gva_prize", style="success")],
            [cbtn(f"🎯 Entries: {'OPEN' if cfg['oj'] else 'PAUSED'}", "gva_oj", style="success" if cfg["oj"] else "danger"), cbtn(f"❤️ Voting: {'OPEN' if cfg['ov'] else 'PAUSED'}", "gva_ov", style="success" if cfg["ov"] else "danger")],
            [cbtn(f"🔒 Must-Join: {'ON' if cfg['req'] else 'OFF'}", "gva_req", style="primary"), cbtn("🏷 Bot Name", "gva_name", style="primary")],
            [cbtn("🖼 Start Banner", "gva_ban", style="primary"), cbtn("📢 Broadcast", "gva_bc", style="success")],
            [cbtn("◀️ Home", "gv_home", style="danger")],
        ])
        return txt, kb

    def top_view():
        cfg = get_cfg()
        if not cfg["ev"]: return "📭 No active giveaway right now.", InlineKeyboardMarkup([[cbtn("◀️ Home", "gv_home", style="danger")]])
        rows = db_query("SELECT id, name, votes, ch_msg_id FROM gv_entries WHERE bot_id=? AND event_id=? ORDER BY votes DESC, id ASC LIMIT 10", (bot_id, cfg["ev"]), fetch=True)
        if not rows: return "🏆 <b>ʟɪᴠᴇ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ  •  ᴛᴏᴘ 10</b>\n\nNo entries submitted yet.", InlineKeyboardMarkup([[cbtn("◀️ Home", "gv_home", style="danger")]])
        medals = ("🥇", "🥈", "🥉")
        lines = []
        for idx, (eid, nm, vt, mid) in enumerate(rows):
            ic = medals[idx] if idx < 3 else f"<b>{idx + 1}.</b>"
            url = _post_url(cfg["ch_id"], cfg["ch_user"], mid)
            nm_s = f'<a href="{url}">{html.escape(nm)}</a>' if url else html.escape(nm)
            lines.append(f"{ic} {nm_s} — <b>{vt}</b> ❤️")
        return "🏆 <b>ʟɪᴠᴇ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ  •  ᴛᴏᴘ 10</b>\n\n" + "\n".join(lines), InlineKeyboardMarkup([[cbtn("🔄 Refresh", "gv_top", style="success"), cbtn("🏠 Home", "gv_home", style="danger")]])

    def queue_view():
        cfg = get_cfg()
        if not cfg["ev"]: return "📭 No active event yet.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]])
        rows = db_query("SELECT id, name, delivered FROM gv_entries WHERE bot_id=? AND event_id=? ORDER BY delivered ASC, id ASC LIMIT 25", (bot_id, cfg["ev"]), fetch=True)
        if not rows: return "📋 <b>NAME REQUESTS</b>\n\nNo names submitted yet.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]])
        btns = [[cbtn(f"{'✅' if dlv else '⏳'} #{eid} · {nm[:22]}", f"gva_dlv_{eid}", style="primary" if dlv else "success")] for eid, nm, dlv in rows]
        btns.append([cbtn("📦 Bulk Upload All (Ek Saath)", "gva_bulk", style="success")])
        btns.append([cbtn("🔄 Refresh", "gva_queue", style="primary"), cbtn("◀️ Panel", "gva_panel", style="danger")])
        return f"📋 <b>NAME REQUESTS ({len(rows)})</b>\n\n👇 <i>Tap any name to send their edited Photo / Video directly:</i>", InlineKeyboardMarkup(btns)

    async def start_join_flow(msg, bot, uid: int, ev_id: int):
        cfg = get_cfg()
        ev = db_query("SELECT id, title, vote_enabled, status FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True)
        if not ev or ev[3] != "active":
            return await msg.reply_html("🔒 This event has ended!", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "gv_home", style="primary")]]))
        if not cfg["oj"] and not is_admin(uid):
            return await msg.reply_html("⏸ New submissions are currently paused.")
        if not await is_member(bot, cfg, uid):
            rows = []
            if cfg["ch_link"]: rows.append([cbtn(f"📢 Join {cfg['ch_title'][:22] or 'Channel'}", url=cfg["ch_link"], style="success")])
            rows.append([cbtn("✅ Joined — Continue", f"gv_join_{ev_id}", style="primary")])
            return await msg.reply_html("🔒 <b>Channel Join Required!</b>\n\nJoin the channel first, then tap <b>✅ Joined — Continue</b>:", reply_markup=InlineKeyboardMarkup(rows))
        ex = db_query("SELECT id, name, votes, ch_msg_id FROM gv_entries WHERE bot_id=? AND event_id=? AND user_id=?", (bot_id, ev_id, uid), one=True)
        if ex:
            url = _post_url(cfg["ch_id"], cfg["ch_user"], ex[3])
            kb = InlineKeyboardMarkup([[cbtn("📢 View My Post in Channel", url=url, style="success")]] if url else [[cbtn("🏠 Home", "gv_home", style="primary")]])
            extra = f" | ❤️ <b>Votes:</b> <code>{ex[2]}</code>" if ev[2] else ""
            return await msg.reply_html(f"✅ <b>You are already registered!</b>\n\n👤 <b>Name:</b> {html.escape(ex[1])}\n🎫 <b>Entry:</b> <code>#{ex[0]}</code>{extra}", reply_markup=kb)
        gv_states[(bot_id, uid)] = f"enter_name_{ev_id}"
        note = "Your voting card will be posted to the channel automatically!" if ev[2] else "Your name will be added to the channel & custom edit queue!"
        await msg.reply_html(f"✦ <b>{html.escape(sc(ev[1]))}</b> ✦\n\n✍️ <b>Send your Name below:</b>\n<i>{note}</i>", reply_markup=cancel_kb("gv_home"))

    async def open_vote_dm(msg, bot, uid: int, eid: int):
        cfg = get_cfg()
        en = db_query("SELECT event_id, name, votes, ch_msg_id FROM gv_entries WHERE bot_id=? AND id=?", (bot_id, eid), one=True)
        if not en: return await msg.reply_html("❌ Entry not found!")
        ev = db_query("SELECT title, vote_enabled, status, media_type, file_id FROM gv_events WHERE bot_id=? AND id=?", (bot_id, en[0]), one=True)
        if not ev or ev[2] != "active" or not ev[1]: return await msg.reply_html("🔒 Voting is closed for this entry.")
        if not await is_member(bot, cfg, uid):
            rows = []
            if cfg["ch_link"]: rows.append([cbtn(f"📢 Join {cfg['ch_title'][:22] or 'Channel'}", url=cfg["ch_link"], style="success")])
            rows.append([cbtn("✅ Joined — Vote Now", f"gv_open_{eid}", style="primary")])
            return await msg.reply_html("🔒 <b>Channel Join Required!</b>\n\nJoin the channel first, then tap <b>✅ Joined — Vote Now</b>:", reply_markup=InlineKeyboardMarkup(rows))
        ctxt, _ = build_entry_card(ev[0], eid, en[1], en[2], bot.username, en[0], vote_on=True, closed=False)
        purl = _post_url(cfg["ch_id"], cfg["ch_user"], en[3])
        rows = [[cbtn(f"❤️ Vote ({en[2]})", f"gv_v_{eid}", style="success")]]
        if purl: rows.append([cbtn("📢 Open Post in Channel", url=purl, style="primary")])
        rows.append([cbtn("🚀 Participate Now", f"gv_join_{en[0]}", style="primary")])
        kb = InlineKeyboardMarkup(rows)
        if ev[3] == "photo" and ev[4]: return await msg.reply_photo(ev[4], caption=ctxt, parse_mode="HTML", reply_markup=kb)
        if ev[3] == "video" and ev[4]: return await msg.reply_video(ev[4], caption=ctxt, parse_mode="HTML", reply_markup=kb)
        if ev[3] == "animation" and ev[4]: return await msg.reply_animation(ev[4], caption=ctxt, parse_mode="HTML", reply_markup=kb)
        return await msg.reply_html(ctxt, reply_markup=kb)

    async def gv_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        u = update.effective_user; uid = u.id; gv_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        if context.args:
            a = context.args[0]
            if a.startswith("join_") and a[5:].isdigit(): return await start_join_flow(update.message, context.bot, uid, int(a[5:]))
            if a.startswith("vote_") and a[5:].isdigit(): return await open_vote_dm(update.message, context.bot, uid, int(a[5:]))
        txt, kb = home_view(u); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_html(txt, reply_markup=kb)

    async def gv_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        gv_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view(); await update.message.reply_html(txt, reply_markup=kb)

    async def gv_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_html(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Coded By:</b> HAMII FORGE (@hamiitech)\n🤖 <b>Cloner:</b> @{master_uname}\n👑 <b>Dev:</b> @{md}", reply_markup=footer(colored=True, in_bot_dev=True))

    async def gv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        cfg = get_cfg()

        if data.startswith("gv_v_"):
            eid = int(data[5:])
            en = db_query("SELECT event_id, name, votes, ch_msg_id FROM gv_entries WHERE bot_id=? AND id=?", (bot_id, eid), one=True)
            if not en: return await q.answer("❌ Entry not found!", show_alert=True)
            ev = db_query("SELECT title, vote_enabled, status, media_type FROM gv_events WHERE bot_id=? AND id=?", (bot_id, en[0]), one=True)
            if not ev or ev[2] != "active" or not ev[1] or not cfg["ov"]:
                return await q.answer("🔒 Voting is closed!", show_alert=True)
            if not await is_member(context.bot, cfg, uid):
                return await q.answer("❌ Please join the channel first to vote!", show_alert=True)
            if db_query("SELECT 1 FROM gv_votes WHERE bot_id=? AND entry_id=? AND voter_id=?", (bot_id, eid, uid), one=True):
                return await q.answer(f"✅ You have already voted for {en[1]}!", show_alert=True)
            db_query("INSERT OR IGNORE INTO gv_votes (bot_id, event_id, entry_id, voter_id) VALUES (?, ?, ?, ?)", (bot_id, en[0], eid, uid))
            db_query("UPDATE gv_entries SET votes=votes+1 WHERE id=?", (eid,))
            nv = int((db_query("SELECT votes FROM gv_entries WHERE id=?", (eid,), one=True) or (en[2] + 1,))[0])
            await q.answer(f"❤️ Vote Counted for {en[1]}! Total: {nv}")
            ntxt, nkb = build_entry_card(ev[0], eid, en[1], nv, context.bot.username, en[0], vote_on=True, closed=False)
            m = q.message
            try:
                if m and (m.photo or m.video or m.animation): await q.edit_message_caption(caption=ntxt, parse_mode="HTML", reply_markup=nkb)
                else: await q.edit_message_text(ntxt, parse_mode="HTML", reply_markup=nkb)
            except TelegramError:
                try: await q.edit_message_reply_markup(reply_markup=nkb)
                except TelegramError: pass
            if m and m.chat.type == "private" and en[3] and cfg["ch_id"]:
                cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
                try:
                    if ev[3] in ("photo", "video", "animation"): await context.bot.edit_message_caption(chat_id=cid, message_id=en[3], caption=ntxt, parse_mode="HTML", reply_markup=nkb)
                    else: await context.bot.edit_message_text(chat_id=cid, message_id=en[3], text=ntxt, parse_mode="HTML", reply_markup=nkb)
                except TelegramError: pass
            return

        await q.answer()
        if data == "gv_home":
            gv_states.pop((bot_id, uid), None); txt, kb = home_view(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_gv(q, txt, kb))
        if data == "gv_top":
            txt, kb = top_view(); return await render_gv(q, txt, kb)
        if data.startswith("gv_join_"):
            return await start_join_flow(q.message, context.bot, uid, int(data[8:]))
        if data.startswith("gv_open_"):
            return await open_vote_dm(q.message, context.bot, uid, int(data[8:]))
        if data == "c_contact_dev":
            gv_states[(bot_id, uid)] = "contact_dev"
            return await render_gv(q, "📩 <b>Contact Admin</b>\n\nSend your message below:", cancel_kb("gv_home"))

        if not is_admin(uid): return
        if data in ("gva_panel", "ua_panel"):
            gv_states.pop((bot_id, uid), None); txt, kb = admin_view(); return await render_gv(q, txt, kb)
        if data == "gva_queue":
            txt, kb = queue_view(); return await render_gv(q, txt, kb)
        if data == "gva_bulk":
            if not cfg["ev"]: return await render_gv(q, "⚠️ No active event yet.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]]))
            pend = db_query("SELECT id, name FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0 ORDER BY id ASC LIMIT 30", (bot_id, cfg["ev"]), fetch=True)
            if not pend: return await render_gv(q, "✅ <b>All pending names are already uploaded!</b>", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="primary")]]))
            gv_states[(bot_id, uid)] = "bulk_upload"
            lst = "\n".join(f"<b>{i}.</b> {html.escape(nm)} (<code>#{eid}</code>)" for i, (eid, nm) in enumerate(pend, 1))
            msg_t = (
                f"📦 <b>BULK UPLOAD EDITS ({len(pend)} Pending)</b>\n\n"
                f"{lst}\n\n"
                "📤 <b>How to upload all together:</b>\n"
                "• Select all edited Photos/Videos in this exact order (1, 2, 3...) and send together!\n"
                "• <i>Or put the Name / <code>#ID</code> in a photo caption to match out of order.</i>\n\n"
                "🚀 Every edit auto-posts to the channel with its Name &amp; delivers to the user's DM!"
            )
            return await render_gv(q, msg_t, InlineKeyboardMarkup([[cbtn("✅ Done / Back to Panel", "gva_panel", style="danger")]]))
        if data == "gva_oj":
            db_query("UPDATE gv_cfg SET open_join=1-open_join WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_gv(q, txt, kb)
        if data == "gva_ov":
            db_query("UPDATE gv_cfg SET open_vote=1-open_vote WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_gv(q, txt, kb)
        if data == "gva_req":
            db_query("UPDATE gv_cfg SET req_join=1-req_join WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_gv(q, txt, kb)
        if data == "gva_post_menu":
            if not cfg["ch_id"]:
                return await render_gv(q, "⚠️ Connect your channel first using <b>📢 Connect Channel</b>!", InlineKeyboardMarkup([[cbtn("📢 Connect Channel", "gva_ch", style="success")], [cbtn("◀️ Back", "gva_panel", style="danger")]]))
            kb = InlineKeyboardMarkup([
                [cbtn("❤️ Giveaway With Voting (Photo / Video)", "gva_pm_vote", style="success")],
                [cbtn("✨ Name Edit — No Voting (Photo / Video)", "gva_pm_edit", style="primary")],
                [cbtn("◀️ Back", "gva_panel", style="danger")],
            ])
            return await render_gv(
                q,
                "🎬 <b>SELECT SYSTEM (PHOTO OR VIDEO)</b>\n\n"
                "• <b>❤️ With Voting:</b> Drop any Premium Photo or Video — users submit Name &amp; collect votes to win.\n"
                "• <b>✨ No Voting (Name Edit):</b> Drop any Photo or Video — users only submit their Name for custom edits.",
                kb,
            )
        if data in ("gva_pm_vote", "gva_pm_edit"):
            gv_states[(bot_id, uid)] = data
            hint = (
                "❤️ <b>VOTING GIVEAWAY MODE</b>\n\nSend your <b>Photo or Video</b> now (no caption needed — stylish English Voting Giveaway caption auto-attaches!):"
                if data == "gva_pm_vote" else
                "✨ <b>DIRECT NAME EDIT MODE (NO VOTING)</b>\n\nSend your <b>Photo or Video</b> now (no caption needed — stylish English Name Edit caption auto-attaches!):"
            )
            return await render_gv(q, hint, cancel_kb("gva_panel"))
        if data.startswith("gva_dlv_"):
            eid = int(data[8:])
            en = db_query("SELECT id, user_id, name, delivered FROM gv_entries WHERE bot_id=? AND id=?", (bot_id, eid), one=True)
            if not en: return await q.message.reply_text("❌ Request not found.")
            gv_states[(bot_id, uid)] = f"dlv_edit_{eid}"
            return await render_gv(q, f"🎁 <b>SEND CUSTOM EDIT</b>\n\n👤 <b>Name:</b> <b>{html.escape(en[2])}</b> (<code>#{en[0]}</code>)\n📤 Send the edited <b>Photo or Video</b> you made for this name — it will be delivered directly to their DM (and you can also post it in the channel in 1 tap):", cancel_kb("gva_queue"))
        if data.startswith("gva_prf_"):
            key = data[8:]
            pr = gv_proof.pop((bot_id, key), None)
            if not pr or not cfg["ch_id"]: return await q.message.reply_text("⚠️ Expired or channel not connected.")
            cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
            try:
                await context.bot.copy_message(cid, pr[0], pr[1], caption=f"✨ <b>ᴄᴜsᴛᴏᴍ ᴇᴅɪᴛ ᴅᴇʟɪᴠᴇʀᴇᴅ</b> ✨\n\n👤 <b>For:</b> <b>{html.escape(pr[2])}</b>\n🏆 <i>Created exclusively for our channel member!</i>", parse_mode="HTML")
                return await q.message.edit_text("✅ Posted edited Photo/Video to channel!")
            except TelegramError as e:
                return await q.message.reply_text(f"❌ Channel error: {e}")
        if data == "gva_win":
            if not cfg["ev"]: return await render_gv(q, "⚠️ No active giveaway.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]]))
            top = db_query("SELECT id, user_id, name, username, votes FROM gv_entries WHERE bot_id=? AND event_id=? ORDER BY votes DESC, id ASC LIMIT 3", (bot_id, cfg["ev"]), fetch=True)
            if not top: return await render_gv(q, "⚠️ No participants yet.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]]))
            w = top[0]
            kb = InlineKeyboardMarkup([[cbtn("🏆 Confirm & Post Winner", "gva_win_go", style="success")], [cbtn("❌ Cancel", "gva_panel", style="danger")]])
            return await render_gv(q, f"🏁 <b>ANNOUNCE WINNER?</b>\n\n🥇 <b>#1 Leader:</b> {html.escape(w[2])}\n❤️ <b>Votes:</b> <code>{w[4]}</code>", kb)
        if data == "gva_win_go":
            ev_id = cfg["ev"]
            ev = db_query("SELECT title FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True)
            top = db_query("SELECT id, user_id, name, username, votes FROM gv_entries WHERE bot_id=? AND event_id=? ORDER BY votes DESC, id ASC LIMIT 3", (bot_id, ev_id), fetch=True)
            if not ev or not top: return
            w = top[0]; u_tag = f" (@{w[3]})" if w[3] else ""
            db_query("UPDATE gv_events SET status='ended', winner_uid=?, winner_name=? WHERE id=?", (w[1], w[2], ev_id))
            runners = "\n".join(f"{'🥈' if i==1 else '🥉'} {html.escape(r[2])} — <b>{r[4]}</b> ❤️" for i, r in enumerate(top[1:], 1))
            wtxt = (
                "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
                "  🏆 <b>ᴏғғɪᴄɪᴀʟ ɢɪᴠᴇᴀᴡᴀʏ ᴡɪɴɴᴇʀ</b>\n"
                "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
                f"🎁 <b>Event:</b> {html.escape(ev[0])}\n"
                f"👑 <b>Winner:</b> <b>{html.escape(w[2])}</b>{html.escape(u_tag)}\n"
                f"❤️ <b>Winning Votes:</b> <code>{w[4]}</code>\n"
                + (f"\n<b>Runners-Up:</b>\n{runners}\n" if runners else "")
                + "\n🎉 <i>Congratulations! Your exclusive edit / XML prize will be delivered shortly.</i>"
            )
            cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
            try: await context.bot.send_message(cid, wtxt, parse_mode="HTML")
            except TelegramError as e: return await q.message.reply_text(f"❌ Channel error: {e}")
            try: await context.bot.send_message(w[1], f"🎉 <b>CONGRATULATIONS!</b>\nYou won <b>{html.escape(ev[0])}</b> with <b>{w[4]} votes</b>! The admin will deliver your prize right here shortly.", parse_mode="HTML")
            except TelegramError: pass
            kb = InlineKeyboardMarkup([[cbtn(f"🎁 Send Prize to {w[2][:16]}", f"gva_pr_{ev_id}", style="success")], [cbtn("👑 Admin Panel", "gva_panel", style="primary")]])
            return await render_gv(q, f"🏆 <b>Winner Announced!</b>\n👑 Winner: <b>{html.escape(w[2])}</b>", kb)
        if data == "gva_prize" or data.startswith("gva_pr_"):
            ev_id = int(data[7:]) if data.startswith("gva_pr_") else cfg["ev"]
            ev = db_query("SELECT id, title, winner_uid, winner_name FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True) if ev_id else None
            if not ev or not ev[2]:
                ev = db_query("SELECT id, title, winner_uid, winner_name FROM gv_events WHERE bot_id=? AND winner_uid>0 ORDER BY id DESC LIMIT 1", (bot_id,), one=True)
            if not ev or not ev[2]:
                return await render_gv(q, "⚠️ Announce a winner first.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "gva_panel", style="danger")]]))
            gv_states[(bot_id, uid)] = f"send_prize_{ev[0]}"
            return await render_gv(q, f"🎁 <b>DELIVER PRIZE TO WINNER</b>\n👑 <b>{html.escape(ev[3])}</b>\n📤 Send the Photo, Video, XML file, or Text:", cancel_kb("gva_panel"))
        if data in ("gva_ch", "gva_link", "gva_name", "gva_ban", "gva_bc"):
            gv_states[(bot_id, uid)] = data
            pm = {
                "gva_ch": "📢 <b>CONNECT PUBLIC OR PRIVATE CHANNEL</b>\nMake bot Admin (Post, Edit &amp; Invite Users), then send:\n• Forward any channel post, OR\n• <code>@username</code>, OR\n• <code>-100ID</code> or <code>-100ID | https://t.me/+InviteLink</code>",
                "gva_link": "🔗 Send your Channel Invite Link (<code>https://t.me/+...</code>):",
                "gva_name": "🏷 Send Bot Name:",
                "gva_ban": "🖼 Send Start Banner (Photo / GIF / Video):",
                "gva_bc": "📢 Send broadcast message:",
            }
            return await render_gv(q, pm[data], cancel_kb("gva_panel"))

    async def gv_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        u = update.effective_user; uid = u.id; st = gv_states.get((bot_id, uid))
        if not st: return
        cfg = get_cfg()
        try:
            if st == "contact_dev":
                gv_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, u, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Message sent to Admin!")

            # PARTICIPANT SENDS NAME -> Always drop Sample Photo/Video + Name in Channel!
            if st.startswith("enter_name_"):
                if not msg.text or len(msg.text.strip()) < 2:
                    return await msg.reply_text("❌ Please enter a valid Name (at least 2 characters).", reply_markup=cancel_kb("gv_home"))
                ev_id = int(st[11:]); nm = msg.text.strip()[:36]
                gv_states.pop((bot_id, uid), None)
                ev = db_query("SELECT title, vote_enabled, status, media_type, file_id FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True)
                if not ev or ev[2] != "active": return await msg.reply_text("🔒 This event has ended.")
                if db_query("SELECT 1 FROM gv_entries WHERE bot_id=? AND event_id=? AND user_id=?", (bot_id, ev_id, uid), one=True):
                    return await msg.reply_text("✅ You have already submitted your name!")
                vote_on = bool(ev[1])
                db_query("INSERT INTO gv_entries (bot_id, event_id, user_id, name, username, created_at) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, ev_id, uid, nm, u.username or "", int(time.time())))
                eid = db_query("SELECT MAX(id) FROM gv_entries WHERE bot_id=?", (bot_id,), one=True)[0]
                cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
                ctxt, ckb = build_entry_card(ev[0], eid, nm, 0, context.bot.username, ev_id, vote_on=vote_on, closed=False, delivered=False)
                if ev[3] == "photo" and ev[4]:
                    sent = await context.bot.send_photo(cid, ev[4], caption=ctxt, parse_mode="HTML", reply_markup=ckb)
                elif ev[3] == "video" and ev[4]:
                    sent = await context.bot.send_video(cid, ev[4], caption=ctxt, parse_mode="HTML", reply_markup=ckb)
                elif ev[3] == "animation" and ev[4]:
                    sent = await context.bot.send_animation(cid, ev[4], caption=ctxt, parse_mode="HTML", reply_markup=ckb)
                else:
                    sent = await context.bot.send_message(cid, ctxt, parse_mode="HTML", reply_markup=ckb)
                db_query("UPDATE gv_entries SET ch_msg_id=? WHERE id=?", (sent.message_id, eid))
                purl = _post_url(cfg["ch_id"], cfg["ch_user"], sent.message_id)
                btns = [[cbtn("📢 View My Post in Channel", url=purl, style="success")]] if purl else []
                if vote_on:
                    share_tgt = purl if cfg["ch_user"] else f"https://t.me/{context.bot.username}?start=vote_{eid}"
                    btns.append([cbtn("📤 Share for Votes", url=f"https://t.me/share/url?url={quote(share_tgt, safe='')}&text=Please%20vote%20for%20me%20in%20the%20giveaway!", style="primary")])
                    btns.append([cbtn("🏆 Live Leaderboard", "gv_top", style="primary")])
                    return await msg.reply_html(f"🎉 <b>Entry Dropped in Channel!</b>\n\n👤 <b>Name:</b> {html.escape(nm)}\n🎫 <b>Entry:</b> <code>#{eid}</code>\n\n👇 <i>Share your card with friends — highest votes wins!</i>", reply_markup=InlineKeyboardMarkup(btns))
                # NAME EDIT MODE -> Also notify Admin DM with Sample Photo/Video + Name & Bulk Upload button
                pd_cnt = db_query("SELECT COUNT(*) FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0", (bot_id, ev_id), one=True)[0]
                acap = (
                    f"🎨 <b>NEW EDIT REQUEST #{eid}</b>\n\n"
                    f"👤 <b>Name to Edit:</b> <code>{html.escape(nm)}</code>\n"
                    f"🆔 <code>{uid}</code> | @{html.escape(u.username or 'N/A')}\n"
                    f"📋 <b>Total Pending:</b> <code>{pd_cnt}</code>\n\n"
                    "👇 <i>Edit this media with the name above, then upload single or all together:</i>"
                )
                akb = InlineKeyboardMarkup([
                    [cbtn(f"🎁 Upload Edit for {nm[:16]}", f"gva_dlv_{eid}", style="success")],
                    [cbtn(f"📦 Bulk Upload All ({pd_cnt})", "gva_bulk", style="primary")],
                ])
                try:
                    if ev[3] == "photo" and ev[4]: await context.bot.send_photo(owner_id, ev[4], caption=acap, parse_mode="HTML", reply_markup=akb)
                    elif ev[3] == "video" and ev[4]: await context.bot.send_video(owner_id, ev[4], caption=acap, parse_mode="HTML", reply_markup=akb)
                    elif ev[3] == "animation" and ev[4]: await context.bot.send_animation(owner_id, ev[4], caption=acap, parse_mode="HTML", reply_markup=akb)
                    else: await context.bot.send_message(owner_id, acap, parse_mode="HTML", reply_markup=akb)
                except TelegramError:
                    pass
                return await msg.reply_html(f"✅ <b>Name Dropped in Channel!</b>\n\n👤 <b>Name:</b> <b>{html.escape(nm)}</b>\n🎫 <b>Request No:</b> <code>#{eid}</code>\n\n✨ <i>Your custom edit will be posted in the channel &amp; sent to you once ready!</i>", reply_markup=InlineKeyboardMarkup(btns or [[cbtn("🏠 Home", "gv_home", style="primary")]]))

            if not is_admin(uid): return

            async def _publish_edit(eid: int, ev_id: int, target_uid: int, nm: str):
                cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
                old_r = db_query("SELECT ch_msg_id FROM gv_entries WHERE id=?", (eid,), one=True)
                ev_r = db_query("SELECT title, media_type FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True)
                if old_r and old_r[0] and cfg["ch_id"] and ev_r:
                    dt, dkb = build_entry_card(ev_r[0], eid, nm, 0, context.bot.username, ev_id, vote_on=False, delivered=True)
                    try:
                        if ev_r[1] in ("photo", "video", "animation"):
                            await context.bot.edit_message_caption(chat_id=cid, message_id=old_r[0], caption=dt, parse_mode="HTML", reply_markup=dkb)
                        else:
                            await context.bot.edit_message_text(chat_id=cid, message_id=old_r[0], text=dt, parse_mode="HTML", reply_markup=dkb)
                    except TelegramError:
                        pass
                is_vid = bool(msg.video or msg.animation)
                cap, ckb = build_delivered_card(nm, eid, ev_id, context.bot.username, is_vid=is_vid)
                sent = None
                if cfg["ch_id"]:
                    if msg.photo: sent = await context.bot.send_photo(cid, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=ckb)
                    elif msg.video: sent = await context.bot.send_video(cid, msg.video.file_id, caption=cap, parse_mode="HTML", reply_markup=ckb)
                    elif msg.animation: sent = await context.bot.send_animation(cid, msg.animation.file_id, caption=cap, parse_mode="HTML", reply_markup=ckb)
                    elif msg.document: sent = await context.bot.send_document(cid, msg.document.file_id, caption=cap, parse_mode="HTML", reply_markup=ckb)
                if sent:
                    db_query("UPDATE gv_entries SET ch_msg_id=?, delivered=1 WHERE id=?", (sent.message_id, eid))
                else:
                    db_query("UPDATE gv_entries SET delivered=1 WHERE id=?", (eid,))
                purl = _post_url(cfg["ch_id"], cfg["ch_user"], sent.message_id) if sent else ""
                dkb = InlineKeyboardMarkup([[cbtn("📢 View in Channel", url=purl, style="success")]]) if purl else None
                try:
                    if msg.photo: await context.bot.send_photo(target_uid, msg.photo[-1].file_id, caption=f"✨ <b>Your Custom Edit Is Ready!</b>\n👤 <b>Name:</b> <b>{html.escape(nm)}</b>", parse_mode="HTML", reply_markup=dkb)
                    elif msg.video: await context.bot.send_video(target_uid, msg.video.file_id, caption=f"✨ <b>Your Custom Edit Is Ready!</b>\n👤 <b>Name:</b> <b>{html.escape(nm)}</b>", parse_mode="HTML", reply_markup=dkb)
                    elif msg.animation: await context.bot.send_animation(target_uid, msg.animation.file_id, caption=f"✨ <b>Your Custom Edit Is Ready!</b>\n👤 <b>Name:</b> <b>{html.escape(nm)}</b>", parse_mode="HTML", reply_markup=dkb)
                    elif msg.document: await context.bot.send_document(target_uid, msg.document.file_id, caption=f"✨ <b>Your Custom Edit Is Ready!</b>\n👤 <b>Name:</b> <b>{html.escape(nm)}</b>", parse_mode="HTML", reply_markup=dkb)
                except TelegramError:
                    pass
                return purl

            # BULK UPLOAD MODE (Admin sends multiple edited Photos/Videos EK SAATH!)
            if st == "bulk_upload":
                if msg.text and msg.text.strip().lower() in ("done", "stop", "cancel"):
                    gv_states.pop((bot_id, uid), None)
                    txt, kb = admin_view()
                    return await msg.reply_html(f"✅ Bulk Upload closed.\n\n{txt}", reply_markup=kb)
                if not (msg.photo or msg.video or msg.animation or msg.document):
                    return await msg.reply_text("❌ Send edited Photos/Videos (or tap Done).")
                async with _gv_lock((bot_id, uid)):
                    ev_id = cfg["ev"]
                    cap_in = (msg.caption or "").strip()
                    row = None
                    m_id = re.search(r"#(\d+)", cap_in)
                    if m_id:
                        row = db_query("SELECT id, user_id, name FROM gv_entries WHERE bot_id=? AND event_id=? AND id=?", (bot_id, ev_id, int(m_id.group(1))), one=True)
                    if not row and cap_in:
                        pend_all = db_query("SELECT id, user_id, name FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0 ORDER BY id ASC", (bot_id, ev_id), fetch=True)
                        low = cap_in.lower()
                        row = next((r for r in pend_all if low in r[2].lower() or r[2].lower() in low), None)
                    if not row:
                        row = db_query("SELECT id, user_id, name FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0 ORDER BY id ASC LIMIT 1", (bot_id, ev_id), one=True)
                    if not row:
                        gv_states.pop((bot_id, uid), None)
                        txt, kb = admin_view()
                        return await msg.reply_html(f"🎉 <b>All pending names are already uploaded!</b>\n\n{txt}", reply_markup=kb)
                    eid, tuid, nm = row
                    db_query("UPDATE gv_entries SET delivered=1 WHERE id=?", (eid,))
                await _publish_edit(eid, ev_id, tuid, nm)
                rem = db_query("SELECT COUNT(*) FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0", (bot_id, ev_id), one=True)[0]
                if rem == 0:
                    gv_states.pop((bot_id, uid), None)
                    return await msg.reply_html(f"✅ Uploaded <b>{html.escape(nm)}</b> (<code>#{eid}</code>) to channel!\n\n🎉 <b>ALL EDITS COMPLETED!</b>", reply_markup=InlineKeyboardMarkup([[cbtn("👑 Admin Panel", "gva_panel", style="primary")]]))
                nxt = db_query("SELECT id, name FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0 ORDER BY id ASC LIMIT 1", (bot_id, ev_id), one=True)
                nxt_s = f" | Next: <b>{html.escape(nxt[1])}</b> (<code>#{nxt[0]}</code>)" if nxt else ""
                return await msg.reply_html(f"✅ Channel + DM: <b>{html.escape(nm)}</b> (<code>#{eid}</code>) | Left: <b>{rem}</b>{nxt_s}")

            # SINGLE UPLOAD EDIT -> Auto-posts to Channel with Name + User DM
            if st.startswith("dlv_edit_"):
                if not (msg.photo or msg.video or msg.animation or msg.document):
                    return await msg.reply_text("❌ Send the edited Photo or Video!")
                eid = int(st[9:]); gv_states.pop((bot_id, uid), None)
                en = db_query("SELECT event_id, user_id, name FROM gv_entries WHERE bot_id=? AND id=?", (bot_id, eid), one=True)
                if not en: return await msg.reply_text("❌ Entry not found.")
                await _publish_edit(eid, en[0], en[1], en[2])
                rem = db_query("SELECT COUNT(*) FROM gv_entries WHERE bot_id=? AND event_id=? AND delivered=0", (bot_id, en[0]), one=True)[0]
                kb = InlineKeyboardMarkup([[cbtn(f"📦 Bulk Upload Remaining ({rem})", "gva_bulk", style="success")], [cbtn("📋 Name Requests", "gva_queue", style="primary"), cbtn("👑 Panel", "gva_panel", style="danger")]])
                return await msg.reply_html(f"✅ <b>Uploaded to Channel &amp; Sent to {html.escape(en[2])} DM!</b>", reply_markup=kb)

            if st.startswith("send_prize_"):
                ev_id = int(st[11:]); gv_states.pop((bot_id, uid), None)
                ev = db_query("SELECT title, winner_uid, winner_name FROM gv_events WHERE bot_id=? AND id=?", (bot_id, ev_id), one=True)
                if not ev or not ev[1]: return await msg.reply_text("❌ Winner not found.")
                await context.bot.send_message(ev[1], f"🎁 <b>Your Giveaway Prize Has Arrived!</b>\n🏆 Event: {html.escape(ev[0])}\n👑 Winner: <b>{html.escape(ev[2])}</b>", parse_mode="HTML")
                await context.bot.copy_message(ev[1], msg.chat_id, msg.message_id)
                key = f"w{ev_id}"
                gv_proof[(bot_id, key)] = (msg.chat_id, msg.message_id, ev[2])
                kb = InlineKeyboardMarkup([[cbtn("📢 Also Post Proof in Channel", f"gva_prf_{key}", style="success")], [cbtn("👑 Admin Panel", "gva_panel", style="primary")]])
                return await msg.reply_html(f"✅ <b>Prize Delivered to {html.escape(ev[2])} DM!</b>", reply_markup=kb)

            if st in ("gva_pm_vote", "gva_pm_edit"):
                raw_cap = (msg.caption or "").strip()
                vote_on = 1 if st == "gva_pm_vote" else 0
                if msg.photo:
                    mt, fid = "photo", msg.photo[-1].file_id
                    def_cap = AUTO_PHOTO_VOTE_CAP if vote_on else AUTO_PHOTO_CAP
                    def_ttl = "PREMIUM PHOTO GIVEAWAY" if vote_on else "PHOTO NAME EDIT"
                elif msg.video:
                    mt, fid = "video", msg.video.file_id
                    def_cap = AUTO_VIDEO_VOTE_CAP if vote_on else AUTO_VIDEO_EDIT_CAP
                    def_ttl = "VIDEO & XML GIVEAWAY" if vote_on else "VIDEO NAME EDIT"
                elif msg.animation:
                    mt, fid = "animation", msg.animation.file_id
                    def_cap = AUTO_VIDEO_VOTE_CAP if vote_on else AUTO_VIDEO_EDIT_CAP
                    def_ttl = "VIDEO & XML GIVEAWAY" if vote_on else "VIDEO NAME EDIT"
                else:
                    return await msg.reply_text("❌ Please send a Photo or Video!", reply_markup=cancel_kb("gva_panel"))
                cap = html.escape(raw_cap) if raw_cap else def_cap
                title = raw_cap.splitlines()[0][:34] if raw_cap else def_ttl
                db_query("UPDATE gv_events SET status='ended' WHERE bot_id=? AND status='active'", (bot_id,))
                db_query("INSERT INTO gv_events (bot_id, title, media_type, file_id, caption, vote_enabled, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'active', ?)", (bot_id, title, mt, fid, cap, vote_on, int(time.time())))
                ev_id = db_query("SELECT MAX(id) FROM gv_events WHERE bot_id=?", (bot_id,), one=True)[0]
                btn_lbl = "🚀 Participate Now" if vote_on else "🚀 Submit Your Name"
                kb = InlineKeyboardMarkup([[cbtn(btn_lbl, url=f"https://t.me/{context.bot.username}?start=join_{ev_id}", style="success")]])
                cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
                if mt == "video": sent = await context.bot.send_video(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                elif mt == "photo": sent = await context.bot.send_photo(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                else: sent = await context.bot.send_animation(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                db_query("UPDATE gv_events SET ch_msg_id=? WHERE id=?", (sent.message_id, ev_id))
                db_query("UPDATE gv_cfg SET active_ev=?, open_join=1, open_vote=1 WHERE bot_id=?", (ev_id, bot_id))
                gv_states.pop((bot_id, uid), None)
                txt, akb = admin_view()
                media_lbl = "Photo" if mt == "photo" else "Video"
                mode_lbl = f"❤️ {media_lbl} Voting Giveaway" if vote_on else f"✨ {media_lbl} Name Edit (No Voting)"
                return await msg.reply_html(f"🚀 <b>Published Live to Channel!</b>\nMode: <b>{mode_lbl}</b>\n\n{txt}", reply_markup=akb)

            if st == "gva_link" and msg.text:
                lk = msg.text.strip()
                if lk.startswith("t.me/"): lk = "https://" + lk
                if not lk.startswith(("https://t.me/", "http://t.me/")): return await msg.reply_text("❌ Send valid link (https://t.me/+...)")
                db_query("UPDATE gv_cfg SET ch_link=? WHERE bot_id=?", (lk, bot_id))
            elif st == "gva_ch":
                fo = getattr(msg, "forward_origin", None)
                fc = getattr(fo, "chat", None) if fo else getattr(msg, "forward_from_chat", None)
                cid, custom_link = (fc.id if fc else None), ""
                if cid is None and msg.text:
                    raw = msg.text.strip()
                    if "|" in raw: raw, custom_link = [x.strip() for x in raw.split("|", 1)]
                    m_priv, m_pub = re.search(r"t\.me/c/(\d+)", raw), re.search(r"t\.me/([A-Za-z][A-Za-z0-9_]{3,})", raw)
                    if m_priv: cid = int("-100" + m_priv.group(1))
                    elif "t.me/+" in raw or "joinchat/" in raw: return await msg.reply_html("❌ Forward 1 post from your private channel OR send <code>-100ID | https://t.me/+link</code>.")
                    elif m_pub: cid = "@" + m_pub.group(1)
                    elif raw.lstrip("-").isdigit(): cid = int(raw)
                    elif raw.startswith("@"): cid = raw
                if cid is None: return await msg.reply_text("❌ Forward a channel post or send @username / -100ID.")
                mem = await context.bot.get_chat_member(cid, context.bot.id)
                if mem.status not in ("administrator", "creator"): return await msg.reply_text("❌ Make bot Admin (Post, Edit & Invite Users) first!")
                ci = await context.bot.get_chat(cid); uname = ci.username or ""
                link = custom_link or (f"https://t.me/{uname}" if uname else (ci.invite_link or ""))
                if not link and not uname:
                    try: link = (await context.bot.create_chat_invite_link(ci.id, name="Giveaway Join")).invite_link
                    except TelegramError:
                        try: link = await context.bot.export_chat_invite_link(ci.id)
                        except TelegramError: link = ""
                db_query("UPDATE gv_cfg SET ch_id=?, ch_title=?, ch_user=?, ch_link=? WHERE bot_id=?", (str(ci.id), ci.title or str(ci.id), uname, link, bot_id))
            elif st == "gva_name" and msg.text: db_query("UPDATE gv_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "gva_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "gva_bc":
                gv_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            gv_states.pop((bot_id, uid), None)
            txt, kb = admin_view(); await msg.reply_html(f"✅ Saved!\n\n{txt}", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", gv_start))
    app.add_handler(CommandHandler("admin", gv_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], gv_dev))
    app.add_handler(CallbackQueryHandler(gv_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), gv_msg))
