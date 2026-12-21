import asyncio, html, io, json, os, re, shutil, sqlite3, tempfile, uuid
from urllib.parse import urlparse
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove
from telegram.constants import ChatAction
from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import TelegramError

HAMII_ADMINS = {5232047195, 8623799724}
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
URL_RE = re.compile(r"https?://[^\s<>]+", re.I)

_PF_SRC = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_PF_DST = "".join(
    [chr(0x1D5D4 + i) for i in range(26)]
    + [chr(0x1D5EE + i) for i in range(26)]
    + [chr(0x1D7EC + i) for i in range(10)]
)
_PF_MAP = str.maketrans(_PF_SRC, _PF_DST)

def pf(text: str) -> str:
    return text.translate(_PF_MAP)

MODES = {
    "allinone": {
        "name": "ALL IN ONE DL",
        "hosts": ("instagram.com", "instagr.am", "youtube.com", "youtu.be", "facebook.com", "fb.watch", "fb.com", "x.com", "twitter.com", "pinterest.", "pin.it"),
        "search": True, "audio": True, "video": True, "photo": True,
        "hint": "Paste Instagram, YouTube, Facebook, X, Pinterest link or type a song name.",
        "tags": "IG / YT / FB / X / PIN / SONG SEARCH",
    },
    "musicpro": {
        "name": "MUSIC FINDER",
        "hosts": ("youtube.com", "youtu.be", "soundcloud.com", "instagram.com", "instagr.am", "facebook.com", "fb.watch"),
        "search": True, "audio": True, "video": True, "photo": False,
        "hint": "Type any song name or paste a link to get poster, MP3 audio and video.",
        "tags": "SONG SEARCH / POSTER / MP3 / VIDEO",
    },
    "ytpro": {
        "name": "YOUTUBE PRO",
        "hosts": ("youtube.com", "youtu.be"),
        "search": True, "audio": True, "video": True, "photo": False,
        "hint": "Paste YouTube video or Shorts link, or type a song/video name to search.",
        "tags": "SHORTS / 360P / 720P / 1080P / MP3",
    },
    "pinhd": {
        "name": "PINTEREST HD",
        "hosts": ("pinterest.", "pin.it"),
        "search": False, "audio": False, "video": True, "photo": True,
        "hint": "Paste any public Pinterest Pin photo or idea video link.",
        "tags": "HD PHOTOS / IDEA VIDEOS",
    },
    "fbxpro": {
        "name": "FACEBOOK X PRO",
        "hosts": ("facebook.com", "fb.watch", "fb.com", "x.com", "twitter.com"),
        "search": False, "audio": False, "video": True, "photo": False,
        "hint": "Paste any public Facebook Reel/video or X (Twitter) video link.",
        "tags": "FB REELS / X VIDEOS",
    },
}

soc_states, soc_jobs, soc_search = {}, {}, {}

def cbtn(text, callback_data=None, url=None, style="primary"):
    kw = {"api_kwargs": {"style": style}} if style else {}
    return InlineKeyboardButton(text, url=url, **kw) if url else InlineKeyboardButton(text, callback_data=callback_data, **kw)

def cancel_kb(cb="sm_home"):
    return InlineKeyboardMarkup([[cbtn(pf("CANCEL"), callback_data=cb, style="danger")]])

