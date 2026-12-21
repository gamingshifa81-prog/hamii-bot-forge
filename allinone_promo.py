import html, io, os, sqlite3
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, ApplicationHandlerStop, filters
from telegram.error import TelegramError

DEFAULT_CH = "@hamiitech"
aio_states = {}

BOLD_FONTS = (
    "/system/fonts/Roboto-Bold.ttf",
    "/system/fonts/RobotoStatic-Bold.ttf",
    "/system/fonts/NotoSans-Bold.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
)
REG_FONTS = (
    "/system/fonts/Roboto-Medium.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf",
)

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def _q(db_file: str, sql: str, params=(), one=False):
    with sqlite3.connect(db_file, timeout=30) as conn:
        cur = conn.execute(sql, params)
        if one: return cur.fetchone()
        conn.commit()

def _get(db_file: str, k: str, default: str = "") -> str:
    r = _q(db_file, "SELECT v FROM cp_cfg WHERE k=?", (k,), one=True)
    return r[0] if (r and r[0]) else default

def _set(db_file: str, k: str, v: str):
    _q(db_file, "INSERT OR REPLACE INTO cp_cfg (k, v) VALUES (?, ?)", (k, str(v)))

def _font(sz: int, bold: bool = True):
    for p in (BOLD_FONTS if bold else REG_FONTS):
        if os.path.exists(p):
            try: return ImageFont.truetype(p, size=sz)
            except Exception: pass
    try: return ImageFont.load_default(size=sz)
    except TypeError: return ImageFont.load_default()

def build_aio_caption(master_uname: str, custom: str = "") -> str:
    u = (master_uname or "Hamii_cloner_bot").lstrip("@")
    if custom.strip():
        return custom.replace("{bot}", f"@{u}")
    return (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
        "  ⚡ <b>ʜᴀᴍɪɪ ғᴏʀɢᴇ  •  ᴀʟʟ-ɪɴ-ᴏɴᴇ</b>\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
        "<b>Build, launch &amp; scale your own Telegram bots in seconds — zero coding, zero servers, zero limits.</b>\n\n"
        "<blockquote>"
        "✦ <b>Instant One-Tap Deploy</b> — Paste your token and go live immediately\n"
        "✦ <b>Full Admin Control</b> — Custom branding, UPI QR, force-join &amp; broadcasts\n"
        "✦ <b>Cloud-Grade Speed</b> — Clean interface &amp; reliable 24/7 uptime"
        "</blockquote>\n\n"
        "<i>Stop hunting for separate bots. Everything you need lives inside one powerful creator hub.</i>\n\n"
        "👇 <b>Tap the button below to launch your bot for free:</b>\n"
        f"🤖 @{html.escape(u)}  •  📢 @hamiitech"
    )

def build_aio_kb(master_uname: str, colored: bool = True) -> InlineKeyboardMarkup:
    u = (master_uname or "Hamii_cloner_bot").lstrip("@")
    s1 = "success" if colored else None
    s2 = "primary" if colored else None
    s3 = "danger" if colored else None
    return InlineKeyboardMarkup([
        [cbtn("⚡ Start HAMII FORGE", url=f"https://t.me/{u}", style=s1)],
        [
            cbtn("📢 Official Channel", url="https://t.me/hamiitech", style=s2),
            cbtn("🔥 Create Free Bot", url=f"https://t.me/{u}?start=start", style=s3),
        ],
    ])

