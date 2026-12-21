import asyncio, html, sqlite3, time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ChatJoinRequestHandler, ContextTypes, filters
from telegram.error import TelegramError

aa_states = {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="aaa_panel"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def init_autoacc_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS aa_cfg (
            bot_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 1,
            dm_on INTEGER DEFAULT 1,
            dm_text TEXT DEFAULT '🎉 <b>Request Approved!</b>\n\nWelcome to our private channel! Stay active for exclusive updates.',
            btn_text TEXT DEFAULT '',
            btn_url TEXT DEFAULT '',
            approved_cnt INTEGER DEFAULT 0
        );
        """)
        conn.commit()

async def render_aa(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError: pass

def attach_autoacc_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query = helpers["db_query"]
    is_master = helpers["is_master"]
    footer = helpers["footer"]
    get_setting = helpers["get_setting"]
    master_uname = helpers["master_username"]
    send_start = helpers.get("send_start")
    render_start = helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT enabled, dm_on, dm_text, btn_text, btn_url, approved_cnt FROM aa_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO aa_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"on": 1, "dm": 1, "text": "🎉 <b>Request Approved!</b>\n\nWelcome to our private channel!", "bt": "", "bu": "", "cnt": 0}
        return {"on": int(r[0]), "dm": int(r[1]), "text": r[2], "bt": r[3] or "", "bu": r[4] or "", "cnt": int(r[5])}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "  ✅ <b>ᴀᴜᴛᴏ-ᴀᴄᴄᴇᴘᴛ ᴘʀᴏ</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Hello, {html.escape(user.first_name or 'User')}!</b>\n"
            "▸ Add me as <b>Admin</b> (with Invite Users right) in any private channel or group — I will auto-approve join requests in 1 second & send your custom Welcome DM!\n\n"
            f"📊 <b>Total Approved:</b> {cfg['cnt']}\n"
            f"🛡 <i>Verified via @{master_uname}</i>"
        )
        rows = [[cbtn("➕ Add to Channel / Group", url=f"https://t.me/{app.bot.username}?startchannel=true", style="success")]] if getattr(app, "bot", None) and app.bot.username else []
        if is_admin(user.id):
            rows.append([cbtn("👑 Auto-Accept Admin Panel", "aaa_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows) if rows else None

    def admin_view():
        cfg = get_cfg()
        ucnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>Auto-Accept Pro — Admin Hub</b>\n\n"
            f"⚡ <b>Auto-Approve:</b> {'🟢 ON' if cfg['on'] else '🔴 OFF'}\n"
            f"📩 <b>Welcome DM:</b> {'🟢 ON' if cfg['dm'] else '🔴 OFF'}\n"
            f"✅ <b>Approved Requests:</b> {cfg['cnt']} | 👥 <b>DM Users:</b> {ucnt}\n"
            f"🔗 <b>DM Button:</b> {html.escape(cfg['bt'] or 'Not Set')}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn(f"⚡ Approve: {'ON' if cfg['on'] else 'OFF'}", "aaa_ton", style="success" if cfg["on"] else "danger"),
             cbtn(f"📩 DM: {'ON' if cfg['dm'] else 'OFF'}", "aaa_tdm", style="success" if cfg["dm"] else "danger")],
            [cbtn("✏️ Edit Welcome DM", "aaa_dmt", style="primary"), cbtn("🔗 Set DM Button", "aaa_btn", style="primary")],
            [cbtn("🖼 Start Banner", "aaa_ban", style="primary"), cbtn("📢 Broadcast", "aaa_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "aa_home", style="danger")]
        ])
        return txt, kb

    async def on_join_req(update: Update, context: ContextTypes.DEFAULT_TYPE):
        req = update.chat_join_request
        if not req: return
        cfg = get_cfg()
        if not cfg["on"]: return
        try:
            await req.approve()
            db_query("UPDATE aa_cfg SET approved_cnt=approved_cnt+1 WHERE bot_id=?", (bot_id,))
            db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, req.from_user.id))
        except TelegramError:
            return
        if cfg["dm"]:
            kb = InlineKeyboardMarkup([[cbtn(cfg["bt"], url=cfg["bu"], style="success")]]) if (cfg["bt"] and cfg["bu"]) else None
            try:
                await context.bot.send_message(req.from_user.id, cfg["text"], parse_mode="HTML", reply_markup=kb)
            except TelegramError:
                pass

    async def aa_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        aa_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def aa_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def aa_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def aa_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "aa_home":
            aa_states.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_aa(q, txt, kb))
        if not is_admin(uid): return
        if data in ("aaa_panel", "ua_panel"):
            aa_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await render_aa(q, txt, kb)
        if data == "aaa_ton":
            db_query("UPDATE aa_cfg SET enabled=1-enabled WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_aa(q, txt, kb)
        if data == "aaa_tdm":
            db_query("UPDATE aa_cfg SET dm_on=1-dm_on WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_aa(q, txt, kb)
        if data in ("aaa_dmt", "aaa_btn", "aaa_ban", "aaa_bc"):
            aa_states[(bot_id, uid)] = data
            pm = {
                "aaa_dmt": "✏️ Send new Welcome DM text (HTML supported):",
                "aaa_btn": "🔗 Send button in format: <code>Button Text | https://t.me/yourchannel</code>\nOr type <code>off</code> to remove:",
                "aaa_ban": "🖼 Send Photo, GIF, or Video banner:",
                "aaa_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_aa(q, pm[data], cancel_kb("aaa_panel"))

    async def aa_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = aa_states.get((bot_id, uid))
        if not st or not is_admin(uid): return
        if st == "aaa_dmt" and msg.text:
            db_query("UPDATE aa_cfg SET dm_text=? WHERE bot_id=?", (msg.text, bot_id))
        elif st == "aaa_btn" and msg.text:
            if msg.text.strip().lower() == "off":
                db_query("UPDATE aa_cfg SET btn_text='', btn_url='' WHERE bot_id=?", (bot_id,))
            elif "|" in msg.text:
                bt, bu = [x.strip() for x in msg.text.split("|", 1)]
                db_query("UPDATE aa_cfg SET btn_text=?, btn_url=? WHERE bot_id=?", (bt[:32], bu, bot_id))
            else:
                return await msg.reply_text("❌ Use format: <code>Text | https://t.me/...</code>", parse_mode="HTML")
        elif st == "aaa_ban":
            if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
            elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
            elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
        elif st == "aaa_bc":
            aa_states.pop((bot_id, uid), None)
            users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
            s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
            for (tid,) in users:
                try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                except TelegramError: f += 1
            return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
        aa_states.pop((bot_id, uid), None)
        txt, kb = admin_view()
        await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

    app.add_handler(ChatJoinRequestHandler(on_join_req))
    app.add_handler(CommandHandler("start", aa_start))
    app.add_handler(CommandHandler("admin", aa_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], aa_dev))
    app.add_handler(CallbackQueryHandler(aa_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), aa_msg))
