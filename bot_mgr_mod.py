import asyncio, html, sqlite3, sys
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, CallbackQueryHandler, ContextTypes, ApplicationHandlerStop
from telegram.error import TelegramError

REG_DICTS = []   # [(tag, mod_or_dict, key_name, orig_copy)]
REG_PAGES = []   # [(tag, mod_or_dict, key_name, orig_pages, dict_ref)]

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def _extract_title(k, v):
    if isinstance(v, (tuple, list)) and v: return str(v[0])
    if isinstance(v, dict): return str(v.get("name") or v.get("title") or v.get("label") or k)
    if isinstance(v, str): return v[:28]
    return str(k)

def _looks_like_tpl_dict(obj) -> bool:
    if not isinstance(obj, dict) or not (2 <= len(obj) <= 60):
        return False
    if not all(isinstance(k, str) and 1 <= len(k) <= 40 and " " not in k for k in obj.keys()):
        return False
    vals = list(obj.values())
    if all(isinstance(v, (tuple, list)) and len(v) >= 2 and isinstance(v[0], str) for v in vals):
        return True
    if all(isinstance(v, dict) and any(x in v for x in ("name", "title", "label", "desc")) for v in vals):
        return True
    blob = " ".join(str(v) for v in vals)
    return any(w in blob for w in ("Secret Box", "Form Builder", "Auto Scheduler"))

def discover_registries(cloner_globals: dict = None):
    if REG_DICTS:
        return
    sources = []
    for mod_name, tag in (("std_bots", "STD"), ("vip_bots", "VIP"), ("ultra_bots", "PRO"), ("bot_lab", "LAB")):
        try:
            m = __import__(mod_name)
            sources.append((tag, m.__dict__))
        except Exception:
            pass
    if cloner_globals:
        sources.append(("STD", cloner_globals))

    seen_ids, all_keys = set(), set()
    for tag, ns in sources:
        for name, obj in list(ns.items()):
            if name.startswith("_") or id(obj) in seen_ids:
                continue
            if _looks_like_tpl_dict(obj):
                seen_ids.add(id(obj))
                REG_DICTS.append((tag, obj, name, dict(obj)))
                all_keys.update(obj.keys())

    for tag, ns in sources:
        for name, obj in list(ns.items()):
            if name.startswith("_") or id(obj) in seen_ids:
                continue
            if isinstance(obj, list) and obj and all(isinstance(p, list) and all(isinstance(x, str) for x in p) for p in obj):
                flat = [x for p in obj for x in p]
                if flat and any(x in all_keys for x in flat):
                    seen_ids.add(id(obj))
                    REG_PAGES.append((tag, obj, name, [list(p) for p in obj]))


def sync_all_templates(db_file: str, cloner_globals: dict = None):
    discover_registries(cloner_globals)
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS disabled_templates (tpl TEXT PRIMARY KEY)")
        off = {r[0] for r in conn.execute("SELECT tpl FROM disabled_templates").fetchall()}

    for _, d_ref, _, orig in REG_DICTS:
        d_ref.clear()
        for k, v in orig.items():
            if k not in off:
                d_ref[k] = v

    for _, p_ref, _, orig_pages in REG_PAGES:
        flat = [k for pg in orig_pages for k in pg if k not in off]
        per = 6
        rebuilt = [flat[i:i+per] for i in range(0, len(flat), per)] or [[]]
        p_ref[:] = rebuilt

def get_all_template_items():
    items, seen = [], set()
    for tag, _, _, orig in REG_DICTS:
        for k, v in orig.items():
            if k in seen:
                continue
            seen.add(k)
            items.append((k, tag, _extract_title(k, v)))
    return items

def init_bot_mgr_db(db_file: str, cloner_globals: dict = None):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS disabled_templates (tpl TEXT PRIMARY KEY)")
        conn.commit()
    sync_all_templates(db_file, cloner_globals)

def list_clones(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(clones)").fetchall()]
        if not cols: return []
        ucol = next((c for c in ("username", "bot_username", "name") if c in cols), None)
        ocol = next((c for c in ("owner_id", "user_id") if c in cols), None)
        tcol = "template" if "template" in cols else None
        sel = ["bot_id", ucol or "''", tcol or "''", ocol or "0"]
        return conn.execute(f"SELECT {', '.join(sel)} FROM clones ORDER BY bot_id DESC").fetchall()

def delete_clone_db(db_file: str, bot_id: int):
    tables = (
        "clones", "clone_users", "fsub_channels",
        "upi_cfg", "upi_channels", "upi_orders",
        "vl_cfg", "vl_links", "vl_bans",
        "aa_cfg", "rc_cfg", "vv_cfg", "vv_videos",
        "sh_cfg", "sh_items", "sh_orders",
    )
    with sqlite3.connect(db_file, timeout=30) as conn:
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "vl_items" in existing and "vl_links" in existing:
            conn.execute("DELETE FROM vl_items WHERE token IN (SELECT token FROM vl_links WHERE bot_id=?)", (bot_id,))
        for t in tables:
            if t in existing:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()}
                if "bot_id" in cols:
                    conn.execute(f"DELETE FROM {t} WHERE bot_id=?", (bot_id,))
        conn.commit()

