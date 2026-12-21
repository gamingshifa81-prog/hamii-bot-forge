import os, py_compile, re, shutil

# 1. Update ultra_bots.py: remove instadl from ULTRA_PAGES, create SOCIAL_PAGES
up = "ultra_bots.py"
shutil.copy(up, up + ".bak_soc")
us = open(up, encoding="utf-8").read()

if '"instadl"' not in us:
    us = re.sub(
        r'(ULTRA_TEMPLATES\s*=\s*\{)',
        r'\1\n    "instadl": ("📥 Insta Reels Pro", "Download public Instagram Reels in HD with Force-Join & Broadcast."),',
        us, count=1,
    )
if "ULTRA_PREVIEWS" in us and '"instadl"' not in us.split("ULTRA_PREVIEWS", 1)[1]:
    us = re.sub(
        r'(ULTRA_PREVIEWS\s*=\s*\{)',
        r'\1\n    "instadl": "• <b>Insta Reels Pro:</b> Users send any public Instagram Reel link and get instant HD video + direct download link.\\n• Includes Force-Join, Custom API URL &amp; Broadcast.",',
        us, count=1,
    )

# Remove "instadl" from ULTRA_PAGES if it was added there
m_pg = re.search(r'(ULTRA_PAGES\s*=\s*\[)(.*?)(\n\])', us, re.S)
if m_pg:
    inner = m_pg.group(2)
    inner = re.sub(r',\s*["\']instadl["\']', '', inner)
    inner = re.sub(r'["\']instadl["\']\s*,?\s*', '', inner)
    inner = re.sub(r',\s*\[\s*\]', '', inner)
    us = us[:m_pg.start(2)] + inner + us[m_pg.end(2):]

if "SOCIAL_PAGES" not in us:
    us += '\n\nSOCIAL_PAGES = [["instadl"]]\n'

open(up, "w", encoding="utf-8").write(us)
py_compile.compile(up, doraise=True)
os.remove(up + ".bak_soc")
print("✅ ultra_bots.py: Moved instadl to SOCIAL_PAGES!")

# 2. Update cloner.py: Add "📱 Social Media Bots" tier button & handler
cp = "cloner.py"
shutil.copy(cp, cp + ".bak_soc")
cs = open(cp, encoding="utf-8").read()

# Ensure insta_dl_ultra is imported, initialized & attached
if "insta_dl_ultra" not in cs:
    if "import giveaway_ultra" in cs:
        cs = cs.replace("import giveaway_ultra", "import giveaway_ultra\nimport insta_dl_ultra", 1)
    elif "import ultra_bots" in cs:
        cs = cs.replace("import ultra_bots", "import ultra_bots\nimport insta_dl_ultra", 1)
    cs = re.sub(
        r'(giveaway_ultra\.init_giveaway_db\(([^)]+)\))',
        r'\1; insta_dl_ultra.init_instadl_db(\2)',
        cs, count=1,
    )
    m_att = re.search(r'^([ \t]*)(?:el)?if\s+([^\n]*["\']giveaway["\'][^\n]*):\r?\n([ \t]+)giveaway_ultra\.attach_giveaway_bot\(([^)]+)\)', cs, re.M)
    if m_att:
        ind, cond, ind2, args = m_att.groups()
        cond_ig = cond.replace('"giveaway"', '"instadl"').replace("'giveaway'", "'instadl'")
        cs = cs[:m_att.end()] + f"\n{ind}elif {cond_ig}:\n{ind2}insta_dl_ultra.attach_instadl_bot({args})" + cs[m_att.end():]

# Add "📱 Social Media Bots" button right after "🚀 Ultra Pro Bot" in Deploy menu
if "tier_social" not in cs:
    cs = re.sub(
        r'([ \t]*\[cbtn\([^)\n]*tier_advance[^)\n]*\)\],?)',
        r'\1\n            [cbtn("📱 Social Media Bots", callback_data="tier_social", style="primary")],',
        cs, count=1,
    )
    # Add tier_social menu description line if Ultra Pro description exists
    cs = cs.replace(
        "Pick your edition below:",
        "📱 <b>Social Media Bots</b> — Instagram Reels &amp; social downloader bots with Force-Join &amp; Broadcast.\n\nPick your edition below:",
        1,
    )
    # Add tier_social callback handler right before tier_advance
    m_adv = re.search(r'^([ \t]*)(?:el)?if\s+q\.data\s*==\s*["\']tier_advance["\']', cs, re.M)
    assert m_adv, "tier_advance handler not found!"
    ind = m_adv.group(1)
    soc_handler = (
        f'{ind}if q.data == "tier_social":\n'
        f'{ind}    keys = [k for pg in getattr(ultra_bots, "SOCIAL_PAGES", [["instadl"]]) for k in pg if k in ultra_bots.ULTRA_TEMPLATES]\n'
        f'{ind}    lines = [f"• <b>{{ultra_bots.ULTRA_TEMPLATES[k][0]}}</b> — {{ultra_bots.ULTRA_TEMPLATES[k][1]}}" for k in keys]\n'
        f'{ind}    btns = [[cbtn(ultra_bots.ULTRA_TEMPLATES[k][0], callback_data=f"utpl_info_{{k}}", style="success")] for k in keys]\n'
        f'{ind}    btns.append([cbtn("◀️ Back", callback_data="new_bot", style="danger")])\n'
        f'{ind}    txt = "📱 <b>Social Media Bots</b>\\n━━━━━━━━━━━━━━━━━━━━━━\\n\\n" + "\\n".join(lines) + "\\n\\n👇 <i>Tap any bot to preview &amp; clone:</i>"\n'
        f'{ind}    return await render_screen(q, txt, InlineKeyboardMarkup(btns))\n\n'
    )
    cs = cs[:m_adv.start()] + soc_handler + cs[m_adv.start():]

open(cp, "w", encoding="utf-8").write(cs)
try:
    py_compile.compile(cp, doraise=True)
    os.remove(cp + ".bak_soc")
    print("✅ cloner.py: NEW '📱 Social Media Bots' UPGRADE READY!")
except Exception as e:
    shutil.copy(cp + ".bak_soc", cp)
    os.remove(cp + ".bak_soc")
    print("❌ ERR (restored):", e)
    raise SystemExit(1)
