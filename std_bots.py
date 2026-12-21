import asyncio
import html
import secrets
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    ChatJoinRequestHandler, ContextTypes, filters
)
from telegram.error import TelegramError

STD_TEMPLATES = {
    "filestore": ("📁 File Store", "Upload videos/files & generate shareable links."),
    "contact":   ("💬 Live Contact", "Users message bot; owner replies privately."),
    "approver":  ("✅ Auto Approver", "Auto-approves channel/group join requests."),
    "autoreply": ("🤖 Auto-Reply", "Set custom keywords for instant replies."),
    "caption":   ("📝 Auto-Caption", "Auto-adds your footer to new channel posts."),
    "referral":  ("🎁 Refer & Earn", "Unique invite links & top inviter leaderboard."),
    "idinfo":    ("🆔 ID & Info", "Extract User ID, Channel ID & File IDs."),
}

STD_PAGES = [
    ['filestore', 'contact', 'approver', 'autoreply', 'caption', 'referral'],
    ['idinfo'],
]

STD_PREVIEWS = {
    "filestore": (
        "• <b>For Users:</b> Open your shared link to receive the file/video instantly.\n"
        "• <b>For Owner:</b> Upload any media in Admin Panel to generate instant share links, view saved files & broadcast."
    ),
    "contact": (
        "• <b>For Users:</b> Send any message or photo directly to reach the owner privately.\n"
        "• <b>For Owner:</b> Receive messages with 1-tap Reply & Block buttons without exposing your personal account."
    ),
    "approver": (
        "• <b>For Users:</b> Instant approval when requesting to join your private channel/group + welcome DM.\n"
        "• <b>For Owner:</b> Auto-grows your bot userbase & lets you broadcast to every approved member."
    ),
    "autoreply": (
        "• <b>For Users:</b> Type a keyword or tap the menu to get instant answers 24/7.\n"
        "• <b>For Owner:</b> Add/delete unlimited keyword triggers from Admin Panel."
    ),
    "caption": (
        "• <b>For Users:</b> Clean official bot screen.\n"
        "• <b>For Owner:</b> Automatically attaches your custom footer/channel tag to every new media posted in your channel."
    ),
    "referral": (
        "• <b>For Users:</b> Get a unique referral link, track invite counts & check the live leaderboard.\n"
        "• <b>For Owner:</b> Customize reward details, track users & broadcast updates."
    ),
    "idinfo": (
        "• <b>For Users:</b> Send or forward any message, channel post, or media to get exact IDs & File IDs.\n"
        "• <b>For Owner:</b> Full user stats, custom welcome & broadcast panel."
    ),
}

