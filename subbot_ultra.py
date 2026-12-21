import asyncio, html, re, sqlite3, time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

sb_states, sb_drafts, sb_tasks = {}, {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="sb_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def fmt_left(exp_ts: int) -> str:
    rem = max(0, int(exp_ts) - int(time.time()))
    d, r = divmod(rem, 86400)
    return f"{d}d {r // 3600}h" if d else f"{r // 3600}h"

def clean_target(raw: str) -> str:
    v = (raw or "").strip()
    if v.lower() in ("default", "skip", "none"): return ""
    return ("https://" + v) if v.startswith("t.me/") else v

def is_url(v: str) -> bool:
    return (v or "").startswith(("http://", "https://"))

def init_subbot_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS sb_cfg (
            bot_id INTEGER PRIMARY KEY, bot_name TEXT DEFAULT 'VIP Channel Pass',
            channel_id TEXT DEFAULT '', upi_id TEXT DEFAULT '',
            support_user TEXT DEFAULT '', auto_kick INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sb_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, name TEXT,
            price REAL, days INTEGER DEFAULT 30, desc TEXT DEFAULT '',
            sold_cnt INTEGER DEFAULT 0, channel_target TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS sb_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER,
            user_name TEXT DEFAULT '', plan_id INTEGER, plan_name TEXT,
            amount REAL, days INTEGER, utr TEXT DEFAULT '',
            status TEXT DEFAULT 'pending', created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS sb_subs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, user_id INTEGER,
            plan_name TEXT, starts_at INTEGER, expires_at INTEGER,
            active INTEGER DEFAULT 1, channel_target TEXT DEFAULT ''
        );
        """)
        for tbl in ("sb_plans", "sb_subs"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if "channel_target" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN channel_target TEXT DEFAULT ''")
        conn.commit()

async def render_sb(q, text: str, kb):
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

def stop_bot_tasks(bot_id: int):
    t = sb_tasks.pop(bot_id, None)
    if t and not t.done(): t.cancel()

def attach_sub_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, channel_id, upi_id, support_user, auto_kick FROM sb_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO sb_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "VIP Channel Pass", "ch": "", "upi": "", "sup": "", "kick": 1}
        return {"name": r[0] or "VIP Channel Pass", "ch": r[1] or "", "upi": r[2] or "", "sup": r[3] or "", "kick": int(r[4])}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def ensure_expiry_loop(bot):
        cur = sb_tasks.get(bot_id)
        if cur and not cur.done(): return
        async def _loop():
            try:
                while True:
                    await asyncio.sleep(1800)
                    cfg = get_cfg()
                    if not cfg["kick"]: continue
                    now = int(time.time())
                    due = db_query("SELECT id, user_id, plan_name, channel_target FROM sb_subs WHERE bot_id=? AND active=1 AND expires_at<=?", (bot_id, now), fetch=True)
                    for sid, suid, pname, sub_ch in due:
                        db_query("UPDATE sb_subs SET active=0 WHERE id=?", (sid,))
                        renewed = db_query("SELECT 1 FROM sb_subs WHERE bot_id=? AND user_id=? AND active=1 AND expires_at>? AND COALESCE(channel_target,'')=?", (bot_id, suid, now, sub_ch or ""), one=True)
                        if renewed: continue
                        ch_val = (sub_ch or "").strip() or cfg["ch"]
                        if ch_val and not is_url(ch_val):
                            target = int(ch_val) if ch_val.lstrip("-").isdigit() else ch_val
                            try:
                                await bot.ban_chat_member(target, suid)
                                await asyncio.sleep(0.5)
                                await bot.unban_chat_member(target, suid, only_if_banned=True)
                            except TelegramError:
                                pass
                        try:
                            await bot.send_message(suid, f"⏳ Your <b>{html.escape(pname)}</b> plan expired.\nTap /start to renew & rejoin anytime!", parse_mode="HTML")
                        except TelegramError:
                            pass
            except asyncio.CancelledError:
                pass
        sb_tasks[bot_id] = asyncio.create_task(_loop())

    def build_home(user):
        cfg = get_cfg()
        pc = db_query("SELECT COUNT(*) FROM sb_plans WHERE bot_id=?", (bot_id,), one=True)[0]
        sub = db_query("SELECT plan_name, expires_at FROM sb_subs WHERE bot_id=? AND user_id=? AND active=1 AND expires_at>? ORDER BY expires_at DESC LIMIT 1", (bot_id, user.id, int(time.time())), one=True)
        st_line = f"🟢 Active: <b>{html.escape(sub[0])}</b> ({fmt_left(sub[1])} left)" if sub else "⚪ No Active Plan"
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  💎 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ <b>Welcome, {html.escape(user.first_name or 'User')}!</b>\n"
            f"▸ <b>Status:</b> {st_line}\n▸ <b>Plans Available:</b> {pc}\n\n"
            f"⚡ <i>Select a plan, pay via UPI QR & get instant private channel access!</i>"
        )
        sup_btn = cbtn("🆘 Support", url=f"https://t.me/{cfg['sup'].lstrip('@')}", style="primary") if cfg["sup"] else cbtn("🆘 Support", "c_contact_dev", style="primary")
        rows = [[cbtn("💎 Subscription Plans", "sb_plans", style="success")], [cbtn("👤 My Plan & Profile", "sb_prof", style="primary"), sup_btn]]
        if is_admin(user.id): rows.append([cbtn("👑 Subscription Admin Panel", "sba_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        pc = db_query("SELECT COUNT(*) FROM sb_plans WHERE bot_id=?", (bot_id,), one=True)[0]
        pd = db_query("SELECT COUNT(*) FROM sb_orders WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        act = db_query("SELECT COUNT(*) FROM sb_subs WHERE bot_id=? AND active=1 AND expires_at>?", (bot_id, int(time.time())), one=True)[0]
        rev = db_query("SELECT COALESCE(SUM(amount),0) FROM sb_orders WHERE bot_id=? AND status='approved'", (bot_id,), one=True)[0]
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>Channel Subscription — Admin Hub</b>\n\n"
            f"📢 <b>Default Channel:</b> <code>{html.escape(cfg['ch'] or 'Per-Plan Mode')}</code>\n"
            f"💳 <b>UPI ID:</b> <code>{html.escape(cfg['upi'] or 'NOT SET')}</code>\n"
            f"📦 <b>Plans:</b> {pc} | 🟢 <b>Active Subs:</b> {act} | ⏳ <b>Pending:</b> {pd}\n"
            f"👥 <b>Users:</b> {uc} | 💰 <b>Revenue:</b> ₹{float(rev):.0f} | 🦶 <b>Soft-Kick:</b> {'ON' if cfg['kick'] else 'OFF'}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("➕ Add New Plan", "sba_addp", style="success"), cbtn("📋 Manage Plans", "sba_plans", style="primary")],
            [cbtn("📢 Default Channel", "sba_ch", style="primary"), cbtn("💳 Set UPI ID", "sba_upi", style="success")],
            [cbtn(f"🧾 Pending Orders ({pd})", "sba_pend", style="success"), cbtn(f"🦶 Soft-Kick: {'ON' if cfg['kick'] else 'OFF'}", "sba_kick", style="primary")],
            [cbtn("🆘 Support @user", "sba_sup", style="primary"), cbtn("🏷 Bot Name", "sba_name", style="primary")],
            [cbtn("🖼 Start Banner", "sba_ban", style="primary"), cbtn("📢 Broadcast", "sba_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "sb_home", style="danger")],
        ])
        return txt, kb

    async def sb_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        ensure_expiry_loop(context.bot)
        uid = update.effective_user.id
        sb_states.pop((bot_id, uid), None); sb_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def sb_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        ensure_expiry_loop(context.bot)
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def sb_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def sb_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "sb_home":
            sb_states.pop((bot_id, uid), None); sb_drafts.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_sb(q, txt, kb))
        if data == "c_contact_dev":
            sb_states[(bot_id, uid)] = "contact_dev"
            return await render_sb(q, "📩 <b>Contact Admin</b>\n\nApna message ya screenshot bhejo:", cancel_kb("sb_home"))
        if data == "sb_plans":
            rows = db_query("SELECT id, name, price, days FROM sb_plans WHERE bot_id=? ORDER BY price ASC", (bot_id,), fetch=True)
            if not rows: return await render_sb(q, "📭 Abhi koi plan add nahi hua hai.", InlineKeyboardMarkup([[cbtn("◀️ Home", "sb_home", style="danger")]]))
            btns = [[cbtn(f"💎 {n[:18]} — ₹{float(p):.0f} ({d}d)", f"sb_pv_{i}", style="success")] for i, n, p, d in rows]
            btns.append([cbtn("◀️ Home", "sb_home", style="danger")])
            return await render_sb(q, "💎 <b>Choose a Subscription Plan</b>", InlineKeyboardMarkup(btns))
        if data.startswith("sb_pv_"):
            pid = int(data[6:])
            r = db_query("SELECT name, price, days, desc FROM sb_plans WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
            if not r: return
            n, p, d, ds = r
            txt = f"💎 <b>{html.escape(n)}</b>\n\n💰 <b>Price:</b> ₹{float(p):.0f}\n📅 <b>Validity:</b> {d} Days\n" + (f"\n📝 {html.escape(ds)}" if ds else "")
            return await render_sb(q, txt, InlineKeyboardMarkup([[cbtn(f"💳 Purchase — ₹{float(p):.0f} (UPI QR)", f"sb_buy_{pid}", style="success")], [cbtn("◀️ Plans", "sb_plans", style="danger")]]))
        if data.startswith("sb_buy_"):
            cfg = get_cfg(); pid = int(data[7:])
            r = db_query("SELECT name, price, days, channel_target FROM sb_plans WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
            if not r: return
            n, p, d, pch = r[0], float(r[1]), int(r[2]), (r[3] or "")
            if not cfg["upi"]: return await render_sb(q, "⚠️ Admin ne abhi UPI ID set nahi ki hai.", InlineKeyboardMarkup([[cbtn("◀️ Plans", "sb_plans", style="danger")]]))
            if not (pch or cfg["ch"]): return await render_sb(q, "⚠️ Is plan ka Channel ID/Link abhi set nahi hua hai.", InlineKeyboardMarkup([[cbtn("◀️ Plans", "sb_plans", style="danger")]]))
            sb_drafts[(bot_id, uid)] = {"plan_id": pid, "name": n, "price": p, "days": d}
            import qr_studio
            qr = await asyncio.to_thread(qr_studio.generate_luxury_qr, cfg["upi"], p, f"{n} ({d}D)", master_uname, "CHANNEL SUBSCRIPTION")
            kb = InlineKeyboardMarkup([[cbtn("✅ I Paid (Send SS / UTR)", "sb_paid", style="success")], [cbtn("❌ Cancel", "sb_home", style="danger")]])
            await q.message.reply_photo(qr, caption=f"💳 <b>SCAN & PAY ₹{p:.0f}</b>\n💎 <b>Plan:</b> {html.escape(n)} ({d} Days)\n\nPayment karke <b>✅ I Paid</b> dabao.", parse_mode="HTML", reply_markup=kb)
            try: await q.message.delete()
            except TelegramError: pass
            return
        if data == "sb_paid":
            if (bot_id, uid) not in sb_drafts: return await render_sb(q, "❌ Session expired.", InlineKeyboardMarkup([[cbtn("🏠 Home", "sb_home", style="primary")]]))
            sb_states[(bot_id, uid)] = "wait_utr"
            return await q.message.reply_text("🧾 Apna <b>payment screenshot</b> ya <b>12-digit UTR number</b> bhejo:", parse_mode="HTML", reply_markup=cancel_kb("sb_home"))
        if data == "sb_prof":
            subs = db_query("SELECT plan_name, expires_at FROM sb_subs WHERE bot_id=? AND user_id=? AND active=1 AND expires_at>? ORDER BY expires_at DESC LIMIT 5", (bot_id, uid, int(time.time())), fetch=True)
            ords = db_query("SELECT id, plan_name, amount, status FROM sb_orders WHERE bot_id=? AND user_id=? ORDER BY id DESC LIMIT 5", (bot_id, uid), fetch=True)
            sl = "\n".join(f"• 🟢 <b>{html.escape(n)}</b> ({fmt_left(e)} left)" for n, e in subs) or "⚪ No active subscription"
            ol = "\n".join(f"• #{o} {html.escape(n[:16])} ₹{float(a):.0f} ({s.upper()})" for o, n, a, s in ords) or "<i>None</i>"
            return await render_sb(q, f"👤 <b>My Profile & Plans</b>\n\n🆔 <code>{uid}</code>\n\n💎 <b>Active Plans:</b>\n{sl}\n\n📜 <b>Recent Orders:</b>\n{ol}", InlineKeyboardMarkup([[cbtn("💎 Plans", "sb_plans", style="success"), cbtn("🏠 Home", "sb_home", style="danger")]]))
        if not is_admin(uid): return
        if data in ("sba_panel", "ua_panel"):
            sb_states.pop((bot_id, uid), None); sb_drafts.pop((bot_id, uid), None)
            txt, kb = admin_view(); return await render_sb(q, txt, kb)
        if data == "sba_addp":
            sb_drafts[(bot_id, uid)] = {}; sb_states[(bot_id, uid)] = "p_name"
            return await render_sb(q, "➕ <b>Add Plan (Step 1/5)</b>\n\nPlan ka <b>Name</b> bhejo (e.g. <code>Monthly VIP</code>):", cancel_kb("sba_panel"))
        if data == "sba_plans":
            rows = db_query("SELECT id, name, price, days, channel_target FROM sb_plans WHERE bot_id=? ORDER BY price ASC", (bot_id,), fetch=True)
            if not rows: return await render_sb(q, "📭 Koi plan nahi hai.", InlineKeyboardMarkup([[cbtn("➕ Add Plan", "sba_addp", style="success")], [cbtn("◀️ Back", "sba_panel", style="danger")]]))
            btns = [[cbtn(f"{'🔗' if ch else '⚙️'} {n[:16]} ₹{float(p):.0f} ({d}d)", f"sba_pitem_{i}", style="primary")] for i, n, p, d, ch in rows]
            btns.append([cbtn("◀️ Back", "sba_panel", style="danger")])
            return await render_sb(q, "📋 <b>Manage Plans</b>\nTap any plan to set Channel ID/Link or delete:", InlineKeyboardMarkup(btns))
        if data.startswith("sba_pitem_"):
            pid = int(data[10:])
            r = db_query("SELECT name, price, days, channel_target FROM sb_plans WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
            if not r: return
            n, p, d, ch = r
            txt = f"📦 <b>{html.escape(n)}</b>\n💰 ₹{float(p):.0f} | 📅 {d} Days\n📢 <b>Channel / Link:</b> <code>{html.escape(ch) if ch else 'Default Channel'}</code>"
            kb = InlineKeyboardMarkup([[cbtn("📢 Set / Change Channel ID or Link", f"sba_pch_{pid}", style="success")], [cbtn("🗑 Delete Plan", f"sba_delp_{pid}", style="danger")], [cbtn("◀️ Back", "sba_plans", style="primary")]])
            return await render_sb(q, txt, kb)
        if data.startswith("sba_pch_"):
            sb_drafts[(bot_id, uid)] = {"edit_pid": int(data[8:])}; sb_states[(bot_id, uid)] = "edit_pch"
            return await render_sb(q, "📢 Is plan ka <b>Channel ID</b> (<code>-100...</code>) ya <b>Direct Invite Link</b> (<code>https://t.me/+...</code>) bhejo:", cancel_kb("sba_plans"))
        if data.startswith("sba_delp_"):
            db_query("DELETE FROM sb_plans WHERE bot_id=? AND id=?", (bot_id, int(data[9:])))
            txt, kb = admin_view(); return await render_sb(q, f"🗑 Plan deleted!\n\n{txt}", kb)
        if data == "sba_kick":
            db_query("UPDATE sb_cfg SET auto_kick=1-auto_kick WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_sb(q, txt, kb)
        if data in ("sba_ch", "sba_upi", "sba_sup", "sba_name", "sba_ban", "sba_bc"):
            sb_states[(bot_id, uid)] = data
            pm = {"sba_ch": "📢 Default Channel ID (<code>-100...</code>) ya Link bhejo (ya <code>none</code>):", "sba_upi": "💳 Send <b>UPI ID</b> (e.g. <code>name@upi</code>):", "sba_sup": "🆘 Support @username (or <code>off</code>):", "sba_name": "🏷 Send Bot Title:", "sba_ban": "🖼 Send Photo/GIF/Video banner:", "sba_bc": "📢 Send broadcast message:"}
            return await render_sb(q, pm[data], cancel_kb("sba_panel"))
        if data == "sba_pend":
            rows = db_query("SELECT id, plan_name, amount, utr FROM sb_orders WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 10", (bot_id,), fetch=True)
            if not rows: return await render_sb(q, "✅ No pending orders!", InlineKeyboardMarkup([[cbtn("◀️ Back", "sba_panel", style="danger")]]))
            btns = [[cbtn(f"✅ #{o} ₹{float(a):.0f} ({u[-4:]})", f"sbo_ok_{o}", style="success"), cbtn(f"❌ #{o}", f"sbo_no_{o}", style="danger")] for o, _, a, u in rows]
            btns.append([cbtn("◀️ Back", "sba_panel", style="primary")])
            return await render_sb(q, f"🧾 <b>Pending Orders ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith(("sbo_ok_", "sbo_no_")):
            act, oid = data.split("_")[1], int(data.split("_")[2])
            o = db_query("SELECT user_id, plan_id, plan_name, amount, days, status FROM sb_orders WHERE bot_id=? AND id=?", (bot_id, oid), one=True)
            if not o or o[5] != "pending": return await q.answer("Already processed!", show_alert=True)
            ouid, pid, pname, amt, days, _ = o
            if act == "ok":
                pl = db_query("SELECT channel_target FROM sb_plans WHERE bot_id=? AND id=?", (bot_id, pid), one=True)
                ch_val = ((pl[0] if pl else "") or "").strip() or get_cfg()["ch"]
                if not ch_val: return await q.message.reply_text("❌ Plan ka Channel ID/Link set nahi hai!")
                if is_url(ch_val):
                    link, note = ch_val, "🔗 <b>Channel Access Link:</b>"
                else:
                    target = int(ch_val) if ch_val.lstrip("-").isdigit() else ch_val
                    try: await context.bot.unban_chat_member(chat_id=target, user_id=ouid, only_if_banned=True)
                    except TelegramError: pass
                    try:
                        inv = await context.bot.create_chat_invite_link(chat_id=target, member_limit=1, expire_date=int(time.time()) + 86400)
                        link, note = inv.invite_link, "🔗 <b>Your Private 1-Time Join Link:</b>"
                    except TelegramError as e:
                        return await q.message.reply_text(f"❌ Invite failed: <code>{html.escape(str(e))}</code>\nBot ko channel mein Admin (Invite+Ban) banayein ya plan mein direct link daalein.", parse_mode="HTML")
                now = int(time.time())
                db_query("UPDATE sb_orders SET status='approved' WHERE id=?", (oid,))
                db_query("UPDATE sb_plans SET sold_cnt=sold_cnt+1 WHERE id=?", (pid,))
                db_query("INSERT INTO sb_subs (bot_id, user_id, plan_name, starts_at, expires_at, active, channel_target) VALUES (?, ?, ?, ?, ?, 1, ?)", (bot_id, ouid, pname, now, now + int(days) * 86400, ch_val))
                try: await context.bot.send_message(ouid, f"✅ <b>Subscription Approved!</b>\n\n💎 <b>Plan:</b> {html.escape(pname)} ({days} Days)\n{note}\n{link}", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🚀 Join VIP Channel", url=link, style="success")]]))
                except TelegramError: pass
                return await q.message.reply_text(f"✅ Order #{oid} Approved & link sent!")
            db_query("UPDATE sb_orders SET status='rejected' WHERE id=?", (oid,))
            try: await context.bot.send_message(ouid, f"❌ <b>Order #{oid} Rejected</b> — payment not verified.", parse_mode="HTML")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Order #{oid} Rejected.")

    async def sb_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = sb_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                sb_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Message sent to Admin!")
            if st == "wait_utr":
                d = sb_drafts.pop((bot_id, uid), None); sb_states.pop((bot_id, uid), None)
                if not d: return await msg.reply_text("❌ Session expired.")
                utr = re.sub(r"\D", "", msg.text or "") if msg.text else "SCREENSHOT"
                if msg.text and len(utr) != 12:
                    sb_drafts[(bot_id, uid)] = d; sb_states[(bot_id, uid)] = "wait_utr"
                    return await msg.reply_text("❌ Send a valid <b>12-digit UTR</b> or <b>payment screenshot</b>.", parse_mode="HTML", reply_markup=cancel_kb("sb_home"))
                fname = update.effective_user.first_name or "User"
                db_query("INSERT INTO sb_orders (bot_id, user_id, user_name, plan_id, plan_name, amount, days, utr, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (bot_id, uid, fname, d["plan_id"], d["name"], d["price"], d["days"], utr, int(time.time())))
                oid = db_query("SELECT MAX(id) FROM sb_orders WHERE bot_id=?", (bot_id,), one=True)[0]
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve & Send Link", f"sbo_ok_{oid}", style="success"), cbtn("❌ Reject", f"sbo_no_{oid}", style="danger")]])
                cap = f"💎 <b>New Sub Order #{oid}</b>\n📦 {html.escape(d['name'])} ({d['days']}d) | 💰 ₹{d['price']:.0f}\n🧾 UTR: <code>{utr}</code>\n👤 {html.escape(fname)} (<code>{uid}</code>)"
                try:
                    if msg.photo: await context.bot.send_photo(owner_id, msg.photo[-1].file_id, caption=cap, parse_mode="HTML", reply_markup=akb)
                    else: await context.bot.send_message(owner_id, cap, parse_mode="HTML", reply_markup=akb)
                except TelegramError: pass
                return await msg.reply_text(f"⏳ <b>Order #{oid} Submitted!</b>\nAdmin approve karte hi channel link mil jayega.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "sb_home", style="primary")]]))
            if not is_admin(uid): return
            if st == "p_name" and msg.text:
                sb_drafts[(bot_id, uid)]["name"] = msg.text.strip()[:36]; sb_states[(bot_id, uid)] = "p_price"
                return await msg.reply_text("💰 <b>Step 2/5:</b> Plan <b>Price ₹</b> bhejo (e.g. <code>99</code>):", parse_mode="HTML", reply_markup=cancel_kb("sba_panel"))
            if st == "p_price" and msg.text:
                pr = float(msg.text.strip()); assert pr > 0
                sb_drafts[(bot_id, uid)]["price"] = pr; sb_states[(bot_id, uid)] = "p_days"
                return await msg.reply_text("📅 <b>Step 3/5:</b> Validity <b>Days</b> bhejo (e.g. <code>30</code>):", parse_mode="HTML", reply_markup=cancel_kb("sba_panel"))
            if st == "p_days" and msg.text:
                dy = int(msg.text.strip()); assert dy > 0
                sb_drafts[(bot_id, uid)]["days"] = dy; sb_states[(bot_id, uid)] = "p_chan"
                return await msg.reply_text("📢 <b>Step 4/5:</b> Is plan ka <b>Channel ID</b> (<code>-100...</code>) ya <b>Direct Invite Link</b> bhejo\n<i>(Ya <code>default</code> likho):</i>", parse_mode="HTML", reply_markup=cancel_kb("sba_panel"))
            if st == "p_chan" and msg.text:
                sb_drafts[(bot_id, uid)]["ch"] = clean_target(msg.text); sb_states[(bot_id, uid)] = "p_desc"
                return await msg.reply_text("📝 <b>Step 5/5:</b> Extra description bhejo (ya <code>none</code>):", parse_mode="HTML", reply_markup=cancel_kb("sba_panel"))
            if st == "p_desc" and msg.text:
                ds = "" if msg.text.strip().lower() in ("none", "skip") else msg.text.strip()[:200]
                d = sb_drafts.pop((bot_id, uid)); sb_states.pop((bot_id, uid), None)
                db_query("INSERT INTO sb_plans (bot_id, name, price, days, desc, channel_target) VALUES (?, ?, ?, ?, ?, ?)", (bot_id, d["name"], d["price"], d["days"], ds, d.get("ch", "")))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Plan added: <b>{html.escape(d['name'])}</b> — ₹{d['price']:.0f} ({d['days']}d)\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            if st == "edit_pch" and msg.text:
                pid = sb_drafts.pop((bot_id, uid))["edit_pid"]; sb_states.pop((bot_id, uid), None)
                ch_val = clean_target(msg.text)
                db_query("UPDATE sb_plans SET channel_target=? WHERE bot_id=? AND id=?", (ch_val, bot_id, pid))
                txt, kb = admin_view()
                return await msg.reply_text(f"✅ Channel updated: <code>{html.escape(ch_val or 'Default')}</code>\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            if st == "sba_ch" and msg.text: db_query("UPDATE sb_cfg SET channel_id=? WHERE bot_id=?", (clean_target(msg.text), bot_id))
            elif st == "sba_upi" and msg.text:
                if "@" not in msg.text: return await msg.reply_text("❌ Valid UPI ID bhejo.")
                db_query("UPDATE sb_cfg SET upi_id=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "sba_sup" and msg.text: db_query("UPDATE sb_cfg SET support_user=? WHERE bot_id=?", ("" if msg.text.strip().lower() == "off" else msg.text.strip(), bot_id))
            elif st == "sba_name" and msg.text: db_query("UPDATE sb_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "sba_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "sba_bc":
                sb_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            sb_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", sb_start))
    app.add_handler(CommandHandler("admin", sb_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], sb_dev))
    app.add_handler(CallbackQueryHandler(sb_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), sb_msg))
