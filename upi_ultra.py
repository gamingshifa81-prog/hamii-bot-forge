import asyncio, html, io, random, re, sqlite3
from urllib.parse import quote
import qrcode
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

up_states, up_drafts = {}, {}

THEMES = [
    ((13, 17, 38), (138, 43, 226), (255, 215, 0)),
    ((10, 25, 47), (0, 212, 255), (100, 255, 218)),
    ((24, 10, 36), (255, 46, 151), (255, 200, 87)),
    ((10, 28, 22), (16, 185, 129), (250, 204, 21)),
    ((26, 15, 15), (239, 68, 68), (251, 191, 36)),
]

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="up_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def init_upi_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS upi_cfg (bot_id INTEGER PRIMARY KEY, upi_id TEXT DEFAULT '', store_name TEXT DEFAULT 'VIP Channels')")
        conn.execute("CREATE TABLE IF NOT EXISTS upi_channels (ch_id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, name TEXT, price INTEGER, link TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS upi_orders (order_id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER, user_name TEXT, ch_name TEXT, price INTEGER, ch_link TEXT, utr TEXT, status TEXT DEFAULT 'pending')")
        conn.commit()

def generate_designer_qr(upi_id: str, amount: int, title: str, master_uname: str):
    import qr_studio
    return qr_studio.generate_luxury_qr(upi_id, amount, str(title), str(master_uname), 'VIP CHANNEL PASS')


async def render_up(q, text, kb):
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

