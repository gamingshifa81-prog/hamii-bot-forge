import os
import asyncio, base64, datetime, html, json, random, re, sqlite3, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatAction
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

ag_states, ag_drafts = {}, {}

VIBE_PRESETS = {
    "sweet": "Sweet, warm, caring and slightly shy Indian girl. Texts casually like a real crush.",
    "flirty": "Playful, teasing, charming and flirty Indian girl. Confident, witty and fun to talk to.",
    "bestie": "Chill, funny, sarcastic best-friend vibe Indian girl. Casual slang, friendly teasing.",
    "moody": "Sassy, cute-attitude Indian girl who acts slightly nakhre-wali but secretly likes talking.",
}


def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="ag_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def today_str() -> str:
    return datetime.date.today().isoformat()

def humanize_reply(txt: str) -> str:
    s = (txt or "").strip()
    s = re.sub(r"[*#`~_]+", "", s)
    s = re.sub(r"(?m)^\s*[-•]\s+", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    if len(s) > 420:
        s = s[:400].rsplit(" ", 1)[0]
    return s or "hmm bolo na"

DEFAULT_MASTER_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODELS = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-3-flash-preview", "gemini-flash-latest")
_WORKING_EP = {}

def _discover_models(k: str):
    try:
        req = Request(f"https://generativelanguage.googleapis.com/v1beta/models?key={k}", method="GET")
        with urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        out = []
        for m in data.get("models") or []:
            if "generateContent" in (m.get("supportedGenerationMethods") or []):
                nm = (m.get("name") or "").replace("models/", "")
                if "gemini" in nm and "embedding" not in nm and "vision" not in nm:
                    out.append(nm)
        out.sort(key=lambda x: (0 if "flash" in x else 1, 0 if "2.5" in x or "3" in x else 1))
        return out[:4]
    except Exception:
        return []

def _try_ep(base: str, mdl: str, k: str, body: bytes):
    url = f"{base}/{mdl}:generateContent?key={k}"
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=22) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    cands = data.get("candidates") or []
    if cands:
        pts = (cands[0].get("content") or {}).get("parts") or []
        out = " ".join(p.get("text", "") for p in pts if p.get("text")).strip()
        if out:
            return humanize_reply(out)
    return ""

def _call_gemini_sync(api_key: str, sys_prompt: str, history: list, user_text: str, img_b64: str = ""):
    k = (api_key or "").strip() or DEFAULT_MASTER_KEY
    contents = []
    for role, msg in history[-14:]:
        r = "model" if role == "model" else "user"
        if not contents and r != "user": continue
        if contents and contents[-1]["role"] == r:
            contents[-1]["parts"][0]["text"] += "\n" + msg
        else:
            contents.append({"role": r, "parts": [{"text": msg}]})
    parts = [{"text": user_text or "ye pic dekho aur react karo"}]
    if img_b64:
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": img_b64}})
    if contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].extend(parts)
    else:
        contents.append({"role": "user", "parts": parts})

    body = json.dumps({
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.95, "topP": 0.95, "maxOutputTokens": 180},
    }).encode("utf-8")

    # 1. Try cached working endpoint first
    if k in _WORKING_EP:
        b, m = _WORKING_EP[k]
        try:
            out = _try_ep(b, m, k, body)
            if out: return True, out
        except Exception:
            _WORKING_EP.pop(k, None)

    v_base = "https://aiplatform.googleapis.com/v1/publishers/google/models"
    g_base = "https://generativelanguage.googleapis.com/v1beta/models"
    bases = (v_base, g_base) if k.startswith("AQ.") else (g_base, v_base)

    errs = []
    for base in bases:
        for mdl in GEMINI_MODELS:
            try:
                out = _try_ep(base, mdl, k, body)
                if out:
                    _WORKING_EP[k] = (base, mdl)
                    return True, out
            except HTTPError as e:
                eb = e.read().decode("utf-8", errors="ignore")[:90]
                if len(errs) < 2: errs.append(f"{mdl}({e.code}): {eb}")
            except Exception as e:
                if len(errs) < 2: errs.append(f"{mdl}: {str(e)[:70]}")

    # 2. Live auto-discover models for this key
    for mdl in _discover_models(k):
        try:
            out = _try_ep(g_base, mdl, k, body)
            if out:
                _WORKING_EP[k] = (g_base, mdl)
                return True, out
        except Exception as e:
            if len(errs) < 3: errs.append(f"auto:{mdl}:{str(e)[:60]}")

    return False, " | ".join(errs) or "API error"