def make_aio_banner(master_uname: str) -> io.BytesIO:
    W, H = 1280, 720
    img = Image.new("RGBA", (W, H), (8, 10, 24, 255))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        d.line([(0, y), (W, y)], fill=(int(8 + 14 * t), int(10 + 6 * t), int(24 + 26 * t), 255))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for x in range(0, W, 48): od.line([(x, 0), (x, H)], fill=(147, 51, 234, 22), width=1)
    for y in range(0, H, 48): od.line([(0, y), (W, y)], fill=(147, 51, 234, 22), width=1)
    for r, a in ((340, 26), (240, 32), (140, 36)):
        od.ellipse([220 - r, 140 - r, 220 + r, 140 + r], fill=(147, 51, 234, a))
        od.ellipse([W - 220 - r, H - 140 - r, W - 220 + r, H - 140 + r], fill=(250, 204, 21, int(a * 0.7)))
    od.rounded_rectangle([54, 54, W - 54, H - 54], radius=38, fill=(14, 16, 36, 175), outline=(168, 85, 247, 210), width=4)
    od.rounded_rectangle([70, 70, W - 70, H - 70], radius=30, fill=(0, 0, 0, 0), outline=(250, 204, 21, 110), width=2)
    od.rounded_rectangle([420, 128, W - 420, 182], radius=27, fill=(147, 51, 234, 55), outline=(192, 132, 252, 200), width=2)
    img = Image.alpha_composite(img, ov)

    d = ImageDraw.Draw(img)
    d.text((W // 2, 155), "NEXT-GEN TELEGRAM ENGINE", fill=(238, 230, 255, 255), anchor="mm", font=_font(22, True))
    d.text((W // 2, 315), "HAMII FORGE", fill=(255, 255, 255, 255), anchor="mm", font=_font(112, True))
    d.text((W // 2, 422), "ALL-IN-ONE BOT CLONER", fill=(250, 204, 21, 255), anchor="mm", font=_font(44, True))
    d.line([(290, 488), (W - 290, 488)], fill=(168, 85, 247, 160), width=2)
    d.text((W // 2, 540), "ZERO CODING   |   INSTANT DEPLOY   |   24/7 ONLINE", fill=(205, 212, 236, 255), anchor="mm", font=_font(24, True))
    u = "@" + (master_uname or "Hamii_cloner_bot").lstrip("@")
    d.text((W // 2, 608), f"{u}   •   @hamiitech", fill=(196, 181, 253, 255), anchor="mm", font=_font(28, True))

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    out.seek(0)
    return out

async def send_aio_post(bot, db_file: str, target, photo_obj=None):
    u = getattr(bot, "username", "") or "Hamii_cloner_bot"
    cap = build_aio_caption(u, _get(db_file, "aio_cap", ""))
    last_err = ""
    for colored in (True, False):
        kb = build_aio_kb(u, colored=colored)
        try:
            ph = photo_obj if photo_obj is not None else make_aio_banner(u)
            if isinstance(ph, io.BytesIO): ph.seek(0)
            await bot.send_photo(chat_id=target, photo=ph, caption=cap, parse_mode="HTML", reply_markup=kb)
            return True, ""
        except TelegramError as e:
            last_err = str(e)
            if "style" not in last_err.lower():
                break
    return False, last_err

def attach_allinone(app, db_file: str, allow_admin):
    def aio_menu_view():
        ch = _get(db_file, "channel", DEFAULT_CH)
        has_cap = bool(_get(db_file, "aio_cap", ""))
        has_ph = bool(_get(db_file, "aio_photo", ""))
        txt = (
            "✨ <b>ALL-IN-ONE CHANNEL PROMO</b>\n\n"
            f"🎯 <b>Target Channel:</b> <code>{html.escape(ch)}</code>\n"
            f"🎨 <b>Buttons:</b> Green + Blue + Red Colored Inline Buttons\n"
            f"📝 <b>Caption:</b> {'Custom Saved' if has_cap else 'Default 70+ Word Aesthetic English'}\n"
            f"🖼 <b>Saved Photo:</b> {'🟢 Custom Photo' if has_ph else '🎨 Auto HD Glass Banner'}\n\n"
            "👇 <i>Ek tap mein preview dekho ya seedha @hamiitech mein post karo:</i>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🖼 Send Photo & Post to Channel", "aio_sendph", style="success")],
            [cbtn("🚀 Post Now (Saved / HD Banner)", "aio_postnow", style="success")],
            [cbtn("👀 Preview Post in DM", "aio_prev", style="primary"), cbtn("✏️ Edit Text", "aio_editcap", style="primary")],
            [cbtn("◀️ Back to Promo Hub", "cp_home", style="danger")],
        ])
        return txt, kb

    async def post_to_channel(bot, photo_obj=None):
        ch = _get(db_file, "channel", DEFAULT_CH).strip() or DEFAULT_CH
        targets = [int(ch) if ch.lstrip("-").isdigit() else ch]
        last_err = ""
        for tgt in targets:
            ok, err = await send_aio_post(bot, db_file, tgt, photo_obj=photo_obj)
            if ok: return True, ch
            last_err = err
        return False, last_err

    async def aio_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not allow_admin(update.effective_user.id): return
        aio_states.pop(update.effective_user.id, None)
        txt, kb = aio_menu_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def aio_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        if not allow_admin(uid): return await q.answer("Admin only", show_alert=True)
        await q.answer()

        if data == "aio_menu":
            aio_states.pop(uid, None)
            txt, kb = aio_menu_view()
            try: await q.message.edit_text(txt, parse_mode="HTML", reply_markup=kb)
            except TelegramError: await q.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
            raise ApplicationHandlerStop

        if data == "aio_prev":
            ph = _get(db_file, "aio_photo", "") or None
            ok, err = await send_aio_post(context.bot, db_file, q.message.chat_id, photo_obj=ph)
            if not ok:
                await q.message.reply_text(f"❌ Preview error: <code>{html.escape(err)}</code>", parse_mode="HTML")
            raise ApplicationHandlerStop

        if data == "aio_postnow":
            ph = _get(db_file, "aio_photo", "") or None
            ok, info = await post_to_channel(context.bot, photo_obj=ph)
            msg = f"✅ <b>All-in-One Promo Posted!</b>\nTarget: <code>{html.escape(info)}</code> (Colored Buttons Active)" if ok else f"❌ Failed: <code>{html.escape(info)}</code>"
            await q.message.reply_text(msg, parse_mode="HTML")
            raise ApplicationHandlerStop

        if data == "aio_sendph":
            aio_states[uid] = "photo"
            await q.message.edit_text(
                "🖼 <b>Send Your Promo Image Now</b>\n\nApna banner image bhejo (upar wala HAMII FORGE photo ya koi bhi photo) — bhejte hi colored inline buttons + 70-word aesthetic text ke saath <b>@hamiitech</b> par post ho jayega!\n<i>(Built-in HD banner par wapas jaane ke liye <code>reset</code> likho)</i>",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "aio_menu", style="danger")]])
            )
            raise ApplicationHandlerStop

        if data == "aio_editcap":
            aio_states[uid] = "cap"
            await q.message.edit_text(
                "✏️ <b>Send Custom Aesthetic Caption</b>\n\nApna HTML caption bhejo (<code>{bot}</code> auto bot username ban jayega).\nDefault 70-word caption wapas laane ke liye <code>reset</code> likho:",
                parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "aio_menu", style="danger")]])
            )
            raise ApplicationHandlerStop

    async def aio_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = aio_states.get(uid)
        if not st or not allow_admin(uid): return
        aio_states.pop(uid, None)

        if st == "photo":
            if msg.text and msg.text.strip().lower() == "reset":
                _set(db_file, "aio_photo", "")
                txt, kb = aio_menu_view()
                await msg.reply_text(f"♻️ Reset to Auto HD Glass Banner!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            elif msg.photo:
                fid = msg.photo[-1].file_id
                _set(db_file, "aio_photo", fid)
                ok, info = await post_to_channel(context.bot, photo_obj=fid)
                res = f"✅ <b>Posted to {html.escape(info)}</b> with your photo &amp; colored inline buttons!" if ok else f"❌ Error: <code>{html.escape(info)}</code>"
                await msg.reply_text(res, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("✨ Promo Menu", "aio_menu", style="primary")]]))
            else:
                aio_states[uid] = "photo"
                await msg.reply_text("❌ Please send a Photo (or type <code>reset</code>).", parse_mode="HTML")
        elif st == "cap" and msg.text:
            val = "" if msg.text.strip().lower() == "reset" else msg.text.strip()
            _set(db_file, "aio_cap", val)
            txt, kb = aio_menu_view()
            await msg.reply_text(f"✅ Caption updated!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    app.add_handler(CommandHandler("allpromo", aio_cmd), group=-4)
    app.add_handler(CallbackQueryHandler(aio_cb, pattern=r"^aio_"), group=-4)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), aio_msg), group=-4)
