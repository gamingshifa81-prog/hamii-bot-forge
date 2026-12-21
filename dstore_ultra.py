import asyncio, datetime, html, sqlite3
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
DEFAULT_UPI = "Mahemoodali@fam"
ds_states, ds_drafts = {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def main_rkb(is_adm: bool):
    rows = [[KeyboardButton("🛍 Shop Now"), KeyboardButton("📦 My Orders")], [KeyboardButton("👤 Profile"), KeyboardButton("💳 Add Balance")], [KeyboardButton("🎁 Referral"), KeyboardButton("🆘 Support")]]
    if is_adm: rows.append([KeyboardButton("👑 Admin Panel")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)

def back_rkb():
    return ReplyKeyboardMarkup([[KeyboardButton("◀️ Back")]], resize_keyboard=True)

def admin_rkb():
    return ReplyKeyboardMarkup([
        [KeyboardButton("➕ Add Item"), KeyboardButton("🗑 Remove Item")],
        [KeyboardButton("💳 Set UPI ID"), KeyboardButton("🖼 Set Start Image")],
        [KeyboardButton("📊 Bot Status"), KeyboardButton("👥 All Users")],
        [KeyboardButton("🟢 Open Store"), KeyboardButton("🔴 Close Store")],
        [KeyboardButton("📢 Broadcast"), KeyboardButton("🆘 Set Support")],
        [KeyboardButton("🏷 Store Name"), KeyboardButton("◀️ Back")],
    ], resize_keyboard=True)

def init_dstore_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS ds_cfg (
            bot_id INTEGER PRIMARY KEY, store_name TEXT DEFAULT 'HAMII DIGITAL STORE',
            upi_id TEXT DEFAULT '{DEFAULT_UPI}', support_user TEXT DEFAULT 'hamiitech',
            store_status TEXT DEFAULT 'open', start_img TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS ds_users (
            bot_id INTEGER, user_id INTEGER, full_name TEXT DEFAULT '', username TEXT DEFAULT '',
            balance REAL DEFAULT 0, commission REAL DEFAULT 0, referred_by INTEGER DEFAULT 0,
            joined_date TEXT DEFAULT '', PRIMARY KEY (bot_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS ds_items (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, name TEXT, description TEXT, extra_url TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS ds_subs (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, item_id INTEGER, option_name TEXT, price REAL, content TEXT DEFAULT '', content_type TEXT DEFAULT 'text', file_id TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS ds_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER, item_name TEXT, price REAL, date TEXT);
        """)
        conn.commit()

def attach_dstore_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, get_setting, master_uname = helpers["footer"], helpers["get_setting"], helpers["master_username"]

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT store_name, upi_id, support_user, store_status, start_img FROM ds_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO ds_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "HAMII DIGITAL STORE", "upi": DEFAULT_UPI, "sup": "hamiitech", "st": "open", "img": ""}
        return {"name": r[0] or "HAMII DIGITAL STORE", "upi": r[1] or DEFAULT_UPI, "sup": r[2] or "hamiitech", "st": r[3] or "open", "img": r[4] or ""}

    def ensure_u(u, ref_by=0):
        if not db_query("SELECT 1 FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, u.id), one=True):
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            db_query("INSERT OR IGNORE INTO ds_users (bot_id, user_id, full_name, username, referred_by, joined_date) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, u.id, (u.full_name or "User")[:40], u.username or "N/A", ref_by, now))
            return True
        return False

    async def check_open(update: Update) -> bool:
        if get_cfg()["st"] == "closed" and not is_admin(update.effective_user.id):
            if update.message: await update.message.reply_html("🔒 <b>Store is closed by Admin!</b>")
            elif update.callback_query: await update.callback_query.answer("Store is closed!", show_alert=True)
            return False
        return True

    async def send_home(msg, user):
        cfg = get_cfg()
        cap = (
            f"🥰 <b>Welcome to {html.escape(cfg['name'])}, {html.escape(user.first_name or 'User')}!</b>\n\n"
            f"├ <b>ID:</b> <code>{user.id}</code> | <b>User:</b> @{html.escape(user.username or 'N/A')}\n"
            "• 💵 Automated UPI Checkout · ⚡ Instant Key &amp; File Delivery · 🎁 2% Referral\n\n"
            "👉 <i>Tap <b>🛍 Shop Now</b> below!</i>\n👑 <i>Coded by HAMII FORGE • @hamiitech</i>"
        )
        rkb = main_rkb(is_admin(user.id))
        if cfg["img"]:
            try: return await msg.reply_photo(cfg["img"], caption=cap, parse_mode="HTML", reply_markup=rkb)
            except TelegramError: pass
        await msg.reply_html(cap, reply_markup=rkb)

    async def ds_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not await check_open(update): return
        u = update.effective_user; ds_states.pop((bot_id, u.id), None); ds_drafts.pop((bot_id, u.id), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, u.id))
        ref_by = 0
        if context.args:
            raw = context.args[0].replace("ref_", "")
            if raw.isdigit() and int(raw) != u.id: ref_by = int(raw)
        if ensure_u(u, ref_by):
            try: await context.bot.send_message(owner_id, f"✅ <b>New User:</b> {html.escape(u.full_name or 'User')} (<code>{u.id}</code>)", parse_mode="HTML")
            except TelegramError: pass
        await send_home(update.message, u)

    async def ds_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        ds_states.pop((bot_id, update.effective_user.id), None); cfg = get_cfg()
        await update.message.reply_html(f"👑 <b>{html.escape(cfg['name'])} — Admin</b>\n💳 UPI: <code>{html.escape(cfg['upi'])}</code> | Status: <b>{cfg['st'].upper()}</b>", reply_markup=admin_rkb())

    async def ds_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_html(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Coded By:</b> HAMII FORGE (@hamiitech)\n🤖 <b>Cloner:</b> @{master_uname}\n👑 <b>Dev:</b> @{md}", reply_markup=footer(colored=True, in_bot_dev=True))

    async def ds_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data; await q.answer()
        if data.startswith("dsv_"):
            if not await check_open(update): return
            iid = int(data[4:]); it = db_query("SELECT name, description, extra_url FROM ds_items WHERE bot_id=? AND id=?", (bot_id, iid), one=True)
            if not it: return
            subs = db_query("SELECT id, option_name, price FROM ds_subs WHERE bot_id=? AND item_id=?", (bot_id, iid), fetch=True)
            btns = [[cbtn(f"⚡ {n[:22]} — ₹{float(p):.0f}", f"dsb_{sid}", style="success")] for sid, n, p in subs]
            if it[2]: btns.append([cbtn("🔗 Extra Link", url=it[2], style="primary")])
            return await q.message.reply_html(f"📦 <b>{html.escape(it[0])}</b>\n\n{it[1]}\n\n👇 <i>Select option:</i>", reply_markup=InlineKeyboardMarkup(btns))
        if data.startswith("dsb_"):
            if not await check_open(update): return
            sid = int(data[4:]); sub = db_query("SELECT option_name, price, content, content_type, file_id FROM ds_subs WHERE bot_id=? AND id=?", (bot_id, sid), one=True)
            if not sub: return await q.message.reply_text("❌ Option unavailable!")
            onm, pr, cnt, ctype, fid = sub[0], float(sub[1]), sub[2], sub[3], sub[4]; ensure_u(q.from_user)
            bal = float((db_query("SELECT balance FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0,))[0])
            if bal < pr: return await q.message.reply_html(f"❌ <b>Low Balance!</b> Price: ₹{pr:.0f} | Yours: ₹{bal:.2f}")
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            db_query("UPDATE ds_users SET balance=balance-? WHERE bot_id=? AND user_id=?", (pr, bot_id, uid))
            db_query("INSERT INTO ds_orders (bot_id, user_id, item_name, price, date) VALUES (?, ?, ?, ?, ?)", (bot_id, uid, onm, pr, now))
            ref = (db_query("SELECT referred_by FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0,))[0]
            if ref:
                cm = round(pr * 0.02, 2); db_query("UPDATE ds_users SET commission=commission+? WHERE bot_id=? AND user_id=?", (cm, bot_id, ref))
                try: await context.bot.send_message(ref, f"🎉 <b>2% Commission!</b> +₹{cm:.2f}", parse_mode="HTML")
                except TelegramError: pass
            hdr = f"✅ <b>Purchase Successful!</b>\n📦 {html.escape(onm)} | 💰 ₹{pr:.0f}\n\n"
            if ctype == "photo" and fid: await q.message.reply_photo(fid, caption=hdr + html.escape(cnt), parse_mode="HTML")
            elif ctype == "video" and fid: await q.message.reply_video(fid, caption=hdr + html.escape(cnt), parse_mode="HTML")
            elif ctype == "document" and fid: await q.message.reply_document(fid, caption=hdr + html.escape(cnt), parse_mode="HTML")
            elif ctype == "audio" and fid: await q.message.reply_audio(fid, caption=hdr + html.escape(cnt), parse_mode="HTML")
            else: await q.message.reply_html(hdr + f"<code>{html.escape(cnt)}</code>")
            try: await context.bot.send_message(owner_id, f"🛒 <b>Order:</b> {html.escape(onm)} (₹{pr:.0f}) by <code>{uid}</code>", parse_mode="HTML")
            except TelegramError: pass
            return
        if not is_admin(uid): return
        if data.startswith("dsdel_"):
            iid = int(data[6:]); db_query("DELETE FROM ds_items WHERE bot_id=? AND id=?", (bot_id, iid)); db_query("DELETE FROM ds_subs WHERE bot_id=? AND item_id=?", (bot_id, iid))
            return await q.message.edit_text("✅ Item deleted!")
        if data.startswith("dspno_"):
            tuid = int(data[6:])
            try: await context.bot.send_message(tuid, "❌ Deposit declined.")
            except TelegramError: pass
            try: await q.edit_message_caption((q.message.caption or "") + "\n\n❌ <b>DECLINED</b>", parse_mode="HTML")
            except TelegramError: pass
            return
        if data.startswith("dspok_"):
            tuid = int(data[6:]); ds_states[(bot_id, uid)] = f"dep_amt_{tuid}"
            return await q.message.reply_html(f"💰 Send exact ₹ amount to credit for <code>{tuid}</code>:")

    async def ds_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        u = update.effective_user; uid = u.id; txt = (msg.text or "").strip(); cfg = get_cfg(); ensure_u(u)
        if txt in ("◀️ Back", "Back"):
            ds_states.pop((bot_id, uid), None); ds_drafts.pop((bot_id, uid), None); return await send_home(msg, u)
        st = ds_states.get((bot_id, uid))
        if st:
            try:
                if st == "wait_ss":
                    if not msg.photo: return await msg.reply_text("❌ Send payment screenshot photo!")
                    ds_states.pop((bot_id, uid), None)
                    kb = InlineKeyboardMarkup([[cbtn("✅ Confirm", f"dspok_{uid}", style="success"), cbtn("❌ Decline", f"dspno_{uid}", style="danger")]])
                    await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=f"💳 <b>Deposit</b>\n👤 {html.escape(u.full_name or 'User')} (<code>{uid}</code>)", parse_mode="HTML", reply_markup=kb)
                    return await msg.reply_html("✅ Screenshot sent to Admin!", reply_markup=main_rkb(is_admin(uid)))
                if not is_admin(uid): return
                if st.startswith("dep_amt_") and txt:
                    tuid = int(st[8:]); amt = float(txt); assert amt > 0; ds_states.pop((bot_id, uid), None)
                    db_query("UPDATE ds_users SET balance=balance+? WHERE bot_id=? AND user_id=?", (amt, bot_id, tuid))
                    await msg.reply_html(f"✅ Credited ₹{amt:.2f} to <code>{tuid}</code>!", reply_markup=admin_rkb())
                    try: await context.bot.send_message(tuid, f"🎉 <b>+₹{amt:.2f} Credited!</b>", parse_mode="HTML")
                    except TelegramError: pass
                    return
                if st == "add_name" and txt: ds_drafts[(bot_id, uid)] = {"name": txt[:36], "subs": []}; ds_states[(bot_id, uid)] = "add_desc"; return await msg.reply_html("📝 Send Item Description:")
                if st == "add_desc" and txt: ds_drafts[(bot_id, uid)]["desc"] = msg.text_html; ds_states[(bot_id, uid)] = "add_url"; return await msg.reply_text("🔗 Extra Button URL (or none):")
                if st == "add_url" and txt: ds_drafts[(bot_id, uid)]["url"] = "" if txt.lower() == "none" else txt; ds_states[(bot_id, uid)] = "sub_name"; return await msg.reply_text("⚡ Option 1 Name (e.g. 7 Days):")
                if st == "sub_name" and txt: ds_drafts[(bot_id, uid)]["cur_n"] = txt[:36]; ds_states[(bot_id, uid)] = "sub_price"; return await msg.reply_text("💰 Price ₹ (e.g. 99):")
                if st == "sub_price" and txt: ds_drafts[(bot_id, uid)]["cur_p"] = float(txt); ds_states[(bot_id, uid)] = "sub_cont"; return await msg.reply_text("📦 Send Delivery Content (Text/Photo/Video/File/Audio):")
                if st == "sub_cont":
                    ct, fid, cnt = "text", "", txt
                    if msg.photo: ct, fid, cnt = "photo", msg.photo[-1].file_id, msg.caption or "Delivered"
                    elif msg.video: ct, fid, cnt = "video", msg.video.file_id, msg.caption or "Delivered"
                    elif msg.document: ct, fid, cnt = "document", msg.document.file_id, msg.caption or "Delivered"
                    elif msg.audio: ct, fid, cnt = "audio", msg.audio.file_id, msg.caption or "Delivered"
                    d = ds_drafts[(bot_id, uid)]; d["subs"].append((d["cur_n"], d["cur_p"], cnt, ct, fid)); ds_states[(bot_id, uid)] = "sub_choice"
                    return await msg.reply_html("✅ Option added! Add another or save?", reply_markup=ReplyKeyboardMarkup([[KeyboardButton("➕ Add Another Option")], [KeyboardButton("✅ Save & Finish Item")]], resize_keyboard=True))
                if st == "sub_choice":
                    if "Add Another" in txt: ds_states[(bot_id, uid)] = "sub_name"; return await msg.reply_text("⚡ Next Option Name:")
                    d = ds_drafts.pop((bot_id, uid)); ds_states.pop((bot_id, uid), None)
                    db_query("INSERT INTO ds_items (bot_id, name, description, extra_url) VALUES (?, ?, ?, ?)", (bot_id, d["name"], d["desc"], d["url"]))
                    iid = db_query("SELECT MAX(id) FROM ds_items WHERE bot_id=?", (bot_id,), one=True)[0]
                    for on, op, oc, oct, ofid in d["subs"]: db_query("INSERT INTO ds_subs (bot_id, item_id, option_name, price, content, content_type, file_id) VALUES (?, ?, ?, ?, ?, ?, ?)", (bot_id, iid, on, op, oc, oct, ofid))
                    return await msg.reply_html(f"🎉 Saved <b>{html.escape(d['name'])}</b> ({len(d['subs'])} options)!", reply_markup=admin_rkb())
                if st == "set_upi" and txt and "@" in txt: db_query("UPDATE ds_cfg SET upi_id=? WHERE bot_id=?", (txt, bot_id))
                elif st == "set_img": db_query("UPDATE ds_cfg SET start_img=? WHERE bot_id=?", (msg.photo[-1].file_id if msg.photo else ("" if txt.lower() == "off" else txt), bot_id))
                elif st == "set_sup" and txt: db_query("UPDATE ds_cfg SET support_user=? WHERE bot_id=?", ("" if txt.lower() == "off" else txt, bot_id))
                elif st == "set_name" and txt: db_query("UPDATE ds_cfg SET store_name=? WHERE bot_id=?", (txt[:32], bot_id))
                elif st == "bc":
                    ds_states.pop((bot_id, uid), None); users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                    s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                    for (tid,) in users:
                        try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                        except TelegramError: f += 1
                    return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
                else: return
                ds_states.pop((bot_id, uid), None); return await msg.reply_html("✅ Saved!", reply_markup=admin_rkb())
            except Exception as e:
                return await msg.reply_text(f"❌ Error: {e}")

        if not await check_open(update): return
        if txt == "🛍 Shop Now":
            items = db_query("SELECT id, name FROM ds_items WHERE bot_id=?", (bot_id,), fetch=True)
            if not items: return await msg.reply_html("❌ No items yet!", reply_markup=main_rkb(is_admin(uid)))
            return await msg.reply_html("🎁 <b>Choose a Category</b>", reply_markup=InlineKeyboardMarkup([[cbtn(f"🛍 {n[:26]}", f"dsv_{i}", style="primary")] for i, n in items]))
        if txt == "👤 Profile":
            ud = db_query("SELECT balance, commission, joined_date FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0, 0, "")
            od = db_query("SELECT COUNT(*), COALESCE(SUM(price),0) FROM ds_orders WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
            rc = db_query("SELECT COUNT(*) FROM ds_users WHERE bot_id=? AND referred_by=?", (bot_id, uid), one=True)[0]
            return await msg.reply_html(f"👑 <b>PROFILE</b>\n🆔 <code>{uid}</code> | 💸 Bal: ₹{float(ud[0]):.2f} | 🎁 Comm: ₹{float(ud[1]):.2f}\n📦 Orders: {od[0]} | 💰 Spent: ₹{float(od[1]):.2f} | 👥 Refs: {rc}", reply_markup=back_rkb())
        if txt == "📦 My Orders":
            ords = db_query("SELECT item_name, price, date FROM ds_orders WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 15", (bot_id, uid), fetch=True)
            if not ords: return await msg.reply_html("❌ No orders yet!", reply_markup=back_rkb())
            return await msg.reply_html("🛍 <b>Your Orders:</b>\n\n" + "\n".join(f"• <b>{html.escape(n)}</b> — ₹{float(p):.0f} ({dt})" for n, p, dt in ords), reply_markup=back_rkb())
        if txt == "🎁 Referral":
            ud = db_query("SELECT balance, commission FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0, 0)
            rc = db_query("SELECT COUNT(*) FROM ds_users WHERE bot_id=? AND referred_by=?", (bot_id, uid), one=True)[0]
            link = f"https://t.me/{context.bot.username}?start=ref_{uid}"
            return await msg.reply_html(f"🎁 <b>2% REFERRAL</b>\n👥 Refs: {rc} | 💸 Comm: ₹{float(ud[1]):.2f}\n\n<code>{link}</code>", reply_markup=ReplyKeyboardMarkup([[KeyboardButton("💱 Convert to Balance")], [KeyboardButton("◀️ Back")]], resize_keyboard=True))
        if txt == "💱 Convert to Balance":
            cm = float((db_query("SELECT commission FROM ds_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True) or (0,))[0])
            if cm <= 0: return await msg.reply_text("❌ 0 Commission!")
            db_query("UPDATE ds_users SET balance=balance+?, commission=0 WHERE bot_id=? AND user_id=?", (cm, bot_id, uid))
            return await msg.reply_html(f"✅ Converted ₹{cm:.2f} to Main Balance!", reply_markup=main_rkb(is_admin(uid)))
        if txt == "🆘 Support":
            sup = f"@{cfg['sup'].lstrip('@')}" if cfg["sup"] else "@hamiitech"
            return await msg.reply_html(f"⭐ <b>Support:</b> {html.escape(sup)}", reply_markup=back_rkb())
        if txt == "💳 Add Balance":
            import qr_studio
            qr = await asyncio.to_thread(qr_studio.generate_luxury_qr, cfg["upi"], 0, cfg["name"], master_uname, "DIGITAL STORE DEPOSIT")
            ds_states[(bot_id, uid)] = "wait_ss"
            return await msg.reply_photo(qr, caption=f"💳 <b>Add Balance</b>\n<b>UPI:</b> <code>{html.escape(cfg['upi'])}</code>\nPay &amp; send screenshot here:", parse_mode="HTML", reply_markup=back_rkb())
        if not is_admin(uid): return
        if txt == "👑 Admin Panel": return await ds_admin(update, context)
        if txt == "➕ Add Item": ds_states[(bot_id, uid)] = "add_name"; return await msg.reply_text("📦 Enter Item Category Name:", reply_markup=back_rkb())
        if txt == "🗑 Remove Item":
            items = db_query("SELECT id, name FROM ds_items WHERE bot_id=?", (bot_id,), fetch=True)
            if not items: return await msg.reply_text("❌ No items!")
            return await msg.reply_html("<b>Select item to delete:</b>", reply_markup=InlineKeyboardMarkup([[cbtn(f"❌ {n[:24]}", f"dsdel_{i}", style="danger")] for i, n in items]))
        if txt in ("🟢 Open Store", "🔴 Close Store"):
            nv = "open" if "Open" in txt else "closed"; db_query("UPDATE ds_cfg SET store_status=? WHERE bot_id=?", (nv, bot_id))
            return await msg.reply_html(f"✅ Store: <b>{nv.upper()}</b>!")
        if txt == "📊 Bot Status":
            tu = db_query("SELECT COUNT(*) FROM ds_users WHERE bot_id=?", (bot_id,), one=True)[0]
            od = db_query("SELECT COUNT(*), COALESCE(SUM(price),0) FROM ds_orders WHERE bot_id=?", (bot_id,), one=True)
            return await msg.reply_html(f"📊 Users: {tu} | Orders: {od[0]} | Revenue: ₹{float(od[1]):.2f}")
        if txt == "👥 All Users":
            us = db_query("SELECT user_id, full_name, balance FROM ds_users WHERE bot_id=? ORDER BY balance DESC LIMIT 30", (bot_id,), fetch=True)
            return await msg.reply_html("👥 <b>Top Users:</b>\n" + ("\n".join(f"• <code>{i}</code> | {html.escape(n[:18])} | ₹{float(b):.0f}" for i, n, b in us) or "None"))
        if txt == "💳 Set UPI ID": ds_states[(bot_id, uid)] = "set_upi"; return await msg.reply_text("💳 Send UPI ID:", reply_markup=back_rkb())
        if txt == "🖼 Set Start Image": ds_states[(bot_id, uid)] = "set_img"; return await msg.reply_text("🖼 Send Start Photo/URL (or off):", reply_markup=back_rkb())
        if txt == "🆘 Set Support": ds_states[(bot_id, uid)] = "set_sup"; return await msg.reply_text("🆘 Send @username (or off):", reply_markup=back_rkb())
        if txt == "🏷 Store Name": ds_states[(bot_id, uid)] = "set_name"; return await msg.reply_text("🏷 Send Store Name:", reply_markup=back_rkb())
        if txt == "📢 Broadcast": ds_states[(bot_id, uid)] = "bc"; return await msg.reply_text("📢 Send message to broadcast:", reply_markup=back_rkb())

    app.add_handler(CommandHandler("start", ds_start))
    app.add_handler(CommandHandler("admin", ds_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], ds_dev))
    app.add_handler(CallbackQueryHandler(ds_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), ds_msg))
