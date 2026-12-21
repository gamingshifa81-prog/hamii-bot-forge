import asyncio, html, json, re, sqlite3, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

ot_states, ot_drafts = {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="ot_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def mask_num(num: str) -> str:
    s = str(num or "")
    return s if len(s) < 6 else s[:3] + "****" + s[-4:]

def _http_get(url: str, params: dict) -> str:
    sep = "&" if "?" in url else "?"
    full = f"{url.strip()}{sep}{urlencode(params)}"
    req = Request(full, headers={"User-Agent": "HamiiOTP/1.0"})
    with urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="ignore").strip()

async def api_get_number(api_url: str, api_key: str, svc: str, cnt: str):
    raw = await asyncio.to_thread(_http_get, api_url, {"api_key": api_key, "action": "getNumber", "service": svc, "country": cnt})
    if raw.startswith("ACCESS_NUMBER:"):
        p = raw.split(":", 2)
        return True, p[1], p[2]
    try:
        j = json.loads(raw)
        aid = j.get("id") or j.get("activationId") or j.get("order_id")
        ph = j.get("number") or j.get("phone") or j.get("phoneNumber")
        if aid and ph: return True, str(aid), str(ph)
        return False, "", str(j.get("error") or j.get("message") or raw[:60])
    except Exception:
        return False, "", raw[:60]

async def api_check_otp(api_url: str, api_key: str, aid: str):
    raw = await asyncio.to_thread(_http_get, api_url, {"api_key": api_key, "action": "getStatus", "id": aid})
    if raw.startswith("STATUS_OK:"):
        return "ok", raw.split(":", 1)[1].strip()
    if "STATUS_WAIT" in raw:
        return "wait", ""
    if "STATUS_CANCEL" in raw:
        return "cancel", ""
    try:
        j = json.loads(raw)
        code = j.get("code") or j.get("otp") or j.get("sms")
        if code: return "ok", str(code)
        return "wait", ""
    except Exception:
        return "wait", raw[:40]

async def api_cancel(api_url: str, api_key: str, aid: str):
    try:
        await asyncio.to_thread(_http_get, api_url, {"api_key": api_key, "action": "setStatus", "status": "8", "id": aid})
    except Exception:
        pass

