import os, py_compile, re, shutil

p = "giveaway_ultra.py"
shutil.copy(p, p + ".bak_en")
s = open(p, encoding="utf-8").read()

# 1. Add Small-Caps font helper + Pure English Photo & Video Auto-Captions
if "def sc(" not in s:
    helper = '''_SC = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
)
def sc(t: str) -> str:
    return (t or "").translate(_SC)

AUTO_PHOTO_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\\n"
    "  ✦ <b>ᴘʜᴏᴛᴏ ᴇᴅɪᴛ ɢɪᴠᴇᴀᴡᴀʏ</b> ✦\\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\\n\\n"
    "<b>Want a custom aesthetic edit featuring your photo &amp; name?</b>\\n\\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Participate Now</b> below\\n"
    "▸ <b>Step 2:</b> Drop your photo &amp; name in the bot\\n"
    "▸ <b>Step 3:</b> Share your card &amp; collect the most votes"
    "</blockquote>\\n\\n"
    "🏆 <i>Highest votes wins a custom signature photo edit!</i>\\n"
    "👇 <b>Tap below to enter for free:</b>"
)

AUTO_VIDEO_CAP = (
    "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\\n"
    "  ✦ <b>ᴠɪᴅᴇᴏ &amp; xᴍʟ ɢɪᴠᴇᴀᴡᴀʏ</b> ✦\\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\\n\\n"
    "<b>Ready to win exclusive editing presets &amp; XML files?</b>\\n\\n"
    "<blockquote>"
    "▸ <b>Step 1:</b> Tap <b>Participate Now</b> below\\n"
    "▸ <b>Step 2:</b> Submit your name in the bot\\n"
    "▸ <b>Step 3:</b> Share your voting card &amp; top the leaderboard"
    "</blockquote>\\n\\n"
    "🏆 <i>Most voted participant wins the official giveaway!</i>\\n"
    "👇 <b>Tap below to enter for free:</b>"
)

MODE_CYCLE = ("photo", "any", "name")'''
    s = s.replace('MODE_CYCLE = ("photo", "any", "name")', helper, 1)

# 2. Upgrade Voting Card to Sleek Small-Caps English Typography
s = re.sub(
    r"def build_entry_card\(.*?return txt, InlineKeyboardMarkup\(rows\)",
    '''def build_entry_card(ev_title: str, entry_id: int, name: str, votes: int, bot_uname: str, ev_id: int, closed: bool = False):
    st = "🔒 Voting is now closed." if closed else "👇 Tap Vote below to support! (Channel join required)"
    txt = (
        "╭━━━━━━━━━━━━━━━━━━━━━━━━╮\\n"
        f"  ✦ <b>{html.escape(sc(ev_title))}</b> ✦\\n"
        "╰━━━━━━━━━━━━━━━━━━━━━━━━╯\\n\\n"
        "<blockquote>"
        f"▸ <b>Participant:</b> {html.escape(name)}\\n"
        f"▸ <b>Entry No:</b> <code>#{entry_id}</code>\\n"
        f"▸ <b>Total Votes:</b> <code>{votes}</code>"
        "</blockquote>\\n\\n"
        f"<i>{st}</i>"
    )
    rows = [[cbtn(f"❤️ Vote ({votes})", f"gv_v_{entry_id}", style="success")]]
    if not closed:
        rows.append([cbtn("🚀 Participate Now", url=f"https://t.me/{bot_uname}?start=join_{ev_id}", style="primary")])
    return txt, InlineKeyboardMarkup(rows)''',
    s,
    count=1,
    flags=re.S,
)

