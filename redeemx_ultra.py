import asyncio, html, io, random, re, sqlite3, time
from urllib.parse import quote
import qrcode
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

rx_states, rx_drafts = {}, {}

RX_THEMES = [
    ((13, 17, 38), (138, 43, 226), (255, 215, 0)),
    ((10, 22, 42), (0, 212, 255), (100, 255, 218)),
    ((24, 10, 36), (255, 46, 151), (255, 200, 87)),
]

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="rx_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def make_rx_qr(upi_id: str, amount: float, pay_name: str, master_uname: str):
    import qr_studio
    return qr_studio.generate_luxury_qr(upi_id, amount, title if 'title' in locals() else pay_name, master_uname, 'REDEEMX DEPOSIT')


def init_redeemx_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS rx_cfg (
            bot_id INTEGER PRIMARY KEY,
            shop_name TEXT DEFAULT 'RedeemX Store',
            sup_emoji TEXT DEFAULT '🆘',
            sup_label TEXT DEFAULT 'Support',
            sup_url TEXT DEFAULT '',
            min_dep REAL DEFAULT 10
        );
        CREATE TABLE IF NOT EXISTS rx_users (
            bot_id INTEGER,
            user_id INTEGER,
            balance REAL DEFAULT 0,
            spent REAL DEFAULT 0,
            PRIMARY KEY (bot_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS rx_products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            cat TEXT DEFAULT 'redeem',
            name TEXT,
            desc TEXT DEFAULT '',
            price REAL,
            sold_cnt INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS rx_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            prod_id INTEGER,
            code TEXT,
            used INTEGER DEFAULT 0,
            buyer_id INTEGER DEFAULT 0,
            sold_at INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS rx_pay (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            name TEXT,
            upi_id TEXT
        );
        CREATE TABLE IF NOT EXISTS rx_deposits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            user_id INTEGER,
            user_name TEXT DEFAULT '',
            amount REAL,
            pay_name TEXT DEFAULT '',
            utr TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS rx_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            user_id INTEGER,
            prod_id INTEGER,
            prod_name TEXT,
            cat TEXT,
            price REAL,
            code TEXT,
            created_at INTEGER
        );
        """)
        conn.commit()

async def render_rx(q, text: str, kb):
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

def attach_redeemx_bot(app, bot_id: int, owner_id: int, helpers: dict):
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
        r = db_query("SELECT shop_name, sup_emoji, sup_label, sup_url, min_dep FROM rx_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO rx_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "RedeemX Store", "se": "🆘", "sl": "Support", "su": "", "mind": 10.0}
        return {"name": r[0] or "RedeemX Store", "se": r[1] or "🆘", "sl": r[2] or "Support", "su": r[3] or "", "mind": float(r[4] or 10)}

    def ensure_user(uid: int) -> float:
        db_query("INSERT OR IGNORE INTO rx_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        r = db_query("SELECT balance FROM rx_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        return float(r[0]) if r else 0.0

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        bal = ensure_user(user.id)
        rc = db_query("SELECT COUNT(*) FROM rx_codes c JOIN rx_products p ON c.prod_id=p.id WHERE c.bot_id=? AND c.used=0 AND p.cat='redeem'", (bot_id,), one=True)[0]
        gc = db_query("SELECT COUNT(*) FROM rx_codes c JOIN rx_products p ON c.prod_id=p.id WHERE c.bot_id=? AND c.used=0 AND p.cat='gift'", (bot_id,), one=True)[0]
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  🎟 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Welcome, {html.escape(user.first_name or 'User')}!</b>\n"
            f"▸ <b>Wallet Balance:</b> ₹{bal:.2f}\n"
            f"▸ <b>Live Stock:</b> {rc} Redeem Codes | {gc} Gift Cards\n\n"
            f"⚡ <i>Deposit via UPI & get instant automated code delivery 24/7!</i>"
        )
        sup_btn = (
            cbtn(f"{cfg['se']} {cfg['sl']}", url=cfg["su"], style="primary")
            if cfg["su"] else cbtn(f"{cfg['se']} {cfg['sl']}", "c_contact_dev", style="primary")
        )
        rows = [
            [cbtn("🎟 Redeem Codes", "rx_cat_redeem", style="success"), cbtn("🎁 Gift Cards", "rx_cat_gift", style="success")],
            [cbtn("💳 Deposit (UPI)", "rx_dep", style="primary"), cbtn("📜 History & Bal", "rx_hist", style="primary")],
            [sup_btn],
        ]
        if is_admin(user.id):
            rows.append([cbtn("👑 RedeemX Admin Panel", "rxa_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        pc = db_query("SELECT COUNT(*) FROM rx_products WHERE bot_id=?", (bot_id,), one=True)[0]
        sc = db_query("SELECT COUNT(*) FROM rx_codes WHERE bot_id=? AND used=0", (bot_id,), one=True)[0]
        pd = db_query("SELECT COUNT(*) FROM rx_deposits WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        rev = db_query("SELECT COALESCE(SUM(price),0) FROM rx_orders WHERE bot_id=?", (bot_id,), one=True)[0]
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>RedeemX Pro — Admin Hub</b>\n\n"
            f"📦 <b>Products:</b> {pc} | 🎟 <b>Codes in Stock:</b> {sc}\n"
            f"⏳ <b>Pending Deposits:</b> {pd} | 💰 <b>Sales:</b> ₹{float(rev):.0f}\n"
            f"👥 <b>Users:</b> {uc} | 💳 <b>Min Deposit:</b> ₹{cfg['mind']:.0f}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🎟 + Redeem Product", "rxa_add_redeem", style="success"), cbtn("🎁 + Gift Card", "rxa_add_gift", style="success")],
            [cbtn("📥 Upload Codes", "rxa_upcodes", style="primary"), cbtn("📋 Manage Products", "rxa_prods", style="primary")],
            [cbtn("💳 Payment Methods", "rxa_pay", style="primary"), cbtn(f"🧾 Deposits ({pd})", "rxa_deps", style="success")],
            [cbtn("💰 Add/Cut Balance", "rxa_bal", style="primary"), cbtn("🆘 Support Button", "rxa_sup", style="primary")],
            [cbtn("⚙️ Settings", "rxa_set", style="primary"), cbtn("📢 Broadcast", "rxa_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "rx_home", style="danger")],
        ])
        return txt, kb

    async def rx_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        rx_states.pop((bot_id, uid), None); rx_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def rx_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def rx_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def rx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()

        if data == "rx_home":
            rx_states.pop((bot_id, uid), None); rx_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_rx(q, txt, kb))

        if data == "c_contact_dev":
            rx_states[(bot_id, uid)] = "contact_dev"
            return await render_rx(q, "📩 <b>Message Store Support</b>\n\nSend your query or screenshot below:", cancel_kb("rx_home"))

        if data in ("rx_cat_redeem", "rx_cat_gift"):
            cat = "redeem" if data.endswith("redeem") else "gift"
            title = "🎟 Redeem Codes" if cat == "redeem" else "🎁 Gift Cards"
            rows = db_query("SELECT id, name, price FROM rx_products WHERE bot_id=? AND cat=? ORDER BY id DESC", (bot_id, cat), fetch=True)
            if not rows:
                return await render_rx(q, f"📭 Abhi koi <b>{title}</b> product available nahi hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "rx_home", style="danger")]]))
            btns = []
            for pid, n, p in rows:
                stk = db_query("SELECT COUNT(*) FROM rx_codes WHERE bot_id=? AND prod_id=? AND used=0", (bot_id, pid), one=True)[0]
                btns.append([cbtn(f"{n[:20]} — ₹{float(p):.0f} ({stk} left)", f"rx_p_{pid}", style="success" if stk else "danger")])
            btns.append([cbtn("◀️ Home", "rx_home", style="danger")])
            return await render_rx(q, f"<b>{title}</b>\n\nSelect a product to view details & buy:", InlineKeyboardMarkup(btns))

        if data.startswith("rx_p_"):
            pid = int(data[5:])
            r = db_query("SELECT cat, name, desc, price, sold_cnt FROM rx_products WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
            if not r: return await render_rx(q, "❌ Product not found.", InlineKeyboardMarkup([[cbtn("◀️ Home", "rx_home", style="danger")]]))
            cat, n, ds, p, sc = r
            stk = db_query("SELECT COUNT(*) FROM rx_codes WHERE bot_id=? AND prod_id=? AND used=0", (bot_id, pid), one=True)[0]
            bal = ensure_user(uid)
            txt = (
                f"{'🎟' if cat == 'redeem' else '🎁'} <b>{html.escape(n)}</b>\n\n"
                + (f"📝 {html.escape(ds)}\n\n" if ds else "")
                + f"💰 <b>Price:</b> ₹{float(p):.2f}\n📦 <b>In Stock:</b> {stk} | 🔥 <b>Sold:</b> {sc}\n"
                + f"👛 <b>Your Balance:</b> ₹{bal:.2f}"
            )
            btns = []
            if stk > 0:
                btns.append([cbtn(f"✅ Confirm Buy — ₹{float(p):.0f}", f"rx_buy_{pid}", style="success")])
            else:
                btns.append([cbtn("❌ Out of Stock", "noop", style="danger")])
            if bal < float(p):
                btns.append([cbtn("💳 Deposit Balance", "rx_dep", style="primary")])
            btns.append([cbtn("◀️ Back", f"rx_cat_{cat}", style="danger")])
            return await render_rx(q, txt, InlineKeyboardMarkup(btns))

        if data.startswith("rx_buy_"):
            pid = int(data[7:])
            r = db_query("SELECT cat, name, price FROM rx_products WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
            if not r: return
            cat, pname, price = r[0], r[1], float(r[2])
            bal = ensure_user(uid)
            if bal < price:
                return await render_rx(q, f"⚠️ <b>Insufficient Balance!</b>\n\nNeeded: ₹{price:.2f}\nYour Balance: ₹{bal:.2f}\n\nPehle UPI se deposit karo:", InlineKeyboardMarkup([[cbtn("💳 Deposit Now", "rx_dep", style="success")], [cbtn("◀️ Back", f"rx_p_{pid}", style="danger")]]))
            code_row = db_query("SELECT id, code FROM rx_codes WHERE bot_id=? AND prod_id=? AND used=0 ORDER BY id ASC LIMIT 1", (bot_id, pid), one=True)
            if not code_row:
                return await render_rx(q, "❌ Sorry, abhi stock khatam ho gaya!", InlineKeyboardMarkup([[cbtn("◀️ Back", f"rx_cat_{cat}", style="danger")]]))
            cid, code_val = code_row
            now = int(time.time())
            db_query("UPDATE rx_codes SET used=1, buyer_id=?, sold_at=? WHERE id=?", (uid, now, cid))
            db_query("UPDATE rx_users SET balance=balance-?, spent=spent+? WHERE bot_id=? AND user_id=?", (price, price, bot_id, uid))
            db_query("UPDATE rx_products SET sold_cnt=sold_cnt+1 WHERE id=?", (pid,))
            db_query("INSERT INTO rx_orders (bot_id, user_id, prod_id, prod_name, cat, price, code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, pid, pname, cat, price, code_val, now))
            rem = db_query("SELECT COUNT(*) FROM rx_codes WHERE bot_id=? AND prod_id=? AND used=0", (bot_id, pid), one=True)[0]
            new_bal = ensure_user(uid)
            try:
                await context.bot.send_message(
                    owner_id,
                    f"🔔 <b>New Auto-Sale!</b>\n📦 {html.escape(pname)} — ₹{price:.0f}\n👤 {html.escape(q.from_user.first_name or 'User')} (<code>{uid}</code>)\n🎟 Code: <code>{html.escape(code_val)}</code>\n📊 Stock Left: {rem}",
                    parse_mode="HTML"
                )
            except TelegramError:
                pass
            return await render_rx(
                q,
                f"✅ <b>Purchase Successful!</b>\n\n📦 <b>Product:</b> {html.escape(pname)}\n💰 <b>Paid:</b> ₹{price:.2f} | 👛 <b>Left Bal:</b> ₹{new_bal:.2f}\n\n🎟 <b>Your Code (Tap to Copy):</b>\n<code>{html.escape(code_val)}</code>",
                InlineKeyboardMarkup([[cbtn("📜 My History", "rx_hist", style="primary"), cbtn("🏠 Home", "rx_home", style="success")]])
            )

        if data == "rx_dep":
            pms = db_query("SELECT id, name FROM rx_pay WHERE bot_id=? ORDER BY id ASC", (bot_id,), fetch=True)
            if not pms:
                return await render_rx(q, "⚠️ Admin ne abhi koi UPI Payment Method add nahi kiya hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "rx_home", style="danger")]]))
            btns = [[cbtn(f"💳 {n}", f"rx_pm_{i}", style="success")] for i, n in pms]
            btns.append([cbtn("◀️ Home", "rx_home", style="danger")])
            return await render_rx(q, f"💳 <b>Deposit Funds</b>\n\nMinimum Deposit: <b>₹{get_cfg()['mind']:.0f}</b>\nChoose a UPI Payment Method:", InlineKeyboardMarkup(btns))

        if data.startswith("rx_pm_"):
            pmid = int(data[6:])
            pm = db_query("SELECT name, upi_id FROM rx_pay WHERE bot_id=? AND id=?", (bot_id, pmid), one=True)
            if not pm: return
            rx_drafts[(bot_id, uid)] = {"pay_name": pm[0], "upi_id": pm[1]}
            rx_states[(bot_id, uid)] = "dep_amt"
            return await render_rx(q, f"💳 <b>{html.escape(pm[0])}</b>\n\nKitne ₹ deposit karne hain? Amount bhejo (Min ₹{get_cfg()['mind']:.0f}):", cancel_kb("rx_dep"))

        if data == "rx_paid":
            if (bot_id, uid) not in rx_drafts:
                return await render_rx(q, "❌ Deposit session expired.", InlineKeyboardMarkup([[cbtn("🏠 Home", "rx_home", style="primary")]]))
            rx_states[(bot_id, uid)] = "dep_utr"
            return await q.message.reply_text("🧾 Apna <b>12-digit UTR number</b> ya <b>payment screenshot</b> bhejo:", parse_mode="HTML", reply_markup=cancel_kb("rx_home"))

        if data == "rx_hist":
            bal = ensure_user(uid)
            rows = db_query("SELECT id, prod_name, price, code FROM rx_orders WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 10", (bot_id, uid), fetch=True)
            lines = [f"• <b>#{o}</b> {html.escape(n[:18])} (₹{float(p):.0f})\n  <code>{html.escape(c)}</code>" for o, n, p, c in rows]
            txt = f"👛 <b>Wallet Balance:</b> ₹{bal:.2f}\n\n📜 <b>Recent Purchases</b>\n\n" + ("\n".join(lines) if lines else "<i>No purchases yet.</i>")
            return await render_rx(q, txt, InlineKeyboardMarkup([[cbtn("💳 Deposit", "rx_dep", style="success"), cbtn("🏠 Home", "rx_home", style="danger")]]))

        if not is_admin(uid): return
        if data in ("rxa_panel", "ua_panel"):
            rx_states.pop((bot_id, uid), None); rx_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_rx(q, txt, kb)

        if data in ("rxa_add_redeem", "rxa_add_gift"):
            cat = "redeem" if data.endswith("redeem") else "gift"
            rx_drafts[(bot_id, uid)] = {"cat": cat}
            rx_states[(bot_id, uid)] = "add_pname"
            return await render_rx(q, f"➕ <b>Add {'Redeem Code' if cat=='redeem' else 'Gift Card'} (1/3)</b>\n\nProduct ka <b>Name</b> bhejo (e.g. <code>₹100 Google Play</code>):", cancel_kb("rxa_panel"))

        if data == "rxa_upcodes":
            rows = db_query("SELECT id, cat, name FROM rx_products WHERE bot_id=? ORDER BY id DESC LIMIT 20", (bot_id,), fetch=True)
            if not rows: return await render_rx(q, "📭 Pehle koi product add karo!", InlineKeyboardMarkup([[cbtn("🎟 + Redeem Product", "rxa_add_redeem", style="success")], [cbtn("◀️ Back", "rxa_panel", style="danger")]]))
            btns = []
            for pid, ct, n in rows:
                stk = db_query("SELECT COUNT(*) FROM rx_codes WHERE bot_id=? AND prod_id=? AND used=0", (bot_id, pid), one=True)[0]
                btns.append([cbtn(f"{'🎟' if ct=='redeem' else '🎁'} {n[:20]} ({stk} stock)", f"rxa_up_{pid}", style="primary")])
            btns.append([cbtn("◀️ Panel", "rxa_panel", style="danger")])
            return await render_rx(q, "📥 <b>Upload Codes</b>\nSelect product to add codes:", InlineKeyboardMarkup(btns))

        if data.startswith("rxa_up_"):
            pid = int(data[7:])
            rx_drafts[(bot_id, uid)] = {"up_pid": pid}
            rx_states[(bot_id, uid)] = "up_codes"
            return await render_rx(q, "📥 <b>Send Redeem / Gift Codes</b>\n\nEk line mein 1 code likh kar bhejo (multiple lines ek saath paste kar sakte ho):", cancel_kb("rxa_upcodes"))

        if data == "rxa_prods":
            rows = db_query("SELECT id, cat, name, price FROM rx_products WHERE bot_id=? ORDER BY id DESC LIMIT 20", (bot_id,), fetch=True)
            if not rows: return await render_rx(q, "📭 Koi product nahi hai.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "rxa_panel", style="danger")]]))
            btns = [[cbtn(f"🗑 {'🎟' if ct=='redeem' else '🎁'} {n[:18]} (₹{float(p):.0f})", f"rxa_delp_{i}", style="danger")] for i, ct, n, p in rows]
            btns.append([cbtn("◀️ Panel", "rxa_panel", style="primary")])
            return await render_rx(q, "📋 <b>Manage Products</b>\nTap any product to delete it & its unused codes:", InlineKeyboardMarkup(btns))

        if data.startswith("rxa_delp_"):
            pid = int(data[9:])
            db_query("DELETE FROM rx_codes WHERE bot_id=? AND prod_id=?", (bot_id, pid))
            db_query("DELETE FROM rx_products WHERE bot_id=? AND id=?", (bot_id, pid))
            txt, kb = admin_view(); return await render_rx(q, f"🗑 Product deleted!\n\n{txt}", kb)

        if data == "rxa_pay":
            pms = db_query("SELECT id, name, upi_id FROM rx_pay WHERE bot_id=? ORDER BY id ASC", (bot_id,), fetch=True)
            lines = [f"• <b>{html.escape(n)}</b> → <code>{html.escape(u)}</code>" for _, n, u in pms]
            btns = [[cbtn("➕ Add UPI Method", "rxa_addpay", style="success")]]
            for i, n, _ in pms:
                btns.append([cbtn(f"🗑 Delete {n[:20]}", f"rxa_delpay_{i}", style="danger")])
            btns.append([cbtn("◀️ Panel", "rxa_panel", style="primary")])
            return await render_rx(q, "💳 <b>Payment Methods</b>\n\n" + ("\n".join(lines) if lines else "<i>No UPI method added yet.</i>"), InlineKeyboardMarkup(btns))

        if data == "rxa_addpay":
            rx_states[(bot_id, uid)] = "add_pay"
            return await render_rx(q, "💳 Send Payment Method in format:\n<code>Method Name | yourname@upi</code>\nExample: <code>PhonePe / GPay | hamii@upi</code>", cancel_kb("rxa_pay"))

        if data.startswith("rxa_delpay_"):
            db_query("DELETE FROM rx_pay WHERE bot_id=? AND id=?", (bot_id, int(data[11:])))
            txt, kb = admin_view(); return await render_rx(q, f"🗑 Payment method removed!\n\n{txt}", kb)

        if data == "rxa_deps":
            rows = db_query("SELECT id, amount, utr FROM rx_deposits WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_rx(q, "✅ No pending deposits!", InlineKeyboardMarkup([[cbtn("◀️ Panel", "rxa_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{i} ₹{float(a):.0f} ({u[-4:]})", f"rxd_ok_{i}", style="success"), cbtn(f"❌ #{i}", f"rxd_no_{i}", style="danger")] for i, a, u in rows]
            btns.append([cbtn("◀️ Panel", "rxa_panel", style="primary")])
            return await render_rx(q, f"🧾 <b>Pending Deposits ({len(rows)})</b>", InlineKeyboardMarkup(btns))

        if data.startswith(("rxd_ok_", "rxd_no_")):
            act, did = data.split("_")[1], int(data.split("_")[2])
            d = db_query("SELECT user_id, amount, status FROM rx_deposits WHERE bot_id=? AND id=?", (bot_id, did), one=True)
            if not d or d[2] != "pending": return await q.answer("Already processed!", show_alert=True)
            duid, amt, _ = d[0], float(d[1]), d[2]
            if act == "ok":
                db_query("UPDATE rx_deposits SET status='approved' WHERE id=?", (did,))
                ensure_user(duid)
                db_query("UPDATE rx_users SET balance=balance+? WHERE bot_id=? AND user_id=?", (amt, bot_id, duid))
                nb = ensure_user(duid)
                try: await context.bot.send_message(duid, f"✅ <b>Deposit #{did} Approved!</b>\n💰 Added: ₹{amt:.2f}\n👛 New Balance: ₹{nb:.2f}", parse_mode="HTML")
                except TelegramError: pass
                return await q.message.reply_text(f"✅ Deposit #{did} (₹{amt:.0f}) Approved!")
            db_query("UPDATE rx_deposits SET status='rejected' WHERE id=?", (did,))
            try: await context.bot.send_message(duid, f"❌ <b>Deposit #{did} Rejected</b> — payment could not be verified.", parse_mode="HTML")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Deposit #{did} Rejected.")

        if data == "rxa_bal":
            rx_states[(bot_id, uid)] = "adj_bal"
            return await render_rx(q, "💰 <b>Add / Deduct User Balance</b>\n\nFormat: <code>USER_ID AMOUNT</code>\nExample: <code>123456789 100</code> (or <code>123456789 -50</code> to cut):", cancel_kb("rxa_panel"))

        if data == "rxa_sup":
            rx_states[(bot_id, uid)] = "set_sup"
            return await render_rx(q, "🆘 <b>Custom Support Button</b>\n\nFormat: <code>Emoji | Button Name | https://t.me/yourlink</code>\nOr send <code>off</code> to use in-bot support:", cancel_kb("rxa_panel"))

        if data == "rxa_set":
            kb = InlineKeyboardMarkup([
                [cbtn("🏷 Store Name", "rxs_name", style="primary"), cbtn("💳 Min Deposit ₹", "rxs_mind", style="primary")],
                [cbtn("🖼 Start Banner", "rxs_ban", style="primary"), cbtn("◀️ Panel", "rxa_panel", style="danger")],
            ])
            return await render_rx(q, "⚙️ <b>RedeemX Bot Settings</b>", kb)

        if data in ("rxs_name", "rxs_mind", "rxs_ban", "rxa_bc"):
            rx_states[(bot_id, uid)] = data
            pm = {
                "rxs_name": "🏷 Send new Store Name:",
                "rxs_mind": "💳 Send minimum deposit amount ₹ (e.g. <code>10</code>):",
                "rxs_ban": "🖼 Send Photo, GIF, or Video banner:",
                "rxa_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_rx(q, pm[data], cancel_kb("rxa_panel"))

    async def rx_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = rx_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                rx_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                txt = msg.caption if msg.photo else (msg.text or "")
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pb)
                return await msg.reply_text("✅ Message sent to Support!")

            if st == "dep_amt" and msg.text:
                try:
                    amt = float(msg.text.strip())
                    assert amt >= get_cfg()["mind"]
                except Exception:
                    return await msg.reply_text(f"❌ Enter valid amount ≥ ₹{get_cfg()['mind']:.0f}:", reply_markup=cancel_kb("rx_dep"))
                d = rx_drafts.get((bot_id, uid))
                if not d: return
                d["amount"] = amt
                rx_states.pop((bot_id, uid), None)
                qr = make_rx_qr(d["upi_id"], amt, d["pay_name"], master_uname)
                kb = InlineKeyboardMarkup([[cbtn("✅ I Paid (Submit UTR / SS)", "rx_paid", style="success")], [cbtn("❌ Cancel", "rx_home", style="danger")]])
                return await msg.reply_photo(qr, caption=f"💳 <b>SCAN & DEPOSIT ₹{amt:.0f}</b>\n🏦 <b>Method:</b> {html.escape(d['pay_name'])}\n\nPay karke <b>✅ I Paid</b> dabao.", parse_mode="HTML", reply_markup=kb)

            if st == "dep_utr":
                d = rx_drafts.pop((bot_id, uid), None); rx_states.pop((bot_id, uid), None)
                if not d: return await msg.reply_text("❌ Deposit session expired.")
                utr = re.sub(r"\D", "", msg.text or "") if msg.text else "SCREENSHOT"
                if msg.text and len(utr) != 12:
                    rx_drafts[(bot_id, uid)] = d; rx_states[(bot_id, uid)] = "dep_utr"
                    return await msg.reply_text("❌ Send valid <b>12-digit UTR</b> or <b>payment screenshot</b>.", parse_mode="HTML", reply_markup=cancel_kb("rx_home"))
                fname = update.effective_user.first_name or "User"
                db_query("INSERT INTO rx_deposits (bot_id, user_id, user_name, amount, pay_name, utr, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, fname, d["amount"], d["pay_name"], utr, int(time.time())))
                did = db_query("SELECT MAX(id) FROM rx_deposits WHERE bot_id=?", (bot_id,), one=True)[0]
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve Deposit", f"rxd_ok_{did}", style="success"), cbtn("❌ Reject", f"rxd_no_{did}", style="danger")]])
                cap = f"💳 <b>New Deposit #{did}</b>\n💰 Amount: <b>₹{d['amount']:.0f}</b> ({html.escape(d['pay_name'])})\n🧾 UTR: <code>{utr}</code>\n👤 {html.escape(fname)} (<code>{uid}</code>)"
                try:
                    if msg.photo: await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=akb)
                    else: await context.bot.send_message(owner_id, cap, parse_mode="HTML", reply_markup=akb)
                except TelegramError: pass
                return await msg.reply_text(f"⏳ <b>Deposit #{did} Submitted!</b>\nAdmin approve karte hi ₹{d['amount']:.0f} aapke wallet mein add ho jayenge.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "rx_home", style="primary")]]))

            if not is_admin(uid): return

            if st == "add_pname" and msg.text:
                rx_drafts[(bot_id, uid)]["name"] = msg.text.strip()[:40]
                rx_states[(bot_id, uid)] = "add_pdesc"
                return await msg.reply_text("📝 <b>Step 2/3:</b> Product ka <b>Description</b> bhejo (ya <code>skip</code> likho):", parse_mode="HTML", reply_markup=cancel_kb("rxa_panel"))
            if st == "add_pdesc" and msg.text:
                v = "" if msg.text.strip().lower() == "skip" else msg.text.strip()[:200]
                rx_drafts[(bot_id, uid)]["desc"] = v
                rx_states[(bot_id, uid)] = "add_pprice"
                return await msg.reply_text("💰 <b>Step 3/3:</b> Selling <b>Price ₹</b> bhejo (e.g. <code>95</code>):", parse_mode="HTML", reply_markup=cancel_kb("rxa_panel"))
            if st == "add_pprice" and msg.text:
                try:
                    pr = float(msg.text.strip()); assert pr > 0
                except Exception:
                    return await msg.reply_text("❌ Valid price bhejo (e.g. <code>95</code>).", parse_mode="HTML")
                d = rx_drafts.pop((bot_id, uid)); rx_states.pop((bot_id, uid), None)
                db_query("INSERT INTO rx_products (bot_id, cat, name, desc, price) VALUES (?, ?, ?, ?, ?)", (bot_id, d["cat"], d["name"], d["desc"], pr))
                pid = db_query("SELECT MAX(id) FROM rx_products WHERE bot_id=?", (bot_id,), one=True)[0]
                kb = InlineKeyboardMarkup([[cbtn("📥 Upload Codes Now", f"rxa_up_{pid}", style="success")], [cbtn("👑 Admin Panel", "rxa_panel", style="primary")]])
                return await msg.reply_text(f"✅ Product added: <b>{html.escape(d['name'])}</b> (₹{pr:.0f})\n\nAb iske redeem/gift codes upload karo:", parse_mode="HTML", reply_markup=kb)

            if st == "up_codes" and msg.text:
                pid = rx_drafts.pop((bot_id, uid))["up_pid"]; rx_states.pop((bot_id, uid), None)
                lines = [ln.strip() for ln in msg.text.splitlines() if ln.strip()]
                for code in lines:
                    db_query("INSERT INTO rx_codes (bot_id, prod_id, code) VALUES (?, ?, ?)", (bot_id, pid, code))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ <b>{len(lines)} codes</b> uploaded to stock!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if st == "add_pay" and msg.text:
                if "|" not in msg.text or "@" not in msg.text:
                    return await msg.reply_text("❌ Format use karo: <code>Method Name | name@upi</code>", parse_mode="HTML")
                nm, up = [x.strip() for x in msg.text.split("|", 1)]
                db_query("INSERT INTO rx_pay (bot_id, name, upi_id) VALUES (?, ?, ?)", (bot_id, nm[:28], up))
            elif st == "adj_bal" and msg.text:
                parts = msg.text.strip().split()
                if len(parts) != 2: return await msg.reply_text("❌ Use: <code>USER_ID AMOUNT</code>", parse_mode="HTML")
                tid, amt = int(parts[0]), float(parts[1])
                ensure_user(tid)
                db_query("UPDATE rx_users SET balance=MAX(0, balance+?) WHERE bot_id=? AND user_id=?", (amt, bot_id, tid))
                try: await context.bot.send_message(tid, f"💰 Admin updated your wallet by <b>₹{amt:+.2f}</b>.", parse_mode="HTML")
                except TelegramError: pass
            elif st == "set_sup" and msg.text:
                raw = msg.text.strip()
                if raw.lower() == "off":
                    db_query("UPDATE rx_cfg SET sup_emoji='🆘', sup_label='Support', sup_url='' WHERE bot_id=?", (bot_id,))
                elif raw.count("|") >= 2:
                    em, lb, ur = [x.strip() for x in raw.split("|", 2)]
                    db_query("UPDATE rx_cfg SET sup_emoji=?, sup_label=?, sup_url=? WHERE bot_id=?", (em[:6], lb[:22], ur, bot_id))
                else:
                    return await msg.reply_text("❌ Use: <code>Emoji | Name | https://link...</code>", parse_mode="HTML")
            elif st == "rxs_name" and msg.text:
                db_query("UPDATE rx_cfg SET shop_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "rxs_mind" and msg.text:
                db_query("UPDATE rx_cfg SET min_dep=? WHERE bot_id=?", (max(1.0, float(msg.text.strip())), bot_id))
            elif st == "rxs_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "rxa_bc":
                rx_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else:
                return
            rx_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", rx_start))
    app.add_handler(CommandHandler("admin", rx_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], rx_dev))
    app.add_handler(CallbackQueryHandler(rx_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), rx_msg))
