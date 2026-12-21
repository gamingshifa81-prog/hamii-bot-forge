import re

with open("cloner.py", "r", encoding="utf-8") as f:
    s = f.read()

if "_start_clone_transport" not in s:
    hook = '''
import live_tpl_mod as _ltpl
import neon_sync as _nsync

async def _start_clone_transport(app, bot_id: int, set_wh: bool = True):
    await app.updater.start_polling(drop_pending_updates=True, bootstrap_retries=-1, allowed_updates=Update.ALL_TYPES, error_callback=_poll_err_cb)
'''
    s = s.replace("MASTER_BOT_REF = None", "MASTER_BOT_REF = None\n" + hook, 1)

# 1) Custom template hook inside start_clone_bot
if "attach_custom_bot" not in s:
    target = '    fsub_mod.attach_fsub(app, bot_id, owner_id, db_query, is_master, _fsub_back)'
    add_c = target + '''
    if _init_cfg and _ltpl.is_custom_template(DB_FILE, _init_cfg["template"]):
        _ltpl.attach_custom_bot(app, bot_id, owner_id, _init_cfg["template"], {
            "db_query": db_query, "is_master": is_master, "footer": build_clone_footer,
            "forward_to_owners": forward_to_owners, "get_setting": get_setting,
            "master_username": MASTER_USERNAME, "send_start": send_clone_start_pic,
            "render_start": render_clone_start_pic
        }, DB_FILE)
        await app.initialize()
        await setup_clone_menu_btn(app.bot)
        await app.start()
        await _start_clone_transport(app, bot_id)
        running_clones[bot_id] = app
        return'''
    s = s.replace(target, add_c, 1)

# 2) Replace start_polling inside start_clone_bot with transport hook
s = re.sub(
    r'await app\.updater\.start_polling\(drop_pending_updates=True, bootstrap_retries=-1, allowed_updates=Update\.ALL_TYPES, error_callback=_poll_err_cb\)',
    'await _start_clone_transport(app, bot_id)',
    s
)

# 3) Safe updater stop in stop_clone_bot + Neon sync
s = s.replace('await app.updater.stop()', 'if getattr(app, "updater", None) and app.updater.running: await app.updater.stop()')
if '_nsync.save_db_async(DB_FILE)' not in s:
    s = s.replace('db_query("DELETE FROM clone_fsub_cfg WHERE bot_id=?", (bot_id,))',
                  'db_query("DELETE FROM clone_fsub_cfg WHERE bot_id=?", (bot_id,))\n    _nsync.save_db_async(DB_FILE)')
    s = s.replace('await start_clone_bot(token, me.id, uid)',
                  'await start_clone_bot(token, me.id, uid)\n                _nsync.save_db_async(DB_FILE)')
    s = s.replace('set_setting("def_clone_type", mtype)',
                  'set_setting("def_clone_type", mtype)\n            _nsync.save_file("default_clone_start." + ext)\n            _nsync.save_db_async(DB_FILE)')

# 4) Add colored "Add New Bot (.py)" button to Master Admin Hub
if 'ltpl_add' not in s:
    s = s.replace(
        '[cbtn("🗑 Remove / Manage Bots", callback_data="bma_panel", style="danger")],',
        '[cbtn("➕ Add New Bot (.py / Code)", callback_data="ltpl_add", style="success")],\n         [cbtn("🧩 Custom Bot Templates", callback_data="ltpl_list", style="primary")],\n         [cbtn("🗑 Remove / Manage Bots", callback_data="bma_panel", style="danger")],'
    )

# 5) Fix Downloader BACK button & show custom Downloader bots
s = s.replace('if q.data == "m_newbot":', 'if q.data in ("m_newbot", "new_bot"):')
if 'get_social_customs' not in s:
    s = s.replace(
        '[cbtn("𝗙𝗕 & 𝗫 𝗩𝗔𝗨𝗟𝗧", callback_data="utpl_go_fbxpro", style="primary")],',
        '[cbtn("𝗙𝗕 & 𝗫 𝗩𝗔𝗨𝗟𝗧", callback_data="utpl_go_fbxpro", style="primary")],\n            *[[cbtn(nm, callback_data=f"utpl_go_{sl}", style="success")] for sl, nm, _ in _ltpl.get_social_customs()],'
    )

# 6) Allow ticket reply even if clone evicted from LRU RAM
if '_fallback_tok' not in s:
    s = s.replace(
        'target_bot = context.bot if src_bid == 0 else (running_clones[src_bid].bot if src_bid in running_clones else None)',
        '_fallback_tok = db_query("SELECT token FROM clones WHERE bot_id=?", (src_bid,), one=True) if src_bid else None\n        target_bot = context.bot if src_bid == 0 else (running_clones[src_bid].bot if src_bid in running_clones else (Bot(_fallback_tok[0]) if _fallback_tok else None))'
    )

with open("cloner.py", "w", encoding="utf-8") as f:
    f.write(s)
print("PATCHED cloner.py OK!")
