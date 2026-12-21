import asyncio, html, random, sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, CallbackQueryHandler, ContextTypes, ApplicationHandlerStop
from telegram.error import TelegramError

UP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LO = "abcdefghijklmnopqrstuvwxyz"
DG = "0123456789"

def _mk_map(u0=None, l0=None, d0=None, extra=None):
    m = {}
    if u0:
        for i, c in enumerate(UP): m[ord(c)] = chr(u0 + i)
    if l0:
        for i, c in enumerate(LO): m[ord(c)] = chr(l0 + i)
    if d0:
        for i, c in enumerate(DG): m[ord(c)] = chr(d0 + i)
    if extra:
        for k, v in extra.items(): m[ord(k)] = v
    return m

SMALL_CAPS = str.maketrans(LO, "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")

BASE_MAPS = [
    ("Bold Serif", _mk_map(0x1D400, 0x1D41A, 0x1D7CE)),
    ("Italic Serif", _mk_map(0x1D434, 0x1D44E, extra={"h": "\u210E"})),
    ("Bold Italic", _mk_map(0x1D468, 0x1D482)),
    ("Sans Clean", _mk_map(0x1D5A0, 0x1D5BA, 0x1D7E2)),
    ("Sans Bold", _mk_map(0x1D5D4, 0x1D5EE, 0x1D7EC)),
    ("Sans Italic", _mk_map(0x1D608, 0x1D622)),
    ("Sans Bold Italic", _mk_map(0x1D63C, 0x1D656)),
    ("Monospace", _mk_map(0x1D670, 0x1D68A, 0x1D7F6)),
    ("Bold Script", _mk_map(0x1D4D0, 0x1D4EA)),
    ("Bold Fraktur", _mk_map(0x1D56C, 0x1D586)),
    ("Fullwidth", _mk_map(0xFF21, 0xFF41, 0xFF10)),
    ("Circled", _mk_map(0x24B6, 0x24D0)),
    ("Squared", _mk_map(0x1F130, 0x1F130)),
    ("Dark Circle", _mk_map(0x1F150, 0x1F150)),
    ("Dark Square", _mk_map(0x1F170, 0x1F170)),
    ("Small Caps", SMALL_CAPS),
    ("Classic Upper", {ord(c): c.upper() for c in LO}),
    ("Minimal Lower", {ord(c): c.lower() for c in UP}),
]

WRAPPERS = [
    lambda s: s,
    lambda s: " ".join(list(s)) if len(s) <= 24 else s,
    lambda s: f"「 {s} 」",
    lambda s: f"【 {s} 】",
    lambda s: f"◈ {s} ◈",
    lambda s: f"『 {s} 』",
]

# 18 alphabets x 3+ variants = 54+ distinct font styles
FONT_STYLES = []
for _name, _mp in BASE_MAPS:
    FONT_STYLES.append((_name, lambda t, m=_mp: t.translate(m)))
    FONT_STYLES.append((f"{_name} Caps", lambda t, m=_mp: t.upper().translate(m)))
    FONT_STYLES.append((f"{_name} Frame", lambda t, m=_mp, w=WRAPPERS[len(FONT_STYLES) % len(WRAPPERS)]: w(t.translate(m))))