STD_GUIDES = {
    "filestore": (
        "📖 <b>How to Use File Store Bot</b>\n\n"
        "<b>1. Generate a File Link:</b>\n"
        "Tap <b>📤 Generate File Link</b> in this panel (or directly send any Video, Photo, Document, or APK in chat).\n\n"
        "<b>2. Share the Link:</b>\n"
        "The bot will instantly reply with a unique <code>t.me/...</code> link. Copy and post it in your channel or group.\n\n"
        "<b>3. User Experience:</b>\n"
        "Anyone who clicks that link gets the file immediately in this bot and is saved for your Broadcasts."
    ),
    "contact": (
        "📖 <b>How to Use Live Contact Bot</b>\n\n"
        "<b>1. Share Your Bot:</b>\n"
        "Put this bot link in your bio or channel.\n\n"
        "<b>2. Receive Messages:</b>\n"
        "Whenever a user sends text or a photo, it forwards to you with <b>💬 Reply</b> and <b>🚫 Block</b> buttons.\n\n"
        "<b>3. Reply Privately:</b>\n"
        "Tap <b>💬 Reply</b> and send your answer — the user receives it inside the bot without seeing your ID."
    ),
    "approver": (
        "📖 <b>How to Use Auto Approver Bot</b>\n\n"
        "<b>1. Add Bot to Channel/Group:</b>\n"
        "Add this bot as an <b>Admin</b> with <i>Invite Users</i> permission enabled.\n\n"
        "<b>2. Create Request Link:</b>\n"
        "In your channel/group settings, create an Invite Link with <b>Approve New Members</b> turned ON.\n\n"
        "<b>3. Set Welcome DM:</b>\n"
        "Tap <b>✉️ Set Approve DM</b> to customize the welcome message sent automatically after approval."
    ),
    "autoreply": (
        "📖 <b>How to Use Auto-Reply Bot</b>\n\n"
        "<b>1. Add a Keyword:</b>\n"
        "Tap <b>➕ Add Keyword</b> and send in this format:\n"
        "<code>price | VIP Plan is ₹99/month</code>\n\n"
        "<b>2. Manage Keywords:</b>\n"
        "Tap <b>📋 Keywords</b> anytime to view or delete triggers.\n\n"
        "<b>3. User Experience:</b>\n"
        "Whenever a user types <code>price</code>, the bot replies instantly."
    ),
    "caption": (
        "📖 <b>How to Use Auto-Caption Bot</b>\n\n"
        "<b>1. Set Your Caption:</b>\n"
        "Tap <b>📝 Set Caption</b> and send the footer text you want under every post.\n\n"
        "<b>2. Add Bot as Admin:</b>\n"
        "Add this bot as an Admin in your channel with <b>Edit Messages</b> permission.\n\n"
        "<b>3. Automatic Tagging:</b>\n"
        "Every new Photo, Video, or File posted in your channel will automatically get your footer added."
    ),
    "referral": (
        "📖 <b>How to Use Refer & Earn Bot</b>\n\n"
        "<b>1. Set Reward Details:</b>\n"
        "Tap <b>🎁 Edit Rewards</b> to tell users what they win for inviting friends.\n\n"
        "<b>2. Automatic Tracking:</b>\n"
        "Each user gets a unique invite link from <b>🔗 My Link</b>. Valid invites are counted automatically and shown on the Leaderboard."
    ),
    "idinfo": (
        "📖 <b>How to Use ID & Info Bot</b>\n\n"
        "<b>1. Instant Extraction:</b>\n"
        "Users simply send or forward any message, channel post, sticker, or file to get its exact IDs and File ID.\n\n"
        "<b>2. Owner Tools:</b>\n"
        "Use <b>📊 Stats</b> and <b>📢 Broadcast</b> anytime to grow and notify your audience."
    ),
}

std_states = {}  # {(bot_id, user_id): state_str}

