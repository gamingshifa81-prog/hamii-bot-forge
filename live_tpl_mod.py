import os, re, html, inspect, sqlite3, importlib.util
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, ApplicationHandlerStop, filters

TPL_DIR = "custom_tpls"
_STATES = {}
_DRAFTS = {}
_SOCIAL_CUSTOM = []

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def _q(db_file, sql, params=(), fetch=False, one=False):
    with sqlite3.connect(db_file, timeout=20) as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        if one: return cur.fetchone()
        if fetch: return cur.fetchall()

def init_custom_db(db_file):
    os.makedirs(TPL_DIR, exist_ok=True)
    _q(db_file, """CREATE TABLE IF NOT EXISTS custom_templates (
        slug TEXT PRIMARY KEY, tier TEXT, title TEXT, desc_txt TEXT, code TEXT, enabled INTEGER DEFAULT 1
    )""")

def get_social_customs():
    return list(_SOCIAL_CUSTOM)

def _append_page(pages, slug, per_page=6):
    if any(slug in p for p in pages): return
    if not pages or len(pages[-1]) >= per_page:
        pages.append([slug])
    else:
        pages[-1].append(slug)

def _remove_page(pages, slug):
    for p in pages:
        if slug in p: p.remove(slug)
    while pages and not pages[-1]: pages.pop()

def load_all_custom_templates(db_file):
    import std_bots, vip_bots, ultra_bots
    init_custom_db(db_file)
    _SOCIAL_CUSTOM.clear()
    rows = _q(db_file, "SELECT slug, tier, title, desc_txt, code FROM custom_templates WHERE enabled=1", fetch=True) or []
    for slug, tier, title, desc, code in rows:
        path = os.path.join(TPL_DIR, f"{slug}.py")
        with open(path, "w", encoding="utf-8") as f: f.write(code)
        if tier == "normal":
            std_bots.STD_TEMPLATES[slug] = (title, desc)
            std_bots.STD_PREVIEWS[slug] = f"• <b>{html.escape(title)}:</b> {html.escape(desc)}"
            std_bots.STD_GUIDES[slug] = f"📖 <b>{html.escape(title)}</b>\n\n{html.escape(desc)}"
            _append_page(std_bots.STD_PAGES, slug)
        elif tier == "premium":
            vip_bots.VIP_TEMPLATES[slug] = (title, desc)
            vip_bots.VIP_PREVIEWS[slug] = f"• <b>{html.escape(title)}:</b> {html.escape(desc)}"
            vip_bots.VIP_GUIDES[slug] = f"📖 <b>{html.escape(title)}</b>\n\n{html.escape(desc)}"
            _append_page(vip_bots.VIP_PAGES, slug)
        elif tier == "social":
            ultra_bots.ULTRA_TEMPLATES[slug] = (title, desc)
            ultra_bots.ULTRA_PREVIEWS[slug] = f"• <b>{html.escape(title)}:</b> {html.escape(desc)}"
            _SOCIAL_CUSTOM.append((slug, title, desc))
        else:
            ultra_bots.ULTRA_TEMPLATES[slug] = (title, desc)
            ultra_bots.ULTRA_PREVIEWS[slug] = f"• <b>{html.escape(title)}:</b> {html.escape(desc)}"
            _append_page(ultra_bots.ULTRA_PAGES, slug)

def is_custom_template(db_file, slug):
    return bool(_q(db_file, "SELECT 1 FROM custom_templates WHERE slug=? AND enabled=1", (slug,), one=True))