def init_social_db(db_file: str):
    with sqlite3.connect(db_file, timeout=30) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS social_cfg (
            bot_id INTEGER PRIMARY KEY,
            bot_name TEXT DEFAULT '',
            fsub_id TEXT DEFAULT '',
            fsub_link TEXT DEFAULT '',
            dl_count INTEGER DEFAULT 0
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS social_search (
            skey TEXT PRIMARY KEY, items TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS social_jobs (
            jkey TEXT PRIMARY KEY, url TEXT, title TEXT, artist TEXT,
            dur INTEGER, w INTEGER, h INTEGER, og_vid TEXT, og_img TEXT
        )""")
        conn.commit()

def _has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))

def _host_allowed(url: str, hosts: tuple) -> bool:
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return False
    return any(h in host for h in hosts)

def _fmt_dur(sec) -> str:
    try:
        s = int(sec)
        m, r = divmod(s, 60)
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"
    except Exception:
        return ""

def _to_jpeg(raw: bytes, max_side: int = 1080):
    if not raw:
        return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        if max_side:
            im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception:
        return raw if raw[:2] == b"\xff\xd8" else None

async def _resolve_url(url: str) -> str:
    low = url.lower()
    if not any(k in low for k in ("/share/", "instagr.am", "pin.it", "fb.watch", "youtu.be")):
        return url
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get(url)
            u = str(r.url)
            if "/accounts/login" not in u:
                return u
    except Exception:
        pass
    return url

async def _dl_bytes(url: str, max_bytes: int = 15 * 1024 * 1024):
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=18.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get(url)
            if r.status_code == 200 and 500 < len(r.content) <= max_bytes:
                return r.content
    except Exception:
        pass
    return None

async def _dl_file(url: str, out_path: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=40.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            async with c.stream("GET", url) as r:
                if r.status_code != 200:
                    return False
                total = 0
                with open(out_path, "wb") as f:
                    async for chunk in r.aiter_bytes(65536):
                        total += len(chunk)
                        if total > 48 * 1024 * 1024:
                            return False
                        f.write(chunk)
                return total > 1000
    except Exception:
        return False


async def _itunes_search(query: str, limit: int = 5):
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get("https://itunes.apple.com/search", params={"term": query, "media": "music", "limit": limit})
            js = r.json()
        out = []
        for x in (js.get("results") or []):
            t = (x.get("trackName") or "").strip()
            a = (x.get("artistName") or "").strip()
            if not t: continue
            q_str = f"{a} {t}".strip()
            out.append({
                "title": f"{a} - {t}"[:70] if a else t[:70],
                "artist": a[:40],
                "dur": int((x.get("trackTimeMillis") or 0) / 1000) or None,
                "url": f"ytsearch1:{q_str}",
            })
        return out[:limit]
    except Exception:
        return []

async def _yt_search(query: str, limit: int = 5):
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings",
            "--", f"ytsearch{limit}:{query}",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(p.communicate(), timeout=20)
        items = []
        for line in (out or b"").decode("utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            vid = d.get("id")
            url = d.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
            if url and not url.startswith("http") and vid:
                url = f"https://www.youtube.com/watch?v={vid}"
            if not url:
                continue
            items.append({
                "title": (d.get("title") or "Unknown Track").strip()[:70],
                "artist": (d.get("channel") or d.get("uploader") or "").strip()[:40],
                "dur": d.get("duration"),
                "url": url,
            })
        return items[:limit]
    except Exception:
        return []

async def _fetch_meta(url: str):
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "-J", "--no-playlist", "--no-warnings", "--", url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(p.communicate(), timeout=22)
        if not out:
            return None
        info = json.loads(out.decode("utf-8", errors="ignore").splitlines()[0])
        fmts = {}
        for f in (info.get("formats") or []):
            if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("acodec") not in (None, "none"):
                fmts[int(f.get("height") or 0)] = f["url"]
        thumb = info.get("thumbnail")
        if not thumb and info.get("thumbnails"):
            thumb = info["thumbnails"][-1].get("url")
        return {
            "title": (info.get("title") or info.get("description") or "Media").strip()[:80],
            "artist": (info.get("artist") or info.get("uploader") or info.get("channel") or "").strip()[:45],
            "thumb": thumb,
            "dur": int(info["duration"]) if info.get("duration") else None,
            "w": int(info["width"]) if info.get("width") else None,
            "h": int(info["height"]) if info.get("height") else None,
            "fmts": fmts,
        }
    except Exception:
        return None

async def _fetch_og_media(url: str):
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers={"User-Agent": UA}) as c:
            t = (await c.get(url)).text
        m_img = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', t, re.I) or \
                re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', t, re.I)
        m_vid = re.search(r'<meta[^>]+property=["\']og:video(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']', t, re.I)
        m_ttl = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', t, re.I)
        img = html.unescape(m_img.group(1)) if m_img else None
        if img and "pinimg.com/" in img:
            img_orig = re.sub(r"/\d+x/", "/originals/", img)
            img = img_orig
        vid = html.unescape(m_vid.group(1)) if m_vid else None
        ttl = html.unescape(m_ttl.group(1)).strip()[:80] if m_ttl else "Pinterest Media"
        return vid, img, ttl
    except Exception:
        return None, None, None

async def _dl_video_ytdlp(url: str, out_path: str, qual: str) -> bool:
    h = int(qual) if qual.isdigit() else 720
    if _has_ffmpeg():
        fmt = f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/best[height<={h}][ext=mp4]/best[height<={h}]/best"
        extra = ["--merge-output-format", "mp4"]
    else:
        fmt = f"best[height<={h}][ext=mp4]/best[height<={h}]/best[ext=mp4]/best"
        extra = []
    try:
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "-f", fmt, *extra, "--max-filesize", "48M",
            "--no-playlist", "--no-warnings", "-o", out_path, "--", url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(p.communicate(), timeout=60)
        return os.path.exists(out_path) and 1000 < os.path.getsize(out_path) < 49 * 1024 * 1024
    except Exception:
        return False

async def _dl_audio_ytdlp(url: str, base_out: str):
    if _has_ffmpeg():
        args = ["yt-dlp", "-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "192K",
                "--max-filesize", "48M", "--no-playlist", "--no-warnings", "-o", base_out + ".%(ext)s", "--", url]
    else:
        args = ["yt-dlp", "-f", "bestaudio[ext=m4a]/bestaudio/best",
                "--max-filesize", "48M", "--no-playlist", "--no-warnings", "-o", base_out + ".%(ext)s", "--", url]
    try:
        p = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await asyncio.wait_for(p.communicate(), timeout=60)
        dname, bname = os.path.dirname(base_out), os.path.basename(base_out) + "."
        for fn in os.listdir(dname):
            if fn.startswith(bname):
                full = os.path.join(dname, fn)
                if 1000 < os.path.getsize(full) < 49 * 1024 * 1024:
                    return full
    except Exception:
        pass
    return None

async def _probe_video(path: str):
    try:
        p = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration", "-of", "json", path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(p.communicate(), timeout=8)
        if out:
            js = json.loads(out.decode("utf-8", errors="ignore"))
            st = (js.get("streams") or [{}])[0]
            w, h = int(st.get("width") or 0), int(st.get("height") or 0)
            dur = int(float((js.get("format") or {}).get("duration") or 0))
            return w or None, h or None, dur or None
    except Exception:
        pass
    return None, None, None

async def _frame_thumb(path: str):
    jpg = path + ".jpg"
    try:
        p = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", path, "-vframes", "1", "-vf", "scale=320:-1", jpg,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(p.communicate(), timeout=10)
        if os.path.exists(jpg) and os.path.getsize(jpg) > 500:
            data = open(jpg, "rb").read()
            os.remove(jpg)
            return _to_jpeg(data, 320)
    except Exception:
        pass
    if os.path.exists(jpg):
        try: os.remove(jpg)
        except OSError: pass
    return None

async def _safe_edit(msg, text: str, kb=None):
    try:
        if msg.photo or msg.video or msg.animation or msg.document or msg.audio:
            await msg.edit_caption(caption=text, parse_mode="HTML", reply_markup=kb)
        else:
            await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
    except TelegramError:
        pass

async def _render_sm(q, text: str, kb):
    msg = q.message
    if msg.photo or msg.video or msg.animation or msg.document or msg.audio:
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
        try: await msg.delete()
        except TelegramError: pass
    else:
        try: await msg.edit_text(text=text, parse_mode="HTML", reply_markup=kb)
        except TelegramError as e:
            if "not modified" not in str(e).lower():
                try: await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)
                except TelegramError: pass

def _prune(d: dict, limit: int = 200):
    while len(d) > limit:
        d.pop(next(iter(d)), None)

def attach_social_bot(app, bot_id: int, owner_id: int, helpers: dict, mode: str):
    mcfg = MODES[mode]
    db_query, is_master = helpers["db_query"], helpers["is_master"]
    footer, forward_to_owners = helpers["footer"], helpers["forward_to_owners"]
    get_setting, master_uname = helpers["get_setting"], helpers["master_username"]
    send_start, render_start = helpers.get("send_start"), helpers.get("render_start")

    def is_admin(uid: int) -> bool:
        return uid == owner_id or uid in HAMII_ADMINS or is_master(uid)

    def get_cfg():
        r = db_query("SELECT bot_name, fsub_id, fsub_link, dl_count FROM social_cfg WHERE bot_id=?", (bot_id,), one=True)
        if not r:
            db_query("INSERT OR IGNORE INTO social_cfg (bot_id, bot_name) VALUES (?, ?)", (bot_id, mcfg["name"]))
            return {"name": mcfg["name"], "fsub": "", "flink": "", "dls": 0}
        return {"name": r[0] or mcfg["name"], "fsub": r[1] or "", "flink": r[2] or "", "dls": int(r[3] or 0)}

    def get_banner():
        r = db_query("SELECT banner_type, banner_id FROM clones WHERE bot_id=?", (bot_id,), one=True)
        return (r[0] or "", r[1] or "") if r else ("", "")

    async def is_joined(bot, cfg, uid):
        if not cfg["fsub"] or is_admin(uid):
            return True
        try:
            cid = int(cfg["fsub"]) if cfg["fsub"].lstrip("-").isdigit() else cfg["fsub"]
            return (await bot.get_chat_member(cid, uid)).status not in ("left", "kicked")
        except Exception:
            return True

    def home_view(user):
        cfg = get_cfg()
        txt = (
            "┏━━━━━━━━━━━━━━━━━━━━━━━━┓\n"
            f"  <b>{html.escape(pf(cfg['name'].upper()))}</b>\n"
            "┗━━━━━━━━━━━━━━━━━━━━━━━━┛\n\n"
            f"<b>{html.escape(mcfg['hint'])}</b>\n\n"
            f"<blockquote><b>{pf(mcfg['tags'])}</b>\n"
            f"{pf('POSTER PREVIEW • FAST DELIVERY • NO LOGIN')}</blockquote>"
        )
        rows = [[cbtn(pf("CONTACT ADMIN"), callback_data="c_contact_dev", style="primary")]]
        if cfg["flink"]:
            rows.insert(0, [cbtn(pf("JOIN CHANNEL"), url=cfg["flink"], style="success")])
        if is_admin(user.id):
            rows.append([cbtn(pf("ADMIN PANEL"), callback_data="sma_panel", style="danger")])
        return txt, InlineKeyboardMarkup(rows)

    def admin_view():
        cfg = get_cfg()
        uc = db_query("SELECT COUNT(*) FROM clone_users WHERE bot_id=?", (bot_id,), one=True)[0]
        fstate = pf("ON") if cfg["fsub"] else pf("OFF")
        txt = (
            f"<b>{pf(cfg['name'].upper() + ' ADMIN')}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<b>{pf('USERS')}:</b> <code>{uc}</code>\n"
            f"<b>{pf('DOWNLOADS')}:</b> <code>{cfg['dls']}</code>\n"
            f"<b>{pf('FORCE JOIN')}:</b> <b>{fstate}</b>\n"
            f"<b>{pf('FFMPEG')}:</b> <b>{pf('ON' if _has_ffmpeg() else 'OFF')}</b>"
        )
        kb = InlineKeyboardMarkup([
            [cbtn(pf("BOT NAME"), "sma_name", style="primary"), cbtn(pf("START BANNER"), "sma_ban", style="primary")],
            [cbtn(pf("FORCE JOIN"), "sma_fsub", style="primary"), cbtn(pf("BROADCAST"), "sma_bc", style="success")],
            [cbtn(pf("HOME"), "sm_home", style="danger")],
        ])
        return txt, kb

    async def _send_preview(target_msg, wait_msg, uid: int, raw_url: str):
        url = await _resolve_url(raw_url)
        await _safe_edit(wait_msg, f"<b>{pf('LOADING PREVIEW...')}</b>\n<code>[■■□□□] 40%</code>")
        is_pin = "pinterest." in urlparse(url).netloc.lower()
        meta, og = await asyncio.gather(_fetch_meta(url), _fetch_og_media(url))
        og_vid, og_img, og_ttl = og

        title = (meta.get("title") if meta else None) or og_ttl or "Media"
        artist = (meta.get("artist") if meta else None) or ""
        dur = meta.get("dur") if meta else None
        thumb_url = (meta.get("thumb") if meta else None) or og_img
        raw_thumb = await _dl_bytes(thumb_url) if thumb_url else None
        thumb_hd = _to_jpeg(raw_thumb, 1080) if raw_thumb else None
        thumb_sm = _to_jpeg(raw_thumb, 320) if raw_thumb else None

        is_photo_only = is_pin and not (meta and meta.get("fmts")) and not og_vid and bool(og_img)
        if not meta and not og_vid and not is_photo_only:
            return await _safe_edit(wait_msg, f"<b>{pf('COULD NOT FETCH MEDIA')}</b>\nMake sure the link is public and supported.")

        jid = uuid.uuid4().hex[:8]
        _prune(soc_jobs)
        soc_jobs[f"{bot_id}_{jid}"] = {
            "url": url, "title": title, "artist": artist, "dur": dur,
            "w": (meta.get("w") if meta else None), "h": (meta.get("h") if meta else None),
            "fmts": (meta.get("fmts") if meta else {}),
            "og_vid": og_vid, "og_img": og_img,
            "thumb_sm": thumb_sm, "uid": uid, "busy": False,
        }

        lines = [
            f"<b>{pf('PREVIEW READY')}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━",
            f"<b>{pf('TITLE')}:</b> {html.escape(title)}",
        ]
        if artist:
            lines.append(f"<b>{pf('CHANNEL')}:</b> {html.escape(artist)}")
        if dur:
            lines.append(f"<b>{pf('DURATION')}:</b> <code>{_fmt_dur(dur)}</code>")
        lines.append(f"\n<i>{pf('CHOOSE FORMAT BELOW')}</i>")
        cap = "\n".join(lines)

        rows = []
        if is_photo_only and mcfg["photo"]:
            rows.append([cbtn(pf("DOWNLOAD HD PHOTO"), f"smq_{jid}_photo", style="success")])
        else:
            if mcfg["video"]:
                rows.append([
                    cbtn(pf("VIDEO 360P"), f"smq_{jid}_360", style="primary"),
                    cbtn(pf("VIDEO 720P"), f"smq_{jid}_720", style="success"),
                ])
                rows.append([cbtn(pf("VIDEO 1080P HD"), f"smq_{jid}_1080", style="danger")])
            if mcfg["audio"]:
                rows.append([cbtn(pf("AUDIO MP3 SONG"), f"smq_{jid}_audio", style="success")])
            if is_pin and mcfg["photo"] and og_img:
                rows.append([cbtn(pf("SAVE POSTER PHOTO"), f"smq_{jid}_photo", style="primary")])

        kb = InlineKeyboardMarkup(rows)
        if thumb_hd:
            try:
                await target_msg.reply_photo(photo=thumb_hd, caption=cap, parse_mode="HTML", reply_markup=kb)
                try: await wait_msg.delete()
                except TelegramError: pass
                return
            except TelegramError:
                pass
        await _safe_edit(wait_msg, cap, kb)

    async def _run_search(target_msg, uid: int, query: str):
        wait = await target_msg.reply_html(f"<b>{pf('SEARCHING...')}</b>\n<code>{html.escape(query[:50])}</code>")
        items = await _yt_search(query, limit=3)
        if not items: items = await _itunes_search(query, limit=5)
        if not items:
            return await _safe_edit(wait, f"<b>{pf('NO RESULTS FOUND')}</b>\nTry another song name or paste a direct link.")
        sid = uuid.uuid4().hex[:6]
        _prune(soc_search)
        soc_search[(bot_id, sid)] = items
        db_query('INSERT OR REPLACE INTO social_search (skey, items) VALUES (?, ?)', (f'{bot_id}_{sid}', json.dumps(items)))

        styles = ("primary", "success", "danger")
        txt_lines = [f"<b>{pf('SEARCH RESULTS')}</b>", "━━━━━━━━━━━━━━━━━━━━━━━━"]
        rows = []
        for idx, it in enumerate(items):
            dur_s = f" ({_fmt_dur(it['dur'])})" if it.get("dur") else ""
            txt_lines.append(f"<b>{pf(str(idx + 1))}.</b> {html.escape(it['title'])}{dur_s}")
            btn_lbl = it['title'][:46].strip()
            rows.append([cbtn(f"{idx + 1}. {btn_lbl}", f"smp_{sid}_{idx}", style=styles[idx % 3])])
        txt_lines.append(f"\n<i>{pf('TAP ANY SONG FOR POSTER, MP3 & VIDEO')}</i>")
        await _safe_edit(wait, "\n".join(txt_lines), InlineKeyboardMarkup(rows))

    async def sm_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private": return
        u = update.effective_user; soc_states.pop((bot_id, u.id), None)
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, u.id))
        txt, kb = home_view(u); bt, bid = get_banner()
        try: await update.message.reply_text('\u200b', reply_markup=ReplyKeyboardRemove())
        except Exception: pass
        if send_start: await send_start(update.message, bot_id, txt, kb, bt, bid)
        else: await update.message.reply_html(txt, reply_markup=kb)

    async def sm_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not is_admin(update.effective_user.id): return
        soc_states.pop((bot_id, update.effective_user.id), None)
        txt, kb = admin_view(); await update.message.reply_html(txt, reply_markup=kb)

    async def sm_song_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != "private" or not mcfg["search"]: return
        qtxt = " ".join(context.args).strip()
        if len(qtxt) < 2:
            return await update.message.reply_html(f"<b>{pf('USAGE')}:</b> <code>/song song name</code>")
        if not await is_joined(context.bot, get_cfg(), update.effective_user.id):
            cfg = get_cfg()
            kb = InlineKeyboardMarkup([[cbtn(pf("JOIN CHANNEL"), url=cfg["flink"], style="success")]]) if cfg["flink"] else None
            return await update.message.reply_html(f"<b>{pf('CHANNEL JOIN REQUIRED')}</b>", reply_markup=kb)
        await _run_search(update.message, update.effective_user.id, qtxt)

    async def sm_dev(update: Update, context: ContextTypes.DEFAULT_TYPE):
        md = get_setting("main_dev", master_uname) or master_uname
        await update.message.reply_html(
            f"<b>{pf('ABOUT DEVELOPER')}</b>\n\n<b>{pf('CODED BY')}:</b> HAMII FORGE (@hamiitech)\n<b>{pf('CLONER')}:</b> @{master_uname}\n<b>{pf('DEV')}:</b> @{md}",
            reply_markup=footer(colored=True, in_bot_dev=True),
        )

    async def sm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query; uid, data = q.from_user.id, q.data
        await q.answer()

        if data.startswith("smp_"):
            parts = data.split("_")
            if len(parts) != 3 or not parts[2].isdigit(): return
            items = soc_search.get((bot_id, parts[1]))
            if not items:
                _sr = db_query('SELECT items FROM social_search WHERE skey=?', (f'{bot_id}_{parts[1]}',), one=True)
                if _sr: items = json.loads(_sr[0]); soc_search[(bot_id, parts[1])] = items
            idx = int(parts[2])
            if not items or idx >= len(items):
                return await _safe_edit(q.message, f"<b>{pf('RESULT EXPIRED')}</b>\nSearch again.")
            return await _send_preview(q.message, q.message, uid, items[idx]["url"])

        if data.startswith("smq_"):
            parts = data.split("_")
            if len(parts) != 3: return
            _, jid, kind = parts
            jkey = f"{bot_id}_{jid}"
            job = soc_jobs.get(jkey)
            if not job:
                return await _safe_edit(q.message, f"<b>{pf('LINK EXPIRED')}</b>\nResend link or search again.")
            if job.get("busy"): return
            job["busy"] = True
            tmp_base = os.path.join(tempfile.gettempdir(), f"soc_{bot_id}_{jid}_{kind}")
            created_files = []
            try:
                if kind == "photo":
                    await _safe_edit(q.message, f"<b>{pf('FETCHING HD PHOTO...')}</b>\n<code>[■■■□□] 60%</code>")
                    raw = await _dl_bytes(job.get("og_img"), max_bytes=20 * 1024 * 1024)
                    if not raw:
                        job["busy"] = False
                        return await _safe_edit(q.message, f"<b>{pf('PHOTO FAILED')}</b>")
                    cap = f"<b>{html.escape(job['title'])}</b>\n<b>{pf('VIA')}:</b> @{context.bot.username}"
                    if len(raw) <= 9.5 * 1024 * 1024:
                        await q.message.reply_photo(photo=raw, caption=cap, parse_mode="HTML")
                    else:
                        pfile = tmp_base + ".jpg"
                        open(pfile, "wb").write(raw); created_files.append(pfile)
                        with open(pfile, "rb") as pf_h:
                            await q.message.reply_document(document=pf_h, caption=cap, parse_mode="HTML")
                elif kind == "audio":
                    await _safe_edit(q.message, f"<b>{pf('DOWNLOADING SONG...')}</b>\n<code>[■■■□□] 60%</code>")
                    aud_path = await _dl_audio_ytdlp(job["url"], tmp_base)
                    if not aud_path:
                        job["busy"] = False
                        return await _safe_edit(q.message, f"<b>{pf('AUDIO FAILED')}</b>\nTry video or another link.")
                    created_files.append(aud_path)
                    await _safe_edit(q.message, f"<b>{pf('UPLOADING SONG...')}</b>\n<code>[■■■■■] 100%</code>")
                    try: await context.bot.send_chat_action(q.message.chat_id, ChatAction.UPLOAD_DOCUMENT)
                    except TelegramError: pass
                    mb = os.path.getsize(aud_path) / (1024 * 1024)
                    cap = f"<b>{html.escape(job['title'])}</b>\n<b>{pf('SIZE')}:</b> <code>{mb:.1f} MB</code>\n<b>{pf('VIA')}:</b> @{context.bot.username}"
                    kw = {"caption": cap, "parse_mode": "HTML", "title": job["title"][:60]}
                    if job.get("artist"): kw["performer"] = job["artist"][:60]
                    if job.get("dur"): kw["duration"] = job["dur"]
                    if job.get("thumb_sm"): kw["thumbnail"] = job["thumb_sm"]
                    with open(aud_path, "rb") as af:
                        await q.message.reply_audio(audio=af, **kw)
                else:
                    q_lbl = {"360": "360P", "720": "720P", "1080": "1080P HD"}.get(kind, "HD")
                    await _safe_edit(q.message, f"<b>{pf('DOWNLOADING ' + q_lbl + '...')}</b>\n<code>[■■■□□] 60%</code>")
                    vid_path = tmp_base + ".mp4"
                    created_files.append(vid_path)
                    ok = False
                    target_h = int(kind) if kind.isdigit() else 720
                    fmts = job.get("fmts") or {}
                    cand = [h for h in fmts if h <= target_h]
                    direct = fmts[max(cand)] if cand else job.get("og_vid")
                    if direct:
                        ok = await _dl_file(direct, vid_path)
                    if not ok:
                        ok = await _dl_video_ytdlp(job["url"], vid_path, kind)
                    if not ok and job.get("og_vid") and job["og_vid"] != direct:
                        ok = await _dl_file(job["og_vid"], vid_path)
                    if not ok:
                        job["busy"] = False
                        return await _safe_edit(q.message, f"<b>{pf('DOWNLOAD FAILED')}</b>\nMake sure the post is public.")
                    await _safe_edit(q.message, f"<b>{pf('UPLOADING ' + q_lbl + '...')}</b>\n<code>[■■■■■] 100%</code>")
                    try: await context.bot.send_chat_action(q.message.chat_id, ChatAction.UPLOAD_VIDEO)
                    except TelegramError: pass
                    pw, ph, pdur = await _probe_video(vid_path)
                    vw, vh, vdur = pw or job.get("w"), ph or job.get("h"), pdur or job.get("dur")
                    vth = job.get("thumb_sm") or await _frame_thumb(vid_path)
                    mb = os.path.getsize(vid_path) / (1024 * 1024)
                    rtxt = f" ({vw}x{vh})" if (vw and vh) else ""
                    cap = f"<b>{html.escape(job['title'])}</b>\n<b>{pf('QUALITY')}:</b> <code>{q_lbl}{rtxt}</code> | <code>{mb:.1f} MB</code>\n<b>{pf('VIA')}:</b> @{context.bot.username}"
                    kw = {"caption": cap, "parse_mode": "HTML", "supports_streaming": True}
                    if vw: kw["width"] = vw
                    if vh: kw["height"] = vh
                    if vdur: kw["duration"] = vdur
                    if vth: kw["thumbnail"] = vth
                    with open(vid_path, "rb") as vf:
                        await q.message.reply_video(video=vf, **kw)

                try: await q.message.delete()
                except TelegramError: pass
                db_query("UPDATE social_cfg SET dl_count=dl_count+1 WHERE bot_id=?", (bot_id,))
                soc_jobs.pop(jkey, None)
            except Exception as e:
                job["busy"] = False
                await _safe_edit(q.message, f"<b>{pf('ERROR')}:</b> {html.escape(str(e)[:100])}")
            finally:
                for fp in created_files:
                    if os.path.exists(fp):
                        try: os.remove(fp)
                        except OSError: pass
            return

        if data == "sm_home":
            soc_states.pop((bot_id, uid), None); txt, kb = home_view(q.from_user); bt, bid = get_banner()
            return await (render_start(q, bot_id, txt, kb, bt, bid) if render_start else _render_sm(q, txt, kb))
        if data == "c_contact_dev":
            soc_states[(bot_id, uid)] = "contact_dev"
            return await _render_sm(q, f"<b>{pf('CONTACT ADMIN')}</b>\n\nSend your message below:", cancel_kb("sm_home"))
        if not is_admin(uid): return
        if data in ("sma_panel", "ua_panel"):
            soc_states.pop((bot_id, uid), None); txt, kb = admin_view(); return await _render_sm(q, txt, kb)
        if data in ("sma_name", "sma_ban", "sma_fsub", "sma_bc"):
            soc_states[(bot_id, uid)] = data
            pm = {
                "sma_name": f"<b>{pf('SEND NEW BOT NAME')}</b>",
                "sma_ban": f"<b>{pf('SEND START BANNER')}</b>\nPhoto / GIF / Video",
                "sma_fsub": f"<b>{pf('SEND CHANNEL')}</b>\n<code>@username</code> or <code>-100ID | https://t.me/+link</code>\nSend <code>off</code> to disable.",
                "sma_bc": f"<b>{pf('SEND BROADCAST MESSAGE')}</b>\nText / Photo / Video",
            }
            return await _render_sm(q, pm[data], cancel_kb("sma_panel"))

    async def sm_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.message
        if not msg or not update.effective_user: return
        u = update.effective_user; uid = u.id; st = soc_states.get((bot_id, uid)); cfg = get_cfg()

        if st == "contact_dev":
            soc_states.pop((bot_id, uid), None)
            pb = bytes(await (await msg.photo[-1].get_file()).download_as_bytearray()) if msg.photo else None
            await forward_to_owners(bot_id, context.bot.username, u, msg.caption if msg.photo else (msg.text or ""), pb)
            return await msg.reply_html(f"<b>{pf('MESSAGE SENT TO ADMIN')}</b>")

        if st and is_admin(uid):
            try:
                if st == "sma_name" and msg.text:
                    db_query("UPDATE social_cfg SET bot_name=? WHERE bot_id=?", (msg.text.strip()[:30], bot_id))
                elif st == "sma_fsub" and msg.text:
                    raw = msg.text.strip()
                    if raw.lower() == "off":
                        db_query("UPDATE social_cfg SET fsub_id='', fsub_link='' WHERE bot_id=?", (bot_id,))
                    else:
                        cid, lk = (raw.split("|", 1)[0].strip(), raw.split("|", 1)[1].strip()) if "|" in raw else (raw, f"https://t.me/{raw.lstrip('@')}" if raw.startswith("@") else "")
                        db_query("UPDATE social_cfg SET fsub_id=?, fsub_link=? WHERE bot_id=?", (cid, lk, bot_id))
                elif st == "sma_ban":
                    if msg.animation: db_query("UPDATE clones SET banner_id=?, banner_type='animation' WHERE bot_id=?", (msg.animation.file_id, bot_id))
                    elif msg.video: db_query("UPDATE clones SET banner_id=?, banner_type='video' WHERE bot_id=?", (msg.video.file_id, bot_id))
                    elif msg.photo: db_query("UPDATE clones SET banner_id=?, banner_type='photo' WHERE bot_id=?", (msg.photo[-1].file_id, bot_id))
                elif st == "sma_bc":
                    soc_states.pop((bot_id, uid), None)
                    users = db_query("SELECT user_id FROM clone_users WHERE bot_id=?", (bot_id,), fetch=True)
                    s = f = 0; sm = await msg.reply_html(f"<b>{pf('BROADCASTING')}...</b> ({len(users)})")
                    for (tid,) in users:
                        try: await context.bot.copy_message(tid, msg.chat_id, msg.message_id); s += 1; await asyncio.sleep(0.05)
                        except TelegramError: f += 1
                    return await sm.edit_text(f"<b>{pf('DONE')}</b> | OK: {s} | FAIL: {f}", parse_mode="HTML")
                soc_states.pop((bot_id, uid), None)
                txt, kb = admin_view(); return await msg.reply_html(f"<b>{pf('SAVED')}</b>\n\n{txt}", reply_markup=kb)
            except Exception as e:
                return await msg.reply_html(f"<b>{pf('ERROR')}:</b> {html.escape(str(e)[:120])}")

        text = (msg.text or msg.caption or "").strip()
        if not text: return
        db_query("INSERT OR IGNORE INTO clone_users (bot_id, user_id) VALUES (?, ?)", (bot_id, uid))
        if not await is_joined(context.bot, cfg, uid):
            kb = InlineKeyboardMarkup([[cbtn(pf("JOIN CHANNEL"), url=cfg["flink"], style="success")]]) if cfg["flink"] else None
            return await msg.reply_html(f"<b>{pf('CHANNEL JOIN REQUIRED')}</b>\nJoin first, then send again.", reply_markup=kb)

        m = URL_RE.search(text)
        if m:
            raw_url = m.group(0).rstrip(".,)")
            if not _host_allowed(raw_url, mcfg["hosts"]):
                return await msg.reply_html(f"<b>{pf('UNSUPPORTED LINK')}</b>\n{html.escape(mcfg['hint'])}")
            wait = await msg.reply_html(f"<b>{pf('ANALYZING LINK...')}</b>\n<code>[■□□□□] 20%</code>")
            return await _send_preview(msg, wait, uid, raw_url)

        if mcfg["search"] and len(text) >= 2:
            return await _run_search(msg, uid, text)

    app.add_handler(CommandHandler("start", sm_start))
    app.add_handler(CommandHandler("admin", sm_admin))
    if mcfg["search"]:
        app.add_handler(CommandHandler(["song", "search"], sm_song_cmd))
    app.add_handler(CommandHandler(["developer", "about_developer"], sm_dev))
    app.add_handler(CallbackQueryHandler(sm_cb))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (~filters.COMMAND), sm_msg))
