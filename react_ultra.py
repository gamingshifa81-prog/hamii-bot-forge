import asyncio, html, random, sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

try:
    from telegram import ReactionTypeEmoji
except ImportError:
    ReactionTypeEmoji = None

rc_states, rc_last_err = {}, {}
DEFAULT_EMOJIS = "👍 ❤️ 🔥 🥰 👏 😁 🎉 🤩 🙏 👌 😍 ⚡ 💯 🏆 💘 ❤️‍🔥"

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="rca_panel"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def init_react_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS rc_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT 'AUTO-REACTION PRO',
            enabled INTEGER DEFAULT 1,
            is_big INTEGER DEFAULT 0,
            emojis TEXT DEFAULT '👍 ❤️ 🔥 🥰 👏 😁 🎉 🤩 🙏 👌 😍 ⚡ 💯 🏆 💘 ❤️‍🔥',
            total_reacts INTEGER DEFAULT 0
        );
        """)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(rc_cfg)").fetchall()}
        for col, ddl in (
            ("bot_name", "TEXT DEFAULT 'AUTO-REACTION PRO'"),
            ("enabled", "INTEGER DEFAULT 1"),
            ("is_big", "INTEGER DEFAULT 0"),
            ("emojis", f"TEXT DEFAULT '{DEFAULT_EMOJIS}'"),
            ("total_reacts", "INTEGER DEFAULT 0"),
        ):
            if col not in cols:
                conn.execute(f"ALTER TABLE rc_cfg ADD COLUMN {col} {ddl}")
        conn.commit()

async def render_rc(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError:
            try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass

def attach_react_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, enabled, is_big, emojis, total_reacts FROM rc_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO rc_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "AUTO-REACTION PRO", "on": 1, "big": 0, "em": DEFAULT_EMOJIS.split(), "cnt": 0}
        pool = [e.strip() for e in (r[3] or DEFAULT_EMOJIS).split() if e.strip()] or DEFAULT_EMOJIS.split()
        return {"name": r[0] or "AUTO-REACTION PRO", "on": int(r[1] if r[1] is not None else 1), "big": int(r[2] or 0), "em": pool, "cnt": int(r[4] or 0)}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user, bot_uname: str):
        cfg = get_cfg()
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  🔥 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Status:</b> {'🟢 ACTIVE' if cfg['on'] else '🔴 PAUSED'}  |  <b>Reacts:</b> {cfg['cnt']}\n"
            f"▸ <b>Emojis:</b> {' '.join(cfg['em'][:10])}\n\n"
            "📌 <b>Setup (10 Sec):</b>\n"
            "1. Neeche button se bot ko apne <b>Channel ya Group mein Admin</b> banao.\n"
            "2. Koi bhi post/message bhejo — instant reaction aayega!"
        )
        rows = [
            [cbtn("➕ Add to Channel (Admin)", url=f"https://t.me/{bot_uname}?startchannel&admin=post_messages+edit_messages+delete_messages", style="success")],
            [cbtn("➕ Add to Group (Admin)", url=f"https://t.me/{bot_uname}?startgroup&admin=delete_messages+restrict_members", style="primary")],
            [cbtn("📩 Contact Admin", "c_contact_dev", style="primary")],
        ]
        if is_admin(user.id):
            rows.append([cbtn("👑 Reaction Admin Panel", "rca_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        err = rc_last_err.get(bot_id, "None")
        txt = (
            "👑 <b>Auto-Reaction Pro — Admin Panel</b>\n\n"
            f"⚡ <b>Auto-React:</b> {'🟢 ON' if cfg['on'] else '🔴 OFF'} | 💥 <b>Big FX:</b> {'ON' if cfg['big'] else 'OFF'}\n"
            f"🔥 <b>Total Reactions:</b> {cfg['cnt']} | 👥 <b>Users:</b> {uc}\n"
            f"🎭 <b>Pool:</b> {' '.join(cfg['em'][:12])}\n"
            f"🩺 <b>Last Error:</b> <code>{html.escape(err[:90])}</code>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn(f"⚡ Auto-React: {'ON' if cfg['on'] else 'OFF'}", "rca_on", style="success" if cfg["on"] else "danger"), cbtn(f"💥 Big FX: {'ON' if cfg['big'] else 'OFF'}", "rca_big", style="primary")],
            [cbtn("🎭 Edit Emojis", "rca_em", style="primary"), cbtn("♻️ Reset Emojis", "rca_reset", style="primary")],
            [cbtn("🏷 Bot Title", "rca_name", style="primary"), cbtn("🖼 Start Banner", "rca_ban", style="primary")],
            [cbtn("📢 Broadcast", "rca_bc", style="success"), cbtn("🔒 Force-Join", "fsub_panel", style="primary")],
            [cbtn("◀️ Home", "rc_home", style="danger")],
        ])
        return txt, kb

    async def do_react(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.channel_post or update.message
        if not msg or not msg.chat or msg.chat.type == "private":
            return
        cfg = get_cfg()
        if not cfg["on"]:
            return
        await asyncio.sleep((bot_id % 5) * 0.22)
        pool = cfg["em"]
        emo = pool[(msg.message_id + bot_id) % len(pool)]
        bname = getattr(context.bot, "username", str(bot_id))
        for pick in (emo, "👍", "❤️", "🔥"):
            try:
                r_obj = [ReactionTypeEmoji(pick)] if ReactionTypeEmoji else [pick]
                await context.bot.set_message_reaction(
                    chat_id=msg.chat_id, message_id=msg.message_id,
                    reaction=r_obj, is_big=bool(cfg["big"])
                )
                db_query("UPDATE rc_cfg SET total_reacts=total_reacts+1 WHERE bot_id=?", (bot_id,))
                rc_last_err.pop(bot_id, None)
                return
            except TelegramError as e:
                rc_last_err[bot_id] = str(e)

    async def rc_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        rc_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user, context.bot.username); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def rc_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        rc_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def rc_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def rc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "rc_home":
            rc_states.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user, context.bot.username); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_rc(q, txt, kb))
        if data == "c_contact_dev":
            rc_states[(bot_id, uid)] = "contact_dev"
            return await render_rc(q, "📩 <b>Contact Admin</b>\n\nApna message bhejo:", cancel_kb("rc_home"))
        if not is_admin(uid): return
        if data in ("rca_panel", "ua_panel"):
            rc_states.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_rc(q, txt, kb)
        if data == "rca_on":
            db_query("UPDATE rc_cfg SET enabled=1-enabled WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_rc(q, txt, kb)
        if data == "rca_big":
            db_query("UPDATE rc_cfg SET is_big=1-is_big WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_rc(q, txt, kb)
        if data == "rca_reset":
            db_query("UPDATE rc_cfg SET emojis=? WHERE bot_id=?", (DEFAULT_EMOJIS, bot_id))
            txt, kb = admin_view(); return await render_rc(q, f"♻️ Emojis reset!\n\n{txt}", kb)
        if data in ("rca_em", "rca_name", "rca_ban", "rca_bc"):
            rc_states[(bot_id, uid)] = data
            pm = {
                "rca_em": "🎭 Space dekar reaction emojis bhejo\nExample: <code>🔥 ❤️ 👍 😍 ⚡ 💯 🎉</code>",
                "rca_name": "🏷 Send new Bot Title:",
                "rca_ban": "🖼 Send Photo, GIF, or Video banner:",
                "rca_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_rc(q, pm[data], cancel_kb("rca_panel"))

    async def rc_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = rc_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                rc_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Message sent to Admin!")
            if not is_admin(uid): return
            if st == "rca_em" and msg.text:
                ems = " ".join(e.strip() for e in msg.text.split() if e.strip())
                if not ems: return await msg.reply_text("❌ Valid emojis bhejo.")
                db_query("UPDATE rc_cfg SET emojis=? WHERE bot_id=?", (ems, bot_id))
            elif st == "rca_name" and msg.text:
                db_query("UPDATE rc_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "rca_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "rca_bc":
                rc_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            rc_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    # group=-2 ensures channel posts & group messages NEVER get blocked by private FSub handlers
    app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST | filters.ChatType.GROUPS, do_react), group=-10)
    app.add_handler(CommandHandler("start", rc_start))
    app.add_handler(CommandHandler("admin", rc_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], rc_dev))
    app.add_handler(CallbackQueryHandler(rc_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), rc_msg))
