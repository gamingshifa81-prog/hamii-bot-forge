import asyncio
import html
import secrets
import sqlite3
import string
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, InputMediaAnimation, InputMediaVideo
)
from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)
from telegram.error import TelegramError

vb_states = {}  # {(bot_id, uid): state_str}

def cbtn(text: str, callback_data: str = None, url: str = None, style: str = None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    if url:
        return InlineKeyboardButton(text, url=url, **kw)
    return InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb: str = "vb_home", extra_row=None):
    rows = [extra_row] if extra_row else []
    rows.append([cbtn("❌ CANCEL", callback_data=cb, style="danger")])
    return InlineKeyboardMarkup(rows)

def gen_code(length: int = 8) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(secrets.choice(chars) for _ in range(length))

def init_gw_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vb_settings (
                bot_id INTEGER PRIMARY KEY,
                default_pic TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vb_giveaways (
                code TEXT PRIMARY KEY,
                bot_id INTEGER,
                host_id INTEGER,
                host_label TEXT,
                channel_id TEXT,
                channel_title TEXT,
                channel_user TEXT DEFAULT '',
                photo_id TEXT DEFAULT '',
                vote_lock INTEGER DEFAULT 0,
                ask_name INTEGER DEFAULT 0,
                status TEXT DEFAULT 'open'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vb_entries (
                entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                bot_id INTEGER,
                user_id INTEGER,
                display_name TEXT,
                channel_msg_id INTEGER DEFAULT 0,
                votes INTEGER DEFAULT 0,
                UNIQUE(code, user_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS vb_votes (
                entry_id INTEGER,
                voter_id INTEGER,
                PRIMARY KEY (entry_id, voter_id)
            )
        """)
        conn.commit()

def post_url(ch_id: str, ch_user: str, msg_id: int) -> str:
    if not msg_id:
        return ""
    if ch_user:
        return f"https://t.me/{ch_user.lstrip('@')}/{msg_id}"
    cid = str(ch_id)
    if cid.startswith("-100"):
        return f"https://t.me/c/{cid[4:]}/{msg_id}"
    return ""

def entry_text(name: str, uid: int) -> str:
    return (
        f"😎 <b>Name:</b> {html.escape(name)}\n"
        f"❤️ <b>ID:</b> <code>{uid}</code>"
    )

def entry_kb(entry_id: int, votes: int):
    return InlineKeyboardMarkup([
        [cbtn(f"Vote - {votes}", callback_data=f"vbv_{entry_id}", style="success")]
    ])

async def send_vb_media(msg_obj, text: str, kb, b_type: str = "", b_id: str = ""):
    try:
        if b_id and b_type == "photo":
            return await msg_obj.reply_photo(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
        if b_id and b_type == "animation":
            return await msg_obj.reply_animation(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
        if b_id and b_type == "video":
            return await msg_obj.reply_video(b_id, caption=text, parse_mode="HTML", reply_markup=kb)
    except TelegramError:
        pass
    return await msg_obj.reply_text(text, parse_mode="HTML", reply_markup=kb)

async def render_vb(q, text: str, kb, b_type: str = "", b_id: str = ""):
    msg = q.message
    has_media = bool(msg.photo or msg.video or msg.animation)
    if b_id and b_type:
        mcls = {"photo": InputMediaPhoto, "animation": InputMediaAnimation, "video": InputMediaVideo}.get(b_type, InputMediaPhoto)
        if has_media:
            try:
                await msg.edit_media(media=mcls(media=b_id, caption=text, parse_mode="HTML"), reply_markup=kb)
                return
            except TelegramError as e:
                if "not modified" in str(e).lower():
                    return
        await send_vb_media(msg, text, kb, b_type, b_id)
        try:
            await msg.delete()
        except TelegramError:
            pass
    else:
        if has_media:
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

def attach_giveaway_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query = helpers["db_query"]
    is_master = helpers["is_master"]
    footer = helpers["footer"]
    forward_to_owners = helpers["forward_to_owners"]
    get_setting = helpers["get_setting"]
    master_uname = helpers["master_username"]
    send_start = helpers["send_start"]
    render_start = helpers["render_start"]

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_banner():
        row = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (row[0] or "", row[1] or "") if row else ("", "")

    def get_default_pic() -> str:
        row = db_query("SELECT default_pic FROM vb_settings WHERE bot_id=?", (bot_id,), one=True)
        return row[0] if (row and row[0]) else ""

    def build_home(uid: int, bot_username: str):
        row = db_query("SELECT welcome_text FROM clones WHERE bot_id=?", (bot_id,), one=True)
        custom_w = row[0] if row and row[0] else ""
        if custom_w and not custom_w.startswith("Welcome to @"):
            txt = custom_w
        else:
            txt = (
                f"🗳 <b>WELCOME TO VOTING BOT</b>\n\n"
                f"⚡ <i>Create Powerful Vote Giveaways</i>\n"
                f"📊 <i>Real-Time Channel Vote System</i>\n"
                f"🛠 <i>Smart Channel Management Tools</i>\n"
                f"🏆 <i>Live Leaderboard & Winner Draw</i>\n\n"
                f"🚀 <b>START CREATING NOW!</b>"
            )
        connect_url = f"https://t.me/{bot_username}?startchannel=true&admin=post_messages+edit_messages+delete_messages"
        rows = [
            [cbtn("📢 CONNECT", url=connect_url, style="success")],
            [cbtn("➕ CREATE", callback_data="vb_create", style="primary"),
             cbtn("⚡ MANAGE", callback_data="vb_manage", style="primary")],
            [cbtn("📖 HOW TO USE", callback_data="vb_howto", style="primary")]
        ]
        if is_admin(uid):
            rows.append([cbtn("👑 OWNER ADMIN PANEL", callback_data="vba_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def owner_panel_view():
        ucnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        gcnt = db_query("SELECT COUNT(*) FROM vb_giveaways WHERE bot_id=?", (bot_id,), one=True)[0]
        vcnt = db_query("SELECT COALESCE(SUM(votes), 0) FROM vb_entries WHERE bot_id=?", (bot_id,), one=True)[0]
        dpic = "✅ Set" if get_default_pic() else "❌ None"
        txt = (
            f"👑 <b>Voting Bot Owner Panel</b>\n\n"
            f"👥 Total Users: <b>{ucnt}</b>\n"
            f"🎉 Total Giveaways: <b>{gcnt}</b>\n"
            f"❤️ Total Votes Cast: <b>{vcnt}</b>\n"
            f"🖼 Default Contest Pic: <b>{dpic}</b>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🎬 Start Banner (GIF/Video)", callback_data="vba_ban", style="primary"),
             cbtn("🖼 Default Contest Pic", callback_data="vba_dpic", style="primary")],
            [cbtn("📢 Broadcast All Users", callback_data="vba_bcast", style="success"),
             cbtn("✏️ Welcome Text", callback_data="vba_wel", style="primary")],
            [cbtn("🔒 Force-Join Channels", callback_data="fsub_panel", style="primary")],
            [cbtn("⚡ All Giveaways", callback_data="vba_allgws", style="primary"),
             cbtn("◀️ Home", callback_data="vb_home", style="danger")]
        ])
        return txt, kb

    def manage_single_view(code: str, bot_username: str):
        gw = db_query(
            "SELECT host_label, channel_id, channel_title, channel_user, photo_id, vote_lock, ask_name, status FROM vb_giveaways WHERE bot_id=? AND code=?",
            (bot_id, code), one=True
        )
        if not gw:
            return None, None
        hlabel, ch_id, ch_title, ch_user, ph, vlock, aname, st = gw
        pcnt = db_query("SELECT COUNT(*) FROM vb_entries WHERE code=?", (code,), one=True)[0]
        vtot = db_query("SELECT COALESCE(SUM(votes), 0) FROM vb_entries WHERE code=?", (code,), one=True)[0]
        link = f"https://t.me/{bot_username}?start={code}"
        pic_st = "✅ Custom Pic" if ph else ("✅ Default Pic" if get_default_pic() else "❌ Text Only")

        txt = (
            f"⚡ <b>MANAGE GIVEAWAY</b>\n\n"
            f"🆔 <b>ID:</b> <code>{code}</code>  [{st.upper()}]\n"
            f"📢 <b>Channel:</b> {html.escape(ch_title)}\n"
            f"👥 <b>Participants:</b> {pcnt} | ❤️ <b>Votes:</b> {vtot}\n"
            f"🖼 <b>Post Pic:</b> {pic_st}\n\n"
            f"🔗 <b>Join Link:</b>\n<code>{link}</code>"
        )
        rows = [
            [cbtn("🖼 Set Contest Pic", callback_data=f"vbm_pic_{code}", style="primary"),
             cbtn("🏆 Leaderboard", callback_data=f"vbm_lb_{code}", style="primary")],
            [cbtn(f"🔒 Join-to-Vote: {'ON' if vlock else 'OFF'}", callback_data=f"vbm_vl_{code}", style="success" if vlock else "danger"),
             cbtn(f"✏️ Ask Name: {'ON' if aname else 'OFF'}", callback_data=f"vbm_an_{code}", style="success" if aname else "primary")],
            [cbtn("📢 Post Link Again", callback_data=f"vbm_repost_{code}", style="primary"),
             cbtn("👑 End & Winners" if st == "open" else "🔓 Reopen", callback_data=f"vbm_end_{code}" if st == "open" else f"vbm_open_{code}", style="success")],
            [cbtn("🗑 Delete Giveaway", callback_data=f"vbm_del_{code}", style="danger"),
             cbtn("◀️ Back", callback_data="vb_manage", style="primary")]
        ]
        return txt, InlineKeyboardMarkup(rows)

    async def post_participant(context, reply_target, code: str, user, custom_name: str = None, is_cb: bool = False):
        uid = user.id
        gw = db_query(
            "SELECT channel_id, channel_title, channel_user, photo_id, status FROM vb_giveaways WHERE bot_id=? AND code=?",
            (bot_id, code), one=True
        )
        if not gw or gw[4] != "open":
            txt = "🔒 <b>This giveaway has ended!</b>"
            return await (render_vb(reply_target, txt, InlineKeyboardMarkup([[cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")]])) if is_cb else reply_target.reply_text(txt, parse_mode="HTML"))

        ch_id, ch_title, ch_user, g_pic, _ = gw
        ex = db_query("SELECT display_name, votes, channel_msg_id FROM vb_entries WHERE code=? AND user_id=?", (code, uid), one=True)
        if ex:
            plink = post_url(ch_id, ch_user, ex[2])
            rows = [[cbtn("🔗 View & Share My Post", url=plink, style="success")]] if plink else []
            rows.append([cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")])
            txt = f"✅ <b>Already Registered!</b>\n\n😎 <b>Name:</b> {html.escape(ex[0])}\n❤️ <b>Votes:</b> {ex[1]}\n\nShare your channel post to get more votes!"
            return await (render_vb(reply_target, txt, InlineKeyboardMarkup(rows)) if is_cb else reply_target.reply_text(txt, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows)))

        full_name = custom_name or (f"{user.first_name or ''} {user.last_name or ''}".strip() or "Participant")
        full_name = full_name[:40]

        if is_cb:
            await render_vb(reply_target, "📡 <b>VERIFYING ACCOUNT DETAILS...</b>\n\n⏱ <i>Preparing your voting card. Please wait...</i>", None)
            await asyncio.sleep(1.0)

        db_query("INSERT INTO vb_entries (code, bot_id, user_id, display_name) VALUES (?, ?, ?, ?)", (code, bot_id, uid, full_name))
        eid = db_query("SELECT entry_id FROM vb_entries WHERE code=? AND user_id=?", (code, uid), one=True)[0]

        cap = entry_text(full_name, uid)
        pkb = entry_kb(eid, 0)
        pic_to_use = g_pic or get_default_pic()
        cref = int(ch_id) if str(ch_id).lstrip("-").isdigit() else ch_id

        try:
            if pic_to_use:
                sent = await context.bot.send_photo(chat_id=cref, photo=pic_to_use, caption=cap, parse_mode="HTML", reply_markup=pkb)
            else:
                sent = await context.bot.send_message(chat_id=cref, text=cap, parse_mode="HTML", reply_markup=pkb)
            db_query("UPDATE vb_entries SET channel_msg_id=? WHERE entry_id=?", (sent.message_id, eid))
        except Exception as e:
            db_query("DELETE FROM vb_entries WHERE entry_id=?", (eid,))
            err_txt = f"❌ Could not share your card in <b>{html.escape(ch_title)}</b>.\nMake sure the bot is still an Admin there.\n\nDetails: {e}"
            return await (render_vb(reply_target, err_txt, InlineKeyboardMarkup([[cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")]])) if is_cb else reply_target.reply_text(err_txt, parse_mode="HTML"))

        plink = post_url(ch_id, ch_user, sent.message_id)
        rows = [[cbtn("🔗 VIEW & SHARE MY POST", url=plink, style="success")]] if plink else []
        rows.append([cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")])
        ok_txt = (
            f"✅ <b>Registration Successful!</b>\n\n"
            f"😎 <b>Name:</b> {html.escape(full_name)}\n"
            f"🆔 <b>ID:</b> <code>{uid}</code>\n\n"
            f"⬇️ <b>Profile shared in {html.escape(ch_title)}!</b>\n"
            f"Share your post with friends so they tap <b>Vote</b> for you!"
        )
        if is_cb:
            await render_vb(reply_target, ok_txt, InlineKeyboardMarkup(rows))
        else:
            await reply_target.reply_text(ok_txt, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))

    async def vb_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            return
        uid = update.effective_user.id
        vb_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        args = context.args or []

        # Deep Link: https://t.me/<bot>?start=<code>
        if args:
            code = args[0].strip()
            gw = db_query(
                "SELECT host_label, channel_title, status FROM vb_giveaways WHERE bot_id=? AND code=?",
                (bot_id, code), one=True
            )
            if gw:
                hlabel, ch_title, st = gw
                pcnt = db_query("SELECT COUNT(*) FROM vb_entries WHERE code=?", (code,), one=True)[0]
                if st != "open":
                    return await update.message.reply_text(
                        f"🔒 <b>GIVEAWAY ENDED</b>\n\n📢 <b>Channel:</b> {html.escape(ch_title)}\n👥 <b>Total Participants:</b> {pcnt}",
                        parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")]])
                    )
                kb = InlineKeyboardMarkup([[cbtn("🎉 JOIN GIVEAWAY", callback_data=f"vbj_{code}", style="success")]])
                return await update.message.reply_text(
                    f"🎁 <b>EXCLUSIVE GIVEAWAY</b>\n\n"
                    f"👑 <b>Hosted By:</b> {html.escape(hlabel)}\n"
                    f"📢 <b>Channel:</b> {html.escape(ch_title)}\n"
                    f"👥 <b>Participants:</b> {pcnt}",
                    parse_mode="HTML", reply_markup=kb
                )

        txt, kb = build_home(uid, context.bot.username)
        bt, bid = get_banner()
        await send_start(update.message, bot_id, txt, kb, bt, bid)

    async def vb_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private":
            return
        if not is_admin(update.effective_user.id):
            return await update.message.reply_text("❌ Access denied. Bot Owner only.")
        txt, kb = owner_panel_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def vb_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        vb_states.pop((bot_id, update.effective_user.id), None)
        await update.message.reply_text("✅ Cancelled.")

    async def vb_developer(update: Update, context: ContextTypes.DEFAULT_TYPE):
        main_dev = get_setting("main_dev", master_uname) or master_uname
        txt = (
            f"👨‍💻 <b>About Developer</b>\n\n"
            f"⚡ <b>Powered By:</b> @{master_uname}\n"
            f"👑 <b>Main Developer:</b> @{main_dev}\n\n"
            f"Want to create a Voting Bot just like this? Tap below to clone one for free or message the developer directly."
        )
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def vb_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid = q.from_user.id
        data = q.data

        # ===== 1) LIVE CHANNEL VOTE BUTTON =====
        if data.startswith("vbv_"):
            eid = int(data.split("_")[1])
            row = db_query(
                "SELECT code, user_id, display_name, votes FROM vb_entries WHERE bot_id=? AND entry_id=?",
                (bot_id, eid), one=True
            )
            if not row:
                return await q.answer("❌ Participant not found!", show_alert=True)
            code, p_uid, dname, votes = row
            gw = db_query("SELECT channel_id, vote_lock, status FROM vb_giveaways WHERE code=?", (code,), one=True)
            if not gw or gw[2] != "open":
                return await q.answer("🔒 Voting is closed for this giveaway!", show_alert=True)

            if db_query("SELECT 1 FROM vb_votes WHERE entry_id=? AND voter_id=?", (eid, uid), one=True):
                return await q.answer(f"⚠️ You already voted for {dname}!", show_alert=True)

            if gw[1] and gw[0]:
                cref = int(gw[0]) if str(gw[0]).lstrip("-").isdigit() else gw[0]
                try:
                    cm = await context.bot.get_chat_member(cref, uid)
                    if cm.status not in ("member", "administrator", "creator"):
                        return await q.answer("🔒 Join the channel first to vote!", show_alert=True)
                except TelegramError:
                    pass

            db_query("INSERT OR IGNORE INTO vb_votes (entry_id, voter_id) VALUES (?, ?)", (eid, uid))
            new_v = votes + 1
            db_query("UPDATE vb_entries SET votes=? WHERE entry_id=?", (new_v, eid))
            try:
                await q.message.edit_reply_markup(reply_markup=entry_kb(eid, new_v))
            except TelegramError:
                pass
            return await q.answer(f"❤️ Vote counted for {dname}! Total: {new_v}", show_alert=True)

        await q.answer()

        # ===== 2) HOME / CREATE / HOW TO USE / JOIN =====
        if data == "vb_home":
            vb_states.pop((bot_id, uid), None)
            txt, kb = build_home(uid, context.bot.username)
            bt, bid = get_banner()
            return await render_start(q, bot_id, txt, kb, bt, bid)

        if data == "c_contact_dev":
            vb_states[(bot_id, uid)] = "contact_dev"
            return await render_vb(q, "💬 <b>Message Developer</b>\n\nWrite your message or send a photo below. The Developer will reply right here.", cancel_kb("vb_home"))

        if data == "vb_howto":
            txt = (
                "📖 <b>HOW TO USE VOTING BOT</b>\n\n"
                "<b>1️⃣ Connect Channel:</b> Tap <b>📢 CONNECT</b> to add this bot as an Admin in your channel (with Post & Edit rights).\n\n"
                "<b>2️⃣ Create Giveaway:</b> Tap <b>➕ CREATE</b> and send your channel <code>@username</code>, private ID (<code>-100...</code>), or forward any post from your channel.\n\n"
                "<b>3️⃣ Auto Post & Voting:</b> The bot posts the join link in your channel automatically. Every participant who taps <b>JOIN GIVEAWAY</b> gets posted with a green <b>Vote - 0</b> button!\n\n"
                "<b>4️⃣ Manage & Pic:</b> Open <b>⚡ MANAGE</b> anytime to add a <b>Contest Pic</b>, enable <b>Join-to-Vote</b>, check the Leaderboard, or announce Winners."
            )
            return await render_vb(q, txt, InlineKeyboardMarkup([[cbtn("◀️ MAIN MENU", callback_data="vb_home", style="danger")]]))

        if data == "vb_create":
            vb_states[(bot_id, uid)] = "create_ch"
            txt = (
                "📢 <b>CREATE GIVEAWAY</b>\n\n"
                "👇 <i>Send your channel information (or forward any post from your channel):</i>\n\n"
                "<b>Public:</b> <code>@username</code>\n"
                "<b>Private:</b> <code>-1001234567890</code>"
            )
            return await render_vb(q, txt, cancel_kb("vb_home"))

        if data.startswith("vbj_"):
            code = data[4:]
            gw = db_query("SELECT ask_name, channel_title, status FROM vb_giveaways WHERE bot_id=? AND code=?", (bot_id, code), one=True)
            if not gw or gw[2] != "open":
                return await render_vb(q, "🔒 This giveaway has ended.", InlineKeyboardMarkup([[cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")]]))
            ex = db_query("SELECT 1 FROM vb_entries WHERE code=? AND user_id=?", (code, uid), one=True)
            if not ex and gw[0]:
                vb_states[(bot_id, uid)] = f"join_cname_{code}"
                return await render_vb(
                    q,
                    f"✏️ <b>Enter Your Name</b>\n\nSend the name you want displayed on your voting post in <b>{html.escape(gw[1])}</b>:",
                    cancel_kb("vb_home")
                )
            return await post_participant(context, q, code, q.from_user, custom_name=None, is_cb=True)

        # ===== 3) MULTI-HOST MANAGE PANEL =====
        if data == "vb_manage":
            vb_states.pop((bot_id, uid), None)
            rows = db_query(
                "SELECT code, channel_title, status FROM vb_giveaways WHERE bot_id=? AND host_id=? ORDER BY rowid DESC LIMIT 12",
                (bot_id, uid), fetch=True
            )
            if not rows:
                kb = InlineKeyboardMarkup([
                    [cbtn("➕ CREATE FIRST GIVEAWAY", callback_data="vb_create", style="success")],
                    [cbtn("◀️ MAIN MENU", callback_data="vb_home", style="danger")]
                ])
                return await render_vb(q, "⚡ <b>MANAGE GIVEAWAYS</b>\n\nYou haven't created any voting giveaways yet.", kb)
            btns = [[cbtn(f"{'🟢' if st == 'open' else '🔒'} {ct[:18]} ({cd})", callback_data=f"vbm_view_{cd}", style="success" if st == "open" else "primary")] for cd, ct, st in rows]
            btns.append([cbtn("◀️ MAIN MENU", callback_data="vb_home", style="danger")])
            return await render_vb(q, f"⚡ <b>YOUR GIVEAWAYS ({len(rows)})</b>\n\nTap any giveaway to manage:", InlineKeyboardMarkup(btns))

        if data.startswith("vbm_"):
            parts = data.split("_", 2)
            act, code = parts[1], parts[2]
            gw = db_query("SELECT host_id, channel_id, channel_title, vote_lock, ask_name, status FROM vb_giveaways WHERE bot_id=? AND code=?", (bot_id, code), one=True)
            if not gw or (gw[0] != uid and not is_admin(uid)):
                return
            host_id, ch_id, ch_title, vlock, aname, st = gw

            if act == "view":
                vb_states.pop((bot_id, uid), None)
                txt, kb = manage_single_view(code, context.bot.username)
                return await render_vb(q, txt, kb)

            if act == "pic":
                vb_states[(bot_id, uid)] = f"set_gpic_{code}"
                return await render_vb(
                    q,
                    f"🖼 <b>Set Contest Pic</b> (<code>{code}</code>)\n\nSend a <b>Photo</b> — every new participant card in <b>{html.escape(ch_title)}</b> will be posted with this image:",
                    cancel_kb(f"vbm_view_{code}", [cbtn("🗑 Remove Pic", callback_data=f"vbm_rmpic_{code}", style="danger")])
                )

            if act == "rmpic":
                vb_states.pop((bot_id, uid), None)
                db_query("UPDATE vb_giveaways SET photo_id='' WHERE code=?", (code,))
                txt, kb = manage_single_view(code, context.bot.username)
                return await render_vb(q, f"🗑 Contest pic removed.\n\n{txt}", kb)

            if act == "vl":
                db_query("UPDATE vb_giveaways SET vote_lock=? WHERE code=?", (0 if vlock else 1, code))
                txt, kb = manage_single_view(code, context.bot.username)
                return await render_vb(q, txt, kb)

            if act == "an":
                db_query("UPDATE vb_giveaways SET ask_name=? WHERE code=?", (0 if aname else 1, code))
                txt, kb = manage_single_view(code, context.bot.username)
                return await render_vb(q, txt, kb)

            if act == "repost":
                link = f"https://t.me/{context.bot.username}?start={code}"
                cref = int(ch_id) if str(ch_id).lstrip("-").isdigit() else ch_id
                try:
                    await context.bot.send_message(
                        chat_id=cref,
                        text=f"🎉 <b>NEW GIVEAWAY STARTED!</b>\n\n➡️ <b>JOIN HERE:</b>\n{link}",
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([[cbtn("🎉 JOIN GIVEAWAY", url=link, style="success")]])
                    )
                    return await q.message.reply_text(f"✅ Join link reposted in <b>{html.escape(ch_title)}</b>!", parse_mode="HTML")
                except Exception as e:
                    return await q.message.reply_text(f"❌ Failed to post: {e}")

            if act == "lb":
                top = db_query("SELECT display_name, user_id, votes FROM vb_entries WHERE code=? ORDER BY votes DESC, entry_id ASC LIMIT 10", (code,), fetch=True)
                medals = ["🥇", "🥈", "🥉"]
                lines = [f"{medals[i] if i < 3 else f'{i+1}.'} <b>{html.escape(n)}</b> (<code>{u}</code>) — ❤️ <b>{v}</b>" for i, (n, u, v) in enumerate(top)]
                txt = f"🏆 <b>LIVE LEADERBOARD</b> (<code>{code}</code>)\n📢 {html.escape(ch_title)}\n\n" + ("\n".join(lines) if lines else "No participants yet.")
                return await render_vb(q, txt, InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data=f"vbm_view_{code}", style="danger")]]))

            if act == "open":
                db_query("UPDATE vb_giveaways SET status='open' WHERE code=?", (code,))
                txt, kb = manage_single_view(code, context.bot.username)
                return await render_vb(q, f"🔓 Giveaway reopened!\n\n{txt}", kb)

            if act == "end":
                db_query("UPDATE vb_giveaways SET status='closed' WHERE code=?", (code,))
                top = db_query("SELECT display_name, user_id, votes FROM vb_entries WHERE code=? ORDER BY votes DESC, entry_id ASC LIMIT 3", (code,), fetch=True)
                medals = ["🥇", "🥈", "🥉"]
                wlines = [f"{medals[i]} <b>{html.escape(n)}</b> — ❤️ <b>{v}</b> votes" for i, (n, u, v) in enumerate(top)]
                res = f"🏆 <b>GIVEAWAY RESULTS!</b> (<code>{code}</code>)\n\n" + ("\n".join(wlines) if wlines else "No participants.")
                cref = int(ch_id) if str(ch_id).lstrip("-").isdigit() else ch_id
                if top:
                    try:
                        await context.bot.send_message(chat_id=cref, text=res, parse_mode="HTML")
                    except TelegramError:
                        pass
                    try:
                        await context.bot.send_message(chat_id=top[0][1], text=f"🏆 <b>CONGRATULATIONS {html.escape(top[0][0])}!</b>\n\nYou finished #1 in the {html.escape(ch_title)} Voting Giveaway with ❤️ <b>{top[0][2]}</b> votes!", parse_mode="HTML")
                    except TelegramError:
                        pass
                return await render_vb(q, f"✅ <b>Giveaway Closed & Results Posted!</b>\n\n{res}", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data=f"vbm_view_{code}", style="danger")]]))

            if act == "del":
                db_query("DELETE FROM vb_giveaways WHERE code=?", (code,))
                db_query("DELETE FROM vb_entries WHERE code=?", (code,))
                return await render_vb(q, f"🗑 Giveaway <code>{code}</code> deleted.", InlineKeyboardMarkup([[cbtn("⚡ MANAGE", callback_data="vb_manage", style="primary")], [cbtn("🏠 MAIN MENU", callback_data="vb_home", style="danger")]]))

        # ===== 4) BOT OWNER ADMIN PANEL =====
        if not is_admin(uid):
            return

        if data == "vba_panel":
            vb_states.pop((bot_id, uid), None)
            txt, kb = owner_panel_view()
            return await render_vb(q, txt, kb)

        if data == "vba_ban":
            vb_states[(bot_id, uid)] = "o_ban"
            return await render_vb(
                q, "🎬 <b>Start Banner</b>\n\nSend a <b>Video, GIF, or Photo</b> to show above the /start welcome screen:",
                cancel_kb("vba_panel", [cbtn("🗑 Remove Banner", callback_data="vba_rmban", style="danger")])
            )

        if data == "vba_rmban":
            vb_states.pop((bot_id, uid), None)
            db_query("UPDATE clones SET banner_id='', banner_type='' WHERE bot_id=?", (bot_id,))
            txt, kb = owner_panel_view()
            return await render_vb(q, f"🗑 Start banner removed.\n\n{txt}", kb)

        if data == "vba_dpic":
            vb_states[(bot_id, uid)] = "o_dpic"
            return await render_vb(
                q, "🖼 <b>Default Contest Pic</b>\n\nSend a <b>Photo</b> — this pic will attach automatically to participant vote cards unless a host sets their own pic:",
                cancel_kb("vba_panel", [cbtn("🗑 Remove Default Pic", callback_data="vba_rmdpic", style="danger")])
            )

        if data == "vba_rmdpic":
            vb_states.pop((bot_id, uid), None)
            db_query("INSERT OR REPLACE INTO vb_settings (bot_id, default_pic) VALUES (?, '')", (bot_id,))
            txt, kb = owner_panel_view()
            return await render_vb(q, f"🗑 Default contest pic removed.\n\n{txt}", kb)

        if data == "vba_wel":
            vb_states[(bot_id, uid)] = "o_wel"
            return await render_vb(q, "✏️ <b>Edit Welcome Text</b>\n\nSend your custom /start welcome text:", cancel_kb("vba_panel"))

        if data == "vba_bcast":
            vb_states[(bot_id, uid)] = "o_bcast"
            return await render_vb(q, "📢 <b>Broadcast</b>\n\nSend text, photo, or video to deliver to all bot users:", cancel_kb("vba_panel"))

        if data == "vba_allgws":
            rows = db_query("SELECT code, channel_title, status FROM vb_giveaways WHERE bot_id=? ORDER BY rowid DESC LIMIT 15", (bot_id,), fetch=True)
            btns = [[cbtn(f"{'🟢' if st == 'open' else '🔒'} {ct[:18]} ({cd})", callback_data=f"vbm_view_{cd}", style="success" if st == "open" else "primary")] for cd, ct, st in rows]
            btns.append([cbtn("◀️ Back", callback_data="vba_panel", style="danger")])
            return await render_vb(q, f"⚡ <b>All Hosted Giveaways ({len(rows)})</b>", InlineKeyboardMarkup(btns))

    async def vb_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user:
            return
        uid = update.effective_user.id
        state = vb_states.get((bot_id, uid))
        if not state:
            return

        # 1) Live Developer Chat
        if state == "contact_dev":
            vb_states.pop((bot_id, uid), None)
            pbytes = None
            txt = msg.caption if msg.photo else (msg.text or "")
            if msg.photo:
                f = await msg.photo[-1].get_file()
                pbytes = bytes(await f.download_as_bytearray())
            elif not txt:
                return await msg.reply_text("❌ Send text or a photo.")
            await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pbytes)
            return await msg.reply_text("✅ <b>Message sent to the Developer!</b> They will reply right here soon.", parse_mode="HTML")

        # 2) Custom Name Join (if enabled by host)
        if state.startswith("join_cname_") and msg.text:
            code = state[11:]
            name = msg.text.strip()[:40]
            if len(name) < 2:
                return await msg.reply_text("❌ Enter a valid name (at least 2 characters).", reply_markup=cancel_kb("vb_home"))
            vb_states.pop((bot_id, uid), None)
            return await post_participant(context, msg, code, update.effective_user, custom_name=name, is_cb=False)

        # 3) CREATE GIVEAWAY — Verify Both User & Bot are Channel Admins -> Auto-Post Link!
        if state == "create_ch":
            chat_obj = None
            origin = getattr(msg, "forward_origin", None)
            if origin and getattr(origin, "chat", None):
                chat_obj = origin.chat
            elif getattr(msg, "forward_from_chat", None):
                chat_obj = msg.forward_from_chat

            if chat_obj:
                ch_ref = chat_obj.id
            elif msg.text:
                raw = msg.text.strip()
                if "t.me/+" in raw or "joinchat/" in raw:
                    return await msg.reply_text(
                        "⚠️ Private invite links cannot be checked directly.\nSend the Channel ID (<code>-100...</code>) or <b>forward any post</b> from your channel!",
                        parse_mode="HTML", reply_markup=cancel_kb("vb_home")
                    )
                cleaned = raw.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").split("/")[0].split()[0]
                ch_ref = int(cleaned) if cleaned.lstrip("-").isdigit() else f"@{cleaned.lstrip('@')}"
            else:
                return await msg.reply_text("❌ Send <code>@username</code>, <code>-100...</code>, or forward a channel post.", parse_mode="HTML", reply_markup=cancel_kb("vb_home"))

            ver = await msg.reply_text("📡 <b>Verifying...</b>", parse_mode="HTML")
            try:
                info = await context.bot.get_chat(ch_ref)
                me = await context.bot.get_me()
                bot_cm = await context.bot.get_chat_member(info.id, me.id)
                user_cm = await context.bot.get_chat_member(info.id, uid)
                if bot_cm.status not in ("administrator", "creator") or user_cm.status not in ("administrator", "creator"):
                    connect_url = f"https://t.me/{me.username}?startchannel=true&admin=post_messages+edit_messages+delete_messages"
                    kb = InlineKeyboardMarkup([
                        [cbtn("📢 CONNECT CHANNEL", url=connect_url, style="success")],
                        [cbtn("❌ CANCEL", callback_data="vb_home", style="danger")]
                    ])
                    return await ver.edit_text(
                        "⚠️ <b>Both you and the bot must be Admins in this channel!</b>\n\n"
                        "Tap <b>CONNECT CHANNEL</b> to add this bot as Admin, then send the channel username/ID again.",
                        parse_mode="HTML", reply_markup=kb
                    )
            except Exception:
                connect_url = f"https://t.me/{context.bot.username}?startchannel=true&admin=post_messages+edit_messages+delete_messages"
                kb = InlineKeyboardMarkup([
                    [cbtn("📢 CONNECT CHANNEL", url=connect_url, style="success")],
                    [cbtn("❌ CANCEL", callback_data="vb_home", style="danger")]
                ])
                return await ver.edit_text(
                    "⚠️ <b>Both you and the bot must be Admins in this channel!</b>\n\n"
                    "Make sure the bot is added as Admin with Post & Edit rights, then try again.",
                    parse_mode="HTML", reply_markup=kb
                )

            vb_states.pop((bot_id, uid), None)
            code = gen_code(8)
            hlabel = f"@{update.effective_user.username}" if update.effective_user.username else (update.effective_user.first_name or str(uid))
            ch_id, ch_title, ch_user = str(info.id), (info.title or str(info.id)), (info.username or "")
            db_query(
                "INSERT INTO vb_giveaways (code, bot_id, host_id, host_label, channel_id, channel_title, channel_user) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (code, bot_id, uid, hlabel, ch_id, ch_title, ch_user)
            )
            link = f"https://t.me/{context.bot.username}?start={code}"
            try:
                await context.bot.send_message(
                    chat_id=info.id,
                    text=f"🎉 <b>NEW GIVEAWAY STARTED!</b>\n\n➡️ <b>JOIN HERE:</b>\n{link}",
                    parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup([[cbtn("🎉 JOIN GIVEAWAY", url=link, style="success")]])
                )
            except TelegramError:
                pass

            kb = InlineKeyboardMarkup([
                [cbtn("⚡ MANAGE", callback_data=f"vbm_view_{code}", style="primary"),
                 cbtn("🏠 MAIN MENU", callback_data="vb_home", style="primary")]
            ])
            return await ver.edit_text(
                f"🎉 <b>GIVEAWAY CREATED!</b>\n\n"
                f"🆔 <b>ID:</b> <code>{code}</code>\n"
                f"📢 <b>Channel:</b> {html.escape(ch_title)}\n\n"
                f"🔗 <b>LINK:</b>\n<code>{link}</code>",
                parse_mode="HTML", reply_markup=kb
            )

        # 4) Host setting Contest Pic for a specific giveaway
        if state.startswith("set_gpic_"):
            code = state[9:]
            if not msg.photo:
                return await msg.reply_text("❌ Please send a Photo.", reply_markup=cancel_kb(f"vbm_view_{code}"))
            vb_states.pop((bot_id, uid), None)
            db_query("UPDATE vb_giveaways SET photo_id=? WHERE code=?", (msg.photo[-1].file_id, code))
            txt, kb = manage_single_view(code, context.bot.username)
            return await msg.reply_text(f"✅ <b>Contest Pic Saved!</b>\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        # 5) Owner-only inputs
        if not is_admin(uid):
            return

        if state == "o_ban":
            vb_states.pop((bot_id, uid), None)
            if msg.animation:
                db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
            elif msg.video:
                db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
            elif msg.photo:
                db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            else:
                return await msg.reply_text("❌ Send a Video, GIF, or Photo.", reply_markup=cancel_kb("vba_panel"))
            txt, kb = owner_panel_view()
            return await msg.reply_text(f"✅ <b>Start Banner Saved!</b>\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        if state == "o_dpic":
            if not msg.photo:
                return await msg.reply_text("❌ Please send a Photo.", reply_markup=cancel_kb("vba_panel"))
            vb_states.pop((bot_id, uid), None)
            db_query("INSERT OR REPLACE INTO vb_settings (bot_id, default_pic) VALUES (?, ?)", (bot_id, msg.photo[-1].file_id))
            txt, kb = owner_panel_view()
            return await msg.reply_text(f"✅ <b>Default Contest Pic Saved!</b>\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        if state == "o_wel" and msg.text:
            vb_states.pop((bot_id, uid), None)
            db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (msg.text, bot_id))
            txt, kb = owner_panel_view()
            return await msg.reply_text(f"✅ Welcome text updated!\n\n{txt}", parse_mode="HTML", reply_markup=kb)

        if state == "o_bcast":
            vb_states.pop((bot_id, uid), None)
            users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
            sent, failed = 0, 0
            st = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
            for (tid,) in users:
                try:
                    await context.bot.copy_message(chat_id=tid, from_chat_id=msg.chat_id, message_id=msg.message_id)
                    sent += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    failed += 1
            return await st.edit_text(f"✅ Broadcast Complete!\n✔️ Sent: {sent} | ❌ Failed: {failed}")

    app.add_handler(CommandHandler("start", vb_start))
    app.add_handler(CommandHandler(["developer", "about_developer"], vb_developer))
    app.add_handler(CommandHandler("admin", vb_admin_cmd))
    app.add_handler(CommandHandler("cancel", vb_cancel))
    app.add_handler(CallbackQueryHandler(vb_callback))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.ALL & ~filters.COMMAND, vb_messages))
