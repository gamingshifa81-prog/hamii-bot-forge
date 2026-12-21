import html
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    ChatMemberHandler, ContextTypes, ApplicationHandlerStop, filters
)
from telegram.error import TelegramError

fsub_states = {}    # {(bot_id, uid): state_str}
fsub_drafts = {}    # {(bot_id, uid): dict}
pending_args = {}   # {(bot_id, uid): start_payload_str}

def cbtn(text: str, callback_data: str = None, url: str = None, style: str = None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    if url:
        return InlineKeyboardButton(text, url=url, **kw)
    return InlineKeyboardButton(text, callback_data=callback_data, **kw)

def init_fsub_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clone_fsub (
                bot_id INTEGER,
                chat_id TEXT,
                title TEXT,
                invite_url TEXT,
                PRIMARY KEY (bot_id, chat_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clone_fsub_cfg (
                bot_id INTEGER PRIMARY KEY,
                leave_alert INTEGER DEFAULT 1
            )
        """)
        conn.commit()

async def render_fsub(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation:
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

def attach_fsub(app, bot_id: int, owner_id: int, db_query, is_master, back_cb: str = "c_admin"):
    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_channels():
        return db_query(
            "SELECT chat_id, title, invite_url FROM clone_fsub WHERE bot_id=? ORDER BY rowid ASC",
            (bot_id,), fetch=True
        )

    def is_leave_alert_on() -> bool:
        row = db_query("SELECT leave_alert FROM clone_fsub_cfg WHERE bot_id=?", (bot_id,), one=True)
        return True if not row else bool(row[0])

    async def get_missing(bot_obj, uid: int):
        missing = []
        for cid, title, url in get_channels():
            cref = int(cid) if str(cid).lstrip("-").isdigit() else cid
            try:
                cm = await bot_obj.get_chat_member(cref, uid)
                joined = cm.status in ("member", "administrator", "creator") or (
                    cm.status == "restricted" and getattr(cm, "is_member", False)
                )
                if not joined:
                    missing.append((cid, title, url))
            except TelegramError:
                pass
        return missing

    def build_lock_view(missing):
        btns = [[cbtn(f"📢 Join {t[:24]}", url=u, style="success")] for _, t, u in missing]
        btns.append([cbtn("🔄 I Have Joined (Verify)", callback_data="fsub_verify", style="primary")])
        txt = (
            "🔒 <b>Channel Membership Required</b>\n\n"
            "To use this bot, please join the required channel(s) below and then tap <b>Verify</b>:"
        )
        return txt, InlineKeyboardMarkup(btns)

    def panel_view():
        chs = get_channels()
        la = is_leave_alert_on()
        lines = [f"{i}. <b>{html.escape(t)}</b> (<code>{c}</code>)" for i, (c, t, _) in enumerate(chs, 1)]
        ch_list = "\n".join(lines) if lines else "<i>No Force-Join channels set (Bot is open to all).</i>"
        txt = (
            f"🔒 <b>Force-Join Channel Manager</b>\n\n"
            f"📢 <b>Required Channels ({len(chs)}/4):</b>\n{ch_list}\n\n"
            f"🔔 <b>Leave Rejoin DM Alert:</b> <b>{'ON' if la else 'OFF'}</b>\n"
            f"<i>When enabled, users who leave your channel automatically get a DM asking them to rejoin.</i>"
        )
        rows = []
        if len(chs) < 4:
            rows.append([cbtn("➕ Add Force-Join Channel", callback_data="fsub_add", style="success")])
        for i, (c, t, _) in enumerate(chs):
            rows.append([cbtn(f"🗑 Remove: {t[:22]}", callback_data=f"fsub_del_{i}", style="danger")])
        rows.append([cbtn(f"🔔 Leave Alert DM: {'ON' if la else 'OFF'}", callback_data="fsub_tog_la", style="success" if la else "danger")])
        rows.append([
            cbtn("📖 Setup Help", callback_data="fsub_help", style="primary"),
            cbtn("◀️ Back", callback_data=back_cb, style="primary")
        ])
        return txt, InlineKeyboardMarkup(rows)

    # ===== LEAVE DETECTOR (Auto DM when user leaves channel) =====
    async def on_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cmu = update.chat_member
        if not cmu or not is_leave_alert_on():
            return
        user = cmu.new_chat_member.user
        if not user or user.is_bot or is_admin(user.id):
            return
        old_st = cmu.old_chat_member.status
        new_st = cmu.new_chat_member.status
        was_in = old_st in ("member", "restricted")
        left_now = new_st in ("left", "kicked")
        if not (was_in and left_now):
            return

        cid_str = str(cmu.chat.id)
        row = db_query(
            "SELECT title, invite_url FROM clone_fsub WHERE bot_id=? AND chat_id=?",
            (bot_id, cid_str), one=True
        )
        if not row:
            return
        title, url = row
        fname = html.escape(user.first_name or "Friend")
        txt = (
            f"⚠️ <b>Hey {fname}, You Left {html.escape(title)}!</b>\n\n"
            f"Your access to this bot has been paused because you left our required channel.\n"
            f"👇 Tap below to rejoin and continue using the bot:"
        )
        kb = InlineKeyboardMarkup([
            [cbtn(f"📢 Rejoin {title[:22]}", url=url, style="success")],
            [cbtn("✅ I Rejoined", callback_data="fsub_verify", style="primary")]
        ])
        try:
            await context.bot.send_message(chat_id=user.id, text=txt, parse_mode="HTML", reply_markup=kb)
        except TelegramError:
            pass

    async def cmd_fsub(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            return
        if not update.effective_user: return
        uid = update.effective_user.id
        if not is_admin(uid):
            return
        fsub_states.pop((bot_id, uid), None)
        fsub_drafts.pop((bot_id, uid), None)
        txt, kb = panel_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def fsub_cb_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not q or not q.from_user:
            return
        uid = q.from_user.id
        data = q.data or ""

        # 1) User Verify Button
        if data == "fsub_verify":
            missing = await get_missing(context.bot, uid)
            if missing:
                await q.answer("❌ Please join all required channel(s) first!", show_alert=True)
                txt, kb = build_lock_view(missing)
                await render_fsub(q, txt, kb)
                raise ApplicationHandlerStop
            await q.answer("✅ Membership verified!", show_alert=False)
            arg = pending_args.pop((bot_id, uid), "")
            if arg:
                url = f"https://t.me/{context.bot.username}?start={arg}"
                kb = InlineKeyboardMarkup([[cbtn("🚀 Continue Now", url=url, style="success")]])
                await render_fsub(q, "✅ <b>Verified!</b>\n\nTap <b>Continue Now</b> below to proceed:", kb)
            else:
                url = f"https://t.me/{context.bot.username}?start=ok"
                kb = InlineKeyboardMarkup([[cbtn("🚀 Open Bot Menu", url=url, style="success")]])
                await render_fsub(q, "✅ <b>Verified!</b>\n\nYou now have full access. Tap below or send /start:", kb)
            raise ApplicationHandlerStop

        # 2) Admin Force-Join Panel Callbacks
        if data.startswith("fsub_"):
            await q.answer()
            if not is_admin(uid):
                raise ApplicationHandlerStop

            if data == "fsub_panel":
                fsub_states.pop((bot_id, uid), None)
                fsub_drafts.pop((bot_id, uid), None)
                txt, kb = panel_view()
                await render_fsub(q, txt, kb)
                raise ApplicationHandlerStop

            if data == "fsub_add":
                fsub_states[(bot_id, uid)] = "add_ch"
                kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="fsub_panel", style="danger")]])
                await render_fsub(
                    q,
                    "📢 <b>Add Force-Join Channel</b>\n\n"
                    "First add this bot as an <b>Admin</b> in your channel (with Invite Users right for private channels), then:\n"
                    "• <b>Forward any post</b> from your channel here, OR\n"
                    "• Send its <b>@username</b> / <b>Channel ID</b> (<code>-100...</code>):",
                    kb
                )
                raise ApplicationHandlerStop

            if data.startswith("fsub_del_"):
                idx = int(data.split("_")[2])
                chs = get_channels()
                if 0 <= idx < len(chs):
                    db_query("DELETE FROM clone_fsub WHERE bot_id=? AND chat_id=?", (bot_id, chs[idx][0]))
                txt, kb = panel_view()
                await render_fsub(q, f"🗑 Channel removed.\n\n{txt}", kb)
                raise ApplicationHandlerStop

            if data == "fsub_tog_la":
                new_v = 0 if is_leave_alert_on() else 1
                db_query("INSERT OR REPLACE INTO clone_fsub_cfg (bot_id, leave_alert) VALUES (?, ?)", (bot_id, new_v))
                txt, kb = panel_view()
                await render_fsub(q, txt, kb)
                raise ApplicationHandlerStop

            if data == "fsub_help":
                txt = (
                    "📖 <b>Force-Join & Leave Alert Setup</b>\n\n"
                    "1. Add this bot as an <b>Admin</b> in your channel or group.\n"
                    "2. Tap <b>➕ Add Force-Join Channel</b> and forward any post from that channel (or send <code>@username</code>).\n"
                    "3. Every normal user must join your channel(s) before using the bot.\n"
                    "4. Keep <b>🔔 Leave Alert DM: ON</b> — whenever a user leaves your channel, the bot automatically messages them with a Rejoin button!"
                )
                await render_fsub(q, txt, InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="fsub_panel", style="danger")]]))
                raise ApplicationHandlerStop

            raise ApplicationHandlerStop

        # Clear stale fsub state if admin taps back to normal panel
        if is_admin(uid):
            fsub_states.pop((bot_id, uid), None)
            return

        # 3) Enforce Force-Join on private-chat callbacks for non-admins
        if not q.message or q.message.chat.type != "private":
            return
        if data == "c_contact_dev":
            return
        if not get_channels():
            return
        missing = await get_missing(context.bot, uid)
        if missing:
            await q.answer("🔒 Join the required channel(s) first!", show_alert=True)
            txt, kb = build_lock_view(missing)
            await render_fsub(q, txt, kb)
            raise ApplicationHandlerStop

    async def fsub_msg_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user:
            return
        if not update.effective_user: return
        uid = update.effective_user.id

        # 1) Admin adding a Force-Join channel
        state = fsub_states.get((bot_id, uid))
        if state and is_admin(uid):
            if msg.text and msg.text.strip().startswith("/cancel"):
                fsub_states.pop((bot_id, uid), None)
                fsub_drafts.pop((bot_id, uid), None)
                txt, kb = panel_view()
                await msg.reply_text(f"✅ Cancelled.\n\n{txt}", parse_mode="HTML", reply_markup=kb)
                raise ApplicationHandlerStop

            if state == "add_ch":
                chat_obj = None
                origin = getattr(msg, "forward_origin", None)
                if origin and getattr(origin, "chat", None):
                    chat_obj = origin.chat
                elif getattr(msg, "forward_from_chat", None):
                    chat_obj = msg.forward_from_chat

                if chat_obj:
                    ch_ref = chat_obj.id
                elif msg.text:
                    raw = msg.text.strip()
                    if "t.me/+" in raw or "joinchat/" in raw:
                        await msg.reply_text(
                            "⚠️ For private channels, please <b>forward any post</b> from the channel (or send its <code>-100...</code> Channel ID).",
                            parse_mode="HTML",
                            reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="fsub_panel", style="danger")]])
                        )
                        raise ApplicationHandlerStop
                    cleaned = raw.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").split("/")[0].split()[0]
                    ch_ref = int(cleaned) if cleaned.lstrip("-").isdigit() else f"@{cleaned.lstrip('@')}"
                else:
                    await msg.reply_text("❌ Forward a channel post or send @username / Channel ID.")
                    raise ApplicationHandlerStop

                try:
                    info = await context.bot.get_chat(ch_ref)
                    me = await context.bot.get_me()
                    cm = await context.bot.get_chat_member(info.id, me.id)
                    if cm.status not in ("administrator", "creator"):
                        await msg.reply_text(
                            f"⚠️ Found <b>{html.escape(info.title or str(info.id))}</b>, but @{me.username} is NOT an Admin there yet!\nMake this bot Admin first, then try again.",
                            parse_mode="HTML",
                            reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="fsub_panel", style="danger")]])
                        )
                        raise ApplicationHandlerStop
                except ApplicationHandlerStop:
                    raise
                except Exception:
                    await msg.reply_text(
                        "❌ Could not access that channel. Make sure this bot is an <b>Admin</b> there, then forward a post or send <code>@username</code>.",
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="fsub_panel", style="danger")]])
                    )
                    raise ApplicationHandlerStop

                cid_str = str(info.id)
                title = info.title or cid_str
                inv_url = f"https://t.me/{info.username}" if info.username else (info.invite_link or "")
                if not inv_url:
                    try:
                        link_obj = await context.bot.create_chat_invite_link(info.id)
                        inv_url = link_obj.invite_link
                    except TelegramError:
                        inv_url = ""

                if not inv_url:
                    fsub_drafts[(bot_id, uid)] = {"chat_id": cid_str, "title": title}
                    fsub_states[(bot_id, uid)] = "add_inv"
                    await msg.reply_text(
                        f"🔗 <b>Private Channel Detected: {html.escape(title)}</b>\n\nSend the channel's invite link (starting with <code>https://t.me/</code>):",
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="fsub_panel", style="danger")]])
                    )
                    raise ApplicationHandlerStop

                fsub_states.pop((bot_id, uid), None)
                db_query("INSERT OR REPLACE INTO clone_fsub (bot_id, chat_id, title, invite_url) VALUES (?, ?, ?, ?)", (bot_id, cid_str, title, inv_url))
                txt, kb = panel_view()
                await msg.reply_text(f"✅ <b>Force-Join Added:</b> {html.escape(title)}\n\n{txt}", parse_mode="HTML", reply_markup=kb)
                raise ApplicationHandlerStop

            if state == "add_inv" and msg.text:
                url = msg.text.strip()
                if not url.startswith(("https://t.me/", "http://t.me/")):
                    await msg.reply_text("❌ Send a valid Telegram invite link starting with <code>https://t.me/</code>.", parse_mode="HTML")
                    raise ApplicationHandlerStop
                d = fsub_drafts.pop((bot_id, uid), None)
                fsub_states.pop((bot_id, uid), None)
                if d:
                    db_query("INSERT OR REPLACE INTO clone_fsub (bot_id, chat_id, title, invite_url) VALUES (?, ?, ?, ?)", (bot_id, d["chat_id"], d["title"], url))
                txt, kb = panel_view()
                await msg.reply_text(f"✅ <b>Force-Join Channel Saved!</b>\n\n{txt}", parse_mode="HTML", reply_markup=kb)
                raise ApplicationHandlerStop

        # 2) Never block admin or /developer command
        if is_admin(uid):
            return
        if msg.text and msg.text.split()[0].lower().split("@")[0] in ("/developer", "/about_developer"):
            return
        if not get_channels():
            return

        # 3) Enforce Force-Join for normal users
        missing = await get_missing(context.bot, uid)
        if missing:
            db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
            if msg.text and msg.text.startswith("/start "):
                arg = msg.text.split(maxsplit=1)[1].strip()
                if arg and arg != "ok":
                    pending_args[(bot_id, uid)] = arg
            txt, kb = build_lock_view(missing)
            await msg.reply_text(txt, parse_mode="HTML", reply_markup=kb)
            raise ApplicationHandlerStop

    # Register at group=-1 so Force-Join runs BEFORE every clone bot's own handlers
    app.add_handler(CommandHandler("fsub", cmd_fsub), group=-1)
    app.add_handler(CallbackQueryHandler(fsub_cb_gate), group=-1)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE, fsub_msg_gate), group=-1)
    app.add_handler(ChatMemberHandler(on_member_update, ChatMemberHandler.CHAT_MEMBER), group=-1)

def attach_master_fsub(master_app, db_file: str, is_master):
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
    from telegram.ext import CommandHandler, CallbackQueryHandler, ContextTypes, ApplicationHandlerStop
    from telegram.error import TelegramError
    import sqlite3

    def _get_chs():
        with sqlite3.connect(db_file, timeout=30) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fsub_channels'").fetchone():
                return []
            return [r[0] for r in conn.execute("SELECT channel FROM fsub_channels WHERE bot_id=0").fetchall()]

    async def _missing(bot, uid: int):
        missing = []
        for ch in _get_chs():
            target = f"@{ch.lstrip('@')}" if not ch.startswith("-") else int(ch)
            try:
                m = await bot.get_chat_member(target, uid)
                if m.status in ("left", "kicked"):
                    missing.append(ch)
            except TelegramError:
                missing.append(ch)
        return missing

    async def _gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        if not u: return
        if not u or is_master(u.id):
            return
        miss = await _missing(context.bot, u.id)
        if not miss:
            return
        rows = []
        for ch in miss:
            clean = ch.lstrip("@")
            url = f"https://t.me/{clean}" if not clean.startswith("-100") else None
            if url:
                rows.append([InlineKeyboardButton(f"📢 Join @{clean}", url=url)])
        rows.append([InlineKeyboardButton("✅ I Joined — Verify", callback_data="mfsub_check")])
        txt = "🔒 <b>Force-Join Required</b>\n\nPehle neeche diye gaye channels join karo, phir <b>Verify</b> dabao."
        if update.callback_query:
            await update.callback_query.answer("Pehle channels join karo!", show_alert=True)
            try:
                await update.callback_query.message.reply_text(txt, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
            except TelegramError:
                pass
        elif update.message:
            await update.message.reply_text(txt, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
        raise ApplicationHandlerStop

    async def _check_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        miss = await _missing(context.bot, q.from_user.id)
        if miss:
            return await q.answer("❌ Abhi bhi saare channels join nahi hue!", show_alert=True)
        await q.answer("✅ Verified!", show_alert=True)
        try:
            await q.message.delete()
        except TelegramError:
            pass

    async def _fsub_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        if not u: return
        if not u or not is_master(u.id):
            return
        args = context.args or []
        with sqlite3.connect(db_file, timeout=30) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS fsub_channels (bot_id INTEGER, channel TEXT, PRIMARY KEY (bot_id, channel))")
            if args and args[0].lower() == "add" and len(args) > 1:
                ch = args[1].strip()
                conn.execute("INSERT OR IGNORE INTO fsub_channels (bot_id, channel) VALUES (0, ?)", (ch,))
                conn.commit()
                return await update.message.reply_text(f"✅ Master FJS added: <code>{ch}</code>", parse_mode="HTML")
            if args and args[0].lower() == "rm" and len(args) > 1:
                ch = args[1].strip()
                conn.execute("DELETE FROM fsub_channels WHERE bot_id=0 AND channel=?", (ch,))
                conn.commit()
                return await update.message.reply_text(f"🗑 Master FJS removed: <code>{ch}</code>", parse_mode="HTML")
            chs = [r[0] for r in conn.execute("SELECT channel FROM fsub_channels WHERE bot_id=0").fetchall()]
        await update.message.reply_text(
            "🔒 <b>Master FJS Channels</b>\n\n" + ("\n".join(f"• {c}" for c in chs) if chs else "None") +
            "\n\nUse: <code>/fsub add @channel</code> ya <code>/fsub rm @channel</code>",
            parse_mode="HTML"
        )

    master_app.add_handler(CommandHandler("fsub", _fsub_cmd), group=-2)
    master_app.add_handler(CallbackQueryHandler(_check_cb, pattern="^mfsub_check$"), group=-2)
    master_app.add_handler(CommandHandler("start", _gate), group=-2)
