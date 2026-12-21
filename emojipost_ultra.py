import asyncio, html, json, random, re, sqlite3, string, time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
ep_states, ep_drafts, ep_last_pid = {}, {}, {}

DEF_TEXT_EM = [
    "5303040006347046717", "5303548912726982102", "6154631793787015439", "5870568528049868382",
    "6154603635981423575", "5267394977540889773", "5870619152829386951", "6154729229415093721",
    "6154590274338166128", "6154565990593073474", "6154314868150243661", "6154659543570714696",
    "6154635564768300782", "5267102967009402987", "5303178192624823421", "5337310516769467285",
]
DEF_BTN_EM = [
    "5213285132709929474", "5303040006347046717", "6154631793787015439",
    "5870568528049868382", "6154729229415093721", "6154635564768300782", "6154718341672997377",
]
EMOJI_RE = re.compile("[\U0001f000-\U0001faf8\u2600-\u27bf\U0001f900-\U0001f9ff\U0001f600-\U0001f64f\U0001f300-\U0001f5ff\U0001f680-\U0001f6ff]")
_SC_MAP = str.maketrans("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ", "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")

def sc(t: str) -> str:
    return (t or "").translate(_SC_MAP)

def cbtn(text, callback_data=None, url=None, style=None, icon=None):
    ak = {}
    if style: ak["style"] = style
    if icon: ak["icon_custom_emoji_id"] = str(icon)
    kw = {"api_kwargs": ak} if ak else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def init_emojipost_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS ep_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT 'HAMII EMOJI POST PRO',
            text_emojis TEXT DEFAULT '', btn_emojis TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS ep_posts (
            post_id TEXT, bot_id INTEGER, user_id INTEGER,
            content TEXT, entities_json TEXT, buttons_json TEXT,
            photo_id TEXT DEFAULT '', created_at INTEGER,
            PRIMARY KEY (bot_id, post_id)
        );
        CREATE TABLE IF NOT EXISTS ep_chans (
            bot_id INTEGER, user_id INTEGER, chat_id TEXT, title TEXT,
            PRIMARY KEY (bot_id, user_id, chat_id)
        );
        """)
        conn.commit()

def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2

def convert_emojis(msg, pool: list):
    src = msg.text or msg.caption or ""
    orig = list(msg.entities or msg.caption_entities or [])
    shuffled = list(pool or DEF_TEXT_EM)
    random.shuffle(shuffled)
    out, ents, omap = "", [], {}
    old_o = new_o = idx = 0
    last_id = None
    for ch in src:
        omap[old_o] = new_o
        cl = _u16(ch)
        if ch == "\ufe0f":
            old_o += cl
            continue
        if EMOJI_RE.match(ch):
            eid = shuffled[idx % len(shuffled)]; idx += 1
            if len(shuffled) > 1 and eid == last_id:
                eid = shuffled[idx % len(shuffled)]; idx += 1
            last_id = eid
            ph = "✨"; pl = _u16(ph)
            ents.append({"type": "custom_emoji", "offset": new_o, "length": pl, "custom_emoji_id": str(eid)})
            out += ph; old_o += cl; new_o += pl
        else:
            out += ch; old_o += cl; new_o += cl
    omap[old_o] = new_o
    for e in orig:
        if e.type == "custom_emoji": continue
        ns, ne = omap.get(e.offset), omap.get(e.offset + e.length)
        if ns is not None and ne is not None and ne > ns:
            ents.append({"type": e.type, "offset": ns, "length": ne - ns, "url": e.url, "language": e.language})
    return out, ents

def _load_ents(js: str):
    out = []
    for d in json.loads(js or "[]"):
        kw = {"type": d["type"], "offset": int(d["offset"]), "length": int(d["length"])}
        if d.get("url"): kw["url"] = d["url"]
        if d.get("language"): kw["language"] = d["language"]
        if d.get("custom_emoji_id"): kw["custom_emoji_id"] = str(d["custom_emoji_id"])
        out.append(MessageEntity(**kw))
    return out

def _build_post_kb(buttons: list, with_icons: bool = True, with_style: bool = True):
    if not buttons: return None
    return InlineKeyboardMarkup([
        [cbtn(b["name"], url=b["url"], style=b.get("style") if with_style else None, icon=b.get("icon") if with_icons else None)]
        for b in buttons
    ])

async def send_rich_post(bot, chat_id, content: str, ents_json: str, btns_json: str, photo_id: str = ""):
    ents = _load_ents(ents_json); btns = json.loads(btns_json or "[]")
    last_err = "Failed"
    for use_ic, use_st in ((True, True), (False, True), (False, False)):
        kb = _build_post_kb(btns, with_icons=use_ic, with_style=use_st)
        try:
            if photo_id:
                await bot.send_photo(chat_id, photo=photo_id, caption=content, caption_entities=ents, reply_markup=kb)
            else:
                await bot.send_message(chat_id, text=content, entities=ents, reply_markup=kb)
            return True, ""
        except TelegramError as e:
            last_err = str(e)
            if not any(w in last_err.lower() for w in ("emoji", "style", "button")):
                return False, last_err
    return False, last_err

def attach_emojipost_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer = helpers["footer"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, text_emojis, btn_emojis FROM ep_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO ep_cfg (bot_id, text_emojis, btn_emojis) VALUES (?, ?, ?)", (bot_id, json.dumps(DEF_TEXT_EM), json.dumps(DEF_BTN_EM)))
            return {"name": "HAMII EMOJI POST PRO", "te": list(DEF_TEXT_EM), "be": list(DEF_BTN_EM)}
        te = json.loads(r[1]) if r[1] else list(DEF_TEXT_EM)
        be = json.loads(r[2]) if r[2] else list(DEF_BTN_EM)
        return {"name": r[0] or "HAMII EMOJI POST PRO", "te": te, "be": be}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def main_kb(uid: int):
        rows = [
            [cbtn(f"✨ {sc('MAKE POST')}", "ep_make", style="success")],
            [cbtn(f"🔗 {sc('CONNECT CHANNEL')}", "ep_conn", style="primary"), cbtn(f"📂 {sc('MY POSTS')}", "ep_recent", style="primary")],
            [cbtn(f"📖 {sc('GUIDE')}", "ep_guide", style="primary")],
        ]
        if is_admin(uid): rows.append([cbtn(f"👑 {sc('ADMIN PANEL')}", "epa_panel", style="danger")])
        return InlineKeyboardMarkup(rows)

    def home_txt():
        cfg = get_cfg()
        return (
            f"👑 <b>{sc('WELCOME TO ' + cfg['name'])}</b>\n\n"
            f"✨ <b>{sc('Direct post banao, animated custom emojis + color buttons lagao aur 1-tap mein channel par post karo!')}</b>\n\n"
            f"⚡ <b>{sc('CODED & POWERED BY HAMII FORGE')}</b> • @{master_uname}"
        )

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        pc = db_query("SELECT COUNT(*) FROM ep_posts WHERE bot_id=?", (bot_id,), one=True)[0]
        cc = db_query("SELECT COUNT(*) FROM ep_chans WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = f"👑 <b>{sc('EMOJI POST PRO — ADMIN')}</b>\n\n👥 {uc} | 📝 Posts: {pc} | 📢 Channels: {cc}\n✨ Text Emojis: {len(cfg['te'])} | 🔘 Btn Emojis: {len(cfg['be'])}"
        kb = InlineKeyboardMarkup([
            [cbtn("➕ Add Text Emojis", "epa_addt", style="success"), cbtn("➕ Add Btn Emojis", "epa_addb", style="success")],
            [cbtn("📋 Text Emojis", "epa_lstt", style="primary"), cbtn("📋 Btn Emojis", "epa_lstb", style="primary")],
            [cbtn("🗑 Remove Emoji", "epa_rmem", style="danger"), cbtn("🧹 Clear Posts", "epa_clrp", style="danger")],
            [cbtn("🏷 Bot Name", "epa_name", style="primary"), cbtn("🖼 Start Banner", "epa_ban", style="primary")],
            [cbtn("📢 Broadcast", "epa_bc", style="success"), cbtn("🔒 Force-Join", "fsub_panel", style="primary")],
            [cbtn("🏠 Main Menu", "ep_home", style="danger")],
        ])
        return txt, kb

    async def ask_btn_choice(msg, uid: int):
        d = ep_drafts.get((bot_id, uid))
        if not d: return
        cnt = len(d["btns"])
        kb = InlineKeyboardMarkup([
            [cbtn(f"➕ {sc('ADD COLOR BUTTON')}", "ep_addb", style="primary")],
            [cbtn(f"🚀 {sc('PREVIEW & POST NOW')}", "ep_fin", style="success")],
            [cbtn("❌ Cancel", "ep_home", style="danger")],
        ])
        note = f"Buttons Added: <b>{cnt}</b>" if cnt else "Button lagana optional hai — bina button ke bhi seedha post kar sakte ho!"
        await msg.reply_html(f"🎨 <b>{sc('POST ALMOST READY!')}</b>\n\n{note}", reply_markup=kb)

    async def show_publish_panel(msg, uid: int, pid: str):
        ep_last_pid[(bot_id, uid)] = pid
        chs = db_query("SELECT chat_id, title FROM ep_chans WHERE bot_id=? AND user_id=?", (bot_id, uid), fetch=True)
        rows = [[cbtn(f"🚀 Post to {t[:24]}", f"ep_go_{pid}_{c}", style="success")] for c, t in chs]
        rows.append([cbtn(f"🔗 {sc('CONNECT NEW CHANNEL')}", "ep_conn", style="primary")])
        rows.append([cbtn(f"✨ {sc('NEW POST')}", "ep_make", style="primary"), cbtn("🏠 Menu", "ep_home", style="danger")])
        txt = f"📢 <b>{sc('TAP ANY CHANNEL BELOW TO POST DIRECTLY:')}</b>" if chs else f"📢 <b>{sc('POST READY!')}</b>\n\nAbhi koi channel connected nahi hai — <b>CONNECT NEW CHANNEL</b> dabao (bot ko channel mein Admin banana zaroori hai) aur seedha post karo!"
        await msg.reply_html(txt, reply_markup=InlineKeyboardMarkup(rows))

    async def finalize(msg, uid: int, bot):
        d = ep_drafts.pop((bot_id, uid), None); ep_states.pop((bot_id, uid), None)
        if not d: return
        pid = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
        ej, bj = json.dumps(d["ents"]), json.dumps(d["btns"])
        db_query("INSERT OR REPLACE INTO ep_posts (post_id, bot_id, user_id, content, entities_json, buttons_json, photo_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (pid, bot_id, uid, d["content"], ej, bj, d.get("photo", ""), int(time.time())))
        await msg.reply_html(f"👀 <b>{sc('POST PREVIEW:')}</b>")
        await send_rich_post(bot, msg.chat_id, d["content"], ej, bj, d.get("photo", ""))
        await show_publish_panel(msg, uid, pid)

    async def ep_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        ep_states.pop((bot_id, uid), None); ep_drafts.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = home_txt(), main_kb(uid); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_html(txt, reply_markup=kb)

    async def ep_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view(); await update.message.reply_html(txt, reply_markup=kb)

    async def ep_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_html(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Coded By:</b> HAMII FORGE (@hamiitech)\n🤖 <b>Cloner:</b> @{master_uname}\n👑 <b>Dev:</b> @{md}", reply_markup=footer(colored=True, in_bot_dev=True))

    async def ep_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "ep_home":
            ep_states.pop((bot_id, uid), None); ep_drafts.pop((bot_id, uid), None)
            txt, kb = home_txt(), main_kb(uid); bt, bid = get_banner()
            if render_start: return await render_start(q, bot_id, txt, kb, bt, bid)
            return await q.message.reply_html(txt, reply_markup=kb)
        if data == "ep_guide":
            return await q.message.reply_html(f"📖 <b>{sc('SIMPLE 3-STEP GUIDE:')}</b>\n\n1. <b>CONNECT CHANNEL:</b> Bot ko channel mein Admin banao aur <code>@channel</code> bhej do.\n2. <b>MAKE POST:</b> Text (ya Photo+Caption) bhejo → normal emojis animated ban jayenge → chahe toh color button add karo.\n3. <b>1-TAP POST:</b> Preview ke neeche apne channel par tap karo — seedha post ho jayega!", reply_markup=main_kb(uid))
        if data == "ep_make":
            ep_states[(bot_id, uid)] = "post_txt"; ep_drafts.pop((bot_id, uid), None)
            return await q.message.reply_html(f"📝 <b>{sc('SEND YOUR POST TEXT (OR PHOTO WITH CAPTION):')}</b>\n<i>Normal emojis automatically animated custom emojis ban jayenge!</i>", reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "ep_home", style="danger")]]))
        if data == "ep_med_y":
            ep_states[(bot_id, uid)] = "post_pic"
            return await q.message.reply_html(f"🖼 <b>{sc('SEND THE PHOTO NOW:')}</b>", reply_markup=InlineKeyboardMarkup([[cbtn("⏭ Skip Photo", "ep_med_n", style="primary")]]))
        if data == "ep_med_n":
            ep_states.pop((bot_id, uid), None)
            return await ask_btn_choice(q.message, uid)
        if data == "ep_addb":
            if (bot_id, uid) not in ep_drafts: return await q.message.reply_text("❌ Draft expired. Tap MAKE POST again.")
            ep_states[(bot_id, uid)] = "btn_name"
            return await q.message.reply_html(f"🔘 <b>{sc('ENTER BUTTON NAME (e.g. Join Channel):')}</b>", reply_markup=InlineKeyboardMarkup([[cbtn("🚀 Skip & Post Now", "ep_fin", style="success")]]))
        if data == "ep_fin":
            return await finalize(q.message, uid, context.bot)
        if data.startswith("ep_col_"):
            st_val = data[7:]; d = ep_drafts.get((bot_id, uid))
            if not d: return
            b = {"name": d.pop("bn"), "url": d.pop("bu"), "icon": d.pop("bi")}
            if st_val != "none": b["style"] = st_val
            d["btns"].append(b)
            return await ask_btn_choice(q.message, uid)
        if data == "ep_conn":
            ep_states[(bot_id, uid)] = "conn_ch"
            return await q.message.reply_html(f"📢 <b>{sc('FORWARD ANY CHANNEL POST OR SEND @username:')}</b>\n<i>(Bot ko channel mein Admin zaroor banayein)</i>", reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "ep_home", style="danger")]]))
        if data == "ep_recent":
            rows = db_query("SELECT post_id, content FROM ep_posts WHERE bot_id=? AND user_id=? ORDER BY created_at DESC LIMIT 8", (bot_id, uid), fetch=True)
            if not rows: return await q.message.reply_html("📭 Abhi koi post nahi bana. <b>MAKE POST</b> dabao!", reply_markup=main_kb(uid))
            btns = [[cbtn(f"📝 {(c or 'Post')[:26]}", f"ep_pub_{pid}", style="primary")] for pid, c in rows]
            btns.append([cbtn("🏠 Main Menu", "ep_home", style="danger")])
            return await q.message.reply_html(f"📂 <b>{sc('YOUR RECENT POSTS (TAP TO PUBLISH):')}</b>", reply_markup=InlineKeyboardMarkup(btns))
        if data.startswith("ep_pub_"):
            pid = data[7:]
            p = db_query("SELECT content, entities_json, buttons_json, photo_id FROM ep_posts WHERE bot_id=? AND post_id=?", (bot_id, pid), one=True)
            if not p: return await q.message.reply_text("❌ Post not found!")
            await send_rich_post(context.bot, q.message.chat_id, p[0], p[1], p[2], p[3])
            return await show_publish_panel(q.message, uid, pid)
        if data.startswith("ep_go_"):
            _, _, pid, cid = data.split("_", 3)
            p = db_query("SELECT content, entities_json, buttons_json, photo_id FROM ep_posts WHERE bot_id=? AND post_id=?", (bot_id, pid), one=True)
            if not p: return await q.message.reply_text("❌ Post not found!")
            target = int(cid) if cid.lstrip("-").isdigit() else cid
            ok, err = await send_rich_post(context.bot, target, p[0], p[1], p[2], p[3])
            kb = InlineKeyboardMarkup([[cbtn(f"✨ {sc('MAKE NEW POST')}", "ep_make", style="success"), cbtn("🏠 Menu", "ep_home", style="primary")]])
            if ok: return await q.message.edit_text(f"✅ <b>{sc('POST PUBLISHED TO CHANNEL!')}</b>\n⚡ <i>Powered by HAMII FORGE • @hamiitech</i>", parse_mode="HTML", reply_markup=kb)
            return await q.message.reply_html(f"❌ Publish failed: <code>{html.escape(err)}</code>\n<i>Check bot is Admin (Post Messages) in channel.</i>")

        if not is_admin(uid): return
        if data in ("epa_panel", "ua_panel"): ep_states.pop((bot_id, uid), None); txt, kb = admin_view(); return await q.message.reply_html(txt, reply_markup=kb)
        if data in ("epa_lstt", "epa_lstb"):
            cfg = get_cfg(); lst = cfg["te"] if data == "epa_lstt" else cfg["be"]
            return await q.message.reply_html(f"📋 <b>Emojis ({len(lst)}):</b>\n" + ("\n".join(f"• <code>{x}</code>" for x in lst[:60]) or "None"), reply_markup=InlineKeyboardMarkup([[cbtn("◀️ Admin", "epa_panel", style="primary")]]))
        if data == "epa_clrp":
            db_query("DELETE FROM ep_posts WHERE bot_id=?", (bot_id,)); txt, kb = admin_view(); return await q.message.reply_html(f"🧹 Cleared!\n\n{txt}", reply_markup=kb)
        if data in ("epa_addt", "epa_addb", "epa_rmem", "epa_name", "epa_ban", "epa_bc"):
            ep_states[(bot_id, uid)] = data
            pm = {"epa_addt": "➕ Send Text Custom Emoji ID(s):", "epa_addb": "➕ Send Button Custom Emoji ID(s):", "epa_rmem": "🗑 Send Emoji ID(s) to remove:", "epa_name": "🏷 Send Bot Name:", "epa_ban": "🖼 Send Banner Photo/GIF/Video:", "epa_bc": "📢 Send broadcast message:"}
            return await q.message.reply_html(pm[data], reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "epa_panel", style="danger")]]))

    async def ep_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id; st = ep_states.get((bot_id, uid))
        if not st: return
        cfg = get_cfg()
        try:
            if st == "post_txt":
                if not (msg.text or msg.photo):
                    return await msg.reply_text("❌ Text ya Photo+Caption bhejo!")
                out, ents = convert_emojis(msg, cfg["te"])
                ph = msg.photo[-1].file_id if msg.photo else ""
                ep_drafts[(bot_id, uid)] = {"content": out, "ents": ents, "btns": [], "photo": ph}
                ep_states.pop((bot_id, uid), None)
                if ph:
                    return await ask_btn_choice(msg, uid)
                kb = InlineKeyboardMarkup([[cbtn(f"🖼 {sc('ADD PHOTO')}", "ep_med_y", style="success"), cbtn(f"⏭ {sc('SKIP PHOTO')}", "ep_med_n", style="primary")]])
                return await msg.reply_html(f"📌 <b>{sc('ATTACH A PHOTO TO THIS POST?')}</b>", reply_markup=kb)

            if st == "post_pic":
                if not msg.photo: return await msg.reply_text("❌ Please send a Photo!")
                ep_drafts[(bot_id, uid)]["photo"] = msg.photo[-1].file_id
                ep_states.pop((bot_id, uid), None)
                return await ask_btn_choice(msg, uid)

            if st == "btn_name" and msg.text:
                clean = "".join(c for c in msg.text if not EMOJI_RE.match(c) and c != "\ufe0f").strip() or "Open"
                ep_drafts[(bot_id, uid)]["bn"] = clean[:32]
                ep_drafts[(bot_id, uid)]["bi"] = random.choice(cfg["be"]) if cfg["be"] else "5213285132709929474"
                ep_states[(bot_id, uid)] = "btn_url"
                return await msg.reply_html(f"📎 <b>{sc('SEND LINK FOR THIS BUTTON (e.g. https://t.me/hamiitech):')}</b>", reply_markup=InlineKeyboardMarkup([[cbtn("🚀 Cancel Button & Post", "ep_fin", style="danger")]]))

            if st == "btn_url" and msg.text:
                u = msg.text.strip()
                if u.startswith("t.me/"): u = "https://" + u
                if not u.startswith(("http://", "https://")):
                    return await msg.reply_text("❌ Valid link bhejo (https://t.me/...)")
                ep_drafts[(bot_id, uid)]["bu"] = u; ep_states.pop((bot_id, uid), None)
                kb = InlineKeyboardMarkup([
                    [cbtn("🔴 RED", "ep_col_danger", style="danger"), cbtn("🟢 GREEN", "ep_col_success", style="success")],
                    [cbtn("🔵 BLUE", "ep_col_primary", style="primary"), cbtn("⚪ DEFAULT", "ep_col_none", style="primary")],
                ])
                return await msg.reply_html(f"🎨 <b>{sc('SELECT BUTTON COLOR:')}</b>", reply_markup=kb)

            if st == "conn_ch":
                fo = getattr(msg, "forward_origin", None)
                fc = getattr(fo, "chat", None) if fo else getattr(msg, "forward_from_chat", None)
                cid = fc.id if fc else (msg.text.strip() if msg.text else None)
                if not cid: return await msg.reply_text("❌ Forward a channel post or send @username.")
                mem = await context.bot.get_chat_member(cid, context.bot.id)
                if mem.status not in ("administrator", "creator"):
                    return await msg.reply_text("❌ Pehle bot ko apne channel mein Admin banao!")
                ci = await context.bot.get_chat(cid)
                db_query("INSERT OR REPLACE INTO ep_chans (bot_id, user_id, chat_id, title) VALUES (?, ?, ?, ?)", (bot_id, uid, str(ci.id), ci.title or str(ci.id)))
                ep_states.pop((bot_id, uid), None)
                await msg.reply_html(f"✅ <b>{sc('CHANNEL CONNECTED:')}</b> {html.escape(ci.title or str(ci.id))}")
                last_pid = ep_last_pid.get((bot_id, uid))
                if last_pid and db_query("SELECT 1 FROM ep_posts WHERE bot_id=? AND post_id=?", (bot_id, last_pid), one=True):
                    return await show_publish_panel(msg, uid, last_pid)
                return await msg.reply_html(f"👇 Ab <b>MAKE POST</b> dabakar seedha channel par post karo!", reply_markup=main_kb(uid))

            if not is_admin(uid): return
            if st in ("epa_addt", "epa_addb") and msg.text:
                key = "te" if st == "epa_addt" else "be"; col = "text_emojis" if st == "epa_addt" else "btn_emojis"
                cur = cfg[key]
                for x in re.split(r"[\s,\n]+", msg.text.strip()):
                    if x.isdigit() and x not in cur: cur.append(x)
                db_query(f"UPDATE ep_cfg SET {col}=? WHERE bot_id=?", (json.dumps(cur), bot_id))
            elif st == "epa_rmem" and msg.text:
                rms = set(re.split(r"[\s,\n]+", msg.text.strip()))
                te = [x for x in cfg["te"] if x not in rms]; be = [x for x in cfg["be"] if x not in rms]
                db_query("UPDATE ep_cfg SET text_emojis=?, btn_emojis=? WHERE bot_id=?", (json.dumps(te), json.dumps(be), bot_id))
            elif st == "epa_name" and msg.text: db_query("UPDATE ep_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "epa_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "epa_bc":
                ep_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            ep_states.pop((bot_id, uid), None)
            txt, kb = admin_view(); await msg.reply_html(f"✅ Saved!\n\n{txt}", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", ep_start))
    app.add_handler(CommandHandler("admin", ep_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], ep_dev))
    app.add_handler(CallbackQueryHandler(ep_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), ep_msg))
