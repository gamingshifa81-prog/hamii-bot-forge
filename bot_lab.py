import importlib
import io
import py_compile
import sqlite3
import sys

MODULES = [
    "cloner",
    "std_bots",
    "vip_bots",
    "gw_vip",
    "ultra_bots",
    "upi_ultra",
    "fsub_mod",
]

def check_syntax():
    print("=== 1. Syntax & Import Check ===")
    ok = True
    for name in MODULES:
        path = f"{name}.py"
        try:
            py_compile.compile(path, doraise=True)
            print(f"  [OK] {path}")
        except FileNotFoundError:
            print(f"  [SKIP] {path} (not found)")
        except Exception as e:
            ok = False
            print(f"  [ERR] {path}: {e}")
    return ok

def check_db_init():
    print("\n=== 2. In-Memory SQLite Schema Check ===")
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE clones (bot_id INTEGER PRIMARY KEY, token TEXT, username TEXT, owner_id INTEGER, welcome_text TEXT, bot_type TEXT, template TEXT, banner_type TEXT DEFAULT '', banner_id TEXT DEFAULT '')")
    cur.execute("CREATE TABLE clone_users (bot_id INTEGER, user_id INTEGER, PRIMARY KEY (bot_id, user_id))")
    cur.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    conn.close()

    checks = [
        ("std_bots", "init_std_db"),
        ("vip_bots", "init_vip_db"),
        ("gw_vip", "init_gw_db"),
        ("ultra_bots", "init_ultra_db"),
        ("upi_ultra", "init_upi_db"),
        ("fsub_mod", "init_fsub_db"),
    ]
    for mod_name, fn_name in checks:
        try:
            m = importlib.import_module(mod_name)
            fn = getattr(m, fn_name, None)
            if callable(fn):
                fn(":memory:")
                print(f"  [OK] {mod_name}.{fn_name}()")
        except Exception as e:
            print(f"  [ERR] {mod_name}.{fn_name}: {e}")

def check_features():
    print("\n=== 3. Feature Dry-Runs (No Telegram Token) ===")
    # Spintax + Watermark check
    try:
        ub = importlib.import_module("ultra_bots")
        if hasattr(ub, "with_watermark"):
            out = ub.with_watermark("{Hi|Hello} test", "Hamii_cloner_bot")
            assert "Hamii_cloner_bot" in out
            print("  [OK] ultra_bots watermark + spintax")
    except Exception as e:
        print(f"  [ERR] ultra_bots dry-run: {e}")

    # Designer QR check
    try:
        uu = importlib.import_module("upi_ultra")
        if hasattr(uu, "generate_designer_qr"):
            buf = uu.generate_designer_qr("test@upi", 99, "VIP Channel", "Hamii_cloner_bot")
            assert isinstance(buf, io.BytesIO) and buf.getbuffer().nbytes > 1000
            print("  [OK] upi_ultra designer QR PNG generation")
    except Exception as e:
        print(f"  [ERR] upi_ultra QR dry-run: {e}")

    # Template registries check
    for mod_name, attr in [("vip_bots", "VIP_TEMPLATES"), ("ultra_bots", "ULTRA_TEMPLATES")]:
        try:
            m = importlib.import_module(mod_name)
            tpls = getattr(m, attr, {})
            print(f"  [OK] {mod_name}.{attr}: {list(tpls.keys())}")
        except Exception as e:
            print(f"  [ERR] {mod_name}.{attr}: {e}")

if __name__ == "__main__":
    sys.path.insert(0, ".")
    s_ok = check_syntax()
    check_db_init()
    check_features()
    sys.exit(0 if s_ok else 1)
cat << 'EOF' > patch_lab.py
import py_compile

with open("cloner.py", "r", encoding="utf-8") as f:
    c = f.read()

if "async def m_lab(" in c:
    print("ℹ️ /lab already present.")
    raise SystemExit(0)

handler_code = '''async def m_lab(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_master(update.effective_user.id):
        return
    vip_list = ", ".join(f"<code>{k}</code>" for k in getattr(vip_bots, "VIP_TEMPLATES", {}))
    ult_list = ", ".join(f"<code>{k}</code>" for k in getattr(ultra_bots, "ULTRA_TEMPLATES", {}))
    txt = (
        "🧪 <b>Bot Sandbox Lab (No Token Needed)</b>\\n\\n"
        f"• <b>VIP Templates:</b> {vip_list or 'N/A'}\\n"
        f"• <b>Ultra Templates:</b> {ult_list or 'N/A'}\\n"
        "• <b>CLI Full Audit:</b> run <code>python3 bot_lab.py</code> in Termux.\\n"
        "• <b>Tip:</b> Reuse 1 spare test bot token and re-clone templates instead of creating 10 bots."
    )
    await update.message.reply_text(txt, parse_mode="HTML")
'''

anchor = 'master_app.add_handler(CommandHandler("start", m_start))'
if anchor not in c:
    print("❌ Anchor not found in cloner.py")
    raise SystemExit(1)

c = c.replace("async def m_start(", handler_code + "\nasync def m_start(", 1)
c = c.replace(anchor, anchor + '\n    master_app.add_handler(CommandHandler("lab", m_lab))', 1)

with open("cloner.py", "w", encoding="utf-8") as f:
    f.write(c)

py_compile.compile("cloner.py", doraise=True)
print("✅ /lab command added to cloner.py")