# 55+ distinct premium promo lines
PROMO_LINES = [
    "Build your own Telegram bot suite in seconds",
    "Launch automated bots with zero coding",
    "Official Bot API engine — fast, clean, reliable",
    "Deploy custom UPI, Vault & Video bots instantly",
    "Your complete Telegram automation studio",
    "Create branded bots directly from Telegram",
    "Next-generation bot cloner built for creators",
    "Instant bot deployment with pro admin controls",
    "Monetize channels with Designer QR & UTR approval",
    "Auto-accept join requests in under one second",
    "Protected file delivery with SHA-256 PIN locks",
    "Auto-deleting video vaults with forward lock",
    "Automated channel & group reactions 24/7",
    "Run a full digital shop with instant UPI QR",
    "Zero userbot risk — 100% official Bot API",
    "Upgrade your channel with automated tools",
    "One hub for all your Telegram bot needs",
    "Fast hosting, clean UI, total admin control",
    "Unlock Lifetime VIP free with 5 referrals",
    "Scale your Telegram network effortlessly",
    "Built for speed, designed for professionals",
    "Custom banners, Force-Join & broadcast included",
    "Turn any channel into an automated business",
    "Clone, customize & launch in under 30 seconds",
    "Smart admin panels built for mobile control",
    "Private links, view limits & auto-delete security",
    "Premium Telegram templates ready to deploy",
    "Seamless payments with dynamic Designer QR",
    "No servers required — just paste your token",
    "Automate welcomes, reactions & member growth",
    "Clean dark-luxury UX for every cloned bot",
    "Full control over stock, links & broadcasts",
    "Grow faster with built-in Refer & Earn loops",
    "Professional bot infrastructure at your fingertips",
    "Secure vault links that self-destruct on limit",
    "Instant 1-tap approvals for VIP channel access",
    "Modern bot templates updated regularly",
    "Engineered for high uptime & smooth delivery",
    "All-in-one creator toolkit on Telegram",
    "Launch your personal brand bot today",
    "Verified architecture with anti-flood protection",
    "Smart broadcasting across all your subscribers",
    "Zero clutter — pure performance bot cloning",
    "Your shortcut to automated Telegram income",
    "Deploy unlimited ideas from one master bot",
    "Custom Force-Join gates to multiply members",
    "Lightweight, responsive & always online",
    "Designed for channel admins & digital sellers",
    "Start cloning free — scale to Ultra Pro Max",
    "Precision-built bots with instant setup",
    "Elevate your Telegram presence right now",
    "Real-time analytics, orders & user management",
    "Secure, scalable & mobile-first bot forge",
    "Powering the next wave of Telegram creators",
    "Tap below to forge your own bot instantly",
]

PROMO_FRAMES = [
    "┌──────────────────────────┐\n  {h}\n└──────────────────────────┘\n▸ {b}\n▸ {f}",
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n  {h}\n╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n│ {b}\n╰─▸ {f}",
    "━━━━━━━  {h}  ━━━━━━━\n\n{b}\n\n──  {f}  ──",
    "◈  {h}  ◈\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n▪ {b}\n▪ {f}",
    "┏━━━━━━━━━━━━━━━━━━━━━━━━┓\n  {h}\n┗━━━━━━━━━━━━━━━━━━━━━━━━┛\n• {b}\n• {f}",
    "╔════════════════════════╗\n  {h}\n╚════════════════════════╝\n▸ {b}\n▸ {f}",
    "▌ {h}\n▌ {b}\n▌ {f}",
    "〔 {h} 〕\n────────────────────────\n{b}\n{f}",
    "■  {h}\n────────────────────────\n▸ {b}\n▸ {f}",
    "─── {h} ───\n{b}\n↳ {f}",
]

def stylize(text: str, idx: int = None) -> str:
    _, fn = FONT_STYLES[idx % len(FONT_STYLES)] if idx is not None else random.choice(FONT_STYLES)
    return fn(text)

def make_promo_card(master_uname: str, brand: str = "HAMII FORGE", custom_line: str = None) -> str:
    f_idx = random.randrange(len(FONT_STYLES))
    line = custom_line or random.choice(PROMO_LINES)
    frame = random.choice(PROMO_FRAMES)
    head = html.escape(stylize(brand, f_idx))
    body = html.escape(stylize(line, (f_idx + random.randint(1, 17)) % len(FONT_STYLES)))
    foot = f"@{html.escape(master_uname.lstrip('@'))}"
    return frame.format(h=head, b=body, f=foot)

def make_promo_footer_line(master_uname: str) -> str:
    line = random.choice(PROMO_LINES)
    return f"{stylize(line)} — @{master_uname.lstrip('@')}"

# --- ZERO-EMOJI PREMIUM DEPLOY ANIMATION (NO 100% FREEZE) ---
def _bar(pct: int, width: int = 20) -> str:
    fill = max(0, min(width, round(width * pct / 100)))
    return "█" * fill + "░" * (width - fill)

def _deploy_frame(title: str, stage: str, pct: int) -> str:
    t = html.escape(stylize(title.upper(), 4))
    return (
        f"<b>H A M I I   F O R G E</b>  |  <code>DEPLOY</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<code>TARGET :</code> <b>{t}</b>\n"
        f"<code>STAGE  :</code> <code>{stage}</code>\n"
        f"<code>[{_bar(pct)}] {pct:>3}%</code>"
    )

