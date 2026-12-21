import asyncio, html, importlib, sqlite3, time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, ApplicationHandlerStop, filters
from telegram.error import TelegramError

DEFAULT_CHANNEL = "@hamiitech"
cp_states = {}
_watcher_task = None

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def init_promo_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS cp_cfg (k TEXT PRIMARY KEY, v TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS cp_photos (tpl TEXT PRIMARY KEY, file_id TEXT DEFAULT '', caption TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS cp_tpl_posted (tpl TEXT PRIMARY KEY, posted_at INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS cp_tpl_seen (tpl TEXT PRIMARY KEY);
        INSERT OR IGNORE INTO cp_cfg (k, v) VALUES ('channel', '{DEFAULT_CHANNEL}');
        INSERT OR IGNORE INTO cp_cfg (k, v) VALUES ('auto_on', '1');
        INSERT OR IGNORE INTO cp_cfg (k, v) VALUES ('default_photo', '');
        INSERT OR IGNORE INTO cp_cfg (k, v) VALUES ('tpl_inited', '0');
        """)
        conn.commit()

def _q(db_file: str, sql: str, params=(), fetch=False, one=False):
    with sqlite3.connect(db_file, timeout=30) as conn:
        cur = conn.execute(sql, params)
        if one: return cur.fetchone()
        if fetch: return cur.fetchall()
        conn.commit()

def get_cp_cfg(db_file: str, k: str, default: str = "") -> str:
    r = _q(db_file, "SELECT v FROM cp_cfg WHERE k=?", (k,), one=True)
    return r[0] if (r and r[0] is not None) else default

def set_cp_cfg(db_file: str, k: str, v: str):
    _q(db_file, "INSERT OR REPLACE INTO cp_cfg (k, v) VALUES (?, ?)", (k, str(v)))

def get_all_templates() -> dict:
    out = {}
    for mod_name, tier in (("ultra_bots", "ULTRA PRO"), ("vip_bots", "VIP EDITION"), ("std_bots", "STANDARD")):
        try:
            m = importlib.import_module(mod_name)
            previews = {}
            for attr in dir(m):
                if attr.endswith("PREVIEWS") and isinstance(getattr(m, attr), dict):
                    previews.update(getattr(m, attr))
            for attr in dir(m):
                if attr.endswith("TEMPLATES") and isinstance(getattr(m, attr), dict):
                    for k, v in getattr(m, attr).items():
                        title = v[0] if isinstance(v, (tuple, list)) else str(v)
                        desc = v[1] if isinstance(v, (tuple, list)) and len(v) > 1 else ""
                        out[str(k)] = (str(title), str(desc), str(previews.get(k, "")), tier)
        except Exception:
            pass
    return out

def build_launch_post(tpl: str, master_uname: str, custom_cap: str = ""):
    tpls = get_all_templates()
    title, desc, prev, tier = tpls.get(tpl, (f"🤖 {tpl.upper()} BOT", "Automated 24/7 Telegram bot.", "", "PRO"))
    body = prev.strip() if prev.strip() else f"• {html.escape(desc)}"
    if len(body) > 460:
        body = body[:450].rsplit(" ", 1)[0] + "..."
    if custom_cap.strip():
        cap = custom_cap.replace("{bot}", title).replace("{cloner}", f"@{master_uname}").replace("{tier}", tier)
    else:
        cap = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            "  🚀 <b>NEW BOT LAUNCHED!</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"✨ <b>{html.escape(title)}</b>  •  <code>{tier}</code>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{body}\n\n"
            "⚡ <b>100% Free • Instant Deploy • 24/7 Uptime</b>\n"
            f"👇 <i>Create your own bot in seconds:</i> @{html.escape(master_uname)}"
        )
    kb = InlineKeyboardMarkup([
        [cbtn("⚡ Clone This Bot Directly", url=f"https://t.me/{master_uname}?start=clone_{tpl}", style="success")],
        [cbtn("📢 Join @hamiitech", url="https://t.me/hamiitech", style="primary")],
    ])
    return cap, kb

async def post_template_launch(bot, db_file: str, tpl: str, override_photo: str = "", override_cap: str = ""):
    ch = get_cp_cfg(db_file, "channel", DEFAULT_CHANNEL).strip() or DEFAULT_CHANNEL
    master_uname = getattr(bot, "username", "") or "Hamii_cloner_bot"
    row = _q(db_file, "SELECT file_id, caption FROM cp_photos WHERE tpl=?", (tpl,), one=True)
    photo = override_photo or (row[0] if row and row[0] else "") or get_cp_cfg(db_file, "default_photo", "")
    cap_tpl = override_cap or (row[1] if row and row[1] else "")
    cap, kb = build_launch_post(tpl, master_uname, cap_tpl)

    targets = [int(ch) if ch.lstrip("-").isdigit() else ch]
    last_err = ""
    for tgt in targets:
        try:
            if photo:
                await bot.send_photo(chat_id=tgt, photo=photo, caption=cap, parse_mode="HTML", reply_markup=kb)
            else:
                await bot.send_message(chat_id=tgt, text=cap, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
            _q(db_file, "INSERT OR REPLACE INTO cp_tpl_posted (tpl, posted_at) VALUES (?, ?)", (tpl, int(time.time())))
            _q(db_file, "INSERT OR IGNORE INTO cp_tpl_seen (tpl) VALUES (?)", (tpl,))
            return True, ""
        except TelegramError as e:
            last_err = str(e)
    return False, last_err

async def _safe_edit(q, text: str, kb):
    try:
        await q.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except TelegramError:
        try: await q.message.reply_text(text, parse_mode="HTML", reply_markup=kb)
        except TelegramError: pass

def attach_promo_hub(app, db_file: str, is_master_fn, master_ids=()):
    init_promo_db(db_file)
    extra_admins = {int(x) for x in master_ids if str(x).isdigit()} | {5232047195, 8623799724}

    def allow_admin(uid: int) -> bool:
        try:
            if is_master_fn and is_master_fn(uid): return True
        except Exception:
            pass
        return uid in extra_admins

    def panel_view():
        ch = get_cp_cfg(db_file, "channel", DEFAULT_CHANNEL)
        auto = get_cp_cfg(db_file, "auto_on", "1") == "1"
        defp = bool(get_cp_cfg(db_file, "default_photo", ""))
        tpls = get_all_templates()
        posted = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_posted", fetch=True) or [])}
        pend = [k for k in tpls if k not in posted]
        pcnt = (_q(db_file, "SELECT COUNT(*) FROM cp_photos WHERE file_id!=''", one=True) or (0,))[0]
        txt = (
            "📢 <b>NEW BOT LAUNCH PROMO HUB</b>\n\n"
            f"🎯 <b>Channel:</b> <code>{html.escape(ch)}</code>\n"
            f"⚡ <b>Auto-Post New Bots:</b> {'🟢 ON' if auto else '🔴 OFF'}\n"
            f"🤖 <b>Total Bots:</b> {len(tpls)} | <b>Pending:</b> {len(pend)}\n"
            f"🖼 <b>Custom Photos:</b> {pcnt} | <b>Default Photo:</b> {'🟢 SET' if defp else '⚪ OFF'}\n\n"
            "👇 <i>Promote bots <b>One-by-One</b> or <b>All at Once</b> anytime:</i>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("✨ All-in-One Promo (Color Btns)", "aio_menu", style="success")],
            [cbtn("🎯 Launch One-by-One (1-by-1)", "cp_step_start", style="primary")],
            [cbtn("📋 Pick Any 1 Bot / Set Photo", "cp_tpls_0", style="primary")],
            [cbtn(f"🚀 Launch All Pending ({len(pend)})", "cp_all_pend", style="success"), cbtn("🔁 Re-Post ALL", "cp_all_force", style="danger")],
            [cbtn(f"⚡ Auto-Launch: {'ON' if auto else 'OFF'}", "cp_toggle", style="success" if auto else "danger"), cbtn("🎯 Channel", "cp_setch", style="primary")],
            [cbtn("🖼 Default Photo", "cp_defp", style="primary"), cbtn("❌ Close", "cp_close", style="danger")],
        ])
        return txt, kb

    def stepper_view(idx: int):
        tpls = get_all_templates()
        keys = list(tpls.keys())
        if not keys:
            return "📭 Koi template nahi mila.", InlineKeyboardMarkup([[cbtn("🏠 Hub", "cp_home", style="danger")]])
        idx = idx % len(keys)
        tk = keys[idx]
        title, desc, _, tier = tpls[tk]
        posted = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_posted", fetch=True) or [])}
        has_ph = bool((_q(db_file, "SELECT file_id FROM cp_photos WHERE tpl=?", (tk,), one=True) or ("",))[0])
        st = "✅ Already Launched" if tk in posted else "🆕 Pending Launch"
        txt = (
            f"🎯 <b>1-BY-1 LAUNCH PROMO ({idx + 1}/{len(keys)})</b>\n\n"
            f"🤖 <b>Bot:</b> {html.escape(title)}\n"
            f"🏷 <b>Tier:</b> <code>{tier}</code> | <b>Status:</b> {st}\n"
            f"🖼 <b>Custom Photo:</b> {'🟢 SET' if has_ph else '⚪ Not Set'}\n"
            f"📝 <i>{html.escape(desc[:140])}</i>"
        )
        prev_i = (idx - 1) % len(keys)
        next_i = (idx + 1) % len(keys)
        kb = InlineKeyboardMarkup([
            [cbtn("🖼 Send Photo & Post Now", f"cp_sph_{idx}", style="success")],
            [cbtn("🚀 Post Now (Saved / Text)", f"cp_spost_{idx}", style="success")],
            [cbtn("◀️ Prev Bot", f"cp_step_{prev_i}", style="primary"), cbtn("Skip / Next ▶️", f"cp_step_{next_i}", style="primary")],
            [cbtn("📋 Full List", "cp_tpls_0", style="primary"), cbtn("🏠 Hub", "cp_home", style="danger")],
        ])
        return txt, kb

    async def _watcher(bot):
        await asyncio.sleep(8)
        tpls = get_all_templates()
        if get_cp_cfg(db_file, "tpl_inited", "0") != "1":
            for k in tpls:
                _q(db_file, "INSERT OR IGNORE INTO cp_tpl_seen (tpl) VALUES (?)", (k,))
            set_cp_cfg(db_file, "tpl_inited", "1")
            return
        if get_cp_cfg(db_file, "auto_on", "1") != "1":
            return
        seen = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_seen", fetch=True) or [])}
        for k in tpls:
            if k not in seen:
                await post_template_launch(bot, db_file, k)
                await asyncio.sleep(2.5)

    def start_watcher_now(bot):
        global _watcher_task
        if _watcher_task and not _watcher_task.done(): return
        try: _watcher_task = asyncio.get_running_loop().create_task(_watcher(bot))
        except RuntimeError: pass

    async def cp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not allow_admin(update.effective_user.id): return
        start_watcher_now(context.bot)
        cp_states.pop(update.effective_user.id, None)
        txt, kb = panel_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def cp_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        if not allow_admin(uid): return await q.answer("Admin only", show_alert=True)
        await q.answer()
        tpls = get_all_templates()
        keys = list(tpls.keys())

        if data == "cp_close":
            cp_states.pop(uid, None)
            try: await q.message.delete()
            except TelegramError: pass
            raise ApplicationHandlerStop

        if data == "cp_home":
            cp_states.pop(uid, None)
            txt, kb = panel_view()
            await _safe_edit(q, txt, kb)
            raise ApplicationHandlerStop

        if data == "cp_toggle":
            cur = get_cp_cfg(db_file, "auto_on", "1")
            set_cp_cfg(db_file, "auto_on", "0" if cur == "1" else "1")
            txt, kb = panel_view()
            await _safe_edit(q, txt, kb)
            raise ApplicationHandlerStop

        if data == "cp_step_start":
            posted = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_posted", fetch=True) or [])}
            first_i = next((i for i, k in enumerate(keys) if k not in posted), 0)
            txt, kb = stepper_view(first_i)
            await _safe_edit(q, txt, kb)
            raise ApplicationHandlerStop

        if data.startswith("cp_step_"):
            txt, kb = stepper_view(int(data[8:]))
            await _safe_edit(q, txt, kb)
            raise ApplicationHandlerStop

        if data in ("cp_setch", "cp_defp"):
            cp_states[uid] = {"mode": data}
            pm = "🎯 Send target channel (<code>@hamiitech</code> or <code>-100ID</code>):" if data == "cp_setch" else "🖼 Send <b>Default Launch Photo</b> (or type <code>off</code>):"
            await _safe_edit(q, pm, InlineKeyboardMarkup([[cbtn("❌ Cancel", "cp_home", style="danger")]]))
            raise ApplicationHandlerStop

        if data.startswith("cp_tpls_"):
            pg = int(data[8:])
            pdict = {r[0]: bool(r[1]) for r in (_q(db_file, "SELECT tpl, file_id FROM cp_photos", fetch=True) or [])}
            posted = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_posted", fetch=True) or [])}
            start = pg * 8
            btns = []
            for idx in range(start, min(start + 8, len(keys))):
                k = keys[idx]; title = tpls[k][0]
                ic = "✅" if k in posted else "🆕"
                ph = "🖼" if pdict.get(k) else ""
                btns.append([cbtn(f"{ic}{ph} {title[:24]}", f"cp_item_{idx}", style="success" if k in posted else "primary")])
            nav = []
            if pg > 0: nav.append(cbtn("◀️ Prev", f"cp_tpls_{pg-1}", style="primary"))
            if start + 8 < len(keys): nav.append(cbtn("Next ▶️", f"cp_tpls_{pg+1}", style="primary"))
            if nav: btns.append(nav)
            btns.append([cbtn("🎯 1-by-1 Mode", "cp_step_start", style="success"), cbtn("🏠 Hub", "cp_home", style="danger")])
            await _safe_edit(q, "📋 <b>Pick Any Bot to Launch</b>\n✅ = Launched | 🆕 = Pending | 🖼 = Photo Set", InlineKeyboardMarkup(btns))
            raise ApplicationHandlerStop

        if data.startswith("cp_item_"):
            idx = int(data[8:]) % len(keys)
            tk = keys[idx]; info = tpls[tk]
            has_ph = bool((_q(db_file, "SELECT file_id FROM cp_photos WHERE tpl=?", (tk,), one=True) or ("",))[0])
            kb = InlineKeyboardMarkup([
                [cbtn("🖼 Send Photo & Post This 1 Bot", f"cp_sph_{idx}", style="success")],
                [cbtn("🖼 Save Photo Only (Post Later)", f"cp_psave_{idx}", style="primary")],
                [cbtn("🚀 Post This 1 Bot Now", f"cp_spost_{idx}", style="success")],
                [cbtn("◀️ List", "cp_tpls_0", style="primary"), cbtn("🏠 Hub", "cp_home", style="danger")],
            ])
            await _safe_edit(q, f"🚀 <b>{html.escape(info[0])}</b> (<code>{info[3]}</code>)\n🖼 Photo: {'🟢 SET' if has_ph else '⚪ Not Set'}\n\nChoose an action:", kb)
            raise ApplicationHandlerStop

        if data.startswith(("cp_sph_", "cp_psave_")):
            post_now = data.startswith("cp_sph_")
            idx = int(data[7:] if post_now else data[9:]) % len(keys)
            tk = keys[idx]; nxt = (idx + 1) % len(keys)
            cp_states[uid] = {"mode": "tpl_photo", "tpl": tk, "post_now": post_now, "next_idx": nxt}
            act = "will post to @hamiitech immediately" if post_now else "will be saved for later"
            await _safe_edit(
                q, f"🖼 <b>{html.escape(tpls[tk][0])}</b> — send a <b>Photo</b> ({act}).\n<i>Caption is optional. Type <code>off</code> to remove photo.</i>",
                InlineKeyboardMarkup([[cbtn("❌ Cancel", f"cp_step_{idx}", style="danger")]])
            )
            raise ApplicationHandlerStop

        if data.startswith("cp_spost_"):
            idx = int(data[9:]) % len(keys)
            tk = keys[idx]; nxt = (idx + 1) % len(keys)
            ok, err = await post_template_launch(context.bot, db_file, tk)
            kb = InlineKeyboardMarkup([[cbtn("⏭ Next Bot (1-by-1)", f"cp_step_{nxt}", style="success")], [cbtn("🏠 Promo Hub", "cp_home", style="primary")]])
            msg = f"✅ <b>{html.escape(tpls[tk][0])}</b> posted to @hamiitech!" if ok else f"❌ Error: <code>{html.escape(err)}</code>"
            await _safe_edit(q, msg, kb)
            raise ApplicationHandlerStop

        if data in ("cp_all_pend", "cp_all_force"):
            posted = {r[0] for r in (_q(db_file, "SELECT tpl FROM cp_tpl_posted", fetch=True) or [])}
            todo = keys if data == "cp_all_force" else [k for k in keys if k not in posted]
            if not todo:
                await q.message.reply_text("✅ All bots are already launched! Tap 'Re-Post ALL' to post them again.")
                raise ApplicationHandlerStop
            sm = await q.message.reply_text(f"🚀 Posting {len(todo)} bot launches to @hamiitech...")
            ok_c = err_c = 0; last_e = ""
            for tk in todo:
                ok, err = await post_template_launch(context.bot, db_file, tk)
                if ok: ok_c += 1
                else: err_c += 1; last_e = err
                await asyncio.sleep(2.5)
            await sm.edit_text(f"📢 <b>All Promo Done!</b>\n✅ Posted: {ok_c} | ❌ Failed: {err_c}" + (f"\n<code>{html.escape(last_e[:90])}</code>" if last_e else ""), parse_mode="HTML")
            raise ApplicationHandlerStop

    async def cp_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = cp_states.get(uid)
        if not st or not allow_admin(uid): return
        mode = st["mode"]; cp_states.pop(uid, None)
        if mode == "cp_setch" and msg.text:
            set_cp_cfg(db_file, "channel", msg.text.strip())
            txt, kb = panel_view(); await msg.reply_text(f"✅ Channel updated!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        elif mode == "cp_defp":
            fid = "" if (msg.text and msg.text.strip().lower() == "off") else (msg.photo[-1].file_id if msg.photo else None)
            if fid is None:
                cp_states[uid] = st; await msg.reply_text("❌ Please send a Photo or type <code>off</code>.", parse_mode="HTML")
                raise ApplicationHandlerStop
            set_cp_cfg(db_file, "default_photo", fid)
            txt, kb = panel_view(); await msg.reply_text(f"✅ Default photo saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        elif mode == "tpl_photo":
            tk, nxt = st["tpl"], st.get("next_idx", 0)
            if msg.text and msg.text.strip().lower() == "off":
                _q(db_file, "DELETE FROM cp_photos WHERE tpl=?", (tk,))
                txt, kb = panel_view(); await msg.reply_text(f"🗑 Photo removed!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            elif msg.photo:
                fid, cap = msg.photo[-1].file_id, (msg.caption or "").strip()
                _q(db_file, "INSERT OR REPLACE INTO cp_photos (tpl, file_id, caption) VALUES (?, ?, ?)", (tk, fid, cap))
                if st.get("post_now"):
                    ok, err = await post_template_launch(context.bot, db_file, tk, override_photo=fid, override_cap=cap)
                    kb = InlineKeyboardMarkup([[cbtn("⏭ Next Bot (1-by-1)", f"cp_step_{nxt}", style="success")], [cbtn("🏠 Promo Hub", "cp_home", style="primary")]])
                    await msg.reply_text(f"✅ <b>{html.escape(tk)}</b> photo ke saath posted to @hamiitech!" if ok else f"❌ Error: <code>{html.escape(err)}</code>", parse_mode="HTML", reply_markup=kb)
                else:
                    txt, kb = panel_view(); await msg.reply_text(f"✅ Photo saved for <code>{html.escape(tk)}</code>!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
            else:
                cp_states[uid] = st; await msg.reply_text("❌ Please send a Photo or type <code>off</code>.", parse_mode="HTML")
        raise ApplicationHandlerStop


    TIER_CB = {}
    DIRECT_CB = ''
    FALLBACK_CB = 'rep_t_'

    async def cp_deep_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.effective_user:
            return
        if not (context.args and context.args[0].startswith("clone_")):
            return
        tk = context.args[0][6:].strip()
        tpls = get_all_templates()
        if tk not in tpls:
            return
        uid = update.effective_user.id
        try:
            _q(db_file, "INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
        except Exception:
            pass
        title, desc, prev, tier = tpls[tk]
        cb_data = (DIRECT_CB + tk) if DIRECT_CB else (TIER_CB.get(tier, FALLBACK_CB) + tk)
        body = prev.strip() if prev.strip() else f"• {html.escape(desc)}"
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  ⚡ <b>{html.escape(title)}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            f"🏷 <b>Tier:</b> <code>{tier}</code>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{body}\n\n"
            "👇 <i>Tap below to clone this bot instantly:</i>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("⚡ Clone This Bot Now", callback_data=cb_data, style="success")],
            [cbtn("🏠 Open Full Menu", callback_data="home", style="primary")],
        ])
        row = _q(db_file, "SELECT file_id FROM cp_photos WHERE tpl=?", (tk,), one=True)
        photo = (row[0] if row and row[0] else "") or get_cp_cfg(db_file, "default_photo", "")
        if photo:
            await update.message.reply_photo(photo=photo, caption=txt, parse_mode="HTML", reply_markup=kb)
        else:
            await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    app.add_handler(CommandHandler("start", cp_deep_start), group=-2)
    import allinone_promo as _aio
    _aio.attach_allinone(app, db_file, allow_admin)
    app.add_handler(CommandHandler("promo", cp_cmd), group=-3)
    app.add_handler(CallbackQueryHandler(cp_cb, pattern=r"^cp_"), group=-3)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), cp_msg), group=-3)

    old_pi = getattr(app, "post_init", None)
    async def _on_init(application):
        if old_pi: await old_pi(application)
        start_watcher_now(application.bot)
    app.post_init = _on_init
