import html, re, sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, ApplicationHandlerStop, filters
)
from telegram.error import TelegramError

soc_states = {}  # {uid: ("add"|"edit"|"preset", payload)}

PRESETS = {
    "ig": ("📸 Instagram", "Instagram username ya link bhejo (e.g. <code>@username</code> ya <code>https://instagram.com/...</code>):"),
    "yt": ("▶️ YouTube", "Apne YouTube channel ka full link bhejo (e.g. <code>https://youtube.com/@channel</code>):"),
    "wa": ("💬 WhatsApp", "Apna WhatsApp number (country code ke saath, e.g. <code>919876543210</code>) ya wa.me link bhejo:"),
    "app": ("📱 My Apps", "App / Download link aur naam bhejo:\nFormat: <code>App Name | https://link...</code>"),
    "custom": ("🔗 Custom Link", "Format bhejo: <code>Button Name | https://your-link.com</code>"),
}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def _q(db_file: str, sql: str, params=(), one=False, fetch=False):
    with sqlite3.connect(db_file, timeout=30) as conn:
        cur = conn.execute(sql, params)
        if one: return cur.fetchone()
        if fetch: return cur.fetchall()
        conn.commit()
        return cur.lastrowid

def init_socials_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS master_socials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label TEXT NOT NULL,
            url TEXT NOT NULL
        )
        """)
        conn.commit()

def normalize_url(kind: str, raw: str) -> str:
    raw = raw.strip()
    if raw.startswith(("http://", "https://", "tg://")):
        return raw
    if kind == "ig":
        return f"https://instagram.com/{raw.lstrip('@')}"
    if kind == "wa":
        digits = re.sub(r"\D", "", raw)
        return f"https://wa.me/{digits}" if len(digits) >= 8 else ""
    if raw.startswith("@"):
        return f"https://t.me/{raw.lstrip('@')}"
    if "." in raw and " " not in raw:
        return "https://" + raw
    return ""

async def render_soc(q, text: str, kb):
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

def attach_socials(master_app, db_file: str, is_master, master_uname: str):
    def user_view():
        rows = _q(db_file, "SELECT label, url FROM master_socials ORDER BY id ASC", fetch=True)
        btns = []
        for i in range(0, len(rows), 2):
            pair = [cbtn(lbl, url=u, style="primary") for lbl, u in rows[i:i+2]]
            btns.append(pair)
        btns.append([cbtn("◀️ Close", callback_data="soc_close", style="danger")])
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "  🌐 <b>ᴄᴏɴᴛᴀᴄᴛ • sᴏᴄɪᴀʟs • ᴀᴘᴘs</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            + ("Direct contact ya follow karne ke liye neeche buttons tap karein:" if rows else "<i>Abhi koi social/contact link add nahi kiya gaya hai.</i>")
        )
        return txt, InlineKeyboardMarkup(btns)

    def admin_view():
        rows = _q(db_file, "SELECT id, label, url FROM master_socials ORDER BY id ASC", fetch=True)
        lines = [f"• <b>{html.escape(l)}</b> → <code>{html.escape(u[:38])}</code>" for _, l, u in rows]
        txt = (
            "🌐 <b>Manage Social, WhatsApp & App Links</b>\n\n"
            + ("\n".join(lines) if lines else "<i>No links added yet.</i>")
            + "\n\n<i>Neeche se naya link add karein ya kisi existing link ko edit/delete karein:</i>"
        )
        btns = [
            [cbtn("📸 + Instagram", "soca_p_ig", style="success"), cbtn("▶️ + YouTube", "soca_p_yt", style="success")],
            [cbtn("💬 + WhatsApp", "soca_p_wa", style="success"), cbtn("📱 + App Link", "soca_p_app", style="primary")],
            [cbtn("🔗 + Custom Link", "soca_p_custom", style="primary")],
        ]
        for lid, lbl, _ in rows:
            btns.append([
                cbtn(f"✏️ {lbl[:16]}", f"soca_ed_{lid}", style="primary"),
                cbtn("🗑 Del", f"soca_dl_{lid}", style="danger")
            ])
        btns.append([cbtn("👀 User Preview", "soc_view", style="success"), cbtn("◀️ Close", "soc_close", style="danger")])
        return txt, InlineKeyboardMarkup(btns)

    async def cmd_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt, kb = user_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def cmd_links(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not is_master(update.effective_user.id):
            return
        soc_states.pop(update.effective_user.id, None)
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def soc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not q or not q.from_user: return
        uid, data = q.from_user.id, q.data or ""
        if not data.startswith(("soc_", "soca_")):
            return
        await q.answer()
        if data == "soc_close":
            soc_states.pop(uid, None)
            try: await q.message.delete()
            except TelegramError: pass
            raise ApplicationHandlerStop
        if data == "soc_view":
            txt, kb = user_view()
            await render_soc(q, txt, kb)
            raise ApplicationHandlerStop
        if not is_master(uid):
            raise ApplicationHandlerStop
        if data == "soca_panel":
            soc_states.pop(uid, None)
            txt, kb = admin_view()
            await render_soc(q, txt, kb)
            raise ApplicationHandlerStop
        if data.startswith("soca_p_"):
            kind = data[7:]
            lbl, prompt = PRESETS[kind]
            soc_states[uid] = ("add", kind)
            await render_soc(q, f"<b>{lbl}</b>\n\n{prompt}", InlineKeyboardMarkup([[cbtn("❌ Cancel", "soca_panel", style="danger")]]))
            raise ApplicationHandlerStop
        if data.startswith("soca_ed_"):
            lid = int(data[8:])
            r = _q(db_file, "SELECT label, url FROM master_socials WHERE id=?", (lid,), one=True)
            if not r:
                await q.answer("Not found", show_alert=True)
                raise ApplicationHandlerStop
            soc_states[uid] = ("edit", lid)
            await render_soc(
                q,
                f"✏️ <b>Edit Link:</b> {html.escape(r[0])}\nCurrent: <code>{html.escape(r[1])}</code>\n\n"
                f"Naya link bhejo (ya naam+link dono badalne ke liye: <code>New Name | https://...</code>):",
                InlineKeyboardMarkup([[cbtn("❌ Cancel", "soca_panel", style="danger")]])
            )
            raise ApplicationHandlerStop
        if data.startswith("soca_dl_"):
            _q(db_file, "DELETE FROM master_socials WHERE id=?", (int(data[8:]),))
            txt, kb = admin_view()
            await render_soc(q, f"🗑 Link deleted!\n\n{txt}", kb)
            raise ApplicationHandlerStop

    async def soc_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user or not msg.text:
            return
        uid = update.effective_user.id
        st = soc_states.get(uid)
        if not st or not is_master(uid):
            return
        mode, payload = st
        raw = msg.text.strip()
        if mode == "add":
            kind = payload
            if kind in ("app", "custom"):
                if "|" not in raw:
                    await msg.reply_text("❌ Format use karein: <code>Name | https://link...</code>", parse_mode="HTML")
                    raise ApplicationHandlerStop
                lbl, u_raw = [x.strip() for x in raw.split("|", 1)]
                url = normalize_url(kind, u_raw)
            else:
                lbl = PRESETS[kind][0]
                if "|" in raw:
                    lbl, u_raw = [x.strip() for x in raw.split("|", 1)]
                    url = normalize_url(kind, u_raw)
                else:
                    url = normalize_url(kind, raw)
            if not url:
                await msg.reply_text("❌ Valid URL / username / WhatsApp number bhejo.")
                raise ApplicationHandlerStop
            _q(db_file, "INSERT INTO master_socials (label, url) VALUES (?, ?)", (lbl[:28], url))
        elif mode == "edit":
            lid = payload
            if "|" in raw:
                lbl, u_raw = [x.strip() for x in raw.split("|", 1)]
                url = normalize_url("custom", u_raw)
                if not url:
                    await msg.reply_text("❌ Valid URL bhejo.")
                    raise ApplicationHandlerStop
                _q(db_file, "UPDATE master_socials SET label=?, url=? WHERE id=?", (lbl[:28], url, lid))
            else:
                url = normalize_url("custom", raw)
                if not url:
                    await msg.reply_text("❌ Valid URL bhejo.")
                    raise ApplicationHandlerStop
                _q(db_file, "UPDATE master_socials SET url=? WHERE id=?", (url, lid))
        soc_states.pop(uid, None)
        txt, kb = admin_view()
        await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    master_app.add_handler(CommandHandler("contact", cmd_contact), group=-5)
    master_app.add_handler(CommandHandler("links", cmd_links), group=-5)
    master_app.add_handler(CallbackQueryHandler(soc_cb, pattern=r"^soca?_"), group=-5)
    master_app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), soc_msg), group=-5)
