import asyncio, html, io, random, re, sqlite3, time
from urllib.parse import quote
import qrcode
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

sh_states, sh_drafts = {}, {}

THEMES = [
    ((13, 17, 38), (138, 43, 226), (255, 215, 0)),
    ((10, 25, 47), (0, 212, 255), (100, 255, 218)),
    ((24, 10, 36), (255, 46, 151), (255, 200, 87)),
    ((12, 26, 20), (16, 185, 129), (250, 204, 21)),
]

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="sh_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def make_shop_qr(upi_id: str, amount: float, title: str, master_uname: str):
    import qr_studio
    return qr_studio.generate_luxury_qr(upi_id, amount, title if 'title' in locals() else pay_name, master_uname, 'MINI SHOP PRO')


def init_shop_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS sh_cfg (
            bot_id INTEGER PRIMARY KEY,
            shop_name TEXT DEFAULT 'Mini Shop Pro',
            upi_id TEXT DEFAULT '',
            support_user TEXT DEFAULT '',
            protect_on INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sh_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            name TEXT,
            price REAL,
            desc TEXT DEFAULT '',
            src_chat INTEGER,
            src_msg INTEGER,
            sold_cnt INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sh_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            user_id INTEGER,
            user_name TEXT DEFAULT '',
            item_id INTEGER,
            item_name TEXT,
            amount REAL,
            utr TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            created_at INTEGER
        );
        """)
        conn.commit()

async def render_sh(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError: pass

def attach_shop_bot(app, bot_id: int, owner_id: int, helpers: dict):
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
        r = db_query("SELECT shop_name, upi_id, support_user, protect_on FROM sh_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO sh_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "Mini Shop Pro", "upi": "", "sup": "", "prot": 0}
        return {"name": r[0] or "Mini Shop Pro", "upi": r[1] or "", "sup": r[2] or "", "prot": int(r[3])}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        icnt = db_query("SELECT COUNT(*) FROM sh_items WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  🛍 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Welcome, {html.escape(user.first_name or 'User')}!</b>\n"
            f"▸ Pick any product, scan the instant Designer QR & get automated delivery after verification.\n\n"
            f"📦 <b>Products Available:</b> {icnt}\n"
            f"🛡 <i>Verified Shop via @{master_uname}</i>"
        )
        rows = [
            [cbtn("🛒  B R O W S E   S H O P  🛒", "sh_list", style="success")],
            [cbtn("📦 My Orders", "sh_myord", style="primary"), cbtn("📩 Support", url=f"https://t.me/{cfg['sup'].lstrip('@')}" if cfg["sup"] else None, callback_data=None if cfg["sup"] else "c_contact_dev", style="primary")],
        ]
        if is_admin(user.id):
            rows.append([cbtn("👑 Shop Admin Panel (UPI & Items)", "sha_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        icnt = db_query("SELECT COUNT(*) FROM sh_items WHERE bot_id=?", (bot_id,), one=True)[0]
        pend = db_query("SELECT COUNT(*) FROM sh_orders WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        rev = db_query("SELECT COALESCE(SUM(amount),0) FROM sh_orders WHERE bot_id=? AND status='approved'", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>Mini Shop Pro — Admin Panel</b>\n\n"
            f"💳 <b>UPI ID:</b> <code>{html.escape(cfg['upi'] or '⚠️ NOT SET — Add UPI!')}</code>\n"
            f"📦 <b>Products:</b> {icnt} | ⏳ <b>Pending:</b> {pend} | 💰 <b>Sales:</b> ₹{float(rev):.0f}\n"
            f"🔒 <b>Forward Lock:</b> {'ON' if cfg['prot'] else 'OFF'}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("💳 Set / Change UPI ID", "sha_upi", style="success"), cbtn("➕ Add Product", "sha_add", style="success")],
            [cbtn(f"🧾 Pending Orders ({pend})", "sha_pend", style="primary"), cbtn("📋 Manage Products", "sha_items", style="primary")],
            [cbtn("🏷 Shop Name", "sha_name", style="primary"), cbtn("🆘 Support @user", "sha_sup", style="primary")],
            [cbtn(f"🔒 Delivery Lock: {'ON' if cfg['prot'] else 'OFF'}", "sha_prot", style="primary"), cbtn("🖼 Start Banner", "sha_ban", style="primary")],
            [cbtn("📢 Broadcast", "sha_bc", style="success"), cbtn("🔒 Force-Join", "fsub_panel", style="primary")],
            [cbtn("◀️ Home", "sh_home", style="danger")]
        ])
        return txt, kb

    async def sh_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        sh_states.pop((bot_id, uid), None); sh_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def sh_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def sh_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def sh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()

        if data == "sh_home":
            sh_states.pop((bot_id, uid), None); sh_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_sh(q, txt, kb))

        if data == "c_contact_dev":
            sh_states[(bot_id, uid)] = "contact_dev"
            return await render_sh(q, "📩 <b>Message Shop Admin</b>\n\nSend text or photo below:", cancel_kb("sh_home"))

        if data == "sh_list":
            rows = db_query("SELECT id, name, price FROM sh_items WHERE bot_id=? ORDER BY id DESC LIMIT 20", (bot_id,), fetch=True)
            if not rows:
                return await render_sh(q, "📭 <b>Shop is empty right now.</b> Check back soon!", InlineKeyboardMarkup([[cbtn("◀️ Home", "sh_home", style="danger")]]))
            btns = [[cbtn(f"🛍 {n[:24]} — ₹{float(p):.0f}", f"shi_v_{i}", style="success")] for i, n, p in rows]
            btns.append([cbtn("◀️ Home", "sh_home", style="danger")])
            return await render_sh(q, "🛒 <b>Select a Product</b>", InlineKeyboardMarkup(btns))

        if data.startswith("shi_v_"):
            iid = int(data[6:])
            r = db_query("SELECT name, price, desc, sold_cnt FROM sh_items WHERE bot_id=? AND id=?", (bot_id, iid), one=True)
            if not r: return await render_sh(q, "❌ Product not found.", InlineKeyboardMarkup([[cbtn("◀️ Shop", "sh_list", style="danger")]]))
            n, p, ds, sc = r
            txt = f"🛍 <b>{html.escape(n)}</b>\n\n💰 <b>Price:</b> ₹{float(p):.0f} | 🔥 <b>Sold:</b> {sc}\n" + (f"\n📝 {html.escape(ds)}" if ds else "")
            kb = InlineKeyboardMarkup([[cbtn(f"💳 Buy Now — ₹{float(p):.0f} (QR)", f"shi_b_{iid}", style="success")], [cbtn("◀️ Back", "sh_list", style="danger")]])
            return await render_sh(q, txt, kb)

        if data.startswith("shi_b_"):
            cfg = get_cfg()
            if not cfg["upi"]:
                return await render_sh(q, "⚠️ Shop admin has not set UPI ID yet.", InlineKeyboardMarkup([[cbtn("◀️ Shop", "sh_list", style="danger")]]))
            iid = int(data[6:])
            r = db_query("SELECT name, price FROM sh_items WHERE bot_id=? AND id=?", (bot_id, iid), one=True)
            if not r: return
            n, p = r[0], float(r[1])
            sh_drafts[(bot_id, uid)] = {"item_id": iid, "name": n, "price": p}
            qr = make_shop_qr(cfg["upi"], p, n, master_uname)
            kb = InlineKeyboardMarkup([[cbtn("✅ I Paid (Submit UTR / SS)", "sh_paid", style="success")], [cbtn("❌ Cancel", "sh_home", style="danger")]])
            await q.message.reply_photo(qr, caption=f"💳 <b>SCAN & PAY ₹{p:.0f}</b>\n🛍 <b>Item:</b> {html.escape(n)}\n\nPayment complete karke <b>✅ I Paid</b> dabao.", parse_mode="HTML", reply_markup=kb)
            try: await q.message.delete()
            except TelegramError: pass
            return

        if data == "sh_paid":
            if (bot_id, uid) not in sh_drafts:
                return await render_sh(q, "❌ Payment session expired.", InlineKeyboardMarkup([[cbtn("🏠 Home", "sh_home", style="primary")]]))
            sh_states[(bot_id, uid)] = "wait_utr"
            return await q.message.reply_text("🧾 Send your <b>12-digit UTR number</b> OR <b>payment screenshot</b>:", parse_mode="HTML", reply_markup=cancel_kb("sh_home"))

        if data == "sh_myord":
            rows = db_query("SELECT id, item_name, amount, status FROM sh_orders WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 10", (bot_id, uid), fetch=True)
            if not rows: return await render_sh(q, "📦 No orders yet.", InlineKeyboardMarkup([[cbtn("🛒 Browse Shop", "sh_list", style="success")], [cbtn("◀️ Home", "sh_home", style="danger")]]))
            lines = [f"• <b>#{o}</b> {html.escape(n[:20])} — ₹{float(a):.0f} ({st.upper()})" for o, n, a, st in rows]
            return await render_sh(q, "📦 <b>Your Orders</b>\n\n" + "\n".join(lines), InlineKeyboardMarkup([[cbtn("◀️ Home", "sh_home", style="danger")]]))

        if not is_admin(uid): return
        if data in ("sha_panel", "ua_panel"):
            sh_states.pop((bot_id, uid), None); sh_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_sh(q, txt, kb)
        if data in ("sha_upi", "sha_name", "sha_sup", "sha_ban", "sha_bc"):
            sh_states[(bot_id, uid)] = data
            pm = {
                "sha_upi": "💳 Send your <b>UPI ID</b> (e.g. <code>yourname@upi</code>) — QR isi UPI pe generate hoga:",
                "sha_name": "🏷 Send new Shop Name:",
                "sha_sup": "🆘 Send Support @username (or <code>off</code>):",
                "sha_ban": "🖼 Send Photo, GIF, or Video banner:",
                "sha_bc": "📢 Send broadcast message (text/photo/video):",
            }
            return await render_sh(q, pm[data], cancel_kb("sha_panel"))
        if data == "sha_prot":
            db_query("UPDATE sh_cfg SET protect_on=1-protect_on WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_sh(q, txt, kb)
        if data == "sha_add":
            sh_drafts[(bot_id, uid)] = {}
            sh_states[(bot_id, uid)] = "add_name"
            return await render_sh(q, "➕ <b>Add Product (Step 1/3)</b>\n\nProduct ka <b>Name</b> bhejo (e.g. <code>VIP Pack</code>):", cancel_kb("sha_panel"))
        if data == "sha_items":
            rows = db_query("SELECT id, name, price FROM sh_items WHERE bot_id=? ORDER BY id DESC LIMIT 20", (bot_id,), fetch=True)
            if not rows: return await render_sh(q, "📭 No products added.", InlineKeyboardMarkup([[cbtn("➕ Add Product", "sha_add", style="success")], [cbtn("◀️ Back", "sha_panel", style="danger")]]))
            btns = [[cbtn(f"🗑 {n[:20]} (₹{float(p):.0f})", f"sha_del_{i}", style="danger")] for i, n, p in rows]
            btns.append([cbtn("◀️ Back", "sha_panel", style="primary")])
            return await render_sh(q, "📋 <b>Manage Products</b>\nTap any product to delete:", InlineKeyboardMarkup(btns))
        if data.startswith("sha_del_"):
            db_query("DELETE FROM sh_items WHERE bot_id=? AND id=?", (bot_id, int(data[8:])))
            txt, kb = admin_view(); return await render_sh(q, f"🗑 Deleted!\n\n{txt}", kb)
        if data == "sha_pend":
            rows = db_query("SELECT id, item_name, amount, utr FROM sh_orders WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_sh(q, "✅ No pending orders!", InlineKeyboardMarkup([[cbtn("◀️ Back", "sha_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{o} ₹{float(a):.0f} ({u[-4:]})", f"sho_ok_{o}", style="success"), cbtn(f"❌ #{o}", f"sho_no_{o}", style="danger")] for o, _, a, u in rows]
            btns.append([cbtn("◀️ Back", "sha_panel", style="primary")])
            return await render_sh(q, f"🧾 <b>Pending Shop Orders ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith(("sho_ok_", "sho_no_")):
            act, oid = data.split("_")[1], int(data.split("_")[2])
            o = db_query("SELECT user_id, item_id, item_name, amount, status FROM sh_orders WHERE bot_id=? AND id=?", (bot_id, oid), one=True)
            if not o or o[4] != "pending": return await q.answer("Already processed!", show_alert=True)
            ouid, iid, iname, amt, _ = o
            if act == "ok":
                db_query("UPDATE sh_orders SET status='approved' WHERE id=?", (oid,))
                db_query("UPDATE sh_items SET sold_cnt=sold_cnt+1 WHERE id=?", (iid,))
                it = db_query("SELECT src_chat, src_msg FROM sh_items WHERE id=?", (iid,), one=True)
                cfg = get_cfg()
                try:
                    await context.bot.send_message(ouid, f"✅ <b>Order #{oid} Approved!</b>\n🛍 <b>{html.escape(iname)}</b> (₹{float(amt):.0f})\n👇 Your item is delivered below:", parse_mode="HTML")
                    if it:
                        await context.bot.copy_message(chat_id=ouid, from_chat_id=it[0], message_id=it[1], protect_content=bool(cfg["prot"]))
                except TelegramError:
                    pass
                return await q.message.reply_text(f"✅ Order #{oid} Approved & Delivered!")
            db_query("UPDATE sh_orders SET status='rejected' WHERE id=?", (oid,))
            try: await context.bot.send_message(ouid, f"❌ <b>Order #{oid} Rejected</b> — payment could not be verified.", parse_mode="HTML")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Order #{oid} Rejected.")

    async def sh_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = sh_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                sh_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                txt = msg.caption if msg.photo else (msg.text or "")
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pb)
                return await msg.reply_text("✅ Message sent to Shop Admin!")

            if st == "wait_utr":
                d = sh_drafts.pop((bot_id, uid), None); sh_states.pop((bot_id, uid), None)
                if not d: return await msg.reply_text("❌ Session expired.")
                utr = re.sub(r"\D", "", msg.text or "") if msg.text else "SCREENSHOT"
                if msg.text and len(utr) != 12:
                    sh_drafts[(bot_id, uid)] = d; sh_states[(bot_id, uid)] = "wait_utr"
                    return await msg.reply_text("❌ Send a valid <b>12-digit UTR</b> or <b>payment screenshot</b>.", parse_mode="HTML", reply_markup=cancel_kb("sh_home"))
                fname = update.effective_user.first_name or "User"
                db_query("INSERT INTO sh_orders (bot_id, user_id, user_name, item_id, item_name, amount, utr, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, fname, d["item_id"], d["name"], d["price"], utr, int(time.time())))
                oid = db_query("SELECT MAX(id) FROM sh_orders WHERE bot_id=?", (bot_id,), one=True)[0]
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve & Deliver", f"sho_ok_{oid}", style="success"), cbtn("❌ Reject", f"sho_no_{oid}", style="danger")]])
                cap = f"🛍 <b>New Shop Order #{oid}</b>\n📦 {html.escape(d['name'])} | 💰 ₹{d['price']:.0f}\n🧾 UTR: <code>{utr}</code>\n👤 {html.escape(fname)} (<code>{uid}</code>)"
                try:
                    if msg.photo: await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=akb)
                    else: await context.bot.send_message(owner_id, cap, parse_mode="HTML", reply_markup=akb)
                except TelegramError: pass
                return await msg.reply_text(f"⏳ <b>Order #{oid} Submitted!</b>\nPlease wait 5–10 minutes for admin approval & instant delivery.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "sh_home", style="primary")]]))

            if not is_admin(uid): return

            if st == "add_name" and msg.text:
                sh_drafts[(bot_id, uid)] = {"name": msg.text.strip()[:40]}
                sh_states[(bot_id, uid)] = "add_price"
                return await msg.reply_text("💰 <b>Step 2/3:</b> Product ka <b>Price ₹</b> bhejo (e.g. <code>49</code>):", parse_mode="HTML", reply_markup=cancel_kb("sha_panel"))
            if st == "add_price" and msg.text:
                try:
                    pr = float(msg.text.strip()); assert pr > 0
                except Exception:
                    return await msg.reply_text("❌ Valid price number bhejo (e.g. <code>49</code>).", parse_mode="HTML")
                sh_drafts[(bot_id, uid)]["price"] = pr
                sh_states[(bot_id, uid)] = "add_content"
                return await msg.reply_text("📦 <b>Step 3/3:</b> Delivery content bhejo (koi bhi <b>link, text, file, APK, PDF, photo ya video</b> — jo payment approve hote hi buyer ko milega):", parse_mode="HTML", reply_markup=cancel_kb("sha_panel"))
            if st == "add_content":
                d = sh_drafts.pop((bot_id, uid), None); sh_states.pop((bot_id, uid), None)
                if not d: return
                desc = (msg.caption or "")[:120]
                db_query("INSERT INTO sh_items (bot_id, name, price, desc, src_chat, src_msg) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, d["name"], d["price"], desc, msg.chat_id, msg.message_id))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Product added: <b>{html.escape(d['name'])}</b> (₹{d['price']:.0f})\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if st == "sha_upi" and msg.text:
                if "@" not in msg.text: return await msg.reply_text("❌ Valid UPI ID bhejo (e.g. <code>name@upi</code>).", parse_mode="HTML")
                db_query("UPDATE sh_cfg SET upi_id=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "sha_name" and msg.text:
                db_query("UPDATE sh_cfg SET shop_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "sha_sup" and msg.text:
                v = "" if msg.text.strip().lower() == "off" else msg.text.strip()
                db_query("UPDATE sh_cfg SET support_user=? WHERE bot_id=?", (v, bot_id))
            elif st == "sha_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "sha_bc":
                sh_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else:
                return
            sh_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", sh_start))
    app.add_handler(CommandHandler("admin", sh_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], sh_dev))
    app.add_handler(CallbackQueryHandler(sh_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), sh_msg))
