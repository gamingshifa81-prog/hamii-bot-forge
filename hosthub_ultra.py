import asyncio, contextlib, html, os, re, shutil, signal, sqlite3, sys, time, zipfile
from pathlib import Path
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
DEFAULT_UPI = "Mahemoodali@fam"
HOST_ROOT = Path("./hosted_bots").resolve()
FREE_MAX_BYTES = 100 * 1024
ADMIN_MAX_BYTES = 10 * 1024 * 1024
MAX_RUN_PER_BOT = 5
hh_states, hh_procs, hh_logs, hh_resumed = {}, {}, {}, set()

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="hh_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def get_pid_rss_mb(pid: int) -> float:
    try:
        for ln in Path(f"/proc/{pid}/status").read_text(errors="ignore").splitlines():
            if ln.startswith("VmRSS:"):
                return round(int(ln.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    return 0.0

def get_ram_info():
    tot = avail = free = buf = cach = 0
    try:
        for ln in Path("/proc/meminfo").read_text(errors="ignore").splitlines():
            p = ln.split()
            if len(p) < 2: continue
            k, v = p[0], int(p[1])
            if k == "MemTotal:": tot = v
            elif k == "MemAvailable:": avail = v
            elif k == "MemFree:": free = v
            elif k == "Buffers:": buf = v
            elif k == "Cached:": cach = v
    except Exception:
        pass
    if tot > 0:
        av = avail if avail > 0 else (free + buf + cach)
        t_mb, a_mb = tot // 1024, av // 1024
        u_mb = max(0, t_mb - a_mb)
        pct = min(100, int((u_mb * 100) / max(1, t_mb)))
        return u_mb, a_mb, t_mb, pct
    try:
        t_mb = (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) // (1024 * 1024)
        return 0, 0, t_mb, 0
    except Exception:
        return 0, 0, 0, 0

def ram_bar(pct: int) -> str:
    f = max(0, min(10, round(pct / 10)))
    return ("▰" * f) + ("▱" * (10 - f)) + f" {pct}%"

def init_hosthub_db(db_file: str):
    HOST_ROOT.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS hh_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT 'HAMII HOSTING HUB',
            enabled INTEGER DEFAULT 1, ref_req INTEGER DEFAULT 2, ref_rew INTEGER DEFAULT 1,
            max_run INTEGER DEFAULT {MAX_RUN_PER_BOT},
            upi_id TEXT DEFAULT '{DEFAULT_UPI}', support_user TEXT DEFAULT 'hamiitech',
            updates_url TEXT DEFAULT 'https://t.me/hamiitech', welcome_pic TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS hh_users (
            bot_id INTEGER, user_id INTEGER, name TEXT DEFAULT '',
            credits INTEGER DEFAULT 1, total_refs INTEGER DEFAULT 0,
            ref_rem INTEGER DEFAULT 0, ref_by INTEGER DEFAULT 0,
            PRIMARY KEY (bot_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS hh_bots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER, owner_id INTEGER,
            name TEXT, path TEXT, entry TEXT, status TEXT DEFAULT 'pending',
            pid INTEGER DEFAULT 0, created_at INTEGER, approved_by INTEGER DEFAULT 0
        );
        """)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(hh_cfg)").fetchall()}
        if "upi_id" not in cols:
            conn.execute(f"ALTER TABLE hh_cfg ADD COLUMN upi_id TEXT DEFAULT '{DEFAULT_UPI}'")
        if "max_run" not in cols:
            conn.execute(f"ALTER TABLE hh_cfg ADD COLUMN max_run INTEGER DEFAULT {MAX_RUN_PER_BOT}")
        conn.commit()

def _safe_zip(src: Path, dest: Path, max_bytes: int):
    try:
        tot = 0
        with zipfile.ZipFile(src) as zf:
            infos = zf.infolist()
            if len(infos) > 200: return False, "Too many files in ZIP."
            for info in infos:
                p = Path(info.filename)
                if p.is_absolute() or ".." in p.parts: return False, "Unsafe path in ZIP."
                tot += info.file_size
                if info.file_size > max_bytes or tot > max_bytes: return False, "Unpacked ZIP exceeds size limit."
            zf.extractall(dest)
        return True, "ok"
    except Exception as e:
        return False, str(e)

def _find_entry(d: Path):
    pys = sorted(p for p in d.rglob("*.py") if "__pycache__" not in p.parts and ".venv" not in p.parts)
    if not pys: return None
    for cand in ("bot.py", "main.py", "app.py"):
        for p in pys:
            if p.name.lower() == cand: return str(p.relative_to(d))
    return str(pys[0].relative_to(d))

async def _stop_hb(hid: int, db_query=None):
    proc = hh_procs.pop(hid, None)
    if proc and proc.returncode is None:
        try: os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            with contextlib.suppress(Exception): proc.terminate()
        try: await asyncio.wait_for(proc.wait(), timeout=5)
        except Exception:
            with contextlib.suppress(Exception): os.killpg(proc.pid, signal.SIGKILL)
    lh = hh_logs.pop(hid, None)
    if lh:
        with contextlib.suppress(Exception): lh.close()
    if db_query:
        db_query("UPDATE hh_bots SET status='stopped', pid=0 WHERE id=?", (hid,))

def stop_bot_tasks(bot_id: int):
    hh_resumed.discard(bot_id)
    for hid, proc in list(hh_procs.items()):
        if getattr(proc, "_parent_bot_id", None) == bot_id:
            with contextlib.suppress(Exception): os.killpg(proc.pid, signal.SIGTERM)
            hh_procs.pop(hid, None)
            lh = hh_logs.pop(hid, None)
            if lh:
                with contextlib.suppress(Exception): lh.close()

async def render_hh(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation or msg.document:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try:
            await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError as e:
            if "not modified" in str(e).lower():
                return
            try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass

def attach_hosthub_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, enabled, ref_req, ref_rew, max_run, upi_id, support_user, updates_url, welcome_pic FROM hh_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO hh_cfg (bot_id) VALUES (?)", (bot_id,))
            return {"name": "HAMII HOSTING HUB", "on": 1, "req": 2, "rew": 1, "max_run": MAX_RUN_PER_BOT, "upi": DEFAULT_UPI, "sup": "hamiitech", "upd": "https://t.me/hamiitech", "pic": ""}
        return {"name": r[0] or "HAMII HOSTING HUB", "on": int(r[1]), "req": int(r[2] or 2), "rew": int(r[3] or 1), "max_run": max(1, int(r[4] or MAX_RUN_PER_BOT)), "upi": r[5] or DEFAULT_UPI, "sup": r[6] or "hamiitech", "upd": r[7] or "https://t.me/hamiitech", "pic": r[8] or ""}

    def ensure_u(user):
        uid = user.id; nm = (user.first_name or "User")[:28]
        r = db_query("SELECT credits, total_refs FROM hh_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO hh_users (bot_id, user_id, name, credits) VALUES (?, ?, ?, 1)", (bot_id, uid, nm))
            return 1, 0
        return int(r[0]), int(r[1])

    async def start_hb(hid: int):
        r = db_query("SELECT path, entry FROM hh_bots WHERE bot_id=? AND id=?", (bot_id, hid), one=True)
        if not r: return False, "Bot not found."
        lim = get_cfg()["max_run"]
        active = sum(1 for p in hh_procs.values() if p.returncode is None and getattr(p, "_parent_bot_id", None) == bot_id)
        if active >= lim: return False, f"Capacity reached ({active}/{lim}). Stop a bot or raise Max Limit."
        d = Path(r[0]).resolve(); ep = (d / r[1]).resolve()
        if not ep.is_file(): return False, "Entrypoint file missing."
        if hid in hh_procs and hh_procs[hid].returncode is None: return True, "Already running."
        lh = open(d / "bot.log", "ab", buffering=0)
        hh_logs[hid] = lh
        def _nice():
            with contextlib.suppress(Exception): os.nice(10)
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-u", str(ep), cwd=str(d), stdout=lh, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "PYTHONUNBUFFERED": "1"}, start_new_session=True, preexec_fn=_nice
            )
            proc._parent_bot_id = bot_id
            hh_procs[hid] = proc
            db_query("UPDATE hh_bots SET status='running', pid=? WHERE id=?", (proc.pid, hid))
            async def _watch():
                code = await proc.wait()
                hh_procs.pop(hid, None); h = hh_logs.pop(hid, None)
                if h:
                    with contextlib.suppress(Exception): h.close()
                db_query("UPDATE hh_bots SET status=?, pid=0 WHERE id=?", ("stopped" if code == 0 else "crashed", hid))
            asyncio.create_task(_watch())
            return True, f"Bot #{hid} started! PID: {proc.pid}"
        except Exception as e:
            with contextlib.suppress(Exception): lh.close()
            hh_logs.pop(hid, None); db_query("UPDATE hh_bots SET status='error', pid=0 WHERE id=?", (hid,))
            return False, f"Launch failed: {e}"

    async def _auto_resume():
        await asyncio.sleep(4)
        rows = db_query("SELECT id FROM hh_bots WHERE bot_id=? AND status='running' ORDER BY id ASC", (bot_id,), fetch=True)
        lim = get_cfg()["max_run"]
        for (hid,) in rows[:lim]:
            if hid not in hh_procs or hh_procs[hid].returncode is not None:
                await start_hb(hid)
                await asyncio.sleep(0.6)

    if bot_id not in hh_resumed:
        hh_resumed.add(bot_id)
        try: asyncio.get_running_loop().create_task(_auto_resume())
        except RuntimeError: pass

    def home_view(user):
        cfg = get_cfg(); cr, _ = ensure_u(user)
        txt = (
            f"🚀 <b>{html.escape(cfg['name'].upper())}</b>\n👋 Welcome, <b>{html.escape(user.first_name or 'User')}</b>!\n\n"
            f"🤖 Host &amp; manage your Python bots in one place.\n💰 <b>Credits:</b> <code>{cr}</code>\n\n"
            f"<blockquote>💙 <b>Coded &amp; Powered by HAMII FORGE • @{master_uname}</b></blockquote>"
        )
        sup_btn = cbtn("🛠 Help", url=f"https://t.me/{cfg['sup'].lstrip('@')}", style="danger") if cfg["sup"] else cbtn("🛠 Help", "c_contact_dev", style="danger")
        rows = [
            [cbtn("➕ Add Bot", "hh_add", style="primary")],
            [cbtn("🤖 My Bots", "hh_my", style="danger"), cbtn("💰 Earn Credits", "hh_earn", style="primary")],
            [cbtn("📢 Updates", url=cfg["upd"], style="success"), sup_btn],
            [cbtn("💎 Paid Hosting", "hh_paid", style="success"), cbtn("⚡ Get Your Own Bot", url=f"https://t.me/{master_uname}", style="danger")],
        ]
        if is_admin(user.id): rows.append([cbtn("⚙️ Admin Control Panel", "hha_panel", style="primary")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        tb = db_query("SELECT COUNT(*) FROM hh_bots WHERE bot_id=?", (bot_id,), one=True)[0]
        pd = db_query("SELECT COUNT(*) FROM hh_bots WHERE bot_id=? AND status='pending'", (bot_id,), one=True)[0]
        rn = sum(1 for p in hh_procs.values() if p.returncode is None and getattr(p, "_parent_bot_id", None) == bot_id)
        u_mb, a_mb, t_mb, pct = get_ram_info()
        ram_s = f"{u_mb}/{t_mb} MB ({pct}%) · Free: {a_mb} MB" if t_mb else f"Cloner RSS: {get_pid_rss_mb(os.getpid())} MB"
        txt = (
            "⚙️ <b>HOSTING HUB — ADMIN PANEL</b>\n\n"
            f"🟢 {'ENABLED' if cfg['on'] else 'PAUSED'} | 👥 Users: {uc} | ⏳ Pending: {pd}\n"
            f"▶️ <b>Running:</b> {rn}/{cfg['max_run']} | 📂 Total Hosted: {tb}\n"
            f"🧠 <b>Live RAM:</b> <code>{ram_s}</code>\n"
            f"💳 <code>{html.escape(cfg['upi'])}</code> | 🎁 {cfg['req']} refs = {cfg['rew']}"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("📊 Live RAM Status", "hha_ram", style="primary"), cbtn(f"📈 Max Limit ({cfg['max_run']})", "hha_lim", style="primary")],
            [cbtn(f"📂 All ({tb})", "hha_all", style="primary"), cbtn(f"⏳ Pending ({pd})", "hha_pend", style="success")],
            [cbtn("▶️ Start All", "hha_startall", style="success"), cbtn("🛑 Stop All", "hha_stopall", style="danger")],
            [cbtn(f"⚡ Host: {'ON' if cfg['on'] else 'OFF'}", "hha_tog", style="success" if cfg["on"] else "danger"), cbtn("💳 Set UPI", "hha_upi", style="success")],
            [cbtn("🎁 Ref Rule", "hha_ref", style="primary"), cbtn("🆘 Support", "hha_sup", style="primary")],
            [cbtn("🏷 Name", "hha_name", style="primary"), cbtn("🖼 Welcome Pic", "hha_pic", style="primary")],
            [cbtn("🗑 Remove Pic", "hha_rmpic", style="danger"), cbtn("📢 Broadcast", "hha_bc", style="success")],
            [cbtn("🔒 Force-Join", "fsub_panel", style="primary"), cbtn("◀️ Home", "hh_home", style="danger")],
        ])
        return txt, kb

    def ram_view():
        u_mb, a_mb, t_mb, pct = get_ram_info()
        eng_mb = get_pid_rss_mb(os.getpid())
        tot_clones = db_query("SELECT COUNT(*) FROM clones", (), one=True)[0]
        live_all = [(hid, p) for hid, p in list(hh_procs.items()) if p.returncode is None]
        live_this = [(hid, p) for hid, p in live_all if getattr(p, "_parent_bot_id", None) == bot_id]
        bot_lines, hosted_rss = [], 0.0
        for hid, p in live_this:
            rmb = get_pid_rss_mb(p.pid); hosted_rss += rmb
            nm_r = db_query("SELECT name FROM hh_bots WHERE id=?", (hid,), one=True)
            nm = (nm_r[0] if nm_r else f"Bot#{hid}")[:18]
            bot_lines.append(f"• <b>#{hid}</b> {html.escape(nm)} — <code>{rmb:.1f} MB</code> (PID {p.pid})")
        sys_block = (
            f"📊 <b>Bar:</b> <code>{ram_bar(pct)}</code>\n"
            f"▸ <b>Used:</b> {u_mb} MB | <b>Free:</b> {a_mb} MB | <b>Total:</b> {t_mb} MB"
            if t_mb else "▸ <b>Device RAM:</b> Restricted by Android kernel"
        )
        txt = (
            "🧠 <b>LIVE RAM &amp; SERVER STATUS</b>\n\n"
            f"{sys_block}\n"
            f"▸ <b>Cloner Engine + {tot_clones} Clones:</b> <code>{eng_mb:.1f} MB</code>\n"
            f"▸ <b>Hosted Bots (This / Global):</b> {len(live_this)}/{get_cfg()['max_run']} | Global: {len(live_all)}\n"
            f"▸ <b>Hosted Bots RAM:</b> <code>{hosted_rss:.1f} MB</code>\n\n"
            "🤖 <b>Running Hosted Bots:</b>\n" + ("\n".join(bot_lines) if bot_lines else "<i>No hosted bot running right now.</i>")
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🔄 Refresh RAM", "hha_ram", style="success")],
            [cbtn("▶️ Start All", "hha_startall", style="primary"), cbtn("🛑 Stop All", "hha_stopall", style="danger")],
            [cbtn("◀️ Admin Panel", "hha_panel", style="danger")],
        ])
        return txt, kb

    async def hh_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        u = update.effective_user; uid = u.id; hh_states.pop((bot_id, uid), None)
        is_new = not db_query("SELECT 1 FROM hh_users WHERE bot_id=? AND user_id=?", (bot_id, uid), one=True)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        ensure_u(u); cfg = get_cfg()
        if is_new and context.args and context.args[0].startswith("ref_"):
            try:
                rid = int(context.args[0][4:])
                if rid != uid and db_query("SELECT 1 FROM hh_users WHERE bot_id=? AND user_id=?", (bot_id, rid), one=True):
                    db_query("UPDATE hh_users SET ref_by=? WHERE bot_id=? AND user_id=?", (rid, bot_id, uid))
                    db_query("UPDATE hh_users SET total_refs=total_refs+1, ref_rem=ref_rem+1 WHERE bot_id=? AND user_id=?", (bot_id, rid))
                    rem = db_query("SELECT ref_rem FROM hh_users WHERE bot_id=? AND user_id=?", (bot_id, rid), one=True)[0]
                    if rem >= cfg["req"]:
                        earn = (rem // cfg["req"]) * cfg["rew"]
                        db_query("UPDATE hh_users SET credits=credits+?, ref_rem=? WHERE bot_id=? AND user_id=?", (earn, rem % cfg["req"], bot_id, rid))
                        try: await context.bot.send_message(rid, f"🎉 <b>Referral Bonus!</b> +{earn} credit(s) added!", parse_mode="HTML")
                        except TelegramError: pass
            except Exception: pass
        txt, kb = home_view(u)
        if cfg["pic"]:
            try: return await update.message.reply_photo(cfg["pic"], caption=txt, parse_mode="HTML", reply_markup=kb)
            except TelegramError: pass
        await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def hh_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        txt, kb = admin_view(); await update.message.reply_text(txt, parse_mode="HTML", reply_markup=kb)

    async def hh_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_text(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Coded By:</b> HAMII FORGE (@hamiitech)\n🤖 <b>Cloner:</b> @{master_uname}\n👑 <b>Dev:</b> @{md}", parse_mode="HTML", reply_markup=footer(colored=True, in_bot_dev=True))

    async def hh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer(); cfg = get_cfg()
        if data == "hh_home":
            hh_states.pop((bot_id, uid), None); txt, kb = home_view(q.from_user); return await render_hh(q, txt, kb)
        if data == "c_contact_dev":
            hh_states[(bot_id, uid)] = "contact_dev"; return await render_hh(q, "📩 Send your message for Owner:", cancel_kb("hh_home"))
        if data == "hh_add":
            if not cfg["on"] and not is_admin(uid): return await render_hh(q, "🔧 Hosting paused by admin.", InlineKeyboardMarkup([[cbtn("◀️ Home", "hh_home", style="danger")]]))
            cr, _ = ensure_u(q.from_user)
            if cr <= 0 and not is_admin(uid): return await render_hh(q, "⚠️ <b>0 Credits!</b> Invite friends to earn credits.", InlineKeyboardMarkup([[cbtn("💰 Earn Credits", "hh_earn", style="primary")], [cbtn("◀️ Home", "hh_home", style="danger")]]))
            hh_states[(bot_id, uid)] = "upload"
            return await render_hh(q, "🚀 <b>ADD NEW BOT</b>\n📦 Send your <code>.py</code> or <code>.zip</code> file (Free max 100 KB):", cancel_kb("hh_home"))
        if data == "hh_my":
            rows = db_query("SELECT id, name, status FROM hh_bots WHERE bot_id=? AND owner_id=? ORDER BY id DESC", (bot_id, uid), fetch=True)
            if not rows: return await render_hh(q, "📭 No bots hosted yet.", InlineKeyboardMarkup([[cbtn("➕ Add Bot", "hh_add", style="primary")], [cbtn("◀️ Home", "hh_home", style="danger")]]))
            btns = [[cbtn(f"#{i} · {n[:20]} [{st}]", f"hh_b_{i}", style="primary")] for i, n, st in rows] + [[cbtn("➕ Add Bot", "hh_add", style="success"), cbtn("◀️ Home", "hh_home", style="danger")]]
            return await render_hh(q, f"🤖 <b>MY BOTS ({len(rows)})</b>", InlineKeyboardMarkup(btns))
        if data.startswith("hh_b_"):
            hid = int(data[5:]); r = db_query("SELECT owner_id, name, entry, status FROM hh_bots WHERE bot_id=? AND id=?", (bot_id, hid), one=True)
            if not r or (r[0] != uid and not is_admin(uid)): return
            alive = hid in hh_procs and hh_procs[hid].returncode is None
            rmb = f" | 🧠 {get_pid_rss_mb(hh_procs[hid].pid):.1f} MB" if alive else ""
            btns = [[cbtn("🛑 Stop", f"hh_stop_{hid}", style="danger") if alive else cbtn("▶️ Start", f"hh_go_{hid}", style="success")], [cbtn("🔄 Restart", f"hh_rst_{hid}", style="primary"), cbtn("📋 Logs", f"hh_log_{hid}", style="primary")], [cbtn("🗑 Delete", f"hh_del_{hid}", style="danger"), cbtn("◀️ Back", "hh_my", style="primary")]]
            return await render_hh(q, f"🤖 <b>BOT #{hid}</b>\n📄 <code>{html.escape(r[1])}</code> | ⚙️ <code>{html.escape(r[2])}</code>\n📊 Status: <b>{('RUNNING' if alive else r[3]).upper()}</b>{rmb}", InlineKeyboardMarkup(btns))
        if data.startswith(("hh_go_", "hh_stop_", "hh_rst_", "hh_log_", "hh_del_")):
            act, hid = data.split("_")[1], int(data.split("_")[2])
            r = db_query("SELECT owner_id, path, status, approved_by FROM hh_bots WHERE bot_id=? AND id=?", (bot_id, hid), one=True)
            if not r or (r[0] != uid and not is_admin(uid)): return
            back = InlineKeyboardMarkup([[cbtn("🤖 Details", f"hh_b_{hid}", style="primary"), cbtn("🏠 Home", "hh_home", style="danger")]])
            if act == "go":
                if r[2] == "pending" and not is_admin(uid): return await render_hh(q, "⏳ Waiting for admin approval.", back)
                ok, res = await start_hb(hid); return await render_hh(q, ("✅ " if ok else "❌ ") + html.escape(res), back)
            if act == "stop": await _stop_hb(hid, db_query); return await render_hh(q, f"🛑 Bot #{hid} stopped.", back)
            if act == "rst": await _stop_hb(hid, db_query); ok, res = await start_hb(hid); return await render_hh(q, ("✅ " if ok else "❌ ") + html.escape(res), back)
            if act == "log":
                lp = Path(r[1]) / "bot.log"; txt = lp.read_text(errors="replace")[-3000:] if lp.exists() else "No logs yet."
                return await render_hh(q, f"📋 <b>LOGS #{hid}</b>\n<pre>{html.escape(txt)}</pre>", back)
            if act == "del":
                await _stop_hb(hid, db_query)
                if r[3] and r[2] not in ("pending", "rejected"): db_query("UPDATE hh_users SET credits=credits+1 WHERE bot_id=? AND user_id=?", (bot_id, r[0]))
                shutil.rmtree(Path(r[1]), ignore_errors=True); db_query("DELETE FROM hh_bots WHERE id=?", (hid,))
                return await render_hh(q, f"🗑 Bot #{hid} deleted!", InlineKeyboardMarkup([[cbtn("🤖 My Bots", "hh_my", style="primary"), cbtn("🏠 Home", "hh_home", style="danger")]]))
        if data == "hh_earn":
            cr, tr = ensure_u(q.from_user); link = f"https://t.me/{context.bot.username}?start=ref_{uid}"
            return await render_hh(q, f"🎁 <b>REFER &amp; EARN</b>\n🎯 {cfg['req']} refs = {cfg['rew']} credit(s)\n👥 Refs: {tr} | 💰 Credits: {cr}\n\n<code>{link}</code>", InlineKeyboardMarkup([[cbtn("◀️ Home", "hh_home", style="danger")]]))
        if data == "hh_paid":
            sup = f"https://t.me/{cfg['sup'].lstrip('@')}" if cfg["sup"] else f"https://t.me/{master_uname}"
            return await render_hh(q, f"💎 <b>PAID HOSTING</b>\n💳 UPI: <code>{html.escape(cfg['upi'])}</code>\n📢 @hamiitech", InlineKeyboardMarkup([[cbtn("👑 Contact Owner", url=sup, style="success")], [cbtn("◀️ Home", "hh_home", style="danger")]]))

        if not is_admin(uid): return
        if data in ("hha_panel", "ua_panel"): hh_states.pop((bot_id, uid), None); txt, kb = admin_view(); return await render_hh(q, txt, kb)
        if data == "hha_ram": txt, kb = ram_view(); return await render_hh(q, txt, kb)
        if data == "hha_tog": db_query("UPDATE hh_cfg SET enabled=1-enabled WHERE bot_id=?", (bot_id,)); txt, kb = admin_view(); return await render_hh(q, txt, kb)
        if data == "hha_rmpic": db_query("UPDATE hh_cfg SET welcome_pic='' WHERE bot_id=?", (bot_id,)); txt, kb = admin_view(); return await render_hh(q, f"🗑 Removed!\n\n{txt}", kb)
        if data == "hha_startall":
            rows = db_query("SELECT id FROM hh_bots WHERE bot_id=? AND status IN ('stopped','crashed','error') ORDER BY id ASC", (bot_id,), fetch=True)
            ok_c = fail_c = 0
            for (hid,) in rows:
                ok, _ = await start_hb(hid)
                if ok: ok_c += 1; await asyncio.sleep(0.5)
                else: fail_c += 1; break
            txt, kb = admin_view(); return await render_hh(q, f"▶️ Started: <b>{ok_c}</b> | Stopped/Limit: <b>{fail_c}</b>\n\n{txt}", kb)
        if data == "hha_stopall":
            rows = db_query("SELECT id FROM hh_bots WHERE bot_id=? AND status='running'", (bot_id,), fetch=True)
            for (hid,) in rows: await _stop_hb(hid, db_query)
            txt, kb = admin_view(); return await render_hh(q, f"🛑 Stopped {len(rows)} bot(s).\n\n{txt}", kb)
        if data in ("hha_all", "hha_pend"):
            sql = "SELECT id, name, status FROM hh_bots WHERE bot_id=? AND status='pending' ORDER BY id DESC LIMIT 20" if data == "hha_pend" else "SELECT id, name, status FROM hh_bots WHERE bot_id=? ORDER BY id DESC LIMIT 20"
            rows = db_query(sql, (bot_id,), fetch=True)
            if not rows: return await render_hh(q, "📭 None found.", InlineKeyboardMarkup([[cbtn("◀️ Panel", "hha_panel", style="danger")]]))
            btns = [[cbtn(f"#{i} {n[:18]} [{st}]", f"hh_b_{i}", style="primary")] for i, n, st in rows] + [[cbtn("◀️ Panel", "hha_panel", style="danger")]]
            return await render_hh(q, "📂 <b>HOSTED BOTS</b>", InlineKeyboardMarkup(btns))
        if data.startswith(("hha_ok_", "hha_no_", "hha_src_")):
            act, hid = data.split("_")[1], int(data.split("_")[2])
            r = db_query("SELECT owner_id, name, path, status FROM hh_bots WHERE bot_id=? AND id=?", (bot_id, hid), one=True)
            if not r: return
            if act == "src":
                arch = HOST_ROOT / f"src_{hid}.zip"; shutil.make_archive(str(arch.with_suffix("")), "zip", r[2])
                with open(arch, "rb") as fp: await context.bot.send_document(uid, fp, filename=f"bot_{hid}_source.zip")
                arch.unlink(missing_ok=True); return
            if r[3] != "pending": return await q.answer("Already processed!", show_alert=True)
            if act == "ok":
                if not is_admin(r[0]):
                    cr = (db_query("SELECT credits FROM hh_users WHERE bot_id=? AND user_id=?", (bot_id, r[0]), one=True) or (0,))[0]
                    if cr <= 0: db_query("UPDATE hh_bots SET status='rejected' WHERE id=?", (hid,)); return await q.message.reply_text("❌ 0 credits.")
                    db_query("UPDATE hh_users SET credits=credits-1 WHERE bot_id=? AND user_id=?", (bot_id, r[0]))
                db_query("UPDATE hh_bots SET status='stopped', approved_by=? WHERE id=?", (uid, hid))
                ok, res = await start_hb(hid)
                try: await context.bot.send_message(r[0], f"✅ <b>Bot #{hid} Approved!</b>\n{html.escape(res)}", parse_mode="HTML")
                except TelegramError: pass
                return await q.message.reply_text(f"✅ Approved #{hid}: {res}")
            shutil.rmtree(Path(r[2]), ignore_errors=True); db_query("UPDATE hh_bots SET status='rejected', approved_by=? WHERE id=?", (uid, hid))
            try: await context.bot.send_message(r[0], f"❌ Request #{hid} Rejected.")
            except TelegramError: pass
            return await q.message.reply_text(f"❌ Rejected #{hid}.")
        if data in ("hha_lim", "hha_upi", "hha_ref", "hha_sup", "hha_pic", "hha_name", "hha_bc"):
            hh_states[(bot_id, uid)] = data
            pm = {"hha_lim": "📈 Send Max Running Bots limit (e.g. <code>5</code> or <code>10</code>):", "hha_upi": "💳 Send UPI ID:", "hha_ref": "🎁 Format: <code>REFS CREDITS</code>:", "hha_sup": "🆘 Send @username (or off):", "hha_pic": "🖼 Send Welcome Photo:", "hha_name": "🏷 Send Hub Name:", "hha_bc": "📢 Send broadcast:"}
            return await render_hh(q, pm[data], cancel_kb("hha_panel"))

    async def hh_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        uid = update.effective_user.id; st = hh_states.get((bot_id, uid))
        if not st: return
        try:
            if st == "contact_dev":
                hh_states.pop((bot_id, uid), None)
                pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
                await forward_to_owners(bot_id, context.bot.username, update.effective_user, msg.caption if msg.photo else (msg.text or ""), pb)
                return await msg.reply_text("✅ Sent to Owner!")
            if st == "upload":
                if not msg.document: return await msg.reply_text("❌ Upload a .py or .zip file.", reply_markup=cancel_kb("hh_home"))
                doc = msg.document; fn = Path(doc.file_name or "bot.py").name; suf = Path(fn).suffix.lower()
                if suf not in (".py", ".zip"): return await msg.reply_text("❌ Only .py / .zip allowed.")
                lim = ADMIN_MAX_BYTES if is_admin(uid) else FREE_MAX_BYTES
                if (doc.file_size or 0) > lim: return await msg.reply_text(f"❌ Max size: {lim // 1024} KB.")
                hh_states.pop((bot_id, uid), None)
                safe = re.sub(r"[^A-Za-z0-9_.-]", "_", fn)[:60]
                dest = HOST_ROOT / str(bot_id) / f"{uid}_{int(time.time())}"; dest.mkdir(parents=True, exist_ok=True)
                tmp = dest / safe; await (await doc.get_file()).download_to_drive(str(tmp))
                if suf == ".py": entry = safe
                else:
                    ok, why = _safe_zip(tmp, dest, lim * 4); tmp.unlink(missing_ok=True)
                    if not ok: shutil.rmtree(dest, ignore_errors=True); return await msg.reply_text(f"❌ ZIP rejected: {why}")
                    entry = _find_entry(dest)
                    if not entry: shutil.rmtree(dest, ignore_errors=True); return await msg.reply_text("❌ No .py file in ZIP.")
                db_query("INSERT INTO hh_bots (bot_id, owner_id, name, path, entry, status, created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?)", (bot_id, uid, safe, str(dest), entry, int(time.time())))
                hid = db_query("SELECT MAX(id) FROM hh_bots WHERE bot_id=?", (bot_id,), one=True)[0]
                await msg.reply_text(f"✅ <b>Request #{hid} Submitted!</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[cbtn("🏠 Home", "hh_home", style="primary")]]))
                akb = InlineKeyboardMarkup([[cbtn("✅ Approve", f"hha_ok_{hid}", style="success"), cbtn("❌ Reject", f"hha_no_{hid}", style="danger")], [cbtn("📦 Source", f"hha_src_{hid}", style="primary")]])
                try: await context.bot.send_message(owner_id, f"📥 <b>HOST REQUEST #{hid}</b>\n👤 <code>{uid}</code> | 📄 <code>{html.escape(safe)}</code>", parse_mode="HTML", reply_markup=akb)
                except TelegramError: pass
                return
            if not is_admin(uid): return
            if st == "hha_lim" and msg.text: db_query("UPDATE hh_cfg SET max_run=? WHERE bot_id=?", (max(1, min(30, int(msg.text.strip()))), bot_id))
            elif st == "hha_upi" and msg.text and "@" in msg.text: db_query("UPDATE hh_cfg SET upi_id=? WHERE bot_id=?", (msg.text.strip(), bot_id))
            elif st == "hha_ref" and msg.text: a, b = msg.text.strip().split(); db_query("UPDATE hh_cfg SET ref_req=?, ref_rew=? WHERE bot_id=?", (max(1, int(a)), max(1, int(b)), bot_id))
            elif st == "hha_sup" and msg.text: db_query("UPDATE hh_cfg SET support_user=? WHERE bot_id=?", ("" if msg.text.strip().lower() == "off" else msg.text.strip(), bot_id))
            elif st == "hha_name" and msg.text: db_query("UPDATE hh_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
            elif st == "hha_pic" and msg.photo: db_query("UPDATE hh_cfg SET welcome_pic=? WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
            elif st == "hha_bc":
                hh_states.pop((bot_id, uid), None)
                users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                for (tid,) in users:
                    try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                    except TelegramError: f += 1
                return await sm.edit_text(f"✅ Done! ✔️ {s} | ❌ {f}")
            else: return
            hh_states.pop((bot_id, uid), None); txt, kb = admin_view(); await msg.reply_text(f"✅ Saved!\n\n{txt}", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await msg.reply_text(f"❌ Error: {e}")

    app.add_handler(CommandHandler("start", hh_start))
    app.add_handler(CommandHandler("admin", hh_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], hh_dev))
    app.add_handler(CallbackQueryHandler(hh_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), hh_msg))
