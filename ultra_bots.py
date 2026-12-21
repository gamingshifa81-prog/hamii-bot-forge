import upi_ultra
import vault_ultra
import autoacc_ultra
import react_ultra
import video_ultra
import shop_ultra
import redeemx_ultra
import subbot_ultra
import otpbot_ultra
import aigirl_ultra
import hosthub_ultra
import dstore_ultra
import emojipost_ultra
import giveaway_ultra
import insta_dl_ultra
import social_suite_ultra

ULTRA_TEMPLATES = {
    "fbxpro": ('𝗙𝗕 & 𝗫 𝗩𝗔𝗨𝗟𝗧', 'Facebook Reels & X videos'),
    "pinhd": ('𝗣𝗜𝗡 𝗩𝗔𝗨𝗟𝗧', 'Pinterest HD photos & idea videos'),
    "ytpro": ('𝗧𝗨𝗕𝗘 𝗛𝗗 𝗣𝗥𝗢', 'YouTube videos, Shorts & MP3'),
    "musicpro": ('𝗦𝗢𝗡𝗚 𝗦𝗧𝗨𝗗𝗜𝗢', 'Search songs -> poster, MP3 & video'),
    "allinone": ('𝗢𝗠𝗡𝗜 𝗠𝗘𝗗𝗜𝗔 𝗫', 'IG, YT, FB, X, Pinterest + Song Search'),
    "instadl": ('𝗥𝗘𝗘𝗟𝗦 𝗩𝗔𝗨𝗟𝗧', 'Instagram Reels, posts & share links'),
    "upichannel": ("💳 UPI Paid Channel", "Designer QR, 12-digit UTR & VIP channel delivery."),
    "vaultpro": ("🛡 Secure Vault Pro", "PIN-locked files, view limits & auto-delete."),
    "autoacc": ("✅ Auto-Accept Pro", "1-sec join approval + custom Welcome DM."),
    "reactpro": ("🔥 Auto-Reaction Pro", "Auto-react on every channel & group post."),
    "videovault": ("🎬 Video Vault Pro", "Bulk upload Play Video with auto-delete & lock."),
    "minishop": ("🛍 Mini Shop Pro", "Admin UPI setup, HD QR & instant delivery."),
    "redeemx": ("🎟 RedeemX Pro", "Sell Redeem Codes & Gift Cards with UPI Wallet."),
    "subbot": ("💎 Channel Sub Pro", "Per-plan channels, HD QR, 1-use link & soft-kick."),
    "otpbot": ("📱 OTP Number Pro", "Virtual Numbers, SMS/OTP API, Change/Refund & Wallet."),
    "aigirl": ("💖 AI Girl Pro", "Custom-name real human-like AI girl with Gemini Vision."),
    "hosthub": ("🚀 Bot Hosting Hub", "Host .py/.zip bots with approval, live logs & RAM."),
    "dstore": ("🛒 Digital Store Pro", "Multi-option store, media delivery, HD QR & 2% ref."),
    "emojipost": ("✨ Emoji Post Pro", "Animated custom emojis, color buttons & channel post."),
    "giveaway": ("🏆 Giveaway Vote Pro", "XML & Editing Giveaway video, auto-drop entries & live voting."),
}

ULTRA_PAGES = [
    ["upichannel", "vaultpro", "autoacc", "reactpro", "videovault", "minishop"],
    ["redeemx", "subbot", "otpbot", "aigirl", "hosthub", "dstore"],
    ["emojipost", "giveaway"],
]

