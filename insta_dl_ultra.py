import asyncio, html, io, json, os, re, sqlite3, tempfile, uuid
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatAction
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
DEFAULT_API = "https://instagram-reels-downloader-api.vercel.app/api/instagram"
IG_RE = re.compile(r"https?://(?:www\.|m\.)?(?:instagram\.com|instagr\.am)/[^\s]+", re.I)
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
ig_states, ig_jobs = {}, {}

def cbtn(text, callback_data=None, url=None, style=None):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="ig_home"):
    return InlineKeyboardMarkup([[cbtn("❌ Cancel", callback_data=cb, style="danger")]])

def init_instadl_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS ig_cfg (
            bot_id INTEGER PRIMARY KEY, bot_name TEXT DEFAULT 'INSTA REELS PRO',
            api_url TEXT DEFAULT '', fsub_id TEXT DEFAULT '', fsub_link TEXT DEFAULT '', dl_count INTEGER DEFAULT 0
        )""")
        conn.commit()

def _to_jpeg(raw: bytes, max_side: int = 1080):
    if not raw: return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        if max_side: im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception:
        return raw if raw[:2] == b"\xff\xd8" else None

def _extract_urls(obj):
    urls = []
    if isinstance(obj, str) and obj.startswith("http"): urls.append(obj)
    elif isinstance(obj, list):
        for x in obj: urls.extend(_extract_urls(x))
    elif isinstance(obj, dict):
        for k in ("url", "video_url", "download_url", "link", "media", "data", "result", "urls"):
            if k in obj: urls.extend(_extract_urls(obj[k]))
    return list(dict.fromkeys(urls))

def _extract_thumb(obj):
    if isinstance(obj, dict):
        for k in ("thumbnail", "thumb", "poster", "cover", "image", "display_url"):
            v = obj.get(k)
            if isinstance(v, str) and v.startswith("http"): return v
        for v in obj.values():
            r = _extract_thumb(v)
            if r: return r
    elif isinstance(obj, list):
        for x in obj:
            r = _extract_thumb(x)
            if r: return r
    return None

async def _resolve_share_url(url: str) -> str:
    if "/share/" not in url.lower() and "instagr.am" not in url.lower(): return url
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get(url)
            u = str(r.url)
            if "instagram.com" in u and "/accounts/login" not in u: return u.split("?")[0]
    except Exception: pass
    return url

async def _fetch_via_api(api_url: str, reel_url: str):
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as c:
            js = (await c.get(api_url, params={"url": reel_url})).json()
        if js.get("success"):
            d = js.get("data"); urls = _extract_urls(d)
            return (urls[0] if urls else None), _extract_thumb(d)
    except Exception: pass
    return None, None

async def _fetch_og_thumb(url: str):
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            t = (await c.get(url)).text
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', t, re.I) or \
            re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', t, re.I)
        if m: return html.unescape(m.group(1))
    except Exception: pass
    return None

async def _download_thumb_bytes(url: str):
    if not url: return None
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers={"User-Agent": UA, "Referer": "https://www.instagram.com/"}) as c:
            r = await c.get(url)
            if r.status_code == 200 and len(r.content) > 500: return r.content
    except Exception: pass
    return None

async def _fetch_meta_ytdlp(reel_url: str):
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "-J", "--no-playlist", "--no-warnings", reel_url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=20)
        if out:
            info = json.loads(out.decode("utf-8", errors="ignore").splitlines()[0])
            fmts = {}
            for f in (info.get("formats") or []):
                if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("acodec") not in (None, "none"):
                    h = int(f.get("height") or 0)
                    fmts[h] = f["url"]
            t = (info.get("title") or info.get("description") or "Instagram Reel").strip()
            return {
                "title": t[:80], "thumb": info.get("thumbnail"),
                "dur": int(info["duration"]) if info.get("duration") else None,
                "w": int(info["width"]) if info.get("width") else None,
                "h": int(info["height"]) if info.get("height") else None,
                "fmts": fmts,
            }
    except Exception: pass
    return None

async def _download_direct(url: str, out_path: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=35.0, follow_redirects=True, headers={"User-Agent": UA, "Referer": "https://www.instagram.com/"}) as c:
            r = await c.get(url)
            if r.status_code == 200 and 1000 < len(r.content) < 49 * 1024 * 1024:
                with open(out_path, "wb") as f: f.write(r.content)
                return True
    except Exception: pass
    return False

async def _download_via_ytdlp(reel_url: str, out_path: str, quality: str) -> bool:
    qmap = {
        "360": "best[height<=360][ext=mp4]/best[height<=360]/best[ext=mp4]/best",
        "720": "best[height<=720][ext=mp4]/best[height<=720]/best[ext=mp4]/best",
        "1080": "best[height<=1080][ext=mp4]/best[height<=1080]/best[ext=mp4]/best",
    }
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "-f", qmap.get(quality, "best[ext=mp4]/best"), "--max-filesize", "48M",
            "--no-playlist", "--no-warnings", "-o", out_path, reel_url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await asyncio.wait_for(p.communicate(), timeout=45)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 1000
    except Exception: return False

async def _probe_video(path: str):
    try:
        p = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration", "-of", "json", path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=8)
        if out:
            js = json.loads(out.decode("utf-8", errors="ignore"))
            st = (js.get("streams") or [{}])[0]
            w, h = int(st.get("width") or 0), int(st.get("height") or 0)
            dur = int(float((js.get("format") or {}).get("duration") or 0))
            return w or None, h or None, dur or None
    except Exception: pass
    return None, None, None

async def _extract_frame_thumb(path: str):
    jpg = path + ".jpg"
    try:
        p = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", path, "-vframes", "1", "-vf", "scale=320:-1", jpg,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await asyncio.wait_for(p.communicate(), timeout=10)
        if os.path.exists(jpg) and os.path.getsize(jpg) > 500:
            data = open(jpg, "rb").read(); os.remove(jpg); return data
    except Exception: pass
    if os.path.exists(jpg):
        try: os.remove(jpg)
        except OSError: pass
    return None

async def _safe_edit(msg, text: str, kb=None):
    try:
        if msg.photo or msg.video or msg.animation or msg.document:
            await msg.edit_caption(caption=text, parse_mode="HTML", reply_markup=kb)
        else:
            await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
    except TelegramError: pass

async def render_ig(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation or msg.document:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError as e:
            if "not modified" not in str(e).lower():
                try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
                except TelegramError: pass

def attach_instadl_bot(app, bot_id: int, owner_id: int, helpers: dict):
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, api_url, fsub_id, fsub_link, dl_count FROM ig_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO ig_cfg (bot_id, api_url) VALUES (?, ?)", (bot_id, DEFAULT_API))
            return {"name": "INSTA REELS PRO", "api": DEFAULT_API, "fsub": "", "flink": "", "dls": 0}
        return {"name": r[0] or "INSTA REELS PRO", "api": r[1] or DEFAULT_API, "fsub": r[2] or "", "flink": r[3] or "", "dls": int(r[4] or 0)}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    async def is_joined(bot, cfg, uid):
        if not cfg["fsub"] or is_admin(uid): return True
        try:
            cid = int(cfg["fsub"]) if cfg["fsub"].lstrip("-").isdigit() else cfg["fsub"]
            return (await bot.get_chat_member(cid, uid)).status not in ("left", "kicked")
        except Exception: return True

    def home_view(user):
        cfg = get_cfg()
        txt = (
            "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
            f"  📥 <b>{html.escape(cfg['name'])}</b>\n"
            "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
            "<b>Send any public Instagram Reel link</b> to preview thumbnail &amp; download in <b>360p / 720p / 1080p</b>!\n\n"
            "<blockquote>▸ Original video size &amp; aspect ratio\n▸ Instant thumbnail preview\n▸ No login required</blockquote>\n\n"
            "👇 <i>Just paste an Instagram link below:</i>"
        )
        rows = [[cbtn("📩 Contact Admin", "c_contact_dev", style="primary")]]
        if cfg["flink"]: rows.insert(0, [cbtn("📢 Join Channel", url=cfg["flink"], style="success")])
        if is_admin(user.id): rows.append([cbtn("👑 Admin Panel", "iga_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        txt = (
            "👑 <b>INSTA REELS PRO — ADMIN</b>\n\n"
            f"👥 <b>Total Users:</b> <code>{uc}</code>\n"
            f"📥 <b>Downloads:</b> <code>{cfg['dls']}</code>\n"
            f"🔒 <b>Force-Join:</b> {'🟢 ON' if cfg['fsub'] else '⚪ OFF'}\n"
            f"🌐 <b>API:</b> <code>{html.escape(cfg['api'][:38])}...</code>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn("🏷 Bot Name", "iga_name", style="primary"), cbtn("🖼 Start Banner", "iga_ban", style="primary")],
            [cbtn("🔒 Set Force-Join", "iga_fsub", style="primary"), cbtn("🌐 Change API URL", "iga_api", style="primary")],
            [cbtn("📢 Broadcast", "iga_bc", style="success")],
            [cbtn("◀️ Home", "ig_home", style="danger")],
        ])
        return txt, kb

    async def ig_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        u = update.effective_user; ig_states.pop((bot_id, u.id), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, u.id))
        txt, kb = home_view(u); bt, bid = get_banner()
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_html(txt, reply_markup=kb)

    async def ig_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        ig_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view(); await update.message.reply_html(txt, reply_markup=kb)

    async def ig_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_html(f"👨‍💻 <b>About Developer</b>\n\n⚡ <b>Coded By:</b> HAMII FORGE (@hamiitech)\n🤖 <b>Cloner:</b> @{master_uname}\n👑 <b>Dev:</b> @{md}", reply_markup=footer(colored=True, in_bot_dev=True))

    async def ig_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()

        if data.startswith("igq_"):
            parts = data.split("_")
            if len(parts) != 3: return
            _, jid, qual = parts
            job = ig_jobs.get(jid)
            if not job:
                return await _safe_edit(q.message, "⚠️ <b>Link expired!</b> Please resend the Instagram link.")
            if job.get("busy"): return
            job["busy"] = True

            q_label = {"360": "360p", "720": "720p HD", "1080": "1080p Full HD"}.get(qual, "HD")
            tmp_path = os.path.join(tempfile.gettempdir(), f"ig_{bot_id}_{jid}_{qual}.mp4")
            try:
                await _safe_edit(q.message, f"⚡ <b>Downloading {q_label}...</b>\n<code>[▰▰▱▱▱] Please wait</code>")
                ok = False
                # 1. Pick cached direct URL first (fast, no double extraction!)
                target_h = int(qual)
                fmts = job.get("fmts") or {}
                cand = [h for h in fmts if h <= target_h]
                direct_url = fmts[max(cand)] if cand else (fmts[max(fmts)] if fmts and target_h >= 720 else None)
                if not direct_url and target_h >= 720:
                    direct_url = job.get("api_dl")
                if direct_url:
                    ok = await _download_direct(direct_url, tmp_path)

                # 2. Fallback to yt-dlp for exact quality if direct download skipped/failed
                if not ok:
                    ok = await _download_via_ytdlp(job["url"], tmp_path, qual)

                # 3. Last fallback: API URL
                if not ok and job.get("api_dl") and job["api_dl"] != direct_url:
                    ok = await _download_direct(job["api_dl"], tmp_path)

                if not ok:
                    job["busy"] = False
                    return await _safe_edit(q.message, "❌ <b>Download failed!</b> Make sure the Reel/Post is public.")

                await _safe_edit(q.message, f"📤 <b>Uploading {q_label}...</b>\n<code>[▰▰▰▰▰] 100%</code>")
                try: await context.bot.send_chat_action(q.message.chat_id, ChatAction.UPLOAD_VIDEO)
                except TelegramError: pass

                # Exact original dimensions + duration + JPEG thumbnail
                pw, ph, pdur = await _probe_video(tmp_path)
                vid_w = pw or job.get("w")
                vid_h = ph or job.get("h")
                vid_dur = pdur or job.get("dur")
                vid_thumb = job.get("thumb_sm")
                if not vid_thumb:
                    raw_f = await _extract_frame_thumb(tmp_path)
                    vid_thumb = _to_jpeg(raw_f, 320) if raw_f else None

                size_mb = os.path.getsize(tmp_path) / (1024 * 1024)
                res_txt = f" ({vid_w}x{vid_h})" if (vid_w and vid_h) else ""
                cap = (
                    f"📥 <b>{html.escape(job['title'])}</b>\n"
                    f"🎬 <b>Quality:</b> <code>{q_label}{res_txt}</code> • <code>{size_mb:.1f} MB</code>\n"
                    f"🤖 <b>Via:</b> @{context.bot.username}"
                )
                kw = {"caption": cap, "parse_mode": "HTML", "supports_streaming": True}
                if vid_w: kw["width"] = vid_w
                if vid_h: kw["height"] = vid_h
                if vid_dur: kw["duration"] = vid_dur
                if vid_thumb: kw["thumbnail"] = vid_thumb

                with open(tmp_path, "rb") as vf:
                    await q.message.reply_video(video=vf, **kw)

                try: await q.message.delete()
                except TelegramError: pass
                db_query("UPDATE ig_cfg SET dl_count=dl_count+1 WHERE bot_id=?", (bot_id,))
                ig_jobs.pop(jid, None)
            except Exception as e:
                job["busy"] = False
                await _safe_edit(q.message, f"❌ <b>Error:</b> {html.escape(str(e)[:100])}")
            finally:
                if os.path.exists(tmp_path):
                    try: os.remove(tmp_path)
                    except OSError: pass
            return

        if data == "ig_home":
            ig_states.pop((bot_id, uid), None); txt, kb = home_view(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else render_ig(q, txt, kb))
        if data == "c_contact_dev":
            ig_states[(bot_id, uid)] = "contact_dev"
            return await render_ig(q, "📩 <b>Contact Admin</b>\n\nSend your message below:", cancel_kb("ig_home"))
        if not is_admin(uid): return
        if data in ("iga_panel", "ua_panel"):
            ig_states.pop((bot_id, uid), None); txt, kb = admin_view(); return await render_ig(q, txt, kb)
        if data in ("iga_name", "iga_ban", "iga_fsub", "iga_api", "iga_bc"):
            ig_states[(bot_id, uid)] = data
            pm = {
                "iga_name": "🏷 Send new Bot Name:",
                "iga_ban": "🖼 Send Start Banner (Photo / GIF / Video):",
                "iga_fsub": "🔒 Send Channel <code>@username</code> or <code>-100ID | https://t.me/+link</code>\nSend <code>off</code> to disable:",
                "iga_api": f"🌐 Send custom Vercel API URL (or <code>default</code>):\nCurrent: <code>{html.escape(get_cfg()['api'])}</code>",
                "iga_bc": "📢 Send broadcast message (Text / Photo / Video):",
            }
            return await render_ig(q, pm[data], cancel_kb("iga_panel"))

    async def ig_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        u = update.effective_user; uid = u.id; st = ig_states.get((bot_id, uid)); cfg = get_cfg()

        if st == "contact_dev":
            ig_states.pop((bot_id, uid), None)
            pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
            await forward_to_owners(bot_id, context.bot.username, u, msg.caption if msg.photo else (msg.text or ""), pb)
            return await msg.reply_text("✅ Message sent to Admin!")

        if st and is_admin(uid):
            try:
                if st == "iga_name" and msg.text: db_query("UPDATE ig_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
                elif st == "iga_api" and msg.text:
                    v = msg.text.strip()
                    db_query("UPDATE ig_cfg SET api_url=? WHERE bot_id=?", (DEFAULT_API if v.lower() == "default" else v, bot_id))
                elif st == "iga_fsub" and msg.text:
                    raw = msg.text.strip()
                    if raw.lower() == "off": db_query("UPDATE ig_cfg SET fsub_id='', fsub_link='' WHERE bot_id=?", (bot_id,))
                    else:
                        cid, lk = (raw.split("|", 1)[0].strip(), raw.split("|", 1)[1].strip()) if "|" in raw else (raw, f"https://t.me/{raw.lstrip('@')}" if raw.startswith("@") else "")
                        db_query("UPDATE ig_cfg SET fsub_id=?, fsub_link=? WHERE bot_id=?", (cid, lk, bot_id))
                elif st == "iga_ban":
                    if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                    elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                    elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
                elif st == "iga_bc":
                    ig_states.pop((bot_id, uid), None)
                    users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                    s = f = 0; sm = await msg.reply_text(f"🚀 Broadcasting to {len(users)} users...")
                    for (tid,) in users:
                        try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                        except TelegramError: f += 1
                    return await sm.edit_text(f"✅ Broadcast Done! ✔️ {s} | ❌ {f}")
                ig_states.pop((bot_id, uid), None)
                txt, kb = admin_view(); return await msg.reply_html(f"✅ Saved!\n\n{txt}", reply_markup=kb)
            except Exception as e:
                return await msg.reply_text(f"❌ Error: {e}")

        text = (msg.text or msg.caption or "").strip()
        m = IG_RE.search(text)
        if not m: return
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        if not await is_joined(context.bot, cfg, uid):
            rows = [[cbtn("📢 Join Channel", url=cfg["flink"], style="success")]] if cfg["flink"] else []
            return await msg.reply_html("🔒 <b>Channel Join Required!</b>\nJoin our channel first, then resend your link.", reply_markup=InlineKeyboardMarkup(rows) if rows else None)

        raw_url = m.group(0).rstrip(".,)")
        wait = await msg.reply_html("⏳ <b>Loading Reel Preview...</b>")
        try:
            reel_url = await _resolve_share_url(raw_url)
            meta, api_res, og_thumb = await asyncio.gather(
                _fetch_meta_ytdlp(reel_url),
                _fetch_via_api(cfg["api"], reel_url),
                _fetch_og_thumb(reel_url),
            )
            api_dl, api_thumb = api_res
            title = (meta.get("title") if meta else None) or "Instagram Reel"
            thumb_url = (meta.get("thumb") if meta else None) or api_thumb or og_thumb
            dur = meta.get("dur") if meta else None

            raw_thumb = await _download_thumb_bytes(thumb_url)
            thumb_hd = _to_jpeg(raw_thumb, 1080) if raw_thumb else None
            thumb_sm = _to_jpeg(raw_thumb, 320) if raw_thumb else None

            jid = uuid.uuid4().hex[:8]
            if len(ig_jobs) > 200: ig_jobs.pop(next(iter(ig_jobs)))
            ig_jobs[jid] = {
                "url": reel_url, "title": title, "api_dl": api_dl,
                "fmts": (meta.get("fmts") if meta else {}),
                "w": (meta.get("w") if meta else None),
                "h": (meta.get("h") if meta else None),
                "dur": dur, "thumb_sm": thumb_sm, "uid": uid, "busy": False,
            }

            dur_line = f"⏱ <b>Duration:</b> <code>{dur}s</code>\n" if dur else ""
            cap = (
                "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\n"
                "  🎬 <b>REEL PREVIEW READY</b>\n"
                "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\n\n"
                f"📝 <b>Title:</b> {html.escape(title)}\n{dur_line}\n"
                "👇 <i>Select quality to download:</i>"
            )
            kb = InlineKeyboardMarkup([
                [cbtn("🎬 360p", f"igq_{jid}_360", style="primary"), cbtn("🎬 720p HD", f"igq_{jid}_720", style="success")],
                [cbtn("🔥 1080p Full HD", f"igq_{jid}_1080", style="danger")],
            ])
            if thumb_hd:
                await msg.reply_photo(photo=thumb_hd, caption=cap, parse_mode="HTML", reply_markup=kb)
                try: await wait.delete()
                except TelegramError: pass
            else:
                await wait.edit_text(cap, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            await wait.edit_text(f"❌ Error: {html.escape(str(e)[:120])}", parse_mode="HTML")

    app.add_handler(CommandHandler("start", ig_start))
    app.add_handler(CommandHandler("admin", ig_admin))
    app.add_handler(CommandHandler(["developer", "about_developer"], ig_dev))
    app.add_handler(CallbackQueryHandler(ig_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), ig_msg))