def cbtn(text: str, callback_data: str = None, url: str = None, style: str = None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    if url:
        return InlineKeyboardButton(text, url=url, **kw)
    return InlineKeyboardButton(text, callback_data=callback_data, **kw)

async def safe_edit(q, text: str, kb: InlineKeyboardMarkup):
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

def init_std_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS std_files (
                bot_id INTEGER, code TEXT, file_id TEXT,
                media_type TEXT, caption TEXT,
                PRIMARY KEY (bot_id, code)
            )
        """)
        conn.execute("CREATE TABLE IF NOT EXISTS std_pm_blocks (bot_id INTEGER, user_id INTEGER, PRIMARY KEY (bot_id, user_id))")
        conn.execute("CREATE TABLE IF NOT EXISTS std_keywords (bot_id INTEGER, keyword TEXT, reply_text TEXT, PRIMARY KEY (bot_id, keyword))")
        conn.execute("CREATE TABLE IF NOT EXISTS std_kv (bot_id INTEGER, key TEXT, value TEXT, PRIMARY KEY (bot_id, key))")
        conn.execute("CREATE TABLE IF NOT EXISTS std_refs (bot_id INTEGER, user_id INTEGER, invited_by INTEGER DEFAULT 0, count INTEGER DEFAULT 0, PRIMARY KEY (bot_id, user_id))")
        conn.commit()

def kv_get(db_query, bot_id: int, key: str, default: str = "") -> str:
    row = db_query("SELECT value FROM std_kv WHERE bot_id=? AND key=?", (bot_id, key), one=True)
    return row[0] if row and row[0] is not None else default

def kv_set(db_query, bot_id: int, key: str, val: str):
    db_query("INSERT OR REPLACE INTO std_kv (bot_id, key, value) VALUES (?, ?, ?)", (bot_id, key, val))

def extract_id_card(msg) -> str:
    u = msg.from_user
    lines = [
        "🆔 <b>ID & Info Details</b>", "",
        f"👤 <b>Name:</b> {html.escape(u.first_name or 'User')}",
        f"🆔 <b>Your ID:</b> <code>{u.id}</code>",
        f"🔗 <b>Username:</b> {'@' + u.username if u.username else 'None'}",
        f"💬 <b>Chat ID:</b> <code>{msg.chat_id}</code> ({msg.chat.type})"
    ]
    origin = getattr(msg, "forward_origin", None)
    if origin:
        lines.extend(["", "↪️ <b>Forwarded Source:</b>"])
        chat = getattr(origin, "chat", None)
        sender = getattr(origin, "sender_user", None)
        if chat:
            lines.append(f"• <b>Title:</b> {html.escape(chat.title or 'Unknown')}")
            lines.append(f"• <b>Source ID:</b> <code>{chat.id}</code>")
            if chat.username:
                lines.append(f"• <b>Username:</b> @{chat.username}")
        elif sender:
            lines.append(f"• <b>User:</b> {html.escape(sender.first_name or 'User')}")
            lines.append(f"• <b>User ID:</b> <code>{sender.id}</code>")
        else:
            lines.append(f"• <b>Hidden Sender:</b> {html.escape(getattr(origin, 'sender_user_name', 'Hidden'))}")

    for mtype, fid in [
        ("Photo", msg.photo[-1].file_id if msg.photo else None),
        ("Video", msg.video.file_id if msg.video else None),
        ("Document", msg.document.file_id if msg.document else None),
        ("Sticker", msg.sticker.file_id if msg.sticker else None),
        ("Audio", msg.audio.file_id if msg.audio else None),
        ("Voice", msg.voice.file_id if msg.voice else None),
    ]:
        if fid:
            lines.extend(["", f"📎 <b>Media:</b> {mtype}", f"🔑 <b>File ID:</b> <code>{fid}</code>"])
            break
    return "\n".join(lines)

def attach_std_bot(app, bot_id: int, owner_id: int, template: str, helpers: dict):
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

    def admin_kb():
        rows = []
        if template == "filestore":
            rows.append([cbtn("📤 Generate File Link", callback_data="s_genlink", style="success")])
            rows.append([
                cbtn("📁 Saved Files", callback_data="s_files", style="primary"),
                cbtn("📊 Stats", callback_data="s_stats", style="primary")
            ])
        elif template == "contact":
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("🚫 Blocked List", callback_data="s_blocks", style="primary")
            ])
        elif template == "approver":
            rows.append([cbtn("✉️ Set Approve DM", callback_data="s_appdm", style="success")])
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("📢 Broadcast", callback_data="s_bcast", style="primary")
            ])
        elif template == "autoreply":
            rows.append([
                cbtn("➕ Add Keyword", callback_data="s_addkw", style="success"),
                cbtn("📋 Keywords", callback_data="s_listkw", style="primary")
            ])
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("📢 Broadcast", callback_data="s_bcast", style="primary")
            ])
        elif template == "caption":
            rows.append([cbtn("📝 Set Auto-Caption", callback_data="s_setcap", style="success")])
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("📢 Broadcast", callback_data="s_bcast", style="primary")
            ])
        elif template == "referral":
            rows.append([cbtn("🎁 Edit Rewards", callback_data="s_setrew", style="success")])
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("📢 Broadcast", callback_data="s_bcast", style="primary")
            ])
        else:
            rows.append([
                cbtn("📊 Stats", callback_data="s_stats", style="primary"),
                cbtn("📢 Broadcast", callback_data="s_bcast", style="success")
            ])

        if template in ("filestore", "contact"):
            rows.append([
                cbtn("📢 Broadcast", callback_data="s_bcast", style="success"),
                cbtn("✏️ Edit Welcome", callback_data="s_welcome", style="primary")
            ])
        else:
            rows.append([cbtn("✏️ Edit Welcome Text", callback_data="s_welcome", style="primary")])

        rows.append([cbtn("🔒 Force-Join Channels", callback_data="fsub_panel", style="primary")])
        rows.append([
            cbtn("📖 How to Use", callback_data="s_guide", style="primary"),
            cbtn("◀️ Home", callback_data="s_home", style="danger")
        ])
        return InlineKeyboardMarkup(rows)

    def build_home(user):
        uid = user.id
        fname = html.escape(user.first_name or "User")
        row = db_query("SELECT welcome_text FROM clones WHERE bot_id=?", (bot_id,), one=True)
        custom_w = row[0] if row and row[0] else ""
        main_dev = get_setting("main_dev", master_uname) or master_uname
        top = []

        # Clean, feature-only message for Normal Users (no admin instructions!)
        user_defaults = {
            "filestore": "Open any valid file link to receive your file instantly.",
            "contact":   "Send any text or photo right here to message us directly. You'll get a reply in this chat.",
            "approver":  "You're connected! Stay tuned here for updates and announcements.",
            "autoreply": "Type any keyword or tap the button below to view available options.",
            "caption":   "Welcome! Thanks for connecting with our official bot.",
            "referral":  "Share your unique invite link with friends to climb the leaderboard and earn rewards!",
            "idinfo":    "Send or forward any message, channel post, or media here to get its IDs instantly."
        }
        body = custom_w if (custom_w and not custom_w.startswith("Welcome to @")) else user_defaults.get(template, "Welcome!")

        if template == "autoreply":
            top.append([cbtn("📋 Available Keywords", callback_data="u_kws", style="primary")])
        elif template == "referral":
            top.append([
                cbtn("🔗 My Invite Link", callback_data="u_reflink", style="success"),
                cbtn("🏆 Leaderboard", callback_data="u_reflb", style="primary")
            ])
            top.append([cbtn("🎁 Rewards", callback_data="u_refrew", style="primary")])

        if is_admin(uid):
            top.append([cbtn("⚙️ Owner Admin Panel", callback_data="s_admin", style="danger")])

        text = f"👋 <b>Hello {fname}!</b>\n\n{body}"
        return text, (InlineKeyboardMarkup(top) if top else None)

    async def s_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        std_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        args = context.args or []

        if template == "filestore" and args and args[0].startswith("f_"):
            code = args[0][2:]
            f = db_query("SELECT file_id, media_type, caption FROM std_files WHERE bot_id=? AND code=?", (bot_id, code), one=True)
            if not f:
                return await update.message.reply_text("❌ This file link is invalid or expired.")
            fid, mtype, cap = f
            send_fn = {
                "photo": update.message.reply_photo,
                "video": update.message.reply_video,
                "document": update.message.reply_document,
                "audio": update.message.reply_audio,
                "voice": update.message.reply_voice,
            }.get(mtype)
            if send_fn:
                return await send_fn(fid, caption=cap or None)

        if template == "referral":
            exists = db_query("SELECT 1 FROM std_refs WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
            if not exists:
                inv_id = 0
                if args and args[0].startswith("ref_") and args[0][4:].isdigit():
                    cand = int(args[0][4:])
                    if cand != uid:
                        inv_id = cand
                db_query("INSERT OR IGNORE INTO std_refs (bot_id, user_id, invited_by, count) VALUES (?, ?, ?, 0)", (bot_id, uid, inv_id))
                if inv_id:
                    db_query("INSERT OR IGNORE INTO std_refs (bot_id, user_id, invited_by, count) VALUES (?, ?, 0, 0)", (bot_id, inv_id))
                    db_query("UPDATE std_refs SET count = count + 1 WHERE bot_id=? AND user_id=?", (bot_id, inv_id))
                    cnt = db_query("SELECT count FROM std_refs WHERE bot_id=? AND user_id=?", (bot_id, inv_id), one=True)[0]
                    try:
                        await context.bot.send_message(
                            chat_id=inv_id,
                            text=f"🎉 <b>New Referral!</b>\n<b>{html.escape(update.effective_user.first_name or 'Someone')}</b> joined via your link.\n👥 Total Invites: <b>{cnt}</b>",
                            parse_mode="HTML"
                        )
                    except TelegramError:
                        pass

        text, kb = build_home(update.effective_user)
        await send_start(update.message, bot_id, text, kb)

    async def s_admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update.effective_user.id):
            return await update.message.reply_text("❌ Access denied. Owner only.")
        title = STD_TEMPLATES.get(template, ("Standard Bot", ""))[0]
        await update.message.reply_text(
            f"⚙️ <b>Owner Admin Panel</b>\n🤖 Bot Type: <b>{title}</b>\n\n👇 Choose an action (tap <b>📖 How to Use</b> if you need setup help):",
            parse_mode="HTML", reply_markup=admin_kb()
        )

    async def s_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        std_states.pop((bot_id, update.effective_user.id), None)
        await update.message.reply_text("✅ Cancelled.")

    async def s_developer(update: Update, context: ContextTypes.DEFAULT_TYPE):
        main_dev = get_setting("main_dev", master_uname) or master_uname
        txt = (
            f"👨‍💻 <b>About Developer</b>\n\n"
            f"⚡ <b>Powered By:</b> @{master_uname}\n"
            f"👑 <b>Main Developer:</b> @{main_dev}\n\n"
            f"Want to create a Telegram bot just like this? Tap below to clone one for free or message the developer directly."
        )
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def s_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        uid = q.from_user.id
        await q.answer()

        if q.data == "s_home":
            std_states.pop((bot_id, uid), None)
            text, kb = build_home(q.from_user)
            return await render_start(q, bot_id, text, kb)

        if q.data == "c_contact_dev":
            std_states[(bot_id, uid)] = "contact_dev"
            kb = InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data="s_home", style="danger")]])
            return await safe_edit(q, "💬 <b>Message Developer</b>\n\nWrite your message or send a photo below. The Developer will reply right here.", kb)

        if q.data == "u_kws" and template == "autoreply":
            rows = db_query("SELECT keyword FROM std_keywords WHERE bot_id=? ORDER BY keyword", (bot_id,), fetch=True)
            txt = "📋 <b>Available Keywords:</b>\n\n" + ("\n".join(f"• <code>{html.escape(r[0])}</code>" for r in rows) if rows else "No keywords available yet.")
            return await safe_edit(q, txt, InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="s_home", style="danger")]]))

        if q.data == "u_reflink" and template == "referral":
            db_query("INSERT OR IGNORE INTO std_refs (bot_id, user_id, invited_by, count) VALUES (?, ?, 0, 0)", (bot_id, uid))
            cnt = db_query("SELECT count FROM std_refs WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)[0]
            link = f"https://t.me/{context.bot.username}?start=ref_{uid}"
            return await safe_edit(q, f"🔗 <b>Your Personal Invite Link</b>\n\n<code>{link}</code>\n\n👥 <b>Total Invites:</b> {cnt}", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="s_home", style="danger")]]))

        if q.data == "u_reflb" and template == "referral":
            top = db_query("SELECT user_id, count FROM std_refs WHERE bot_id=? AND count > 0 ORDER BY count DESC LIMIT 10", (bot_id,), fetch=True)
            lines = [f"{i+1}. <code>{u}</code> — <b>{c}</b> invites" for i, (u, c) in enumerate(top)]
            return await safe_edit(q, "🏆 <b>Top Inviters</b>\n\n" + ("\n".join(lines) if lines else "No referrals yet."), InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="s_home", style="danger")]]))

        if q.data == "u_refrew" and template == "referral":
            rew = kv_get(db_query, bot_id, "ref_reward", "Invite friends with your unique link to earn rewards!")
            return await safe_edit(q, f"🎁 <b>Referral Rewards</b>\n\n{html.escape(rew)}", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="s_home", style="danger")]]))

        if not is_admin(uid):
            return

        if q.data in ("s_admin", "s_done_up"):
            std_states.pop((bot_id, uid), None)
            title = STD_TEMPLATES.get(template, ("Standard Bot", ""))[0]
            return await safe_edit(q, f"⚙️ <b>Owner Admin Panel</b>\n🤖 Bot Type: <b>{title}</b>\n\n👇 Choose an action:", admin_kb())

        if q.data == "s_guide":
            guide = STD_GUIDES.get(template, "Use the panel buttons to manage your bot.")
            return await safe_edit(q, guide, InlineKeyboardMarkup([[cbtn("◀️ Back to Panel", callback_data="s_admin", style="danger")]]))

        if q.data == "s_stats":
            cnt = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
            extra = ""
            if template == "filestore":
                fc = db_query("SELECT COUNT(*) FROM std_files WHERE bot_id=?", (bot_id,), one=True)[0]
                extra = f"\n📁 Total Stored Files: <b>{fc}</b>"
            return await safe_edit(q, f"📊 <b>Bot Statistics</b>\n\n👥 Total Users: <b>{cnt}</b>{extra}", InlineKeyboardMarkup([[cbtn("◀️ Back", callback_data="s_admin", style="danger")]]))

        if q.data == "s_bcast":
            std_states[(bot_id, uid)] = "bcast"
            return await q.message.reply_text("📢 Send the message (text, photo, or video) to broadcast to all users.\nSend /cancel to abort.")

        if q.data == "s_welcome":
            std_states[(bot_id, uid)] = "welcome"
            return await q.message.reply_text("✏️ Send your custom welcome message for normal users.\nSend /cancel to abort.")

        if q.data == "s_genlink" and template == "filestore":
            std_states[(bot_id, uid)] = "upload_file"
            kb = InlineKeyboardMarkup([[cbtn("✅ Done Uploading", callback_data="s_done_up", style="danger")]])
            return await safe_edit(
                q,
                "📤 <b>File Link Generator Active</b>\n\n"
                "Send or forward any <b>Video, Photo, Document, APK, or Audio</b> right now.\n"
                "• The bot will reply with a shareable link for every file you send.\n"
                "• Tap <b>Done Uploading</b> when finished.",
                kb
            )

        if q.data == "s_files" and template == "filestore":
            rows = db_query("SELECT code, media_type FROM std_files WHERE bot_id=? LIMIT 15", (bot_id,), fetch=True)
            lines = [f"• [{m.upper()}] <code>https://t.me/{context.bot.username}?start=f_{c}</code>" for c, m in rows]
            txt = f"📁 <b>Saved Files ({len(rows)})</b>\n\n" + ("\n".join(lines) if lines else "No files saved yet. Tap Generate File Link below!")
            kb = InlineKeyboardMarkup([
                [cbtn("📤 Generate New Link", callback_data="s_genlink", style="success")],
                [cbtn("◀️ Back", callback_data="s_admin", style="danger")]
            ])
            return await safe_edit(q, txt, kb)

        if q.data == "s_blocks" and template == "contact":
            cnt = db_query("SELECT COUNT(*) FROM std_pm_blocks WHERE bot_id=?", (bot_id,), one=True)[0]
            kb = InlineKeyboardMarkup([
                [cbtn("🔓 Unblock All", callback_data="s_unblk_all", style="success"),
                 cbtn("◀️ Back", callback_data="s_admin", style="danger")]
            ])
            return await safe_edit(q, f"🚫 <b>Blocked Users:</b> {cnt}", kb)

        if q.data == "s_unblk_all" and template == "contact":
            db_query("DELETE FROM std_pm_blocks WHERE bot_id=?", (bot_id,))
            return await safe_edit(q, "✅ All users have been unblocked.", admin_kb())

        if q.data.startswith("pm_rep_") and template == "contact":
            target = q.data.split("_")[2]
            std_states[(bot_id, uid)] = f"pm_rep_{target}"
            return await q.message.reply_text(f"💬 Send your reply to user <code>{target}</code> (or /cancel):", parse_mode="HTML")

        if q.data.startswith("pm_blk_") and template == "contact":
            target = int(q.data.split("_")[2])
            db_query("INSERT OR IGNORE INTO std_pm_blocks (bot_id, user_id) VALUES (?, ?)", (bot_id, target))
            return await q.message.reply_text(f"🚫 User <code>{target}</code> blocked.", parse_mode="HTML")

        if q.data == "s_appdm" and template == "approver":
            std_states[(bot_id, uid)] = "set_appdm"
            cur = kv_get(db_query, bot_id, "approver_welcome", "Default approve message")
            return await q.message.reply_text(f"✉️ <b>Set Auto-Approve DM</b>\nCurrent: <i>{html.escape(cur)}</i>\n\nSend the new DM text (or /cancel):", parse_mode="HTML")

        if q.data == "s_addkw" and template == "autoreply":
            std_states[(bot_id, uid)] = "add_kw"
            return await q.message.reply_text("➕ Send in format:\n<code>keyword | Your automatic reply</code>", parse_mode="HTML")

        if q.data == "s_listkw" and template == "autoreply":
            rows = db_query("SELECT keyword FROM std_keywords WHERE bot_id=? ORDER BY keyword LIMIT 20", (bot_id,), fetch=True)
            btns = []
            for i in range(0, len(rows), 2):
                btns.append([cbtn(f"🗑 {r[0][:18]}", callback_data=f"dkw_{r[0][:40]}", style="danger") for r in rows[i:i+2]])
            btns.append([cbtn("◀️ Back", callback_data="s_admin", style="primary")])
            return await safe_edit(q, f"📋 <b>Saved Keywords ({len(rows)})</b>\nTap any keyword to delete:", InlineKeyboardMarkup(btns))

        if q.data.startswith("dkw_") and template == "autoreply":
            kw = q.data[4:]
            db_query("DELETE FROM std_keywords WHERE bot_id=? AND keyword=?", (bot_id, kw))
            return await safe_edit(q, f"🗑 Deleted keyword <code>{html.escape(kw)}</code>.", admin_kb())

        if q.data == "s_setcap" and template == "caption":
            std_states[(bot_id, uid)] = "set_cap"
            cur = kv_get(db_query, bot_id, "auto_caption", "Not Set")
            return await q.message.reply_text(f"📝 <b>Set Auto-Caption</b>\nCurrent: <i>{html.escape(cur)}</i>\n\nSend new caption footer (or <code>off</code> to disable):", parse_mode="HTML")

        if q.data == "s_setrew" and template == "referral":
            std_states[(bot_id, uid)] = "set_rew"
            return await q.message.reply_text("🎁 Send the new Referral Rewards text (or /cancel):")

    async def s_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user:
            return
        uid = update.effective_user.id
        state = std_states.get((bot_id, uid))

        # 1) Live Developer Chat (for everyone)
        if state == "contact_dev":
            std_states.pop((bot_id, uid), None)
            pbytes = None
            txt = msg.caption if msg.photo else (msg.text or "")
            if msg.photo:
                f = await msg.photo[-1].get_file()
                pbytes = bytes(await f.download_as_bytearray())
            elif not txt:
                return await msg.reply_text("❌ Please send text or a photo.")
            await forward_to_owners(bot_id, context.bot.username, update.effective_user, txt, pbytes)
            return await msg.reply_text("✅ <b>Message sent!</b> The Developer will reply right here soon.", parse_mode="HTML")

        # 2) File Store Upload (works both in upload_file mode AND directly in chat for owner)
        if template == "filestore" and is_admin(uid) and state in (None, "upload_file"):
            media_opts = [
                ("photo", msg.photo[-1].file_id if msg.photo else None),
                ("video", msg.video.file_id if msg.video else None),
                ("document", msg.document.file_id if msg.document else None),
                ("audio", msg.audio.file_id if msg.audio else None),
                ("voice", msg.voice.file_id if msg.voice else None),
            ]
            for mtype, fid in media_opts:
                if fid:
                    code = secrets.token_urlsafe(5)
                    db_query("INSERT INTO std_files (bot_id, code, file_id, media_type, caption) VALUES (?, ?, ?, ?, ?)",
                             (bot_id, code, fid, mtype, msg.caption or ""))
                    link = f"https://t.me/{context.bot.username}?start=f_{code}"
                    kb = InlineKeyboardMarkup([
                        [cbtn("🔗 Test Link", url=link, style="success"),
                         cbtn("📁 All Files", callback_data="s_files", style="primary")],
                        [cbtn("✅ Done Uploading", callback_data="s_done_up", style="danger")]
                    ])
                    return await msg.reply_text(
                        f"✅ <b>File Link Generated!</b>\n\n"
                        f"📎 <b>Type:</b> {mtype.title()}\n"
                        f"🔗 <b>Share Link (Tap to Copy):</b>\n<code>{link}</code>\n\n"
                        f"💡 Send more files to generate more links, or tap <b>Done Uploading</b>.",
                        parse_mode="HTML", reply_markup=kb
                    )
            if state == "upload_file":
                return await msg.reply_text("❌ Please send a Photo, Video, Document, APK, or Audio (or tap Done).")

        # 3) Other Owner Admin States
        if state and is_admin(uid):
            std_states.pop((bot_id, uid), None)

            if state == "welcome" and msg.text:
                db_query("UPDATE clones SET welcome_text=? WHERE bot_id=?", (msg.text, bot_id))
                return await msg.reply_text("✅ Welcome message updated!", reply_markup=admin_kb())

            if state == "bcast":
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

            if state.startswith("pm_rep_"):
                tid = int(state.split("_")[2])
                try:
                    if msg.text:
                        await context.bot.send_message(chat_id=tid, text=f"📩 <b>Reply:</b>\n\n{html.escape(msg.text)}", parse_mode="HTML")
                    else:
                        await context.bot.copy_message(chat_id=tid, from_chat_id=msg.chat_id, message_id=msg.message_id)
                    return await msg.reply_text("✅ Reply delivered!")
                except Exception as e:
                    return await msg.reply_text(f"❌ Failed: {e}")

            if state == "set_appdm" and msg.text:
                kv_set(db_query, bot_id, "approver_welcome", msg.text)
                return await msg.reply_text("✅ Auto-Approve DM saved!", reply_markup=admin_kb())

            if state == "add_kw" and msg.text:
                if "|" not in msg.text:
                    return await msg.reply_text("❌ Use format: <code>keyword | reply text</code>", parse_mode="HTML")
                kw, rep = [x.strip() for x in msg.text.split("|", 1)]
                db_query("INSERT OR REPLACE INTO std_keywords (bot_id, keyword, reply_text) VALUES (?, ?, ?)", (bot_id, kw.lower(), rep))
                return await msg.reply_text(f"✅ Saved keyword: <code>{html.escape(kw.lower())}</code>", parse_mode="HTML", reply_markup=admin_kb())

            if state == "set_cap" and msg.text:
                val = "" if msg.text.strip().lower() == "off" else msg.text
                kv_set(db_query, bot_id, "auto_caption", val)
                return await msg.reply_text("🗑 Auto-Caption disabled." if not val else "✅ Auto-Caption saved!", reply_markup=admin_kb())

            if state == "set_rew" and msg.text:
                kv_set(db_query, bot_id, "ref_reward", msg.text)
                return await msg.reply_text("✅ Rewards text updated!", reply_markup=admin_kb())
            return

        # 4) Normal User Live Behavior
        if template == "contact" and not is_admin(uid):
            if db_query("SELECT 1 FROM std_pm_blocks WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True):
                return await msg.reply_text("🚫 You are blocked from messaging this bot.")
            uname = f"@{update.effective_user.username}" if update.effective_user.username else "No Username"
            fname = html.escape(update.effective_user.first_name or "User")
            kb = InlineKeyboardMarkup([[
                cbtn("💬 Reply", callback_data=f"pm_rep_{uid}", style="success"),
                cbtn("🚫 Block", callback_data=f"pm_blk_{uid}", style="danger")
            ]])
            try:
                if msg.text:
                    await context.bot.send_message(
                        chat_id=owner_id,
                        text=f"📩 <b>New User Message</b>\n👤 {fname} ({uname}) | <code>{uid}</code>\n━━━━━━━━━━\n{html.escape(msg.text)}",
                        parse_mode="HTML", reply_markup=kb
                    )
                else:
                    await context.bot.copy_message(chat_id=owner_id, from_chat_id=msg.chat_id, message_id=msg.message_id)
                    await context.bot.send_message(chat_id=owner_id, text=f"☝️ From {fname} ({uname}) | <code>{uid}</code>", parse_mode="HTML", reply_markup=kb)
                await msg.reply_text("✅ Message delivered! You will get a reply soon.")
            except TelegramError:
                await msg.reply_text("❌ Could not deliver right now.")

        elif template == "autoreply" and msg.text:
            row = db_query("SELECT reply_text FROM std_keywords WHERE bot_id=? AND keyword=?", (bot_id, msg.text.strip().lower()), one=True)
            if row:
                await msg.reply_text(row[0])

        elif template == "idinfo":
            await msg.reply_text(extract_id_card(msg), parse_mode="HTML")

    async def on_join_req(update: Update, context: ContextTypes.DEFAULT_TYPE):
        req = update.chat_join_request
        if not req:
            return
        try:
            await req.approve()
            db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, req.from_user.id))
            dm = kv_get(db_query, bot_id, "approver_welcome", f"✅ Your request to join {req.chat.title} has been approved! Welcome!")
            await context.bot.send_message(chat_id=req.from_user.id, text=dm)
        except TelegramError:
            pass

    async def on_channel_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
        post = update.channel_post
        if not post:
            return
        cap = kv_get(db_query, bot_id, "auto_caption", "")
        if not cap:
            return
        base = post.caption or ""
        new_cap = f"{base}\n\n{cap}".strip() if base else cap
        try:
            await post.edit_caption(caption=new_cap[:1024])
        except TelegramError:
            pass

    app.add_handler(CommandHandler("start", s_start))
    app.add_handler(CommandHandler(["developer", "about_developer"], s_developer))
    app.add_handler(CommandHandler("admin", s_admin_cmd))
    app.add_handler(CommandHandler("cancel", s_cancel))
    app.add_handler(CallbackQueryHandler(s_callback))
    if template == "approver":
        app.add_handler(ChatJoinRequestHandler(on_join_req))
    if template == "caption":
        app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST & (filters.PHOTO | filters.VIDEO | filters.Document.ALL | filters.AUDIO), on_channel_post))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND & ~filters.UpdateType.CHANNEL_POST, s_messages))