# 3. Upgrade post_vid -> Auto Photo Caption & Auto Video Caption + HTML Parse Mode
old_post = re.search(r"elif st == \"post_vid\":.*?return await msg\.reply_html\(.*?\)", s, flags=re.S)
assert old_post, "post_vid block not found!"
new_post = '''elif st == "post_vid":
                raw_cap = (msg.caption or "").strip()
                new_mode = cfg["mode"]
                if msg.photo:
                    mt, fid, new_mode = "photo", msg.photo[-1].file_id, "photo"
                    cap = html.escape(raw_cap) if raw_cap else AUTO_PHOTO_CAP
                    title = raw_cap.splitlines()[0][:34] if raw_cap else "PHOTO EDIT GIVEAWAY"
                elif msg.video:
                    mt, fid, new_mode = "video", msg.video.file_id, "name"
                    cap = html.escape(raw_cap) if raw_cap else AUTO_VIDEO_CAP
                    title = raw_cap.splitlines()[0][:34] if raw_cap else "VIDEO & XML GIVEAWAY"
                elif msg.animation:
                    mt, fid, new_mode = "animation", msg.animation.file_id, "name"
                    cap = html.escape(raw_cap) if raw_cap else AUTO_VIDEO_CAP
                    title = raw_cap.splitlines()[0][:34] if raw_cap else "VIDEO & XML GIVEAWAY"
                else:
                    mt, fid = "text", ""
                    raw_t = (msg.text or "").strip()
                    cap = html.escape(raw_t) if raw_t else AUTO_VIDEO_CAP
                    title = raw_t.splitlines()[0][:34] if raw_t else "OFFICIAL GIVEAWAY"
                db_query("UPDATE gv_events SET status='ended' WHERE bot_id=? AND status='active'", (bot_id,))
                db_query("INSERT INTO gv_events (bot_id, title, media_type, file_id, caption, status, created_at) VALUES (?, ?, ?, ?, ?, 'active', ?)", (bot_id, title, mt, fid, cap, int(time.time())))
                ev_id = db_query("SELECT MAX(id) FROM gv_events WHERE bot_id=?", (bot_id,), one=True)[0]
                kb = InlineKeyboardMarkup([[cbtn("🚀 Participate Now", url=f"https://t.me/{context.bot.username}?start=join_{ev_id}", style="success")]])
                cid = int(cfg["ch_id"]) if cfg["ch_id"].lstrip("-").isdigit() else cfg["ch_id"]
                if mt == "video": sent = await context.bot.send_video(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                elif mt == "photo": sent = await context.bot.send_photo(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                elif mt == "animation": sent = await context.bot.send_animation(cid, fid, caption=cap, parse_mode="HTML", reply_markup=kb)
                else: sent = await context.bot.send_message(cid, cap, parse_mode="HTML", reply_markup=kb)
                db_query("UPDATE gv_events SET ch_msg_id=? WHERE id=?", (sent.message_id, ev_id))
                db_query("UPDATE gv_cfg SET active_ev=?, entry_mode=?, open_join=1, open_vote=1 WHERE bot_id=?", (ev_id, new_mode, bot_id))
                gv_states.pop((bot_id, uid), None)
                txt, akb = admin_view()
                return await msg.reply_html(f"🚀 <b>Giveaway Published Live!</b>\\n🎨 Auto Mode: <b>{MODE_LABELS[new_mode]}</b>\\n\\n{txt}", reply_markup=akb)'''
s = s[:old_post.start()] + new_post + s[old_post.end():]

