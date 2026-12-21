import asyncio, html, sqlite3, time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

vv_states, vv_pos, vv_tasks = {}, {}, {}
vv_bulk_cnt, vv_bulk_msg, vv_bulk_deb = {}, {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="vv_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def fmt_del(sec: int) -> str:
    if sec <= 0: return "OFF"
    return f"{sec // 60} min" if sec >= 60 else f"{sec}s"

def init_video_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS vv_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT 'VIDEO VAULT PRO',
            protect INTEGER DEFAULT 1,
            del_sec INTEGER DEFAULT 180
        );
        CREATE TABLE IF NOT EXISTS vv_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER,
            file_id TEXT DEFAULT '',
            media_type TEXT DEFAULT 'video',
            src_chat_id INTEGER DEFAULT 0,
            src_msg_id INTEGER DEFAULT 0,
            caption TEXT DEFAULT '',
            added_at INTEGER DEFAULT 0
        );
        """)
        c_cols = {r[1] for r in conn.execute("PRAGMA table_info(vv_cfg)").fetchall()}
        for col, ddl in (("bot_name", "TEXT DEFAULT 'VIDEO VAULT PRO'"), ("protect", "INTEGER DEFAULT 1"), ("del_sec", "INTEGER DEFAULT 180")):
            if col not in c_cols:
                conn.execute(f"ALTER TABLE vv_cfg ADD COLUMN {col} {ddl}")
        v_cols = {r[1] for r in conn.execute("PRAGMA table_info(vv_videos)").fetchall()}
        for col, ddl in (("file_id", "TEXT DEFAULT ''"), ("media_type", "TEXT DEFAULT 'video'"), ("src_chat_id", "INTEGER DEFAULT 0"), ("src_msg_id", "INTEGER DEFAULT 0"), ("caption", "TEXT DEFAULT ''"), ("added_at", "INTEGER DEFAULT 0")):
            if col not in v_cols:
                conn.execute(f"ALTER TABLE vv_videos ADD COLUMN {col} {ddl}")
        conn.commit()

async def render_vv(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation or msg.document:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError:
            try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass

def stop_bot_tasks(bot_id: int):
    for t in vv_tasks.pop(bot_id, []):
        if t and not t.done(): t.cancel()

async def _auto_del(bot, chat_id: int, msg_id: int, delay: int):
    try:
        await asyncio.sleep(delay)
        await bot.delete_message(chat_id, msg_id)
    except Exception:
        pass

async def send_vault_video(bot, chat_id: int, row, protect: bool, del_sec: int, kb):
    vid_id, fid, mtype, sch, smsg, cap = row
    cap_body = (f"🎬 {html.escape((cap or '')[:420])}\n\n" if cap else "")
    cap_txt = cap_body + (f"⏳ <i>Auto-deletes in {fmt_del(del_sec)}</i>" if del_sec > 0 else "🎬 <i>Enjoy watching!</i>")
    last_err = ""
    if fid:
        methods = [("video", bot.send_video), ("document", bot.send_document), ("animation", bot.send_animation)]
        methods.sort(key=lambda x: 0 if x[0] == (mtype or "video") else 1)
        for kind, fn in methods[:2]:
            try:
                kw = {"chat_id": chat_id, "caption": cap_txt, "parse_mode": "HTML", "protect_content": protect, "reply_markup": kb}
                kw[kind] = fid
                return await fn(**kw), ""
            except TelegramError as e:
                last_err = str(e)
    if sch and smsg:
        try:
            res = await bot.copy_message(chat_id=chat_id, from_chat_id=sch, message_id=smsg, protect_content=protect, reply_markup=kb)
            return res, ""
        except TelegramError as e:
            last_err = str(e)
    return None, last_err or "Missing file_id"

def attach_video_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, protect, del_sec FROM vv_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO vv_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "VIDEO VAULT PRO", "lock": 1, "del": 180}
        return {"name": r[0] or "VIDEO VAULT PRO", "lock": int(r[1] if r[1] is not None else 1), "del": int(r[2] if r[2] is not None else 180)}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    def build_home(user):
        cfg = get_cfg()
        cnt = db_query("SELECT COUNT(*) FROM vv_videos WHERE bot_id=?", (bot_id,), one=True)[0]
        del_note = f"Har video {fmt_del(cfg['del'])} baad auto-delete ho jayegi." if cfg["del"] > 0 else "Instant HD playback ready."
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  🎬 <b>{html.escape(cfg['name'].upper())}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"▸ Hello, <b>{html.escape(user.first_name or 'User')}</b>!\n"
            f"▸ Tap Play Video below to watch admin videos. {del_note}\n\n"
            f"🎞 <b>Videos:</b> {cnt}  |  🔒 <b>Lock:</b> {'ON' if cfg['lock'] else 'OFF'}\n"
            f"🛡 Verified via @{master_uname}"
        )
        rows = [[cbtn("▶️  P L A Y   V I D E O  ▶️", "vv_play", style="success")]]
        rows.append([cbtn("📩 Contact Admin", "c_contact_dev", style="primary")])
        if is_admin(user.id):
            rows.append([cbtn("👑 Video Admin Panel", "vva_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        cnt = db_query("SELECT COUNT(*) FROM vv_videos WHERE bot_id=?", (bot_id,), one=True)[0]
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>Video Vault Pro — Admin Panel</b>\n\n"
            f"🎞 <b>Total Videos:</b> {cnt} | 👥 <b>Users:</b> {uc}\n"
            f"🔒 <b>Forward Lock:</b> {'ON' if cfg['lock'] else 'OFF'} | ⏳ <b>Auto-Delete:</b> {fmt_del(cfg['del'])}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("📤 Bulk Upload Videos (10–100+)", "vva_bulk", style="success")],
            [cbtn(f"🔒 Lock: {'ON' if cfg['lock'] else 'OFF'}", "vva_lock", style="primary"), cbtn(f"⏳ Timer: {fmt_del(cfg['del'])}", "vva_del", style="primary")],
            [cbtn("🗑 Delete Last Video", "vva_dellast", style="danger"), cbtn("🧹 Clear All Videos", "vva_clear", style="danger")],
            [cbtn("🏷 Bot Title", "vva_name", style="primary"), cbtn("🖼 Start Banner", "vva_ban", style="primary")],
            [cbtn("📢 Broadcast", "vva_bc", style="success"), cbtn("🔒 Force-Join", "fsub_panel", style="primary")],
            [cbtn("◀️ Home", "vv_home", style="danger")],
        ])
        return txt, kb

    async def play_next(chat_id: int, uid: int, bot):
        cfg = get_cfg()
        vids = db_query("SELECT id, file_id, media_type, src_chat_id, src_msg_id, caption FROM vv_videos WHERE bot_id=? ORDER BY id ASC", (bot_id,), fetch=True)
        if not vids:
            return await bot.send_message(chat_id, "📭 Abhi koi video uploaded nahi hai. Admin `/upload` se bulk upload kare.", parse_mode="HTML")
        idx = vv_pos.get((bot_id, uid), 0) % len(vids)
        kb = InlineKeyboardMarkup([[cbtn("⏭ Next Video", "vv_play", style="success"), cbtn("🏠 Home", "vv_home", style="primary")]])
        tries, last_err = min(5, len(vids)), ""
        for step in range(tries):
            cur = (idx + step) % len(vids)
            sent, err = await send_vault_video(bot, chat_id, vids[cur], bool(cfg["lock"]), cfg["del"], kb)
            if sent:
                vv_pos[(bot_id, uid)] = (cur + 1) % len(vids)
                if cfg["del"] > 0 and hasattr(sent, "message_id"):
                    t = asyncio.create_task(_auto_del(bot, chat_id, sent.message_id, cfg["del"]))
                    vv_tasks.setdefault(bot_id, []).append(t)
                return
            last_err = err
        extra = f"\n<code>{html.escape(last_err[:120])}</code>\n💡 <i>Admin: Clear All dabakar Bulk Upload se fresh videos add karein.</i>" if is_admin(uid) else ""
        await bot.send_message(chat_id, f"⚠️ Video unavailable. Admin fresh video upload kare.{extra}", parse_mode="HTML")

    async def vv_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        uid = update.effective_user.id
        vv_states.pop((bot_id, uid), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        txt, kb = build_home(update.effective_user); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def vv_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        vv_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def vv_upload_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        uid = update.effective_user.id
        vv_states[(bot_id, uid)] = "bulk_upload"; vv_bulk_cnt[(bot_id, uid)] = 0; vv_bulk_msg.pop((bot_id, uid), None)
        await update.message.reply_text(
            "📤 <b>BULK UPLOAD MODE ON</b>\n\nAb lagatar jitni chahe videos send ya kisi channel se forward karo (10, 50, 100+ ek saath!).\nSab automatic save hoti jayengi. Khatam hone par neeche button dabao:",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("✅ Done Uploading", "vva_done", style="success")]])
        )

    async def vv_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Cloned Via:</b> @{master_uname}\n👑 <b>Main Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def vv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()
        if data == "vv_home":
            vv_states.pop((bot_id, uid), None)
            txt, kb = build_home(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_vv(q, txt, kb))
        if data == "c_contact_dev":
            vv_states[(bot_id, uid)] = "contact_dev"
            return await render_vv(q, "📩 <b>Contact Admin</b>\n\nApna message bhejo:", cancel_kb("vv_home"))
        if data == "vv_play":
            return await play_next(q.message.chat_id, uid, context.bot)

        if not is_admin(uid): return
        if data in ("vva_panel", "ua_panel", "vva_done"):
            added = vv_bulk_cnt.pop((bot_id, uid), 0)
            vv_states.pop((bot_id, uid), None); vv_bulk_msg.pop((bot_id, uid), None)
            txt, kb = admin_view()
            pre = f"✅ <b>Bulk Upload Complete!</b> (+{added} videos added)\n\n" if (data == "vva_done" and added) else ""
            return await render_vv(q, pre + txt, kb)

        if data == "vva_bulk":
            vv_states[(bot_id, uid)] = "bulk_upload"; vv_bulk_cnt[(bot_id, uid)] = 0; vv_bulk_msg.pop((bot_id, uid), None)
            return await render_vv(
                q,
                "📤 <b>BULK UPLOAD MODE ON</b>\n\nAb lagatar jitni chahe videos send ya kisi channel se forward karo (10, 50, 100+ ek saath!).\nVideo ya video-document sab auto-save honge:",
                InlineKeyboardMarkup([[cbtn("✅ Done Uploading", "vva_done", style="success")]])
            )

        if data == "vva_lock":
            db_query("UPDATE vv_cfg SET protect=1-protect WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_vv(q, txt, kb)

        if data == "vva_del":
            order = [60, 180, 300, 600, 0]
            cur = get_cfg()["del"]
            nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else 180
            db_query("UPDATE vv_cfg SET del_sec=? WHERE bot_id=?", (nxt, bot_id))
            txt, kb = admin_view(); return await render_vv(q, txt, kb)

        if data == "vva_dellast":
            last = db_query("SELECT MAX(id) FROM vv_videos WHERE bot_id=?", (bot_id,), one=True)
            if last and last[0]: db_query("DELETE FROM vv_videos WHERE id=?", (last[0],))
            txt, kb = admin_view(); return await render_vv(q, f"🗑 Last video deleted!\n\n{txt}", kb)

        if data == "vva_clear":
            return await render_vv(
                q, "⚠️ <b>Confirm Clear All Videos?</b>\nSaari purani/broken videos delete ho jayengi.",
                InlineKeyboardMarkup([[cbtn("🧹 Yes, Clear All", "vva_clear_yes", style="danger")], [cbtn("◀️ Cancel", "vva_panel", style="primary")]])
            )

        if data == "vva_clear_yes":
            db_query("DELETE FROM vv_videos WHERE bot_id=?", (bot_id,))
            txt, kb = admin_view(); return await render_vv(q, f"🧹 All videos cleared! Ab Bulk Upload se fresh videos add karo.\n\n{txt}", kb)

        if data in ("vva_name", "vva_ban", "vva_bc"):
            vv_states[(bot_id, uid)] = data
            pm = {"vva_name": "🏷 Send new Bot Title:", "vva_ban": "🖼 Send Photo, GIF, or Video banner:", "vva_bc": "📢 Send broadcast message (text/photo/video):"}
            return await render_vv(q, pm[data], cancel_kb("vva_panel"))

    async def vv_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = vv_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                vv_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Message sent to Admin!")

            if not is_admin(uid): return

            if st == "bulk_upload":
                fid, mtype = "", ""
                if msg.video:
                    fid, mtype = msg.video.file_id, "video"
                elif msg.document and (msg.document.mime_type or "").startswith("video/"):
                    fid, mtype = msg.document.file_id, "document"
                elif msg.animation:
                    fid, mtype = msg.animation.file_id, "animation"
                if not fid:
                    return await msg.reply_text("⚠️ Sirf Video bhejo/forward karo — ya finish karne ke liye Done dabao:", reply_markup=InlineKeyboardMarkup([[cbtn("✅ Done Uploading", "vva_done", style="success")]]))
                cap = (msg.caption or "").strip()[:300]
                db_query("INSERT INTO vv_videos (bot_id, file_id, media_type, src_chat_id, src_msg_id, caption, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (bot_id, fid, mtype, msg.chat_id, msg.message_id, cap, int(time.time())))
                key = (bot_id, uid)
                vv_bulk_cnt[key] = vv_bulk_cnt.get(key, 0) + 1
                old_t = vv_bulk_deb.pop(key, None)
                if old_t and not old_t.done(): old_t.cancel()
                async def _notify():
                    await asyncio.sleep(1.2)
                    tot = db_query("SELECT COUNT(*) FROM vv_videos WHERE bot_id=?", (bot_id,), one=True)[0]
                    added = vv_bulk_cnt.get(key, 0)
                    txt = f"✅ <b>Bulk Upload Active</b>\n\n📥 Added this batch: <b>{added}</b>\n🎞 Total in Vault: <b>{tot}</b>\n\nAur videos bhejo/forward karo ya finish dabao:"
                    kb = InlineKeyboardMarkup([[cbtn("✅ Done Uploading", "vva_done", style="success")]])
                    bm = vv_bulk_msg.get(key)
                    if bm:
                        try: await bm.edit_text(txt, parse_mode="HTML", reply_markup=kb); return
                        except TelegramError: pass
                    vv_bulk_msg[key] = await msg.reply_text(txt, parse_mode="HTML", reply_markup=kb)
                vv_bulk_deb[key] = asyncio.create_task(_notify())
                return

            if st == "vva_name" and msg.text:
                db_query("UPDATE vv_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "vva_ban":
                if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "vva_bc":
                vv_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else:
                return
            vv_states.pop((bot_id, uid), None)
            txt, kb = admin_view()
            return await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", vv_start))
    app.add_handler(CommandHandler("admin", vv_admin))
    app.add_handler(CommandHandler("upload", vv_upload_cmd))
    app.add_handler(CommandHandler(["developer", "about_developer"], vv_dev))
    app.add_handler(CallbackQueryHandler(vv_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), vv_msg))