def attach_custom_bot(app, bot_id, owner_id, slug, helpers, db_file):
    row = _q(db_file, "SELECT code FROM custom_templates WHERE slug=? AND enabled=1", (slug,), one=True)
    if not row: return False
    os.makedirs(TPL_DIR, exist_ok=True)
    path = os.path.join(TPL_DIR, f"{slug}.py")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f: f.write(row[0])
    spec = importlib.util.spec_from_file_location(f"ctpl_{slug}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if hasattr(mod, "init_db"):
        mod.init_db(db_file)
    fn = getattr(mod, "attach_bot", None) or getattr(mod, "attach", None) or getattr(mod, "setup", None)
    if not fn:
        for nm in dir(mod):
            if nm.startswith("attach_") and callable(getattr(mod, nm)):
                fn = getattr(mod, nm); break
    if not fn: raise RuntimeError("Code mein def attach_bot(app, bot_id, owner_id, helpers): function missing hai!")
    nargs = len(inspect.signature(fn).parameters)
    if nargs >= 4: fn(app, bot_id, owner_id, helpers)
    elif nargs == 3: fn(app, bot_id, owner_id)
    elif nargs == 2: fn(app, bot_id)
    else: fn(app)
    return True

SAMPLE_CODE = """from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, ContextTypes

def cbtn(text, cb=None, url=None, style="success"):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=cb, **kw)

def attach_bot(app, bot_id, owner_id, helpers):
    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        kb = InlineKeyboardMarkup([[cbtn("🔥 Working!", cb="ping_ok", style="success")]])
        await update.message.reply_html("⚡ <b>Custom Bot Live!</b>", reply_markup=kb)
    app.add_handler(CommandHandler("start", start))
"""

def attach_live_tpl_admin(master_app, db_file, is_master, on_change=None):
    init_custom_db(db_file)
    load_all_custom_templates(db_file)

    def tier_kb():
        return InlineKeyboardMarkup([
            [cbtn("🔹 NORMAL", "ltpl_t_normal", style="primary"), cbtn("💎 PRO (VIP)", "ltpl_t_premium", style="primary")],
            [cbtn("🚀 PRO MAX (Ultra)", "ltpl_t_advance", style="success"), cbtn("📥 DOWNLOADER", "ltpl_t_social", style="success")],
            [cbtn("📄 Get Starter Code", "ltpl_sample", style="primary")],
            [cbtn("◀️ Back to Hub", "m_panel", style="danger")]
        ])

    def list_view():
        rows = _q(db_file, "SELECT slug, tier, title FROM custom_templates ORDER BY rowid DESC", fetch=True) or []
        btns = [[cbtn(f"🗑 [{t[:3].upper()}] {nm[:20]}", f"ltpl_del_{s}", style="danger")] for s, t, nm in rows[:20]]
        btns.append([cbtn("➕ Add New Bot (.py)", "ltpl_add", style="success")])
        btns.append([cbtn("◀️ Back to Hub", "m_panel", style="primary")])
        txt = f"🧩 <b>Custom Bot Templates ({len(rows)})</b>\n\nJo bhi bot yahan add karoge wo seedha <b>Launch New Bot</b> menu mein live ho jayega:"
        return txt, InlineKeyboardMarkup(btns)

    async def cmd_addbot(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not is_master(update.effective_user.id): return
        _STATES.pop(update.effective_user.id, None)
        await update.message.reply_html("➕ <b>Add New Bot Template</b>\n\nKis edition mein add karna hai? Neeche select karo:", reply_markup=tier_kb())

    async def lt_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not q or not q.data or not q.data.startswith("ltpl_"): return
        uid = q.from_user.id
        if not is_master(uid): return
        await q.answer()
        d = q.data
        if d == "ltpl_add":
            _STATES.pop(uid, None)
            await q.message.reply_html("➕ <b>Add New Bot Template</b>\n\nEdition choose karo:", reply_markup=tier_kb())
        elif d == "ltpl_sample":
            await q.message.reply_html(f"📄 <b>Starter Template Code</b>\n\n<pre>{html.escape(SAMPLE_CODE)}</pre>")
        elif d == "ltpl_list":
            _STATES.pop(uid, None)
            txt, kb = list_view()
            await q.message.reply_html(txt, reply_markup=kb)
        elif d.startswith("ltpl_t_"):
            tier = d[7:]
            _DRAFTS[uid] = {"tier": tier}
            _STATES[uid] = "lt_title"
            await q.message.reply_html(f"🎭 Edition: <b>{tier.upper()}</b>\n\n<b>Step 1/3:</b> Naye bot ka <b>Name</b> bhejo (jaise <code>🔥 Insta Bio Bot</code>):",
                                       reply_markup=InlineKeyboardMarkup([[cbtn("❌ Cancel", "ltpl_cancel", style="danger")]]))
        elif d.startswith("ltpl_del_"):
            slug = d[9:]
            row = _q(db_file, "SELECT tier FROM custom_templates WHERE slug=?", (slug,), one=True)
            _q(db_file, "DELETE FROM custom_templates WHERE slug=?", (slug,))
            p = os.path.join(TPL_DIR, f"{slug}.py")
            if os.path.exists(p): os.remove(p)
            import std_bots, vip_bots, ultra_bots
            for m, t_attr, p_attr in [(std_bots, "STD_TEMPLATES", "STD_PAGES"), (vip_bots, "VIP_TEMPLATES", "VIP_PAGES"), (ultra_bots, "ULTRA_TEMPLATES", "ULTRA_PAGES")]:
                getattr(m, t_attr).pop(slug, None)
                _remove_page(getattr(m, p_attr), slug)
            load_all_custom_templates(db_file)
            if on_change: on_change(del_path=p)
            txt, kb = list_view()
            await q.message.reply_html(f"🗑 Deleted <code>{slug}</code>!\n\n{txt}", reply_markup=kb)
        elif d == "ltpl_cancel":
            _STATES.pop(uid, None); _DRAFTS.pop(uid, None)
            await q.message.reply_html("✅ Cancelled.")
        raise ApplicationHandlerStop

    async def lt_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id
        st = _STATES.get(uid)
        if not st or not is_master(uid): return
        if st == "lt_title" and msg.text:
            _DRAFTS[uid]["title"] = msg.text.strip()[:36]
            _STATES[uid] = "lt_desc"
            await msg.reply_html("<b>Step 2/3:</b> Bot ki 1-line <b>Description</b> bhejo:")
            raise ApplicationHandlerStop
        if st == "lt_desc" and msg.text:
            _DRAFTS[uid]["desc"] = msg.text.strip()[:120]
            _STATES[uid] = "lt_code"
            await msg.reply_html("<b>Step 3/3:</b> Ab bot ki <b>.py file upload karo</b> ya seedha <b>Python code paste</b> karke bhejo:",
                                 reply_markup=InlineKeyboardMarkup([[cbtn("📄 Starter Code", "ltpl_sample", style="primary"), cbtn("❌ Cancel", "ltpl_cancel", style="danger")]]))
            raise ApplicationHandlerStop
        if st == "lt_code":
            code = ""
            if msg.document and msg.document.file_name.endswith(".py"):
                f = await msg.document.get_file()
                code = bytes(await f.download_as_bytearray()).decode("utf-8", errors="replace")
            elif msg.text:
                code = msg.text
            else:
                await msg.reply_html("❌ Sirf `.py` file ya Python code text bhejo.")
                raise ApplicationHandlerStop
            try:
                compile(code, "custom_bot.py", "exec")
            except SyntaxError as e:
                await msg.reply_html(f"❌ <b>Syntax Error (Line {e.lineno}):</b> <code>{html.escape(str(e))}</code>\n\nCode fix karke dobara bhejo:")
                raise ApplicationHandlerStop
            dr = _DRAFTS.pop(uid)
            _STATES.pop(uid, None)
            base = re.sub(r"[^a-z0-9]+", "", dr["title"].lower())[:14] or "cbot"
            slug = f"c_{base}"
            i = 1
            while _q(db_file, "SELECT 1 FROM custom_templates WHERE slug=?", (slug,), one=True):
                slug = f"c_{base}{i}"; i += 1
            _q(db_file, "INSERT OR REPLACE INTO custom_templates (slug, tier, title, desc_txt, code, enabled) VALUES (?,?,?,?,?,1)",
               (slug, dr["tier"], dr["title"], dr["desc"], code))
            load_all_custom_templates(db_file)
            p = os.path.join(TPL_DIR, f"{slug}.py")
            if on_change: on_change(add_path=p)
            kb = InlineKeyboardMarkup([[cbtn("⚡ Open Launch Menu", "m_newbot", style="success"), cbtn("🧩 All Custom Bots", "ltpl_list", style="primary")]])
            await msg.reply_html(f"✅ <b>New Bot Template Live!</b>\n\n🤖 <b>{html.escape(dr['title'])}</b>\n🎭 Edition: <b>{dr['tier'].upper()}</b>\n☁️ Permanently saved in Neon DB!", reply_markup=kb)
            raise ApplicationHandlerStop

    master_app.add_handler(CommandHandler("addbot", cmd_addbot), group=-1)
    master_app.add_handler(CallbackQueryHandler(lt_cb, pattern="^ltpl_"), group=-1)
    master_app.add_handler(MessageHandler((filters.TEXT | filters.Document.ALL) & ~filters.COMMAND, lt_msg), group=-1)