# 4. Clean Pure English Typography Across All Bot Screens, Alerts & Proofs
repls = [
    ("  🏆 <b>{html.escape(cfg['name'].upper())}</b>", "  ✦ <b>{html.escape(sc(cfg['name']))}</b> ✦"),
    ("  🏆 <b>GIVEAWAY WINNER ANNOUNCED!</b>", "  🏆 <b>ᴏғғɪᴄɪᴀʟ ɢɪᴠᴇᴀᴡᴀʏ ᴡɪɴɴᴇʀ</b>"),
    ("🏆 <b>GIVEAWAY LIVE LEADERBOARD (TOP 10)</b>", "🏆 <b>ʟɪᴠᴇ ʟᴇᴀᴅᴇʀʙᴏᴀʀᴅ  •  ᴛᴏᴘ 10</b>"),
    ("🏆 <b>WINNER PRIZE DELIVERED!</b>", "✨ <b>ᴘʀɪᴢᴇ ᴅᴇʟɪᴠᴇʀᴇᴅ</b> ✨"),
    ("👇 <i>Participate karo, apna photo/naam channel par drop karwao aur sabse zyada votes laakar jeeto!</i>",
     "👇 <i>Join the giveaway, share your voting card, and collect the most votes to win!</i>"),
    ("👇 <i>Apna post dosto ko share karo — jiske sabse zyada votes honge usi ke naam ka custom photo / edit milega!</i>",
     "👇 <i>Share your card with friends — the highest voted entry wins the giveaway!</i>"),
    ("❌ Ye giveaway close ho chuka hai.", "🔒 This giveaway has already ended."),
    ("❌ Ye giveaway khatam ho chuka hai!", "🔒 This giveaway has ended!"),
    ("🔒 Ye giveaway close ho chuka hai.", "🔒 This giveaway is closed."),
    ("✅ Aap already enter ho chuke hain!", "✅ You have already entered this giveaway!"),
    ("✅ <b>Aap already participated hain!</b>", "✅ <b>You are already registered!</b>"),
    ("⏸ Abhi nayi entries paused hain!", "⏸ New entries are currently paused."),
    ("📭 Abhi koi active giveaway nahi hai.", "📭 No active giveaway right now."),
    ("Abhi tak koi entry nahi aayi hai.", "No entries submitted yet."),
    ("Pehle channel join karo, phir <b>✅ Joined — Continue</b> dabao:",
     "Join the channel first, then tap <b>✅ Joined — Continue</b>:"),
    ("Pehle channel join karo, phir <b>✅ Joined — Vote Now</b> dabakar vote karo:",
     "Join the channel first, then tap <b>✅ Joined — Vote Now</b> to cast your vote:"),
    ("❌ Pehle channel join karo, tabhi vote count hoga!", "❌ Please join the channel first to vote!"),
    ("✅ Aap {en[1]} ko already vote kar chuke hain!", "✅ You have already voted for {en[1]}!"),
    ("🖼 <b>Apna Photo bhejo (caption mein apna Name likh kar)</b>\\n<i>Ya pehle Photo bhejo, phir bot aapse Name pooch lega — turant channel par drop ho jayega!</i>",
     "🖼 <b>Send your Photo</b> (add your Name in the caption, or send them separately).\\n<i>Your voting card will be posted to the channel automatically!</i>"),
    ("✍️ <b>Apna Name bhejo</b> (ya seedha <b>Photo/Video + Name caption</b> mein bhejo):",
     "✍️ <b>Send your Name</b> (or send a <b>Photo/Video with your Name</b> in the caption):"),
    ("✍️ <b>Apna Name bhejo:</b>\\n<i>Name bhejte hi automatically channel par voting ke liye drop ho jayega!</i>",
     "✍️ <b>Send your Name:</b>\\n<i>Your voting card will be posted to the channel automatically!</i>"),
    ("✅ Photo mil gaya! Ab <b>apna Name</b> bhejo (jiske naam ka photo edit hoga):",
     "✅ Photo received! Now send <b>your Name</b>:"),
    ("🖼 Ab <b>apna Photo</b> bhejo — bhejte hi channel par drop ho jayega:",
     "🖼 Now send <b>your Photo</b> to drop your entry in the channel:"),
    ("❌ Apna Photo (caption mein naam ke saath) ya apna Name bhejo!",
     "❌ Please send your Photo (with your name) or send your Name first."),
    ("❌ Kam se kam 2 letters ka naam bhejo!", "❌ Please enter a name with at least 2 characters."),
    ("❌ Please apna ek Photo bhejo!", "❌ Please send a valid Photo!"),
    ("✅ Media mil gaya! Ab <b>apna Name</b> bhejo:", "✅ Media received! Now send <b>your Name</b>:"),
    ("🖼 Photo ya Video attach karni hai toh abhi bhejo, warna <b>⏭ Skip</b> dabao:",
     "🖼 Send a Photo or Video to attach, or tap <b>⏭ Skip</b>:"),
    ("❌ Apna Name ya Photo/Video bhejo!", "❌ Please send your Name or a Photo/Video."),
    ("❌ Photo/Video bhejo ya Skip dabao!", "❌ Send a Photo/Video or tap Skip."),
    ("❌ Valid Name bhejo!", "❌ Please send a valid Name!"),
    ("Aap <b>{html.escape(ev[0])}</b> mein <b>{w[4]} votes</b> ke saath jeet gaye hain! Admin aapke naam ka custom photo / prize yahin bhej denge.",
     "You won <b>{html.escape(ev[0])}</b> with <b>{w[4]} votes</b>! The admin will deliver your custom prize right here shortly."),
    ("🎁 <b>Aapka Giveaway Prize Ready Hai!</b>", "🎁 <b>Your Giveaway Prize Has Arrived!</b>"),
    ("Apna <b>Video, Photo, GIF ya Text</b> caption ke saath bhejo — bhejte hi channel par <b>🚀 Participate in Giveaway</b> button ke saath drop ho jayega!",
     "Just drop a <b>Photo</b> or <b>Video</b> (no caption needed!) — the bot will automatically attach a stylish English caption &amp; <b>🚀 Participate Now</b> button!\\n<i>(Add your own caption only if you want custom text.)</i>"),
    ("📩 <b>Contact Admin</b>\\n\\nApna message bhejo:", "📩 <b>Contact Admin</b>\\n\\nSend your message below:"),
]
for old, new in repls:
    s = s.replace(old, new)

open(p, "w", encoding="utf-8").write(s)
try:
    py_compile.compile(p, doraise=True)
    os.remove(p + ".bak_en")
    print("✅ PURE ENGLISH AUTO-CAPTION + STYLISH FONT READY!")
except Exception as e:
    shutil.copy(p + ".bak_en", p)
    os.remove(p + ".bak_en")
    print("❌ ERR:", e)
    raise SystemExit(1)