ULTRA_PREVIEWS = {
    "fbxpro": '• <b>Facebook X Pro:</b> Public FB Reels &amp; X videos.',
    "pinhd": '• <b>Pinterest HD:</b> Public Pin photos &amp; idea videos.',
    "ytpro": '• <b>YouTube Pro:</b> Shorts, 360p/720p/1080p video &amp; MP3 audio.',
    "musicpro": '• <b>Music Finder:</b> Search by song name -> poster + MP3 audio &amp; video.',
    "allinone": '• <b>All in One DL:</b> IG, YT, FB, X, Pinterest &amp; song search with poster preview.',
    "instadl": "• <b>Insta Reels Pro:</b> Users send any public Instagram Reel link and get instant HD video + direct download link.\n• Includes Force-Join, Custom API URL &amp; Broadcast.",
    "upichannel": "• <b>Designer QR + UTR:</b> Instant VIP channel access after manual approval.",
    "vaultpro": "• <b>Anti-Forward + SHA-256 PIN:</b> Protected file/batch links with auto-delete.",
    "autoacc": "• <b>1-Sec Auto-Approve:</b> Accepts private channel join requests + Welcome DM.",
    "reactpro": "• <b>Channel & Group Auto-React:</b> Custom emoji pool & Big Animation toggle.",
    "videovault": "• <b>Instant Play Video:</b> Bulk upload 100+ videos with auto-delete & forward lock.",
    "minishop": "• <b>Admin UPI Shop:</b> Sell files/links/APKs with HD QR & 1-tap approval.",
    "redeemx": "• <b>Redeem & Gift Store:</b> UPI wallet deposits, bulk codes & auto delivery.",
    "subbot": "• <b>Channel Sub Pro:</b> Per-plan channels, HD QR, 1-use link & soft-kick.",
    "otpbot": "• <b>OTP Number Pro:</b> Plug any SMS panel API URL/Key, countries, Check/Change/Refund.",
    "aigirl": "• <b>AI Girl Pro:</b> Set her custom Name, Age, City & Vibe — real human-like chat.",
    "hosthub": "• <b>Bot Hosting Hub:</b> Upload .py/.zip bots, admin approval, Start/Stop/Logs & live RAM.",
    "dstore": "• <b>Digital Store Pro:</b> Multi-option items, photo/video/file delivery, HD UPI QR & 2% commission.",
    "emojipost": "• <b>Emoji Post Pro:</b> Auto animated custom emojis, colored inline buttons & 1-tap channel publish.",
    "giveaway": "• <b>Giveaway Vote Pro:</b> Drop Editing/XML Giveaway video in channel → users tap button, enter name → auto-drops voting card in channel with join-to-vote protection, live leaderboard & 1-tap Winner announcement.",
}

def init_ultra_db(db_file: str):
    upi_ultra.init_upi_db(db_file)
    vault_ultra.init_vault_db(db_file)
    autoacc_ultra.init_autoacc_db(db_file)
    react_ultra.init_react_db(db_file)
    video_ultra.init_video_db(db_file)
    shop_ultra.init_shop_db(db_file)
    redeemx_ultra.init_redeemx_db(db_file)
    subbot_ultra.init_subbot_db(db_file)
    otpbot_ultra.init_otp_db(db_file)
    aigirl_ultra.init_aigirl_db(db_file)
    hosthub_ultra.init_hosthub_db(db_file)
    dstore_ultra.init_dstore_db(db_file)
    emojipost_ultra.init_emojipost_db(db_file)
    giveaway_ultra.init_giveaway_db(db_file); insta_dl_ultra.init_instadl_db(db_file); social_suite_ultra.init_social_db(db_file)

def attach_ultra_bot(app, bot_id: int, owner_id: int, template: str, helpers: dict):
    if template == "upichannel": return upi_ultra.attach_upi_bot(app, bot_id, owner_id, helpers)
    if template == "vaultpro": return vault_ultra.attach_vault_bot(app, bot_id, owner_id, helpers)
    if template == "autoacc": return autoacc_ultra.attach_autoacc_bot(app, bot_id, owner_id, helpers)
    if template == "reactpro": return react_ultra.attach_react_bot(app, bot_id, owner_id, helpers)
    if template == "videovault": return video_ultra.attach_video_bot(app, bot_id, owner_id, helpers)
    if template == "minishop": return shop_ultra.attach_shop_bot(app, bot_id, owner_id, helpers)
    if template == "redeemx": return redeemx_ultra.attach_redeemx_bot(app, bot_id, owner_id, helpers)
    if template == "subbot": return subbot_ultra.attach_sub_bot(app, bot_id, owner_id, helpers)
    if template == "otpbot": return otpbot_ultra.attach_otp_bot(app, bot_id, owner_id, helpers)
    if template == "aigirl": return aigirl_ultra.attach_aigirl_bot(app, bot_id, owner_id, helpers)
    if template == "hosthub": return hosthub_ultra.attach_hosthub_bot(app, bot_id, owner_id, helpers)
    if template == "dstore": return dstore_ultra.attach_dstore_bot(app, bot_id, owner_id, helpers)
    if template == "emojipost": return emojipost_ultra.attach_emojipost_bot(app, bot_id, owner_id, helpers)
    if template == "giveaway": return giveaway_ultra.attach_giveaway_bot(app, bot_id, owner_id, helpers)
    if template == "instadl": return insta_dl_ultra.attach_instadl_bot(app, bot_id, owner_id, helpers)
    if template in social_suite_ultra.MODES: return social_suite_ultra.attach_social_bot(app, bot_id, owner_id, helpers, template)

def stop_bot_tasks(bot_id: int):
    vault_ultra.stop_bot_tasks(bot_id)
    video_ultra.stop_bot_tasks(bot_id)
    subbot_ultra.stop_bot_tasks(bot_id)
    hosthub_ultra.stop_bot_tasks(bot_id)


SOCIAL_PAGES = [["allinone"], ["musicpro", "ytpro"], ["instadl", "pinhd"], ["fbxpro"]]