async def stop_live_clone(bot_id: int, cloner_globals: dict):
    try:
        import ultra_bots
        if hasattr(ultra_bots, "stop_bot_tasks"):
            ultra_bots.stop_bot_tasks(bot_id)
    except Exception:
        pass
    for val in list((cloner_globals or {}).values()):
        if not isinstance(val, dict): continue
        tkey = bot_id if bot_id in val else (str(bot_id) if str(bot_id) in val else None)
        if tkey is None: continue
        obj = val.get(tkey)
        app_obj = obj if (hasattr(obj, "stop") and hasattr(obj, "shutdown")) else None
        if not app_obj and isinstance(obj, dict):
            app_obj = next((v for v in obj.values() if hasattr(v, "stop") and hasattr(v, "shutdown")), None)
        elif not app_obj and isinstance(obj, (list, tuple)):
            app_obj = next((v for v in obj if hasattr(v, "stop") and hasattr(v, "shutdown")), None)
        elif isinstance(obj, asyncio.Task):
            if not obj.done(): obj.cancel()
            val.pop(tkey, None)
            continue
        if app_obj:
            for fn in (
                lambda: app_obj.updater.stop() if getattr(app_obj, "updater", None) and getattr(app_obj.updater, "running", False) else None,
                lambda: app_obj.stop() if getattr(app_obj, "running", False) else None,
                lambda: app_obj.shutdown(),
            ):
                try:
                    res = fn()
                    if res is not None: await res
                except Exception:
                    pass
            val.pop(tkey, None)

async def render_bm(q, text: str, kb):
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