async def run_deploy_fx(chat_or_msg, title: str, deploy_coro=None):
    """
    Runs deploy_coro IN PARALLEL with a smooth zero-emoji animation.
    Never freezes at 100% — waits for deploy_coro at 92%, then snaps to 100% instantly.
    """
    is_msg = hasattr(chat_or_msg, "edit_text")
    status_msg = chat_or_msg if is_msg else await chat_or_msg.reply_text(
        _deploy_frame(title, "INITIALIZING CORE", 12), parse_mode="HTML"
    )
    task = asyncio.create_task(deploy_coro) if deploy_coro is not None else None
    steps = [
        (36, "VERIFYING BOT API", 0.45),
        (68, "MOUNTING MODULES", 0.45),
        (92, "STARTING ENGINE", 0.40),
    ]
    for pct, stg, delay in steps:
        await asyncio.sleep(delay)
        try:
            await status_msg.edit_text(_deploy_frame(title, stg, pct), parse_mode="HTML")
        except TelegramError:
            pass
        if task and task.done():
            break

    result = None
    if task is not None:
        result = await task

    try:
        await status_msg.edit_text(_deploy_frame(title, "DEPLOYMENT LIVE", 100), parse_mode="HTML")
    except TelegramError:
        pass
    await asyncio.sleep(0.25)
    return result, status_msg

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def attach_promo_studio(master_app, db_file: str, is_master, master_uname: str):
    def studio_kb():
        return InlineKeyboardMarkup([
            [cbtn("Next Style Preview", "pm_prev", style="primary")],
            [cbtn("Send Promo to Master Users", "pm_blast", style="success")],
            [cbtn("Close", "pm_close", style="danger")],
        ])

    async def cmd_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not is_master(update.effective_user.id):
            return
        card = make_promo_card(master_uname)
        await update.message.reply_text(
            f"<b>PROMO STUDIO</b>  |  <code>{len(FONT_STYLES)} Fonts • {len(PROMO_LINES)} Texts</code>\n\n{card}",
            parse_mode="HTML", reply_markup=studio_kb()
        )
        raise ApplicationHandlerStop

    async def pm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not q or not q.from_user: return
        uid, data = q.from_user.id, q.data or ""
        if not data.startswith("pm_"): return
        if not is_master(uid):
            await q.answer("Master Admin only!", show_alert=True)
            raise ApplicationHandlerStop
        await q.answer()
        if data == "pm_close":
            try: await q.message.delete()
            except TelegramError: pass
            raise ApplicationHandlerStop
        if data == "pm_prev":
            card = make_promo_card(master_uname)
            try:
                await q.message.edit_text(
                    f"<b>PROMO STUDIO</b>  |  <code>{len(FONT_STYLES)} Fonts • {len(PROMO_LINES)} Texts</code>\n\n{card}",
                    parse_mode="HTML", reply_markup=studio_kb()
                )
            except TelegramError:
                await q.message.reply_text(card, parse_mode="HTML", reply_markup=studio_kb())
            raise ApplicationHandlerStop
        if data == "pm_blast":
            with sqlite3.connect(db_file, timeout=30) as conn:
                tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                uids = set()
                for t in ("users", "master_users", "growth_users"):
                    if t in tbls:
                        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()]
                        if "user_id" in cols:
                            uids.update(r[0] for r in conn.execute(f"SELECT user_id FROM {t}").fetchall())
            st = await q.message.reply_text(f"Broadcasting unique promo cards to {len(uids)} users...")
            ok = fail = 0
            for tid in uids:
                try:
                    await context.bot.send_message(
                        tid, make_promo_card(master_uname), parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([[cbtn("Launch Bot Forge", url=f"https://t.me/{master_uname.lstrip('@')}", style="success")]])
                    )
                    ok += 1
                    await asyncio.sleep(0.06)
                except TelegramError:
                    fail += 1
            await st.edit_text(f"Promo Done | Sent: {ok} | Failed: {fail}")
            raise ApplicationHandlerStop

    master_app.add_handler(CommandHandler("promo", cmd_promo), group=-5)
    master_app.add_handler(CallbackQueryHandler(pm_cb, pattern=r"^pm_"), group=-5)