def init_otp_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS otp_cfg (
            bot_id INTEGER PRIMARY KEY, bot_name TEXT DEFAULT 'OTP Number Hub',
            api_url TEXT DEFAULT '', api_key TEXT DEFAULT '',
            upi_id TEXT DEFAULT '', otp_channel TEXT DEFAULT '',
            support_user TEXT DEFAULT '', ref_bonus REAL DEFAULT 2, min_dep REAL DEFAULT 10
        );
        CREATE TABLE IF NOT EXISTS otp_users (
            bot_id INTEGER, user_id INTEGER, name TEXT DEFAULT '',
            balance REAL DEFAULT 0, spent REAL DEFAULT 0,
            ref_by INTEGER DEFAULT 0, refs INTEGER DEFAULT 0,
            PRIMARY KEY (bot_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS otp_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER,
            country TEXT, country_code TEXT, service TEXT, service_code TEXT,
            price REAL, sold_cnt INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS otp_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER,
            item_id INTEGER, label TEXT, price REAL, api_id TEXT,
            phone TEXT, otp_code TEXT DEFAULT '', status TEXT DEFAULT 'active', created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS otp_deposits (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER,
            user_name TEXT DEFAULT '', amount REAL, utr TEXT DEFAULT '',
            status TEXT DEFAULT 'pending', created_at INTEGER
        );
        """)
        conn.commit()

async def render_ot(q, text: str, kb):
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

def attach_otp_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, api_url, api_key, upi_id, otp_channel, support_user, ref_bonus, min_dep FROM otp_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO otp_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "OTP Number Hub", "url": "", "key": "", "upi": "", "ch": "", "sup": "", "ref": 2.0, "mind": 10.0}
        return {"name": r[0] or "OTP Number Hub", "url": r[1] or "", "key": r[2] or "", "upi": r[3] or "", "ch": r[4] or "", "sup": r[5] or "", "ref": float(r[6] or 0), "mind": float(r[7] or 10)}

    def ensure_user(user) -> float:
        uid = user.id
        nm = (user.first_name or "User")[:28]
        r = db_query("SELECT balance FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO otp_users (bot_id, user_id, name) VALUES (?, ?, ?)", (bot_id, uid, nm))
            return 0.0
        db_query("UPDATE otp_users SET name=? WHERE bot_id=? AND user_id=?", (nm, bot_id, uid))
        return float(r[0])

    def get_bal(uid: int) -> float:
        r = db_query("SELECT balance FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        return float(r[0]) if r else 0.0

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        bal = ensure_user(user)
        sc = db_query("SELECT COUNT(*) FROM otp_items WHERE bot_id=?", (bot_id,), one=True)[0]
        done = db_query("SELECT COUNT(*) FROM otp_orders WHERE bot_id=? AND status='done'", (bot_id,), one=True)[0]
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  📱 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Welcome, {html.escape(user.first_name or 'User')}!</b>\n"
            f"▸ <b>Wallet Balance:</b> ₹{bal:.2f}\n"
            f"▸ <b>Services:</b> {sc} | <b>OTPs Delivered:</b> {done}\n\n"
            f"⚡ <i>Get virtual numbers across countries with instant SMS/OTP & auto-refund!</i>"
        )
        sup = cbtn("🆘 Support", url=f"https://t.me/{cfg['sup'].lstrip('@')}", style="primary") if cfg["sup"] else cbtn("🆘 Support", "c_contact_dev", style="primary")
        rows = [
            [cbtn("📱  G E T   N U M B E R  📱", "ot_cnts", style="success")],
            [cbtn("💳 Deposit (UPI)", "ot_dep", style="primary"), cbtn("💰 Balance & Orders", "ot_prof", style="primary")],
            [cbtn("🎁 Refer & Earn", "ot_ref", style="primary"), cbtn("🏆 Leaderboard", "ot_lb", style="primary")],
        ]
        if cfg["ch"] and cfg["ch"].startswith("@"):
            rows.append([cbtn("📢 Live OTP Channel", url=f"https://t.me/{cfg['ch'].lstrip('@')}", style="primary"), sup])
        else:
            rows.append([sup])
        if is_admin(user.id):
            rows.append([cbtn("👑 OTP Panel Admin Hub", "ota_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        sc = db_query("SELECT COUNT(*) FROM otp_items WHERE bot_id=?", (bot_id,), one=True)[0]
        pd = db_query("SELECT COUNT(*) FROM otp_deposits WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        rev = db_query("SELECT COALESCE(SUM(price),0) FROM otp_orders WHERE bot_id=? AND status='done'", (bot_id,), one=True)[0]
        api_st = "🟢 SET" if (cfg["url"] and cfg["key"]) else "🔴 NOT SET"
        txt = (
            "👑 <b>OTP Number Pro — Admin Hub</b>\n\n"
            f"🔌 <b>SMS API:</b> {api_st} | 💳 <b>UPI:</b> <code>{html.escape(cfg['upi'] or 'NOT SET')}</code>\n"
            f"📢 <b>OTP Channel:</b> <code>{html.escape(cfg['ch'] or 'OFF')}</code>\n"
            f"🌍 <b>Services:</b> {sc} | ⏳ <b>Deposits:</b> {pd} | 👥 <b>Users:</b> {uc}\n"
            f"💰 <b>OTP Sales:</b> ₹{float(rev):.0f} | 🎁 <b>Ref Bonus:</b> ₹{cfg['ref']:.0f}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🔌 Set API URL", "ota_url", style="success"), cbtn("🔑 Set API Key", "ota_key", style="success")],
            [cbtn("➕ Add Country/Service", "ota_add", style="primary"), cbtn("📋 Manage Services", "ota_items", style="primary")],
            [cbtn("💳 Set UPI ID", "ota_upi", style="success"), cbtn(f"🧾 Deposits ({pd})", "ota_deps", style="success")],
            [cbtn("📢 OTP Channel", "ota_ch", style="primary"), cbtn("💰 Add/Cut Bal", "ota_bal", style="primary")],
            [cbtn("🎁 Refer Bonus ₹", "ota_ref", style="primary"), cbtn("🆘 Support @user", "ota_sup", style="primary")],
            [cbtn("🏷 Bot Name", "ota_name", style="primary"), cbtn("🖼 Start Banner", "ota_ban", style="primary")],
            [cbtn("📢 Broadcast", "ota_bc", style="success"), cbtn("🔒 Force-Join", "fsub_panel", style="primary")],
            [cbtn("◀️ Home", "ot_home", style="danger")],
        ])
        return txt, kb

    async def ot_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        u = update.effective_user; uid = u.id
        ot_states.pop((bot_id, uid), None); ot_drafts.pop((bot_id, uid), None)
        is_new = not db_query("SELECT 1 FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        ensure_user(u)
        if is_new and context.args and context.args[0].startswith("ref_"):
            try:
                rid = int(context.args[0][4:])
                if rid != uid and db_query("SELECT 1 FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, rid), one=True):
                    bon = get_cfg()["ref"]
                    db_query("UPDATE otp_users SET ref_by=? WHERE bot_id=? AND user_id=?", (rid, bot_id, uid))
                    db_query("UPDATE otp_users SET refs=refs+1, balance=balance+? WHERE bot_id=? AND user_id=?", (bon, bot_id, rid))
                    if bon > 0:
                        try: await context.bot.send_message(rid, f"🎁 <b>New Referral!</b> +₹{bon:.2f} added to your wallet.", parse_mode="HTML")
                        except TelegramError: pass
            except Exception:
                pass
        txt, kb = build_home(u); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def ot_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def ot_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def ot_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()

        if data == "ot_home":
            ot_states.pop((bot_id, uid), None); ot_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_ot(q, txt, kb))

        if data == "c_contact_dev":
            ot_states[(bot_id, uid)] = "contact_dev"
            return await render_ot(q, "📩 <b>Contact Support</b>\n\nApna message ya screenshot bhejo:", cancel_kb("ot_home"))

        if data == "ot_cnts":
            rows = db_query("SELECT DISTINCT country FROM otp_items WHERE bot_id=? ORDER BY country ASC", (bot_id,), fetch=True)
            if not rows:
                return await render_ot(q, "📭 Admin ne abhi koi country/service add nahi ki hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "ot_home", style="danger")]]))
            btns = []
            for i in range(0, len(rows), 2):
                btns.append([cbtn(f"🌍 {r[0][:18]}", f"ot_c_{r[0][:24]}", style="primary") for r in rows[i:i+2]])
            btns.append([cbtn("◀️ Home", "ot_home", style="danger")])
            return await render_ot(q, "🌍 <b>Select Country</b>\n\nChoose a country to view available OTP services:", InlineKeyboardMarkup(btns))

        if data.startswith("ot_c_"):
            cnt = data[5:]
            rows = db_query("SELECT id, service, price FROM otp_items WHERE bot_id=? AND country=? ORDER BY price ASC", (bot_id, cnt), fetch=True)
            if not rows: return await render_ot(q, "📭 No services here.", InlineKeyboardMarkup([[cbtn("◀️ Back", "ot_cnts", style="danger")]]))
            btns = [[cbtn(f"📱 {s[:20]} — ₹{float(p):.0f}", f"ot_buy_{i}", style="success")] for i, s, p in rows]
            btns.append([cbtn("◀️ Countries", "ot_cnts", style="danger")])
            return await render_ot(q, f"🌍 <b>{html.escape(cnt)}</b> | 👛 Bal: ₹{get_bal(uid):.2f}\n\nTap any service to get a virtual number:", InlineKeyboardMarkup(btns))

        if data.startswith("ot_buy_"):
            cfg = get_cfg()
            if not cfg["url"] or not cfg["key"]:
                return await render_ot(q, "⚠️ Admin ne abhi SMS API configure nahi ki hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "ot_home", style="danger")]]))
            iid = int(data[7:])
            it = db_query("SELECT country, country_code, service, service_code, price FROM otp_items WHERE bot_id=? AND id=?", (bot_id, iid), one=True)
            if not it: return
            cnt, cc, svc, sc, pr = it[0], it[1], it[2], it[3], float(it[4])
            if get_bal(uid) < pr:
                return await render_ot(q, f"⚠️ <b>Low Balance!</b>\nNeeded: ₹{pr:.2f} | Yours: ₹{get_bal(uid):.2f}", InlineKeyboardMarkup([[cbtn("💳 Deposit Now", "ot_dep", style="success")], [cbtn("◀️ Back", "ot_cnts", style="danger")]]))
            await render_ot(q, f"⏳ Requesting <b>{html.escape(cnt)} — {html.escape(svc)}</b> number...", InlineKeyboardMarkup([[cbtn("Please wait...", "noop", style="primary")]]))
            ok, aid, phone = await api_get_number(cfg["url"], cfg["key"], sc, cc)
            if not ok:
                return await render_ot(q, f"❌ <b>Number Unavailable</b>\nServer: <code>{html.escape(phone)}</code>", InlineKeyboardMarkup([[cbtn("🔄 Try Again", f"ot_buy_{iid}", style="success")], [cbtn("◀️ Countries", "ot_cnts", style="danger")]]))
            db_query("UPDATE otp_users SET balance=balance-?, spent=spent+? WHERE bot_id=? AND user_id=?", (pr, pr, bot_id, uid))
            lbl = f"{cnt} • {svc}"
            db_query("INSERT INTO otp_orders (bot_id, user_id, item_id, label, price, api_id, phone, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, iid, lbl, pr, aid, phone, int(time.time())))
            oid = db_query("SELECT MAX(id) FROM otp_orders WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([[cbtn("📲 Check OTP", f"ot_chk_{oid}", style="success")], [cbtn("🔄 Change Number", f"ot_chg_{oid}", style="primary"), cbtn("❌ Cancel & Refund", f"ot_can_{oid}", style="danger")]])
            return await render_ot(q, f"✅ <b>Number Issued (#{oid})</b>\n\n🌍 <b>Service:</b> {html.escape(lbl)}\n📱 <b>Number (Tap to Copy):</b> <code>{html.escape(phone)}</code>\n💰 <b>Charged:</b> ₹{pr:.0f}\n\n⏳ Waiting for SMS/OTP...", kb)

        if data.startswith("ot_chk_"):
            oid = int(data[7:])
            o = db_query("SELECT item_id, label, price, api_id, phone, status FROM otp_orders WHERE bot_id=? AND id=? AND user_id=?", (bot_id, oid, uid), one=True)
            if not o or o[5] != "active": return await q.answer("Order already closed!", show_alert=True)
            cfg = get_cfg()
            st, code = await api_check_otp(cfg["url"], cfg["key"], o[3])
            if st == "ok":
                db_query("UPDATE otp_orders SET otp_code=?, status='done' WHERE id=?", (code, oid))
                db_query("UPDATE otp_items SET sold_cnt=sold_cnt+1 WHERE id=?", (o[0],))
                if cfg["ch"]:
                    try:
                        tgt = int(cfg["ch"]) if cfg["ch"].lstrip("-").isdigit() else cfg["ch"]
                        await context.bot.send_message(tgt, f"📲 <b>New OTP Delivered!</b>\n🌍 {html.escape(o[1])}\n📱 <code>{mask_num(o[4])}</code>\n🔐 OTP: <code>{html.escape(code)}</code>", parse_mode="HTML")
                    except TelegramError: pass
                return await render_ot(q, f"🎉 <b>OTP Received (#{oid})</b>\n\n📱 <b>Number:</b> <code>{html.escape(o[4])}</code>\n🔐 <b>OTP Code:</b> <code>{html.escape(code)}</code>", InlineKeyboardMarkup([[cbtn("📱 Get Another", "ot_cnts", style="success"), cbtn("🏠 Home", "ot_home", style="primary")]]))
            return await q.answer("⏳ OTP abhi nahi aaya, 5-10 sec baad dobara Check OTP dabao!", show_alert=True)

        if data.startswith("ot_chg_"):
            oid = int(data[7:])
            o = db_query("SELECT item_id, label, price, api_id, status FROM otp_orders WHERE bot_id=? AND id=? AND user_id=?", (bot_id, oid, uid), one=True)
            if not o or o[4] != "active": return await q.answer("Order closed!", show_alert=True)
            cfg = get_cfg()
            it = db_query("SELECT country_code, service_code FROM otp_items WHERE id=?", (o[0],), one=True)
            if not it: return
            await api_cancel(cfg["url"], cfg["key"], o[3])
            ok, naid, nph = await api_get_number(cfg["url"], cfg["key"], it[1], it[0])
            if not ok:
                db_query("UPDATE otp_orders SET status='cancelled' WHERE id=?", (oid,))
                db_query("UPDATE otp_users SET balance=balance+?, spent=MAX(0,spent-?) WHERE bot_id=? AND user_id=?", (float(o[2]), float(o[2]), bot_id, uid))
                return await render_ot(q, f"⚠️ New number not available (<code>{html.escape(nph)}</code>).\n💰 ₹{float(o[2]):.0f} refunded to your wallet!", InlineKeyboardMarkup([[cbtn("🏠 Home", "ot_home", style="primary")]]))
            db_query("UPDATE otp_orders SET api_id=?, phone=? WHERE id=?", (naid, nph, oid))
            kb = InlineKeyboardMarkup([[cbtn("📲 Check OTP", f"ot_chk_{oid}", style="success")], [cbtn("🔄 Change Number", f"ot_chg_{oid}", style="primary"), cbtn("❌ Cancel & Refund", f"ot_can_{oid}", style="danger")]])
            return await render_ot(q, f"🔄 <b>Number Changed (#{oid})</b>\n\n🌍 <b>Service:</b> {html.escape(o[1])}\n📱 <b>New Number:</b> <code>{html.escape(nph)}</code>\n\n⏳ Waiting for SMS/OTP...", kb)

        if data.startswith("ot_can_"):
            oid = int(data[7:])
            o = db_query("SELECT price, api_id, status FROM otp_orders WHERE bot_id=? AND id=? AND user_id=?", (bot_id, oid, uid), one=True)
            if not o or o[2] != "active": return await q.answer("Already closed!", show_alert=True)
            cfg = get_cfg()
            await api_cancel(cfg["url"], cfg["key"], o[1])
            db_query("UPDATE otp_orders SET status='cancelled' WHERE id=?", (oid,))
            db_query("UPDATE otp_users SET balance=balance+?, spent=MAX(0,spent-?) WHERE bot_id=? AND user_id=?", (float(o[0]), float(o[0]), bot_id, uid))
            return await render_ot(q, f"↩️ <b>Order #{oid} Cancelled!</b>\n💰 ₹{float(o[0]):.2f} refunded to your wallet.", InlineKeyboardMarkup([[cbtn("📱 Get Number", "ot_cnts", style="success"), cbtn("🏠 Home", "ot_home", style="primary")]]))

        if data == "ot_dep":
            cfg = get_cfg()
            if not cfg["upi"]: return await render_ot(q, "⚠️ Admin ne abhi UPI ID set nahi ki hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "ot_home", style="danger")]]))
            ot_states[(bot_id, uid)] = "dep_amt"
            return await render_ot(q, f"💳 <b>Deposit via UPI</b>\n\nMinimum: ₹{cfg['mind']:.0f}\nKitne ₹ add karne hain? Amount bhejo:", cancel_kb("ot_home"))

        if data == "ot_paid":
            if (bot_id, uid) not in ot_drafts: return await render_ot(q, "❌ Session expired.", InlineKeyboardMarkup([[cbtn("🏠 Home", "ot_home", style="primary")]]))
            ot_states[(bot_id, uid)] = "dep_utr"
            return await q.message.reply_text("🧾 Send <b>12-digit UTR</b> or <b>payment screenshot</b>:", parse_mode="HTML", reply_markup=cancel_kb("ot_home"))

        if data == "ot_prof":
            r = db_query("SELECT balance, spent, refs FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0, 0, 0)
            ords = db_query("SELECT id, label, phone, otp_code, status FROM otp_orders WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 6", (bot_id, uid), fetch=True)
            ol = "\n".join(f"• #{o} {html.escape(l[:16])} | <code>{html.escape(c or s.upper())}</code>" for o, l, _, c, s in ords) or "<i>None</i>"
            return await render_ot(q, f"💰 <b>Wallet & Orders</b>\n\n👛 <b>Balance:</b> ₹{float(r[0]):.2f}\n💸 <b>Spent:</b> ₹{float(r[1]):.2f} | 👥 <b>Refs:</b> {r[2]}\n\n📜 <b>Recent Numbers:</b>\n{ol}", InlineKeyboardMarkup([[cbtn("💳 Deposit", "ot_dep", style="success"), cbtn("🏠 Home", "ot_home", style="danger")]]))

        if data == "ot_ref":
            cfg = get_cfg()
            me = context.bot.username
            link = f"https://t.me/{me}?start=ref_{uid}"
            refs = (db_query("SELECT refs FROM otp_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0,))[0]
            return await render_ot(q, f"🎁 <b>Refer & Earn</b>\n\nHar valid invite par <b>₹{cfg['ref']:.0f}</b> wallet bonus!\n👥 <b>Your Referrals:</b> {refs}\n\n🔗 <b>Your Link:</b>\n<code>{link}</code>", InlineKeyboardMarkup([[cbtn("🏠 Home", "ot_home", style="danger")]]))

        if data == "ot_lb":
            rows = db_query("SELECT name, spent, refs FROM otp_users WHERE bot_id=? ORDER BY spent DESC, refs DESC LIMIT 10", (bot_id,), fetch=True)
            lines = [f"{i+1}. <b>{html.escape(n or 'User')}</b> — ₹{float(s):.0f} | {rf} refs" for i, (n, s, rf) in enumerate(rows)]
            return await render_ot(q, "🏆 <b>Top Users Leaderboard</b>\n\n" + ("\n".join(lines) if lines else "<i>No activity yet.</i>"), InlineKeyboardMarkup([[cbtn("🏠 Home", "ot_home", style="danger")]]))

        if not is_admin(uid): return
        if data in ("ota_panel", "ua_panel"):
            ot_states.pop((bot_id, uid), None); ot_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_ot(q, txt, kb)

        if data in ("ota_url", "ota_key", "ota_add", "ota_upi", "ota_ch", "ota_bal", "ota_ref", "ota_sup", "ota_name", "ota_ban", "ota_bc"):
            ot_states[(bot_id, uid)] = data
            pm = {
                "ota_url": "🔌 Send SMS Panel <b>API URL</b> (e.g. <code>https://panel.com/stubs/handler_api.php</code>):",
                "ota_key": "🔑 Send your <b>API Key</b>:",
                "ota_add": "➕ <b>Add Country & Service</b>\nFormat: <code>Country | CountryCode | Service | ServiceCode | Price₹</code>\nExample: <code>India | 22 | WhatsApp | wa | 35</code>",
                "ota_upi": "💳 Send your <b>UPI ID</b> (e.g. <code>name@upi</code>):",
                "ota_ch": "📢 Send <b>OTP Channel</b> (@channel or -100ID, or <code>off</code>):",
                "ota_bal": "💰 Format: <code>USER_ID AMOUNT</code> (e.g. <code>123456 50</code> or <code>123456 -20</code>):",
                "ota_ref": "🎁 Send per-referral bonus ₹ (e.g. <code>2</code>, or <code>0</code> to disable):",
                "ota_sup": "🆘 Send Support @username (or <code>off</code>):",
                "ota_name": "🏷 Send new Bot Name:",
                "ota_ban": "🖼 Send Photo, GIF, or Video banner:",
                "ota_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_ot(q, pm[data], cancel_kb("ota_panel"))

        if data == "ota_items":
            rows = db_query("SELECT id, country, service, price FROM otp_items WHERE bot_id=? ORDER BY id DESC LIMIT 20", (bot_id,), fetch=True)
            if not rows: return await render_ot(q, "📭 Koi service nahi hai.", InlineKeyboardMarkup([[cbtn("➕ Add Service", "ota_add", style="success")], [cbtn("◀️ Back", "ota_panel", style="danger")]]))
            btns = [[cbtn(f"🗑 {c[:10]}•{s[:12]} ₹{float(p):.0f}", f"ota_del_{i}", style="danger")] for i, c, s, p in rows]
            btns.append([cbtn("◀️ Panel", "ota_panel", style="primary")])
            return await render_ot(q, "📋 <b>Manage Services</b>\nTap to delete:", InlineKeyboardMarkup(btns))

        if data.startswith("ota_del_"):
            db_query("DELETE FROM otp_items WHERE bot_id=? AND id=?", (bot_id, int(data[8:])))
            txt, kb = admin_view(); return await render_ot(q, f"🗑 Deleted!\n\n{txt}", kb)

        if data == "ota_deps":
            rows = db_query("SELECT id, amount, utr FROM otp_deposits WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_ot(q, "✅ No pending deposits!", InlineKeyboardMarkup([[cbtn("◀️ Panel", "ota_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{i} ₹{float(a):.0f} ({u[-4:]})", f"otd_ok_{i}", style="success"), cbtn(f"❌ #{i}", f"otd_no_{i}", style="danger")] for i, a, u in rows]
            btns.append([cbtn("◀️ Panel", "ota_panel", style="primary")])
            return await render_ot(q, f"🧾 <b>Pending Deposits ({len(rows)})</b>", InlineKeyboardMarkup(btns))

        if data.startswith(("otd_ok_", "otd_no_")):
            act, did = data.split("_")[1], int(data.split("_")[2])
            d = db_query("SELECT user_id, amount, status FROM otp_deposits WHERE bot_id=? AND id=?", (bot_id, did), one=True)
            if not d or d[2] != "pending": return await q.answer("Already processed!", show_alert=True)
            duid, amt = d[0], float(d[1])
            if act == "ok":
                db_query("UPDATE otp_deposits SET status='approved' WHERE id=?", (did,))
                db_query("INSERT OR IGNORE INTO otp_users (bot_id, user_id) VALUES (?, ?)", (bot_id, duid))
                db_query("UPDATE otp_users SET balance=balance+? WHERE bot_id=? AND user_id=?", (amt, bot_id, duid))
                try: await context.bot.send_message(duid, f"✅ <b>Deposit #{did} Approved!</b>\n💰 +₹{amt:.2f} added | 👛 Bal: ₹{get_bal(duid):.2f}", parse_mode="HTML")
                except TelegramError: pass
                return await q.message.reply_text(f"✅ Deposit #{did} Approved!")
            db_query("UPDATE otp_deposits SET status='rejected' WHERE id=?", (did,))
            try: await context.bot.send_message(duid, f"❌ <b>Deposit #{did} Rejected.</b>", parse_mode="HTML")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Deposit #{did} Rejected.")

    async def ot_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = ot_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                ot_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Message sent to Support!")

            if st == "dep_amt" and msg.text:
                cfg = get_cfg()
                amt = float(msg.text.strip()); assert amt >= cfg["mind"]
                ot_drafts[(bot_id, uid)] = {"amount": amt}; ot_states.pop((bot_id, uid), None)
                import qr_studio
                qr = await asyncio.to_thread(qr_studio.generate_luxury_qr, cfg["upi"], amt, cfg["name"], master_uname, "OTP WALLET DEPOSIT")
                kb = InlineKeyboardMarkup([[cbtn("✅ I Paid (UTR / SS)", "ot_paid", style="success")], [cbtn("❌ Cancel", "ot_home", style="danger")]])
                return await msg.reply_photo(qr, caption=f"💳 <b>SCAN & DEPOSIT ₹{amt:.0f}</b>\nPay karke <b>✅ I Paid</b> dabao.", parse_mode="HTML", reply_markup=kb)

            if st == "dep_utr":
                d = ot_drafts.pop((bot_id, uid), None); ot_states.pop((bot_id, uid), None)
                if not d: return await msg.reply_text("❌ Session expired.")
                utr = re.sub(r"\D", "", msg.text or "") if msg.text else "SCREENSHOT"
                if msg.text and len(utr) != 12:
                    ot_drafts[(bot_id, uid)] = d; ot_states[(bot_id, uid)] = "dep_utr"
                    return await msg.reply_text("❌ Send valid <b>12-digit UTR</b> or <b>screenshot</b>.", parse_mode="HTML", reply_markup=cancel_kb("ot_home"))
                fn = update.effective_user.first_name or "User"
                db_query("INSERT INTO otp_deposits (bot_id, user_id, user_name, amount, utr, created_at) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, uid, fn, d["amount"], utr, int(time.time())))
                did = db_query("SELECT MAX(id) FROM otp_deposits WHERE bot_id=?", (bot_id,), one=True)[0]
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve", f"otd_ok_{did}", style="success"), cbtn("❌ Reject", f"otd_no_{did}", style="danger")]])
                cap = f"💳 <b>OTP Deposit #{did}</b>\n💰 ₹{d['amount']:.0f} | 🧾 <code>{utr}</code>\n👤 {html.escape(fn)} (<code>{uid}</code>)"
                try:
                    if msg.photo: await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=akb)
                    else: await context.bot.send_message(owner_id, cap, parse_mode="HTML", reply_markup=akb)
                except TelegramError: pass
                return await msg.reply_text(f"⏳ <b>Deposit #{did} Submitted!</b> Admin approve karte hi ₹{d['amount']:.0f} wallet mein add ho jayega.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "ot_home", style="primary")]]))

            if not is_admin(uid): return
            if st == "ota_url" and msg.text: db_query("UPDATE otp_cfg SET api_url=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "ota_key" and msg.text: db_query("UPDATE otp_cfg SET api_key=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "ota_upi" and msg.text:
                if "@" not in msg.text: return await msg.reply_text("❌ Valid UPI ID bhejo.")
                db_query("UPDATE otp_cfg SET upi_id=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "ota_ch" and msg.text: db_query("UPDATE otp_cfg SET otp_channel=? WHERE bot_id=?", ("" if msg.text.strip().lower() == "off" else msg.text.strip(), bot_id))
            elif st == "ota_sup" and msg.text: db_query("UPDATE otp_cfg SET support_user=? WHERE bot_id=?", ("" if msg.text.strip().lower() == "off" else msg.text.strip(), bot_id))
            elif st == "ota_name" and msg.text: db_query("UPDATE otp_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "ota_ref" and msg.text: db_query("UPDATE otp_cfg SET ref_bonus=? WHERE bot_id=?", (max(0.0, float(msg.text.strip())), bot_id))
            elif st == "ota_add" and msg.text:
                pts = [x.strip() for x in msg.text.split("|")]
                if len(pts) != 5: return await msg.reply_text("❌ Format: <code>Country | Code | Service | Code | Price</code>", parse_mode="HTML")
                db_query("INSERT INTO otp_items (bot_id, country, country_code, service, service_code, price) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, pts[0][:22], pts[1], pts[2][:22], pts[3], float(pts[4])))
            elif st == "ota_bal" and msg.text:
                tid, amt = msg.text.strip().split()
                tid, amt = int(tid), float(amt)
                db_query("INSERT OR IGNORE INTO otp_users (bot_id, user_id) VALUES (?, ?)", (bot_id, tid))
                db_query("UPDATE otp_users SET balance=MAX(0, balance+?) WHERE bot_id=? AND user_id=?", (amt, bot_id, tid))
                try: await context.bot.send_message(tid, f"💰 Admin updated your wallet by <b>₹{amt:+.2f}</b>.", parse_mode="HTML")
                except TelegramError: pass
            elif st == "ota_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "ota_bc":
                ot_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            ot_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", ot_start))
    app.add_handler(CommandHandler("admin", ot_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], ot_dev))
    app.add_handler(CallbackQueryHandler(ot_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), ot_msg))