def init_aigirl_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS ag_cfg (
            bot_id INTEGER PRIMARY KEY,
            girl_name TEXT DEFAULT 'Aanya',
            girl_age INTEGER DEFAULT 19,
            girl_city TEXT DEFAULT 'Mumbai',
            vibe TEXT DEFAULT 'sweet',
            custom_prompt TEXT DEFAULT '',
            api_key TEXT DEFAULT '',
            daily_limit INTEGER DEFAULT 25,
            vip_price REAL DEFAULT 49,
            upi_id TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS ag_users (
            bot_id INTEGER, user_id INTEGER, name TEXT DEFAULT '',
            msg_day TEXT DEFAULT '', msg_cnt INTEGER DEFAULT 0,
            is_vip INTEGER DEFAULT 0, chat_on INTEGER DEFAULT 1,
            PRIMARY KEY (bot_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS ag_hist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER, user_id INTEGER, role TEXT, text TEXT, ts INTEGER
        );
        CREATE TABLE IF NOT EXISTS ag_global (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS ag_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER, user_id INTEGER, user_name TEXT DEFAULT '',
            amount REAL, utr TEXT DEFAULT '', status TEXT DEFAULT 'pending', created_at INTEGER
        );
        """)
        conn.commit()

async def render_ag(q, text: str, kb):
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

def attach_aigirl_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_master_key() -> str:
        try:
            r = db_query("SELECT v FROM ag_global WHERE k='gemini_key'", one=True)
            if r and r[0]: return r[0].strip()
        except Exception:
            pass
        return DEFAULT_MASTER_KEY

    def get_cfg():
        r = db_query("SELECT girl_name, girl_age, girl_city, vibe, custom_prompt, api_key, daily_limit, vip_price, upi_id FROM ag_cfg WHERE bot_id=?", (bot_id,), one=True)
        mk = get_master_key()
        if not r:
            db_query("INSERT OR IGNORE INTO ag_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "Aanya", "age": 19, "city": "Mumbai", "vibe": "sweet", "cp": "", "key": mk, "own_key": False, "lim": 25, "vip": 49.0, "upi": ""}
        own = (r[5] or "").strip()
        return {"name": r[0] or "Aanya", "age": int(r[1] or 19), "city": r[2] or "Mumbai", "vibe": r[3] or "sweet", "cp": r[4] or "", "key": own or mk, "own_key": bool(own), "lim": int(r[6] if r[6] is not None else 25), "vip": float(r[7] or 49), "upi": r[8] or ""}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def ensure_user(user):
        uid = user.id; nm = (user.first_name or "Friend")[:24]; td = today_str()
        r = db_query("SELECT msg_day, msg_cnt, is_vip FROM ag_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO ag_users (bot_id, user_id, name, msg_day, msg_cnt) VALUES (?, ?, ?, ?, 0)", (bot_id, uid, nm, td))
            return 0, 0
        cnt = int(r[1]) if r[0] == td else 0
        if r[0] != td:
            db_query("UPDATE ag_users SET msg_day=?, msg_cnt=0, name=? WHERE bot_id=? AND user_id=?", (td, nm, bot_id, uid))
        return cnt, int(r[2] or 0)

    def build_sys_prompt(cfg: dict, user_name: str) -> str:
        persona = cfg["cp"].strip() if cfg["cp"].strip() else VIBE_PRESETS.get(cfg["vibe"], VIBE_PRESETS["sweet"])
        return (
            f"You are {cfg['name']}, a real {cfg['age']}-year-old Indian girl from {cfg['city']} texting on Telegram with {user_name}.\n"
            f"Personality: {persona}\n"
            "STRICT TEXTING RULES:\n"
            "1. Never say you are an AI, bot, assistant, or language model. Stay 100% in character as a real human girl.\n"
            "2. Reply like real WhatsApp/Telegram texting: short, natural, 1 to 2 casual sentences max. Never write paragraphs or essays.\n"
            "3. Match the user's exact language and script (Hinglish in Roman letters if they type Hinglish, English if English, Hindi if Devanagari).\n"
            "4. Never use markdown symbols (*, **, #, bullets, numbered lists). Use lowercase/casual style and at most 0-1 natural emoji.\n"
            "5. Match their mood: be sweet when they are sweet, playful when they joke, and give cute attitude if they are rude.\n"
            "6. Ask natural follow-up questions occasionally so the chat feels alive and real."
        )

    def build_home(user):
        cfg = get_cfg(); cnt, vip = ensure_user(user)
        rem = "Unlimited 💎" if (vip or cfg["lim"] <= 0 or is_admin(user.id)) else f"{max(0, cfg['lim'] - cnt)}/{cfg['lim']} left today"
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  💖 <b>{html.escape(cfg['name'].upper())}</b>  •  <code>{cfg['age']}, {html.escape(cfg['city'])}</code>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ Hey <b>{html.escape(user.first_name or 'there')}</b>! Bas seedha koi bhi message bhejo aur mujhse baat karo.\n"
            f"▸ <b>Vibe:</b> {cfg['vibe'].title()}  |  <b>Quota:</b> {rem}\n\n"
            f"💬 <i>Text ya photo bhejo — main online hoon!</i>"
        )
        rows = [
            [cbtn(f"💬 Chat with {cfg['name'][:14]}", "ag_ping", style="success"), cbtn("🔄 Reset Memory", "ag_reset", style="primary")],
        ]
        if cfg["lim"] > 0 and cfg["upi"] and not vip:
            rows.append([cbtn(f"💎 Unlimited VIP — ₹{cfg['vip']:.0f}", "ag_vip", style="primary")])
        rows.append([cbtn("📩 Contact Owner", "c_contact_dev", style="primary")])
        if is_admin(user.id):
            rows.append([cbtn(f"👑 Manage {cfg['name'][:12]} (Admin)", "aga_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        pd = db_query("SELECT COUNT(*) FROM ag_orders WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        kst = "🟢 CUSTOM" if cfg.get("own_key") else "🟢 AUTO-READY"
        lim_s = "Unlimited" if cfg["lim"] <= 0 else f"{cfg['lim']}/day"
        txt = (
            "👑 <b>AI Girl Pro — Admin Setup</b>\n\n"
            f"👩 <b>Girl Name:</b> <code>{html.escape(cfg['name'])}</code> ({cfg['age']}, {html.escape(cfg['city'])})\n"
            f"✨ <b>Vibe:</b> <code>{cfg['vibe'].title()}</code> | 🔑 <b>Gemini Key:</b> {kst}\n"
            f"💬 <b>Free Limit:</b> {lim_s} | 💎 <b>VIP:</b> ₹{cfg['vip']:.0f}\n"
            f"💳 <b>UPI:</b> <code>{html.escape(cfg['upi'] or 'OFF')}</code> | 👥 <b>Users:</b> {uc}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("👩 Set Girl Name", "aga_name", style="success"), cbtn("🔑 Set Gemini API Key", "aga_key", style="success")],
            [cbtn("✨ Change Vibe", "aga_vibe", style="primary"), cbtn("📍 Set Age & City", "aga_bio", style="primary")],
            [cbtn("🧠 Custom Persona", "aga_cp", style="primary"), cbtn("💬 Free Limit/Day", "aga_lim", style="primary")],
            [cbtn("💳 Set UPI & VIP ₹", "aga_upi", style="primary"), cbtn(f"🧾 VIP Orders ({pd})", "aga_ords", style="success")],
            [cbtn("🖼 Start Banner", "aga_ban", style="primary"), cbtn("📢 Broadcast", "aga_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "ag_home", style="danger")],
        ])
        return txt, kb

    async def ag_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        ag_states.pop((bot_id, uid), None); ag_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def ag_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        ag_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def ag_new(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        db_query("DELETE FROM ag_hist WHERE bot_id=? AND user_id=?", (bot_id, update.effective_user.id))
        await update.message.reply_text("✨ Memory reset! Chalo fresh start karte hain, bolo kya haal hai?")

    async def ag_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def ag_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        cfg = get_cfg()

        if data == "ag_home":
            ag_states.pop((bot_id, uid), None); ag_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_ag(q, txt, kb))

        if data == "ag_ping":
            greets = [
                f"heyy {q.from_user.first_name or 'cutie'}! kya kar rahe ho abhi?",
                "finally msg kiya tumne, kahan gayab the?",
                f"hii! main {cfg['name']} hoon, bolo aaj kya scene hai?",
            ]
            return await q.message.reply_text(random.choice(greets))

        if data == "ag_reset":
            db_query("DELETE FROM ag_hist WHERE bot_id=? AND user_id=?", (bot_id, uid))
            return await q.message.reply_text("🔄 Purani baatein bhul gayi, ab fresh chat karte hain! bolo?")

        if data == "c_contact_dev":
            ag_states[(bot_id, uid)] = "contact_dev"
            return await render_ag(q, "📩 <b>Message Bot Owner</b>\n\nApna message bhejo:", cancel_kb("ag_home"))

        if data == "ag_vip":
            if not cfg["upi"]: return await render_ag(q, "⚠️ VIP UPI abhi set nahi hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "ag_home", style="danger")]]))
            import qr_studio
            qr = await asyncio.to_thread(qr_studio.generate_luxury_qr, cfg["upi"], cfg["vip"], f"{cfg['name']} Unlimited VIP", master_uname, "AI GIRL VIP PASS")
            kb = InlineKeyboardMarkup([[cbtn("✅ I Paid (UTR / SS)", "ag_paid", style="success")], [cbtn("❌ Cancel", "ag_home", style="danger")]])
            await q.message.reply_photo(qr, caption=f"💎 <b>UNLOCK UNLIMITED CHAT — ₹{cfg['vip']:.0f}</b>\n\nPay karke <b>✅ I Paid</b> dabao.", parse_mode="HTML", reply_markup=kb)
            try: await q.message.delete()
            except TelegramError: pass
            return

        if data == "ag_paid":
            ag_states[(bot_id, uid)] = "wait_utr"
            return await q.message.reply_text("🧾 Send <b>12-digit UTR</b> or <b>payment screenshot</b>:", parse_mode="HTML", reply_markup=cancel_kb("ag_home"))

        if not is_admin(uid): return
        if data in ("aga_panel", "ua_panel"):
            ag_states.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_ag(q, txt, kb)

        if data == "aga_vibe":
            btns = [[cbtn(f"{'✅ ' if cfg['vibe']==k else ''}{k.title()}", f"aga_sv_{k}", style="success" if cfg["vibe"]==k else "primary")] for k in VIBE_PRESETS]
            btns.append([cbtn("◀️ Back", "aga_panel", style="danger")])
            return await render_ag(q, "✨ <b>Select Her Personality Vibe</b>", InlineKeyboardMarkup(btns))

        if data.startswith("aga_sv_"):
            v = data[7:]
            if v in VIBE_PRESETS:
                db_query("UPDATE ag_cfg SET vibe=?, custom_prompt='' WHERE bot_id=?", (v, bot_id))
            txt, kb = admin_view(); return await render_ag(q, f"✅ Vibe set to <b>{v.title()}</b>!\n\n{txt}", kb)

        if data in ("aga_name", "aga_key", "aga_bio", "aga_cp", "aga_lim", "aga_upi", "aga_ban", "aga_bc"):
            ag_states[(bot_id, uid)] = data
            pm = {
                "aga_name": "👩 <b>Set Girl Name</b>\n\nIs bot ki girl ka naam bhejo (e.g. <code>Riya</code>, <code>Zoya</code>, <code>Sana</code>):",
                "aga_key": "🔑 <b>Set Gemini API Key</b>\n\nApni Google AI Studio Gemini API Key paste karo (<code>AIza...</code>):",
                "aga_bio": "📍 <b>Set Age & City</b>\nFormat: <code>Age | City</code> (e.g. <code>20 | Delhi</code>):",
                "aga_cp": "🧠 <b>Custom Personality Prompt</b>\nApni pasand ka character description bhejo (ya <code>reset</code> likho):",
                "aga_lim": "💬 <b>Daily Free Messages Limit</b>\nNumber bhejo (e.g. <code>25</code>, ya <code>0</code> for 100% unlimited free):",
                "aga_upi": "💳 <b>Set VIP UPI & Price</b>\nFormat: <code>yourname@upi | 49</code> (ya <code>off</code>):",
                "aga_ban": "🖼 Send Photo, GIF, or Video for Start Banner:",
                "aga_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_ag(q, pm[data], cancel_kb("aga_panel"))

        if data == "aga_ords":
            rows = db_query("SELECT id, amount, utr FROM ag_orders WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_ag(q, "✅ No pending VIP orders!", InlineKeyboardMarkup([[cbtn("◀️ Panel", "aga_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{i} ₹{float(a):.0f} ({u[-4:]})", f"ago_ok_{i}", style="success"), cbtn(f"❌ #{i}", f"ago_no_{i}", style="danger")] for i, a, u in rows]
            btns.append([cbtn("◀️ Panel", "aga_panel", style="primary")])
            return await render_ag(q, f"🧾 <b>Pending VIP Orders ({len(rows)})</b>", InlineKeyboardMarkup(btns))

        if data.startswith(("ago_ok_", "ago_no_")):
            act, oid = data.split("_")[1], int(data.split("_")[2])
            o = db_query("SELECT user_id, amount, status FROM ag_orders WHERE bot_id=? AND id=?", (bot_id, oid), one=True)
            if not o or o[2] != "pending": return await q.answer("Already processed!", show_alert=True)
            ouid, amt = o[0], float(o[1])
            if act == "ok":
                db_query("UPDATE ag_orders SET status='approved' WHERE id=?", (oid,))
                db_query("INSERT OR IGNORE INTO ag_users (bot_id, user_id) VALUES (?, ?)", (bot_id, ouid))
                db_query("UPDATE ag_users SET is_vip=1 WHERE bot_id=? AND user_id=?", (bot_id, ouid))
                try: await context.bot.send_message(ouid, f"💎 <b>Unlimited VIP Unlocked!</b>\nAb {html.escape(cfg['name'])} se jitni chahe baat karo!")
                except TelegramError: pass
                return await q.message.reply_text(f"✅ VIP Order #{oid} Approved!")
            db_query("UPDATE ag_orders SET status='rejected' WHERE id=?", (oid,))
            try: await context.bot.send_message(ouid, f"❌ VIP Order #{oid} rejected.")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Order #{oid} Rejected.")

    async def ag_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        u = update.effective_user; uid = u.id
        st = ag_states.get((bot_id, uid))
        cfg = get_cfg()

        # 1. Active states (Contact, UTR, Admin inputs)
        if st:
            try:
                if st == "contact_dev":
                    ag_states.pop((bot_id, uid), None)
                    pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                    await forward_to_owners(bot_id, context.bot.username, u, msg.caption if msg.photo else (msg.text or ""), pb)
                    return await msg.reply_text("✅ Message sent to Owner!")
                if st == "wait_utr":
                    ag_states.pop((bot_id, uid), None)
                    utr = re.sub(r"\D", "", msg.text or "") if msg.text else "SCREENSHOT"
                    if msg.text and len(utr) != 12:
                        ag_states[(bot_id, uid)] = "wait_utr"
                        return await msg.reply_text("❌ Send valid <b>12-digit UTR</b> or <b>screenshot</b>.", parse_mode="HTML", reply_markup=cancel_kb("ag_home"))
                    fn = u.first_name or "User"
                    db_query("INSERT INTO ag_orders (bot_id, user_id, user_name, amount, utr, created_at) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, uid, fn, cfg["vip"], utr, int(time.time())))
                    oid = db_query("SELECT MAX(id) FROM ag_orders WHERE bot_id=?", (bot_id,), one=True)[0]
                    akb = InlineKeyboardMarkup([[cbtn("✅ Approve VIP", f"ago_ok_{oid}", style="success"), cbtn("❌ Reject", f"ago_no_{oid}", style="danger")]])
                    cap = f"💎 <b>AI Girl VIP #{oid}</b>\n💰 ₹{cfg['vip']:.0f} | 🧾 <code>{utr}</code>\n👤 {html.escape(fn)} (<code>{uid}</code>)"
                    try:
                        if msg.photo: await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=akb)
                        else: await context.bot.send_message(owner_id, cap, parse_mode="HTML", reply_markup=akb)
                    except TelegramError: pass
                    return await msg.reply_text(f"⏳ VIP Order #{oid} submitted! Approve hote hi unlimited chat on ho jayegi.")

                if not is_admin(uid): return
                if st == "aga_name" and msg.text:
                    db_query("UPDATE ag_cfg SET girl_name=? WHERE bot_id=?", (msg.text.strip()[:24], bot_id))
                elif st == "aga_key" and msg.text:
                    db_query("UPDATE ag_cfg SET api_key=? WHERE bot_id=?", (msg.text.strip(), bot_id))
                    try: await msg.delete()
                    except TelegramError: pass
                elif st == "aga_bio" and msg.text:
                    if "|" not in msg.text: return await msg.reply_text("❌ Format: <code>Age | City</code> (e.g. <code>20 | Delhi</code>)", parse_mode="HTML")
                    a_s, ct = [x.strip() for x in msg.text.split("|", 1)]
                    db_query("UPDATE ag_cfg SET girl_age=?, girl_city=? WHERE bot_id=?", (max(18, min(35, int(a_s))), ct[:24], bot_id))
                elif st == "aga_cp" and msg.text:
                    v = "" if msg.text.strip().lower() == "reset" else msg.text.strip()[:500]
                    db_query("UPDATE ag_cfg SET custom_prompt=? WHERE bot_id=?", (v, bot_id))
                elif st == "aga_lim" and msg.text:
                    db_query("UPDATE ag_cfg SET daily_limit=? WHERE bot_id=?", (max(0, int(msg.text.strip())), bot_id))
                elif st == "aga_upi" and msg.text:
                    if msg.text.strip().lower() == "off":
                        db_query("UPDATE ag_cfg SET upi_id='' WHERE bot_id=?", (bot_id,))
                    elif "|" in msg.text and "@" in msg.text:
                        up, pr = [x.strip() for x in msg.text.split("|", 1)]
                        db_query("UPDATE ag_cfg SET upi_id=?, vip_price=? WHERE bot_id=?", (up, max(1.0, float(pr)), bot_id))
                    else:
                        return await msg.reply_text("❌ Format: <code>name@upi | 49</code>", parse_mode="HTML")
                elif st == "aga_ban":
                    if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                    elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                    elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
                elif st == "aga_bc":
                    ag_states.pop((bot_id, uid), None)
                    users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                    s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                    for (tid,) in users:
                        try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                        except TelegramError: f += 1
                    return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
                else:
                    return
                ag_states.pop((bot_id, uid), None)
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            except Exception as e:
                return await msg.reply_text(f"❌ Error: {e}")

        # 2. Live Human-Like AI Chat
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        cnt, vip = ensure_user(u)
        if not cfg["key"]:
            hint = "Admin `/admin` → **🔑 Set Gemini API Key** dabakar apni key add karein." if is_admin(uid) else "thodi der baad msg karna, abhi thoda busy hoon."
            return await msg.reply_text(hint, parse_mode="Markdown")

        if cfg["lim"] > 0 and not vip and not is_admin(uid) and cnt >= cfg["lim"]:
            kb = InlineKeyboardMarkup([[cbtn(f"💎 Unlock Unlimited — ₹{cfg['vip']:.0f}", "ag_vip", style="success")]]) if cfg["upi"] else None
            return await msg.reply_text(f"aaj ki free chat limit ({cfg['lim']} msgs) khatam ho gayi 🥺 kal milte hain" + (" ya VIP unlock kar lo!" if cfg["upi"] else "!"), reply_markup=kb)

        user_txt = (msg.caption if msg.photo else (msg.text or "")).strip()
        if not user_txt and not msg.photo:
            return
        img_b64 = ""
        if msg.photo:
            try:
                raw_b = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray())
                img_b64 = base64.b64encode(raw_b).decode("ascii")
            except Exception:
                pass

        try: await context.bot.send_chat_action(chat_id=msg.chat_id, action=ChatAction.TYPING)
        except TelegramError: pass

        hist_rows = db_query("SELECT role, text FROM ag_hist WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 14", (bot_id, uid), fetch=True)
        hist = list(reversed(hist_rows))
        sys_p = build_sys_prompt(cfg, u.first_name or "Friend")

        t0 = time.monotonic()
        ok, reply = await asyncio.to_thread(_call_gemini_sync, cfg["key"], sys_p, hist, user_txt, img_b64)
        wait_more = random.uniform(0.75, 1.35) - (time.monotonic() - t0)
        if wait_more > 0:
            await asyncio.sleep(wait_more)

        if not ok:
            if is_admin(uid):
                return await msg.reply_text(f"⚠️ Gemini Key/API Error: <code>{html.escape(reply)}</code>", parse_mode="HTML")
            return await msg.reply_text("ek min rukna, network slow chal raha hai mera 😅")

        now = int(time.time())
        db_query("INSERT INTO ag_hist (bot_id, user_id, role, text, ts) VALUES (?, ?, 'user', ?, ?)", (bot_id, uid, (user_txt or "[photo]")[:400], now))
        db_query("INSERT INTO ag_hist (bot_id, user_id, role, text, ts) VALUES (?, ?, 'model', ?, ?)", (bot_id, uid, reply[:400], now))
        db_query("DELETE FROM ag_hist WHERE bot_id=? AND user_id=? AND id NOT IN (SELECT id FROM ag_hist WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 20)", (bot_id, uid, bot_id, uid))
        db_query("UPDATE ag_users SET msg_cnt=msg_cnt+1 WHERE bot_id=? AND user_id=?", (bot_id, uid))
        await msg.reply_text(reply)

    async def ag_setgkey(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not is_master(update.effective_user.id): return
        if not context.args: return await update.message.reply_text("Usage: /setgkey NEW_API_KEY")
        db_query("CREATE TABLE IF NOT EXISTS ag_global (k TEXT PRIMARY KEY, v TEXT)")
        db_query("INSERT OR REPLACE INTO ag_global (k, v) VALUES ('gemini_key', ?)", (context.args[0].strip(),))
        try: await update.message.delete()
        except TelegramError: pass
        await update.message.reply_text("✅ Global Master Gemini Key updated for ALL AI bots!")

    app.add_handler(CommandHandler("setgkey", ag_setgkey))
    app.add_handler(CommandHandler("start", ag_start))
    app.add_handler(CommandHandler("admin", ag_admin))
    app.add_handler(CommandHandler(["new", "reset"], ag_new))
    app.add_handler(CommandHandler(["developer", "about_developer"], ag_dev))
    app.add_handler(CallbackQueryHandler(ag_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), ag_msg))
