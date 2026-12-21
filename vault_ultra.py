import asyncio, hashlib, html, secrets, sqlite3, time
from urllib.parse import quote
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

vl_states, vl_drafts, vl_cd, vl_tasks = {}, {}, {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="vl_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def gen_tok() -> str:
    return secrets.token_urlsafe(9)

def hash_pin(bot_id: int, tok: str, pin: str) -> str:
    return hashlib.sha256(f"{bot_id}:{tok}:{pin.strip()}".encode()).hexdigest()

def fmt_dur(sec: int) -> str:
    if not sec: return "OFF"
    return f"{sec // 60} min" if sec < 3600 else f"{sec // 3600} hr"

def msg_kind(msg) -> str:
    if msg.photo: return "photo"
    if msg.video: return "video"
    if msg.document: return "doc"
    if msg.audio: return "audio"
    if msg.voice: return "voice"
    if msg.animation: return "gif"
    if msg.sticker: return "sticker"
    return "text"

def msg_title(msg, kind: str) -> str:
    if msg.document and msg.document.file_name: return msg.document.file_name[:32]
    if msg.caption: return msg.caption.strip()[:32]
    if msg.text: return msg.text.strip()[:32]
    return f"{kind.title()} File"

def init_vault_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS vl_cfg (
            bot_id INTEGER PRIMARY KEY,
            vault_name TEXT DEFAULT 'Secure Vault',
            protect_on INTEGER DEFAULT 1,
            autodel_sec INTEGER DEFAULT 600,
            cooldown_sec INTEGER DEFAULT 3
        );
        CREATE TABLE IF NOT EXISTS vl_links (
            token TEXT PRIMARY KEY,
            bot_id INTEGER,
            title TEXT DEFAULT 'Secure File',
            pin TEXT DEFAULT '',
            max_views INTEGER DEFAULT 0,
            views INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS vl_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT,
            chat_id INTEGER,
            msg_id INTEGER,
            kind TEXT DEFAULT 'file'
        );
        CREATE TABLE IF NOT EXISTS vl_bans (
            bot_id INTEGER,
            user_id INTEGER,
            PRIMARY KEY (bot_id, user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_vl_items_tok ON vl_items(token);
        """)
        conn.commit()

async def render_vl(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError: pass

def schedule_delete(bot_id: int, bot, chat_id: int, msg_ids: list, delay: int, tok: str):
    async def _worker():
        try:
            await asyncio.sleep(delay)
            for mid in msg_ids:
                try: await bot.delete_message(chat_id, mid)
                except TelegramError: pass
            kb = InlineKeyboardMarkup([[cbtn("🔁 Get Again", callback_data=f"vlo_{tok}", style="primary")]])
            try:
                await bot.send_message(chat_id, "🗑 <b>Files auto-deleted for security.</b>", parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass
        except asyncio.CancelledError:
            pass
        finally:
            vl_tasks.get(bot_id, set()).discard(asyncio.current_task())
    t = asyncio.create_task(_worker())
    vl_tasks.setdefault(bot_id, set()).add(t)

def stop_bot_tasks(bot_id: int):
    for t in list(vl_tasks.pop(bot_id, set())):
        if not t.done(): t.cancel()

def attach_vault_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query = helpers["db_query"]
    is_master = helpers["is_master"]
    footer = helpers["footer"]
    forward_to_owners = helpers["forward_to_owners"]
    get_setting = helpers["get_setting"]
    master_uname = helpers["master_username"]
    send_start = helpers.get("send_start")
    render_start = helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT vault_name, protect_on, autodel_sec, cooldown_sec FROM vl_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO vl_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "Secure Vault", "protect": 1, "autodel": 600, "cd": 3}
        return {"name": r[0] or "Secure Vault", "protect": int(r[1]), "autodel": int(r[2]), "cd": int(r[3])}

    def is_banned(uid: int) -> bool:
        return bool(db_query("SELECT 1 FROM vl_bans WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True))

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        row = db_query("SELECT welcome_text FROM clones WHERE bot_id=?", (bot_id,), one=True)
        cw = row[0] if row and row[0] else ""
        body = cw if (cw and not cw.startswith("Welcome to @")) else "Protected file & media delivery with anti-forward lock, PIN links, view limits & auto-delete."
        txt = (
            f"╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  🛡 <b>{html.escape(cfg['name'].upper())}</b>\n"
            f"╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Hello, {html.escape(user.first_name or 'User')}!</b>\n"
            f"▸ {body}\n\n"
            f"🔒 <b>Forward Lock:</b> {'ON' if cfg['protect'] else 'OFF'}  |  ⏳ <b>Auto-Del:</b> {fmt_dur(cfg['autodel'])}\n"
            f"🛡 <i>Verified Vault via @{master_uname}</i>"
        )
        rows = [
            [cbtn("ℹ️ How It Works", "vl_info", style="primary"), cbtn("🛡 Security Status", "vl_stat", style="success")],
            [cbtn("📩 Contact Admin", "c_contact_dev", style="primary")],
        ]
        if is_admin(user.id):
            rows.append([cbtn("👑 Vault Admin Panel", "vla_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        lcnt = db_query("SELECT COUNT(*) FROM vl_links WHERE bot_id=?", (bot_id,), one=True)[0]
        ucnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        vcnt = db_query("SELECT COALESCE(SUM(views),0) FROM vl_links WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            f"👑 <b>Secure Vault Admin Panel</b>\n\n"
            f"🔗 <b>Links:</b> {lcnt} | 👁 <b>Opens:</b> {int(vcnt)} | 👥 <b>Users:</b> {ucnt}\n"
            f"🛡 <b>Anti-Forward:</b> {'ON' if cfg['protect'] else 'OFF'} | ⏳ <b>Auto-Del:</b> {fmt_dur(cfg['autodel'])}\n"
            f"⏱ <b>Cooldown:</b> {cfg['cd']}s"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("📤 Single File Link", "vla_single", style="success"), cbtn("📦 Batch Link", "vla_batch", style="success")],
            [cbtn("📋 Manage Links", "vla_links", style="primary"), cbtn("⚙️ Security Settings", "vla_sec", style="primary")],
            [cbtn("👤 Ban / Unban", "vla_users", style="danger"), cbtn("📢 Broadcast", "vla_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "vl_home", style="danger")]
        ])
        return txt, kb

    def link_card(tok: str, bot_uname: str):
        r = db_query("SELECT title, pin, max_views, views FROM vl_links WHERE bot_id=? AND token=?", (bot_id, tok), one=True)
        if not r: return None, None
        title, ph, mv, vw = r
        icnt = db_query("SELECT COUNT(*) FROM vl_items WHERE token=?", (tok,), one=True)[0]
        link = f"https://t.me/{bot_uname}?start=v_{tok}"
        lim_s = f"{vw}/{mv}" if mv > 0 else f"{vw}/∞"
        txt = (
            f"🔗 <b>Secure Link Card</b>\n\n"
            f"📄 <b>Title:</b> {html.escape(title)}\n"
            f"📦 <b>Files:</b> {icnt} | 👁 <b>Views:</b> {lim_s}\n"
            f"🔐 <b>PIN Lock:</b> {'ON' if ph else 'OFF'}\n\n"
            f"<code>{link}</code>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🔐 Set / Clear PIN", f"vll_pin_{tok}", style="primary"), cbtn("👁 View Limit", f"vll_lim_{tok}", style="primary")],
            [cbtn("📤 Share Link", url=f"https://t.me/share/url?url={quote(link)}", style="success"), cbtn("▶️ Preview", f"vlo_{tok}", style="success")],
            [cbtn("🗑 Revoke Link", f"vll_del_{tok}", style="danger"), cbtn("◀️ Links", "vla_links", style="primary")]
        ])
        return txt, kb

    async def deliver_link(target, context, tok: str, is_cb: bool, pin_ok: bool = False):
        uid = target.from_user.id
        send_fn = (lambda t, kb=None: render_vl(target, t, kb)) if is_cb else (lambda t, kb=None: target.reply_text(t, parse_mode="HTML", reply_markup=kb))
        if is_banned(uid) and not is_admin(uid):
            return await send_fn("🚫 You are banned from this vault.")
        cfg = get_cfg()
        if not is_admin(uid) and cfg["cd"] > 0:
            now = time.time()
            last = vl_cd.get((bot_id, uid), 0)
            if now - last < cfg["cd"]:
                return await send_fn(f"⏳ Please wait {int(cfg['cd'] - (now - last)) + 1}s before opening another link.")
            vl_cd[(bot_id, uid)] = now
        r = db_query("SELECT title, pin, max_views, views FROM vl_links WHERE bot_id=? AND token=?", (bot_id, tok), one=True)
        if not r:
            return await send_fn("❌ <b>Invalid or revoked link.</b>", InlineKeyboardMarkup([[cbtn("🏠 Home", "vl_home", style="primary")]]))
        title, pin_h, max_v, views = r
        if max_v > 0 and views >= max_v and not is_admin(uid):
            return await send_fn("🔥 <b>Link expired</b> (max view limit reached).")
        if pin_h and not pin_ok and not is_admin(uid):
            vl_drafts[(bot_id, uid)] = {"pin_tok": tok}
            vl_states[(bot_id, uid)] = "wait_pin"
            return await send_fn(f"🔐 <b>Password Protected</b>\n\nSend the secret PIN to unlock <b>{html.escape(title)}</b>:", cancel_kb("vl_home"))
        items = db_query("SELECT chat_id, msg_id FROM vl_items WHERE token=? ORDER BY id ASC", (tok,), fetch=True)
        if not items:
            return await send_fn("⚠️ No files attached to this link.")
        if not is_admin(uid):
            db_query("UPDATE vl_links SET views=views+1 WHERE token=?", (tok,))
        sent_ids = []
        for cid, mid in items:
            try:
                m = await context.bot.copy_message(chat_id=uid, from_chat_id=cid, message_id=mid, protect_content=bool(cfg["protect"]))
                sent_ids.append(m.message_id)
                await asyncio.sleep(0.08)
            except TelegramError:
                pass
        if not sent_ids:
            return await send_fn("⚠️ Original files are unavailable.")
        note_parts = [f"🛡 Forward Lock: <b>{'ON' if cfg['protect'] else 'OFF'}</b>"]
        if cfg["autodel"] > 0:
            note_parts.append(f"⏳ Auto-delete in <b>{fmt_dur(cfg['autodel'])}</b>")
        note_msg = await context.bot.send_message(uid, " • ".join(note_parts), parse_mode="HTML")
        sent_ids.append(note_msg.message_id)
        if cfg["autodel"] > 0:
            schedule_delete(bot_id, context.bot, uid, sent_ids, cfg["autodel"], tok)

    async def vl_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        vl_states.pop((bot_id, uid), None); vl_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        if is_banned(uid) and not is_admin(uid):
            return await update.message.reply_text("🚫 You are banned from this vault.")
        if context.args and context.args[0].startswith("v_"):
            return await deliver_link(update.message, context, context.args[0][2:], False)
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def vl_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def vl_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def vl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid, data = q.from_user.id, q.data
        await q.answer()
        if is_banned(uid) and not is_admin(uid):
            return await q.answer("🚫 Banned.", show_alert=True)

        if data == "vl_home":
            vl_states.pop((bot_id, uid), None); vl_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_vl(q, txt, kb))
        if data == "c_contact_dev":
            vl_states[(bot_id, uid)] = "contact_dev"
            return await render_vl(q, "📩 <b>Message Admin</b>\n\nSend text or photo below:", cancel_kb("vl_home"))
        if data == "vl_info":
            return await render_vl(q, "ℹ️ <b>How Secure Vault Works</b>\n\n• Open any shared link to receive files securely.\n• Locked links ask for a secret PIN first.\n• Files auto-delete on schedule to protect privacy.", InlineKeyboardMarkup([[cbtn("◀️ Home", "vl_home", style="danger")]]))
        if data == "vl_stat":
            cfg = get_cfg()
            return await render_vl(q, f"🛡 <b>Security Status</b>\n\n• Forward/Save Lock: <b>{'ON' if cfg['protect'] else 'OFF'}</b>\n• Auto-Delete: <b>{fmt_dur(cfg['autodel'])}</b>\n• Anti-Flood Cooldown: <b>{cfg['cd']}s</b>\n• PIN Hashing: <b>SHA-256</b>\n• Engine: <b>Official Bot API Only</b>", InlineKeyboardMarkup([[cbtn("◀️ Home", "vl_home", style="danger")]]))
        if data.startswith("vlo_"):
            return await deliver_link(q, context, data[4:], True)

        if not is_admin(uid): return
        if data in ("vla_panel", "ua_panel"):
            vl_states.pop((bot_id, uid), None); vl_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await render_vl(q, txt, kb)
        if data == "vla_single":
            vl_states[(bot_id, uid)] = "single_up"
            return await render_vl(q, "📤 <b>Single File Link</b>\n\nSend any photo, video, PDF, audio, or text:", cancel_kb("vla_panel"))
        if data == "vla_batch":
            vl_drafts[(bot_id, uid)] = {"items": []}
            vl_states[(bot_id, uid)] = "batch_up"
            return await render_vl(q, "📦 <b>Batch Upload Mode</b>\n\nSend files one by one (or as album). When finished, tap <b>✅ Generate Link</b>.", InlineKeyboardMarkup([[cbtn("✅ Generate Link", "vlb_done", style="success")], [cbtn("❌ Cancel", "vla_panel", style="danger")]]))
        if data == "vlb_done":
            d = vl_drafts.pop((bot_id, uid), None)
            vl_states.pop((bot_id, uid), None)
            items = d.get("items", []) if d else []
            if not items:
                return await render_vl(q, "⚠️ No files uploaded yet.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "vla_panel", style="danger")]]))
            tok = gen_tok()
            title = items[0][3] if len(items[0]) > 3 else f"Batch ({len(items)} files)"
            db_query("INSERT INTO vl_links (token, bot_id, title, created_at) VALUES (?, ?, ?, ?)", (tok, bot_id, f"{title} (+{len(items)-1})" if len(items) > 1 else title, int(time.time())))
            for cid, mid, k, _ in items:
                db_query("INSERT INTO vl_items (token, chat_id, msg_id, kind) VALUES (?, ?, ?, ?)", (tok, cid, mid, k))
            txt, kb = link_card(tok, context.bot.username)
            return await render_vl(q, txt, kb)
        if data == "vla_links":
            rows = db_query("SELECT token, title, pin, views, max_views FROM vl_links WHERE bot_id=? ORDER BY created_at DESC LIMIT 12", (bot_id,), fetch=True)
            if not rows:
                return await render_vl(q, "📭 No links created yet.", InlineKeyboardMarkup([[cbtn("📤 Create Link", "vla_single", style="success")], [cbtn("◀️ Back", "vla_panel", style="danger")]]))
            btns = [[cbtn(f"{'🔐' if ph else '🔗'} {t[:18]} ({v}/{m or '∞'})", f"vll_v_{tk}", style="primary")] for tk, t, ph, v, m in rows]
            btns.append([cbtn("◀️ Panel", "vla_panel", style="danger")])
            return await render_vl(q, f"📋 <b>Saved Links ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith("vll_v_"):
            txt, kb = link_card(data[6:], context.bot.username)
            return await render_vl(q, txt or "❌ Not found.", kb or InlineKeyboardMarkup([[cbtn("◀️ Links", "vla_links", style="danger")]]))
        if data.startswith("vll_pin_"):
            tok = data[8:]
            vl_drafts[(bot_id, uid)] = {"edit_tok": tok}; vl_states[(bot_id, uid)] = "set_pin"
            return await render_vl(q, "🔐 Send PIN/password (2–20 chars) for this link, or type <code>off</code> to remove lock:", cancel_kb(f"vll_v_{tok}"))
        if data.startswith("vll_lim_"):
            tok = data[8:]
            vl_drafts[(bot_id, uid)] = {"edit_tok": tok}; vl_states[(bot_id, uid)] = "set_maxv"
            return await render_vl(q, "👁 Send max view count (e.g. <code>5</code>), or <code>0</code> for unlimited:", cancel_kb(f"vll_v_{tok}"))
        if data.startswith("vll_del_"):
            tok = data[8:]
            db_query("DELETE FROM vl_items WHERE token=?", (tok,))
            db_query("DELETE FROM vl_links WHERE bot_id=? AND token=?", (bot_id, tok))
            txt, kb = admin_view()
            return await render_vl(q, f"🗑 Link revoked!\n\n{txt}", kb)
        if data == "vla_sec":
            cfg = get_cfg()
            kb = InlineKeyboardMarkup([
                [cbtn(f"🛡 Forward Lock: {'ON' if cfg['protect'] else 'OFF'}", "vls_prot", style="success" if cfg["protect"] else "danger")],
                [cbtn(f"⏳ Auto-Del: {fmt_dur(cfg['autodel'])}", "vls_del", style="primary"), cbtn(f"⏱ Cooldown: {cfg['cd']}s", "vls_cd", style="primary")],
                [cbtn("🏷 Vault Name", "vls_name", style="primary"), cbtn("✏️ Welcome", "vls_wel", style="primary")],
                [cbtn("🖼 Start Banner", "vls_ban", style="primary"), cbtn("◀️ Panel", "vla_panel", style="danger")]
            ])
            return await render_vl(q, "⚙️ <b>Security & UI Settings</b>", kb)
        if data == "vls_prot":
            db_query("UPDATE vl_cfg SET protect_on=1-protect_on WHERE bot_id=?", (bot_id,))
            cfg = get_cfg()
            return await render_vl(q, f"🛡 Forward Lock is now <b>{'ON' if cfg['protect'] else 'OFF'}</b>", InlineKeyboardMarkup([[cbtn("◀️ Settings", "vla_sec", style="primary")]]))
        if data == "vls_del":
            opts = [0, 300, 600, 1800, 3600]
            cur = get_cfg()["autodel"]
            nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else 600
            db_query("UPDATE vl_cfg SET autodel_sec=? WHERE bot_id=?", (nxt, bot_id))
            return await render_vl(q, f"⏳ Auto-Delete set to <b>{fmt_dur(nxt)}</b>", InlineKeyboardMarkup([[cbtn("◀️ Settings", "vla_sec", style="primary")]]))
        if data == "vls_cd":
            opts = [0, 3, 5, 10]
            cur = get_cfg()["cd"]
            nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else 3
            db_query("UPDATE vl_cfg SET cooldown_sec=? WHERE bot_id=?", (nxt, bot_id))
            return await render_vl(q, f"⏱ Cooldown set to <b>{nxt}s</b>", InlineKeyboardMarkup([[cbtn("◀️ Settings", "vla_sec", style="primary")]]))
        if data in ("vls_name", "vls_wel", "vls_ban"):
            vl_states[(bot_id, uid)] = data
            pm = {"vls_name": "🏷 Send new Vault name:", "vls_wel": "✏️ Send new welcome text:", "vls_ban": "🖼 Send Photo, GIF, or Video banner:"}
            return await render_vl(q, pm[data], cancel_kb("vla_sec"))
        if data == "vla_users":
            return await render_vl(q, "👤 <b>Ban / Unban Manager</b>", InlineKeyboardMarkup([[cbtn("🚫 Ban User ID", "vlu_ban", style="danger"), cbtn("✅ Unban User ID", "vlu_unban", style="success")], [cbtn("◀️ Panel", "vla_panel", style="primary")]]))
        if data in ("vlu_ban", "vlu_unban"):
            vl_states[(bot_id, uid)] = data
            return await render_vl(q, "Send numeric User ID:", cancel_kb("vla_users"))
        if data == "vla_bc":
            vl_states[(bot_id, uid)] = "set_bc"
            return await render_vl(q, "📢 Send broadcast message (text/photo/video):", cancel_kb("vla_panel"))

    async def vl_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        state = vl_states.get((bot_id, uid))
        if not state: return
        try:
            if state == "contact_dev":
                vl_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                txt = msg.caption if msg.photo else (msg.text or "")
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pb)
                return await msg.reply_text("✅ Message sent to Admin!")
            if state == "wait_pin" and msg.text:
                pin = msg.text.strip()
                try: await msg.delete()
                except TelegramError: pass
                d = vl_drafts.get((bot_id, uid))
                if not d:
                    vl_states.pop((bot_id, uid), None)
                    return await msg.reply_text("❌ Session expired.")
                tok = d["pin_tok"]
                r = db_query("SELECT pin FROM vl_links WHERE bot_id=? AND token=?", (bot_id, tok), one=True)
                if not r or not secrets.compare_digest(hash_pin(bot_id, tok, pin), r[0]):
                    return await msg.reply_text("❌ Wrong PIN. Try again:", reply_markup=cancel_kb("vl_home"))
                vl_states.pop((bot_id, uid), None); vl_drafts.pop((bot_id, uid), None)
                return await deliver_link(msg, context, tok, False, pin_ok=True)
            if not is_admin(uid): return
            if state == "single_up":
                vl_states.pop((bot_id, uid), None)
                k = msg_kind(msg); t = msg_title(msg, k); tok = gen_tok()
                db_query("INSERT INTO vl_links (token, bot_id, title, created_at) VALUES (?, ?, ?, ?)", (tok, bot_id, t, int(time.time())))
                db_query("INSERT INTO vl_items (token, chat_id, msg_id, kind) VALUES (?, ?, ?, ?)", (tok, msg.chat_id, msg.message_id, k))
                txt, kb = link_card(tok, context.bot.username)
                return await msg.reply_text(txt, parse_mode="HTML", reply_markup=kb)
            if state == "batch_up":
                d = vl_drafts.setdefault((bot_id, uid), {"items": []})
                k = msg_kind(msg); t = msg_title(msg, k)
                d["items"].append((msg.chat_id, msg.message_id, k, t))
                return await msg.reply_text(f"✅ Added <b>#{len(d['items'])}</b> to batch.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("✅ Generate Link", "vlb_done", style="success")], [cbtn("❌ Cancel", "vla_panel", style="danger")]]))
            if state == "set_pin" and msg.text:
                val = msg.text.strip()
                try: await msg.delete()
                except TelegramError: pass
                tok = vl_drafts.pop((bot_id, uid))["edit_tok"]; vl_states.pop((bot_id, uid), None)
                if val.lower() == "off":
                    db_query("UPDATE vl_links SET pin='' WHERE bot_id=? AND token=?", (bot_id, tok))
                else:
                    if not (2 <= len(val) <= 20): return await msg.reply_text("❌ PIN must be 2–20 chars.")
                    db_query("UPDATE vl_links SET pin=? WHERE bot_id=? AND token=?", (hash_pin(bot_id, tok, val), bot_id, tok))
                txt, kb = link_card(tok, context.bot.username)
                return await msg.reply_text(f"✅ PIN updated!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            if state == "set_maxv" and msg.text and msg.text.strip().isdigit():
                tok = vl_drafts.pop((bot_id, uid))["edit_tok"]; vl_states.pop((bot_id, uid), None)
                db_query("UPDATE vl_links SET max_views=? WHERE bot_id=? AND token=?", (int(msg.text.strip()), bot_id, tok))
                txt, kb = link_card(tok, context.bot.username)
                return await msg.reply_text(f"✅ View limit saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            if state == "vls_name" and msg.text:
                db_query("UPDATE vl_cfg SET vault_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif state == "vls_wel" and msg.text:
                db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (msg.text, bot_id))
            elif state == "vls_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif state in ("vlu_ban", "vlu_unban") and msg.text and msg.text.strip().isdigit():
                tid = int(msg.text.strip())
                if state == "vlu_ban": db_query("INSERT OR IGNORE INTO vl_bans (bot_id, user_id) VALUES (?, ?)", (bot_id, tid))
                else: db_query("DELETE FROM vl_bans WHERE bot_id=? AND user_id=?", (bot_id, tid))
            elif state == "set_bc":
                vl_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0
                st = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await st.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else:
                return
            vl_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", vl_start))
    app.add_handler(CommandHandler("admin", vl_admin_cmd))
    app.add_handler(CommandHandler(["developer", "about_developer"], vl_dev))
    app.add_handler(CallbackQueryHandler(vl_callback))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), vl_messages))