def attach_upi_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query = helpers["db_query"]
    is_master = helpers["is_master"]
    footer = helpers["footer"]
    forward_to_owners = helpers["forward_to_owners"]
    get_setting = helpers["get_setting"]
    master_uname = helpers["master_username"]
    send_start = helpers.get("send_start")
    render_start = helpers.get("render_start")

    def is_admin(uid): return uid == owner_id or is_master(uid)

    def get_cfg():
        row = db_query("SELECT upi_id, store_name FROM upi_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not row:
            db_query("INSERT OR IGNORE INTO upi_cfg (bot_id) VALUES (?)", (bot_id,))
            return "", "VIP Channels"
        return row[0] or "", row[1] or "VIP Channels"

    def get_banner():
        row = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (row[0] or "", row[1] or "") if row else ("", "")

    def build_home(user):
        uid, fname = user.id, html.escape(user.first_name or "User")
        _, sname = get_cfg()
        chs = db_query("SELECT ch_id, name, price FROM upi_channels WHERE bot_id=? ORDER BY ch_id ASC", (bot_id,), fetch=True)
        row = db_query("SELECT welcome_text FROM clones WHERE bot_id=?", (bot_id,), one=True)
        cw = row[0] if row and row[0] else ""
        body = cw if (cw and not cw.startswith("Welcome to @")) else "Select any VIP channel below to scan the Designer QR & unlock instant access!"
        txt = (
            f"╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n  💳 <b>{html.escape(sname.upper())}</b>\n╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Hello, {fname}!</b>\n▸ {body}\n\n🛡 <i>Verified Store via @{master_uname}</i>"
        )
        rows = [[cbtn(f"🔥 {n[:22]} — ₹{p}", callback_data=f"up_buy_{cid}", style="success")] for cid, n, p in chs]
        if not rows:
            rows.append([cbtn("📭 No Channels Added Yet", callback_data="noop", style="primary")])
        rows.append([cbtn("📦 My Orders", callback_data="up_myord", style="primary")])
        if is_admin(uid):
            rows.append([cbtn("👑 Store Admin Panel", callback_data="upa_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        upi, _ = get_cfg()
        ucnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        ccnt = db_query("SELECT COUNT(*) FROM upi_channels WHERE bot_id=?", (bot_id,), one=True)[0]
        pcnt = db_query("SELECT COUNT(*) FROM upi_orders WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        upi_st = f"✅ <code>{html.escape(upi)}</code>" if upi else "❌ Not Set"
        txt = f"👑 <b>UPI Paid Channel Admin</b>\n\n💳 <b>UPI ID:</b> {upi_st}\n📢 <b>Channels:</b> {ccnt} | 👥 <b>Users:</b> {ucnt}\n⏳ <b>Pending Orders:</b> {pcnt}"
        kb = InlineKeyboardMarkup([
            [cbtn("💳 Set UPI ID", callback_data="upa_upi", style="success"), cbtn("➕ Add Channel", callback_data="upa_addch", style="success")],
            [cbtn("📋 Manage Channels", callback_data="upa_listch", style="primary"), cbtn("🧾 Pending Orders", callback_data="upa_orders", style="primary")],
            [cbtn("📢 Broadcast", callback_data="upa_bcast", style="success"), cbtn("✏️ Welcome Text", callback_data="upa_wel", style="primary")],
            [cbtn("🖼 Start Banner", callback_data="upa_ban", style="primary"), cbtn("🔒 Force-Join", callback_data="fsub_panel", style="primary")],
            [cbtn("◀️ Home", callback_data="up_home", style="danger")]
        ])
        return txt, kb

    def price_kb():
        return InlineKeyboardMarkup([
            [cbtn("₹49", callback_data="upp_49", style="success"), cbtn("₹99", callback_data="upp_99", style="success"), cbtn("₹199", callback_data="upp_199", style="success")],
            [cbtn("₹299", callback_data="upp_299", style="primary"), cbtn("₹499", callback_data="upp_499", style="primary"), cbtn("₹999", callback_data="upp_999", style="primary")],
            [cbtn("✏️ Custom Price", callback_data="upp_custom", style="primary")],
            [cbtn("❌ Cancel", callback_data="upa_panel", style="danger")]
        ])

    async def up_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        up_states.pop((bot_id, uid), None); up_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user)
        bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def up_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def up_developer(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def up_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "noop": return
        if data == "up_home":
            up_states.pop((bot_id, uid), None); up_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user)
            bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_up(q, txt, kb))
        if data == "c_contact_dev":
            up_states[(bot_id, uid)] = "contact_dev"
            return await render_up(q, "💬 <b>Message Developer</b>\n\nSend text or photo below:", cancel_kb("up_home"))
        if data.startswith("up_buy_"):
            ch = db_query("SELECT name, price, link FROM upi_channels WHERE bot_id=? AND ch_id=?", (bot_id, int(data.split("_")[2])), one=True)
            upi, _ = get_cfg()
            if not ch or not upi:
                return await render_up(q, "⚠️ Channel or UPI not configured yet.", InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="up_home", style="danger")]]))
            cname, price, clink = ch
            qr_buf = generate_designer_qr(upi, price, cname, master_uname)
            up_drafts[(bot_id, uid)] = {"name": cname, "price": price, "link": clink}
            cap = f"💳 <b>SCAN & PAY TO UNLOCK</b>\n\n📢 <b>Channel:</b> {html.escape(cname)}\n💰 <b>Amount:</b> <b>₹{price}</b>\n\n1️⃣ Scan QR via GPay/PhonePe/Paytm.\n2️⃣ Tap <b>✅ I Have Paid</b> & enter 12-digit UTR.\n\n⚡ <i>Powered via @{master_uname}</i>"
            kb = InlineKeyboardMarkup([[cbtn("✅ I Have Paid (Enter UTR)", callback_data="up_utr", style="success")], [cbtn("❌ Cancel", callback_data="up_home", style="danger")]])
            await q.message.reply_photo(photo=qr_buf, caption=cap, parse_mode="HTML", reply_markup=kb)
            try: await q.message.delete()
            except TelegramError: pass
            return
        if data == "up_utr":
            if (bot_id, uid) not in up_drafts:
                return await render_up(q, "❌ Session expired.", InlineKeyboardMarkup([[cbtn("🏠 Home", callback_data="up_home", style="primary")]]))
            up_states[(bot_id, uid)] = "wait_utr"
            return await q.message.reply_text("🧾 <b>Send 12-Digit UTR Number</b> (e.g. <code>435219876543</code>):", parse_mode="HTML", reply_markup=cancel_kb("up_home"))
        if data == "up_myord":
            rows = db_query("SELECT order_id, ch_name, price, status FROM upi_orders WHERE bot_id=? AND user_id=? ORDER BY order_id DESC LIMIT 10", (bot_id, uid), fetch=True)
            lines = [f"• <b>#{o}</b> {html.escape(n)} (₹{p}) — <b>{s.upper()}</b>" for o, n, p, s in rows]
            return await render_up(q, "📦 <b>My Orders</b>\n\n" + ("\n".join(lines) if lines else "No orders yet."), InlineKeyboardMarkup([[cbtn("◀️ Home", callback_data="up_home", style="danger")]]))
        if not is_admin(uid): return
        if data in ("upa_panel", "ua_panel"):
            up_states.pop((bot_id, uid), None); up_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await render_up(q, txt, kb)
        if data == "upa_upi":
            up_states[(bot_id, uid)] = "set_upi"
            return await render_up(q, "💳 Send your UPI ID (e.g. <code>name@upi</code>):", cancel_kb("upa_panel"))
        if data == "upa_addch":
            up_states[(bot_id, uid)] = "add_ch_name"; up_drafts[(bot_id, uid)] = {}
            return await render_up(q, "📢 <b>Step 1/3:</b> Send Channel Name:", cancel_kb("upa_panel"))
        if data.startswith("upp_"):
            val, d = data[4:], up_drafts.get((bot_id, uid))
            if not d: return await render_up(q, "❌ Session expired.", admin_view()[1])
            if val == "custom":
                up_states[(bot_id, uid)] = "add_ch_price"
                return await render_up(q, "✏️ Send numeric price in ₹:", cancel_kb("upa_panel"))
            d["price"] = int(val); up_states[(bot_id, uid)] = "add_ch_link"
            return await render_up(q, f"🔗 <b>Step 3/3:</b> Send channel link (<code>https://t.me/...</code>):", cancel_kb("upa_panel"))
        if data == "upa_listch":
            rows = db_query("SELECT ch_id, name, price FROM upi_channels WHERE bot_id=? ORDER BY ch_id DESC", (bot_id,), fetch=True)
            btns = [[cbtn(f"🗑 {n[:20]} (₹{p})", callback_data=f"up_delch_{cid}", style="danger")] for cid, n, p in rows]
            btns.append([cbtn("◀️ Back", callback_data="upa_panel", style="primary")])
            return await render_up(q, f"📋 <b>Listed Channels ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith("up_delch_"):
            db_query("DELETE FROM upi_channels WHERE bot_id=? AND ch_id=?", (bot_id, int(data.split("_")[2])))
            txt, kb = admin_view()
            return await render_up(q, f"🗑 Removed.\n\n{txt}", kb)
        if data == "upa_orders":
            rows = db_query("SELECT order_id, user_name, ch_name, price, utr FROM upi_orders WHERE bot_id=? AND status='pending' ORDER BY order_id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_up(q, "✅ No pending orders!", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="upa_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{o} ₹{p} ({u[-4:]})", callback_data=f"upo_acc_{o}", style="success"), cbtn(f"❌ #{o}", callback_data=f"upo_rej_{o}", style="danger")] for o, _, _, p, u in rows]
            btns.append([cbtn("◀️ Back", callback_data="upa_panel", style="primary")])
            return await render_up(q, f"🧾 <b>Pending Orders ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith(("upo_acc_", "upo_rej_")):
            act, oid = data.split("_")[1], int(data.split("_")[2])
            row = db_query("SELECT user_id, ch_name, price, ch_link, status FROM upi_orders WHERE bot_id=? AND order_id=?", (bot_id, oid), one=True)
            if not row or row[4] != "pending": return await q.answer("Already processed!", show_alert=True)
            buid, cname, price, clink, _ = row
            if act == "acc":
                db_query("UPDATE upi_orders SET status='approved' WHERE order_id=?", (oid,))
                kb_u = InlineKeyboardMarkup([[cbtn("🚀 Join Channel", url=clink, style="success")]]) if clink.startswith("http") else None
                try: await context.bot.send_message(buid, f"✅ <b>Payment Approved! (#{oid})</b>\n📢 {html.escape(cname)} (₹{price})\n🔗 {html.escape(clink)}", parse_mode="HTML", reply_markup=kb_u)
                except TelegramError: pass
                return await q.message.reply_text(f"✅ Order #{oid} APPROVED!", parse_mode="HTML")
            db_query("UPDATE upi_orders SET status='rejected' WHERE order_id=?", (oid,))
            try: await context.bot.send_message(buid, f"❌ <b>Payment Rejected (#{oid})</b>\nUTR for {html.escape(cname)} could not be verified.", parse_mode="HTML")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Order #{oid} REJECTED.", parse_mode="HTML")
        if data == "upa_wel":
            up_states[(bot_id, uid)] = "o_wel"
            return await render_up(q, "✏️ Send new Start welcome text:", cancel_kb("upa_panel"))
        if data == "upa_ban":
            up_states[(bot_id, uid)] = "o_ban"
            return await render_up(q, "🖼 Send Photo, GIF, or Video for Start Banner:", cancel_kb("upa_panel"))
        if data == "upa_bcast":
            up_states[(bot_id, uid)] = "o_bcast"
            return await render_up(q, "📢 Send broadcast message:", cancel_kb("upa_panel"))

    async def up_setupi_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id):
            return
        if not context.args or "@" not in context.args[0]:
            return await update.message.reply_text("Use: <code>/setupi yourname@upi</code>", parse_mode="HTML")
        upi = context.args[0].strip()
        db_query("INSERT OR IGNORE INTO upi_cfg (bot_id) VALUES (?)", (bot_id,))
        db_query("UPDATE upi_cfg SET upi_id=? WHERE bot_id=?", (upi, bot_id))
        txt, kb = admin_view()
        await update.message.reply_text(f"✅ UPI saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

    async def up_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user:
            return
        uid = update.effective_user.id
        state = up_states.get((bot_id, uid))
        if not state:
            return
        try:
            if state == "contact_dev":
                up_states.pop((bot_id, uid), None)
                pbytes = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                txt = msg.caption if msg.photo else (msg.text or "")
                if not pbytes and not txt:
                    return await msg.reply_text("❌ Send text or photo.")
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pbytes)
                return await msg.reply_text("✅ Message sent to Developer!")

            if state == "wait_utr" and msg.text:
                utr = re.sub(r"\D", "", msg.text.strip())
                if len(utr) != 12:
                    return await msg.reply_text("❌ Enter valid <b>12-digit</b> UTR.", parse_mode="HTML", reply_markup=cancel_kb("up_home"))
                d = up_drafts.pop((bot_id, uid), None)
                up_states.pop((bot_id, uid), None)
                if not d:
                    return await msg.reply_text("❌ Order expired.")
                fname = update.effective_user.first_name or "Buyer"
                uname = f"@{update.effective_user.username}" if update.effective_user.username else "No Username"
                db_query("INSERT INTO upi_orders (bot_id, user_id, user_name, ch_name, price, ch_link, utr) VALUES (?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, fname, d["name"], d["price"], d["link"], utr))
                oid = db_query("SELECT MAX(order_id) FROM upi_orders WHERE bot_id=?", (bot_id,), one=True)[0]
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve & Send Link", callback_data=f"upo_acc_{oid}", style="success"), cbtn("❌ Reject", callback_data=f"upo_rej_{oid}", style="danger")]])
                try:
                    await context.bot.send_message(owner_id, f"💳 <b>New UPI Order #{oid}</b>\n📢 {html.escape(d['name'])} | ₹{d['price']}\n🧾 UTR: <code>{utr}</code>\n👤 {html.escape(fname)} ({uname})", parse_mode="HTML", reply_markup=akb)
                except TelegramError:
                    pass
                return await msg.reply_text(f"⏳ <b>UTR Submitted (#{oid})</b>\n🧾 <code>{utr}</code>\n\n🕒 <b>Please wait 5–10 minutes</b> for admin verification. Link will arrive here automatically!", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", callback_data="up_home", style="primary")]]))

            if not is_admin(uid):
                return

            if state == "set_upi" and msg.text:
                if "@" not in msg.text:
                    return await msg.reply_text("❌ Invalid UPI ID.", reply_markup=cancel_kb("upa_panel"))
                up_states.pop((bot_id, uid), None)
                db_query("INSERT OR IGNORE INTO upi_cfg (bot_id) VALUES (?)", (bot_id,))
                db_query("UPDATE upi_cfg SET upi_id=? WHERE bot_id=?", (msg.text.strip(), bot_id))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ UPI saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if state == "add_ch_name" and msg.text:
                up_drafts[(bot_id, uid)] = {"name": msg.text.strip()[:40]}
                up_states.pop((bot_id, uid), None)
                return await msg.reply_text(f"💰 <b>Step 2/3 — Select Price</b>\n📢 {html.escape(msg.text.strip())}", parse_mode="HTML", reply_markup=price_kb())

            if state == "add_ch_price" and msg.text:
                if not msg.text.strip().isdigit() or int(msg.text.strip()) < 1:
                    return await msg.reply_text("❌ Send valid number.", reply_markup=cancel_kb("upa_panel"))
                up_drafts[(bot_id, uid)]["price"] = int(msg.text.strip())
                up_states[(bot_id, uid)] = "add_ch_link"
                return await msg.reply_text("🔗 <b>Step 3/3:</b> Send channel link (<code>https://t.me/...</code>):", parse_mode="HTML", reply_markup=cancel_kb("upa_panel"))

            if state == "add_ch_link" and msg.text:
                link = msg.text.strip()
                if not link.startswith(("https://t.me/", "http://t.me/")):
                    return await msg.reply_text("❌ Link must start with <code>https://t.me/</code>", parse_mode="HTML", reply_markup=cancel_kb("upa_panel"))
                d = up_drafts.pop((bot_id, uid), None)
                up_states.pop((bot_id, uid), None)
                if d:
                    db_query("INSERT INTO upi_channels (bot_id, name, price, link) VALUES (?, ?, ?, ?)", (bot_id, d["name"], d["price"], link))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Channel Added!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if state == "o_wel" and msg.text:
                up_states.pop((bot_id, uid), None)
                db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (msg.text, bot_id))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Welcome updated!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if state == "o_ban":
                up_states.pop((bot_id, uid), None)
                if msg.animation:
                    db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video:
                    db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo:
                    db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Banner saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

            if state == "o_bcast":
                up_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0
                st = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try:
                        await context.bot.copy_message(tid, msg.chat_id, msg.message_id)
                        s += 1
                        await asyncio.sleep(0.05)
                    except Exception:
                        f += 1
                return await st.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", up_start))
    app.add_handler(CommandHandler(["developer", "about_developer"], up_developer))
    app.add_handler(CommandHandler("admin", up_admin_cmd))
    app.add_handler(CommandHandler("setupi", up_setupi_cmd))
    app.add_handler(CallbackQueryHandler(up_callback))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), up_messages))