def attach_bot_mgr(master_app, db_file: str, is_master, cloner_globals: dict):
    init_bot_mgr_db(db_file, cloner_globals)
    PER_PAGE = 8

    def panel_view():
        bots = list_clones(db_file)
        all_t = get_all_template_items()
        with sqlite3.connect(db_file, timeout=30) as conn:
            off = len(conn.execute("SELECT tpl FROM disabled_templates").fetchall())
        txt = (
            "<b>BOT MANAGER — MASTER CONTROL</b>\n\n"
            f"Active Cloned Bots: <b>{len(bots)}</b>\n"
            f"Total Templates (Std + VIP + Pro): <b>{len(all_t)}</b>\n"
            f"Currently Hidden: <b>{off}</b>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn(f"Remove Cloned Bots ({len(bots)})", "bma_list_0", style="danger")],
            [cbtn(f"Hide / Show ALL Templates ({len(all_t)})", "bma_tpls_0", style="primary")],
            [cbtn("Promo Studio (50+ Fonts)", "pm_prev", style="success")],
            [cbtn("Close", "bma_close", style="danger")],
        ])
        return txt, kb

    def bots_list_view(page: int):
        bots = list_clones(db_file)
        if not bots:
            return "No cloned bots found.", InlineKeyboardMarkup([[cbtn("Back", "bma_panel", style="primary")]])
        total_pages = max(1, (len(bots) + PER_PAGE - 1) // PER_PAGE)
        page = max(0, min(page, total_pages - 1))
        btns = []
        for bid, uname, tpl, _ in bots[page*PER_PAGE:(page+1)*PER_PAGE]:
            tag = f"@{uname}" if uname else f"ID:{bid}"
            btns.append([cbtn(f"DEL | {tag} [{tpl or 'std'}]", f"bma_ask_{bid}_{page}", style="danger")])
        nav = []
        if page > 0: nav.append(cbtn("Prev", f"bma_list_{page-1}", style="primary"))
        if page + 1 < total_pages: nav.append(cbtn("Next", f"bma_list_{page+1}", style="primary"))
        if nav: btns.append(nav)
        btns.append([cbtn("Back", "bma_panel", style="primary")])
        return f"<b>Cloned Bots (Page {page+1}/{total_pages})</b>\nTap any bot to stop & remove:", InlineKeyboardMarkup(btns)

    def tpl_view(page: int):
        sync_all_templates(db_file, cloner_globals)
        items = get_all_template_items()
        with sqlite3.connect(db_file, timeout=30) as conn:
            off = {r[0] for r in conn.execute("SELECT tpl FROM disabled_templates").fetchall()}
        total_pages = max(1, (len(items) + PER_PAGE - 1) // PER_PAGE)
        page = max(0, min(page, total_pages - 1))
        btns = []
        for k, tag, title in items[page*PER_PAGE:(page+1)*PER_PAGE]:
            is_on = k not in off
            st = "success" if is_on else "danger"
            btns.append([cbtn(f"{'ON' if is_on else 'OFF'} [{tag}] {title[:22]}", f"bma_tog_{k}|{page}", style=st)])
        nav = []
        if page > 0: nav.append(cbtn("Prev", f"bma_tpls_{page-1}", style="primary"))
        if page + 1 < total_pages: nav.append(cbtn("Next", f"bma_tpls_{page+1}", style="primary"))
        if nav: btns.append(nav)
        btns.append([cbtn("Back", "bma_panel", style="primary")])
        txt = f"<b>ALL Bot Templates (Page {page+1}/{total_pages})</b>\nTap any Standard or Pro template to Hide / Show:"
        return txt, InlineKeyboardMarkup(btns)

    async def cmd_rmbots(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not is_master(update.effective_user.id): return
        txt, kb = panel_view()
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)
        raise ApplicationHandlerStop

    async def bm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not q or not q.from_user: return
        uid, data = q.from_user.id, q.data or ""
        if not data.startswith("bma_"): return
        if not is_master(uid):
            await q.answer("Master Admin only!", show_alert=True)
            raise ApplicationHandlerStop
        await q.answer()
        if data == "bma_close":
            try: await q.message.delete()
            except TelegramError: pass
            raise ApplicationHandlerStop
        if data == "bma_panel":
            txt, kb = panel_view(); await render_bm(q, txt, kb); raise ApplicationHandlerStop
        if data.startswith("bma_list_"):
            txt, kb = bots_list_view(int(data.split("_")[2])); await render_bm(q, txt, kb); raise ApplicationHandlerStop
        if data.startswith("bma_ask_"):
            _, _, bid_s, pg_s = data.split("_"); bid, pg = int(bid_s), int(pg_s)
            row = next((r for r in list_clones(db_file) if int(r[0]) == bid), None)
            if not row:
                txt, kb = bots_list_view(pg); await render_bm(q, txt, kb); raise ApplicationHandlerStop
            _, uname, tpl, oid = row
            txt = f"<b>Confirm Removal</b>\n\nBot: @{html.escape(uname or str(bid))}\nTemplate: <code>{html.escape(tpl or 'std')}</code>\nOwner: <code>{oid}</code>"
            kb = InlineKeyboardMarkup([[cbtn("Confirm Delete", f"bma_del_{bid}_{pg}", style="danger")], [cbtn("Cancel", f"bma_list_{pg}", style="primary")]])
            await render_bm(q, txt, kb); raise ApplicationHandlerStop
        if data.startswith("bma_del_"):
            _, _, bid_s, pg_s = data.split("_"); bid, pg = int(bid_s), int(pg_s)
            await stop_live_clone(bid, cloner_globals); delete_clone_db(db_file, bid)
            txt, kb = bots_list_view(pg); await render_bm(q, f"Removed bot {bid}.\n\n{txt}", kb); raise ApplicationHandlerStop
        if data.startswith("bma_tpls"):
            pg = int(data.split("_")[2]) if len(data.split("_")) > 2 else 0
            txt, kb = tpl_view(pg); await render_bm(q, txt, kb); raise ApplicationHandlerStop
        if data.startswith("bma_tog_"):
            payload = data[8:]
            key, pg_s = payload.rsplit("|", 1) if "|" in payload else (payload, "0")
            with sqlite3.connect(db_file, timeout=30) as conn:
                if conn.execute("SELECT 1 FROM disabled_templates WHERE tpl=?", (key,)).fetchone():
                    conn.execute("DELETE FROM disabled_templates WHERE tpl=?", (key,))
                else:
                    conn.execute("INSERT OR IGNORE INTO disabled_templates (tpl) VALUES (?)", (key,))
                conn.commit()
            sync_all_templates(db_file, cloner_globals)
            txt, kb = tpl_view(int(pg_s)); await render_bm(q, txt, kb); raise ApplicationHandlerStop

    master_app.add_handler(CommandHandler("rmbots", cmd_rmbots), group=-5)
    master_app.add_handler(CallbackQueryHandler(bm_cb, pattern=r"^bma_"), group=-5)
