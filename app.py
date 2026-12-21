import os, json, time, sqlite3, urllib.parse, requests
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)
DB = "cloner.db"

def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS bots (bid TEXT PRIMARY KEY, token TEXT, username TEXT, tier TEXT, owner_id TEXT, cfg TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")

init_db()

def get_meta(k, default=""):
    with db() as c:
        r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

def set_meta(k, v):
    with db() as c:
        c.execute("INSERT OR REPLACE INTO meta (k,v) VALUES (?,?)", (k, str(v)))

def get_bot(bid):
    with db() as c:
        r = c.execute("SELECT * FROM bots WHERE bid=?", (str(bid),)).fetchone()
        if not r: return None
        d = dict(r)
        d["cfg"] = json.loads(d["cfg"] or "{}")
        return d

def save_bot(b):
    with db() as c:
        c.execute("INSERT OR REPLACE INTO bots VALUES (?,?,?,?,?,?)",
            (str(b["bid"]), b["token"], b["username"], b["tier"], str(b["owner_id"]), json.dumps(b["cfg"])))

def all_bots():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT bid,username,tier,owner_id FROM bots").fetchall()]

def del_bot(bid):
    b = get_bot(bid)
    if b: tg(b["token"], "deleteWebhook", {"drop_pending_updates": True})
    with db() as c:
        c.execute("DELETE FROM bots WHERE bid=?", (str(bid),))

def tg(tok, method, data=None):
    try:
        return requests.post(f"https://api.telegram.org/bot{tok}/{method}", json=data or {}, timeout=12).json()
    except Exception as e:
        return {"ok": False, "description": str(e)}

def base_url():
    u = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if u: return u
    return request.url_root.rstrip("/").replace("http://", "https://")

def deploy_clone(token, tier, owner_id, host):
    token = token.strip()
    if ":" not in token or not token.split(":")[0].isdigit():
        return False, "Invalid @BotFather token!"
    mt = get_meta("master_token")
    if mt and token.split(":")[0] == mt.split(":")[0]:
        return False, "Master bot ka token clone nahi kar sakte!"
    me = tg(token, "getMe")
    if not me.get("ok"):
        return False, "Token galat ya revoked hai!"
    res = me["result"]
    bid = str(res["id"])
    uname = res.get("username", "bot")
    wh = f"{host}/wh/{bid}"
    sr = tg(token, "setWebhook", {"url": wh, "drop_pending_updates": True})
    if not sr.get("ok"):
        return False, "Webhook error: " + str(sr.get("description", "failed"))
    old = get_bot(bid)
    cfg = old["cfg"] if old else {
        "welcome": f"Welcome to @{uname}!",
        "upi": "",
        "plans": [{"name": "30 Days VIP", "price": 99}],
        "kws": {},
        "users": [],
        "refs": {}
    }
    save_bot({"bid": bid, "token": token, "username": uname, "tier": tier, "owner_id": owner_id or (old["owner_id"] if old else ""), "cfg": cfg})
    return True, {"bid": bid, "username": uname, "tier": tier}

HTML = """<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HAMII BOT FORGE — Unlimited Cloner</title>
<style>
*{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,sans-serif}
body{background:#09040f;color:#f3e8ff;padding:16px}
.w{max-width:650px;margin:0 auto}
.c{background:#140b24;border:1px solid #5b21b6;border-radius:14px;padding:16px;margin-bottom:14px}
h1{font-size:1.4rem;color:#c084fc}.g{color:#fbbf24}
p{font-size:.82rem;color:#a78bfa;margin:4px 0 10px}
label{display:block;font-size:.78rem;color:#c4b5fd;margin:8px 0 4px}
input,select{width:100%;padding:10px;border-radius:8px;border:1px solid #4c1d95;background:#0b0514;color:#fff}
.btn{width:100%;margin-top:12px;padding:11px;border:0;border-radius:9px;font-weight:700;background:linear-gradient(90deg,#7c3aed,#ec4899);color:#fff;cursor:pointer}
.btn2{background:linear-gradient(90deg,#d97706,#7c3aed)}
.sm{padding:6px 10px;border:0;border-radius:7px;font-size:.74rem;font-weight:700;color:#fff;cursor:pointer;text-decoration:none}
.gr{background:#16a34a}.rd{background:#dc2626}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px;background:#0b0514;border:1px solid #3b0764;border-radius:10px;margin-top:8px;flex-wrap:wrap}
.tag{font-size:.7rem;padding:2px 7px;border-radius:99px;background:#14532d;color:#4ade80;font-weight:700}
</style></head><body><div class="w">
<div class="c"><h1>⚡ HAMII <span class="g">UNLIMITED CLONER</span></h1>
<p>Webhook Engine Active • Cloned Bots: <b id="tot">0</b> • Master Bot: <b id="mst">OFF</b></p></div>

<div class="c"><h3>🚀 Instant Clone Bot (Auto Webhook)</h3>
<label>@BotFather Token</label><input id="tk" placeholder="123456789:AAF...">
<label>Bot Type</label><select id="tr"><option>Normal</option><option>Pro</option><option>Pro Max</option><option>Downloader</option></select>
<button class="btn" onclick="cloneBot()">⚡ Launch Bot Instant</button>
<p id="ms" style="color:#fbbf24;margin-top:8px"></p></div>

<div class="c"><h3>👑 Connect Master Telegram Bot (1-Time)</h3>
<p>Isse log seedha Telegram par hi unlimited bots clone kar payenge.</p>
<label>Master Bot Token (@HAMII_TG_BOT)</label><input id="mtk" placeholder="Master @BotFather Token">
<label>Your Admin Telegram ID</label><input id="aid" value="8623799724">
<button class="btn btn2" onclick="setMaster()">🔗 Activate Master Bot</button>
<p id="mms" style="color:#4ade80;margin-top:8px"></p></div>

<div class="c"><h3>🤖 Live Cloned Bots</h3><div id="ls"></div></div>
</div><script>
async function ld(){
  const d=await (await fetch('/api/bots')).json();
  document.getElementById('tot').innerText=d.bots.length;
  document.getElementById('mst').innerText=d.master?'@'+d.master:'OFF';
  document.getElementById('ls').innerHTML=d.bots.length?d.bots.map(b=>`<div class="row"><div><b>@${b.username}</b> <span class="tag">${b.tier}</span></div><div style="display:flex;gap:6px"><a class="sm gr" target="_blank" href="https://t.me/${b.username}">Open</a><button class="sm rd" onclick="rm('${b.bid}')">Del</button></div></div>`).join(''):'<p>Abhi koi cloned bot nahi hai.</p>';
}
async function cloneBot(){
  document.getElementById('ms').innerText='Deploying...';
  const r=await fetch('/api/clone',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:document.getElementById('tk').value,tier:document.getElementById('tr').value})});
  const d=await r.json();
  document.getElementById('ms').innerText=d.ok?'✅ Live: @'+d.bot.username+' (Send /admin inside bot)':('❌ '+d.error);
  if(d.ok){document.getElementById('tk').value='';ld();}
}
async function setMaster(){
  document.getElementById('mms').innerText='Connecting...';
  const r=await fetch('/api/set_master',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:document.getElementById('mtk').value,admin_id:document.getElementById('aid').value})});
  const d=await r.json();
  document.getElementById('mms').innerText=d.ok?'✅ Master Bot Active: @'+d.username:('❌ '+d.error);
  if(d.ok){document.getElementById('mtk').value='';ld();}
}
async function rm(id){await fetch('/api/delete/'+id,{method:'POST'});ld();}
ld(); setInterval(ld,8000);
</script></body></html>"""

@app.route("/")
def home(): return render_template_string(HTML)

@app.route("/ping")
def ping(): return "OK", 200

@app.route("/api/bots")
def api_bots():
    return jsonify({"bots": all_bots(), "master": get_meta("master_user")})

@app.route("/api/clone", methods=["POST"])
def api_clone():
    d = request.get_json(silent=True) or {}
    ok, res = deploy_clone(d.get("token", ""), d.get("tier", "Normal"), "", base_url())
    return jsonify({"ok": True, "bot": res}) if ok else (jsonify({"ok": False, "error": res}), 400)

@app.route("/api/delete/<bid>", methods=["POST"])
def api_delete(bid):
    del_bot(bid)
    return jsonify({"ok": True})

@app.route("/api/set_master", methods=["POST"])
def api_set_master():
    d = request.get_json(silent=True) or {}
    tok = d.get("token", "").strip()
    aid = str(d.get("admin_id", "")).strip()
    me = tg(tok, "getMe")
    if not me.get("ok"): return jsonify({"ok": False, "error": "Invalid Master token!"}), 400
    uname = me["result"].get("username", "bot")
    wh = f"{base_url()}/master_wh"
    sr = tg(tok, "setWebhook", {"url": wh, "drop_pending_updates": True})
    if not sr.get("ok"): return jsonify({"ok": False, "error": sr.get("description", "Webhook error")}), 400
    set_meta("master_token", tok)
    set_meta("master_user", uname)
    if aid: set_meta("master_admin", aid)
    return jsonify({"ok": True, "username": uname})

@app.route("/master_wh", methods=["POST"])
def master_wh():
    try:
        mt = get_meta("master_token")
        if not mt: return "OK", 200
        upd = request.get_json(silent=True) or {}
        if "callback_query" in upd:
            cq = upd["callback_query"]
            uid = str(cq["from"]["id"])
            cid = cq["message"]["chat"]["id"]
            data = cq.get("data", "")
            tg(mt, "answerCallbackQuery", {"callback_query_id": cq["id"]})
            if data.startswith("tier:"):
                tier = data.split(":", 1)[1]
                set_meta("st_" + uid, tier)
                tg(mt, "sendMessage", {"chat_id": cid, "text": f"🎭 Selected: <b>{tier}</b>\n\nAb @BotFather se naya token copy karke seedha yahan paste kar do:", "parse_mode": "HTML"})
            elif data == "mybots":
                mine = [b for b in all_bots() if str(b["owner_id"]) == uid]
                if not mine:
                    tg(mt, "sendMessage", {"chat_id": cid, "text": "Abhi tumhara koi cloned bot nahi hai."})
                else:
                    kb = [[{"text": f"🤖 @{b['username']} ({b['tier']})", "url": f"https://t.me/{b['username']}"}, {"text": "🗑 Del", "callback_data": "del:" + b["bid"]}] for b in mine[:20]]
                    tg(mt, "sendMessage", {"chat_id": cid, "text": f"🤖 <b>Your Cloned Bots ({len(mine)}):</b>", "parse_mode": "HTML", "reply_markup": {"inline_keyboard": kb}})
            elif data.startswith("del:"):
                bid = data.split(":", 1)[1]
                b = get_bot(bid)
                if b and (str(b["owner_id"]) == uid or uid == get_meta("master_admin")):
                    del_bot(bid)
                    tg(mt, "sendMessage", {"chat_id": cid, "text": "✅ Bot deleted!"})
            return "OK", 200

        msg = upd.get("message") or {}
        txt = (msg.get("text") or "").strip()
        if not txt: return "OK", 200
        uid = str(msg["from"]["id"])
        cid = msg["chat"]["id"]
        mu = json.loads(get_meta("m_users", "[]"))
        if uid not in mu:
            mu.append(uid)
            set_meta("m_users", json.dumps(mu))

        if txt.startswith("/start"):
            set_meta("st_" + uid, "")
            kb = {"inline_keyboard": [
                [{"text": "🚀 Normal Bot", "callback_data": "tier:Normal"}, {"text": "⚡ Pro Bot", "callback_data": "tier:Pro"}],
                [{"text": "👑 Pro Max (VIP)", "callback_data": "tier:Pro Max"}, {"text": "📥 Downloader", "callback_data": "tier:Downloader"}],
                [{"text": "🤖 My Cloned Bots", "callback_data": "mybots"}]
            ]}
            tg(mt, "sendMessage", {"chat_id": cid, "text": f"⚡ <b>HAMII UNLIMITED CLONER</b>\n\nTotal Live Bots: <b>{len(all_bots())}</b>\nNeeche se bot select karo aur apna @BotFather token bhejo:", "parse_mode": "HTML", "reply_markup": kb})
        elif txt.startswith("/broadcast ") and uid == get_meta("master_admin"):
            btxt = txt.replace("/broadcast ", "", 1)
            for u in mu: tg(mt, "sendMessage", {"chat_id": u, "text": btxt})
            tg(mt, "sendMessage", {"chat_id": cid, "text": f"✅ Sent to {len(mu)} users."})
        elif ":" in txt and txt.split(":")[0].isdigit():
            tier = get_meta("st_" + uid) or "Normal"
            ok, res = deploy_clone(txt, tier, uid, base_url())
            if ok:
                set_meta("st_" + uid, "")
                kb = {"inline_keyboard": [[{"text": f"🚀 Open @{res['username']}", "url": f"https://t.me/{res['username']}"}]]}
                tg(mt, "sendMessage", {"chat_id": cid, "text": f"✅ <b>Bot Deployed!</b>\n\n🤖 @{res['username']}\n🎭 Edition: <b>{tier}</b>\n⚙️ Bot mein jakar <code>/admin</code> bhejo.", "parse_mode": "HTML", "reply_markup": kb})
            else:
                tg(mt, "sendMessage", {"chat_id": cid, "text": "❌ " + str(res)})
    except Exception:
        pass
    return "OK", 200

@app.route("/wh/<bid>", methods=["POST"])
def clone_wh(bid):
    try:
        b = get_bot(bid)
        if not b: return "OK", 200
        tok, cfg, uname, tier = b["token"], b["cfg"], b["username"], b["tier"]
        upd = request.get_json(silent=True) or {}

        if "callback_query" in upd:
            cq = upd["callback_query"]
            uid, cid, data = str(cq["from"]["id"]), cq["message"]["chat"]["id"], cq.get("data", "")
            tg(tok, "answerCallbackQuery", {"callback_query_id": cq["id"]})
            if data == "ref":
                cnt = cfg.get("refs", {}).get(uid, 0)
                tg(tok, "sendMessage", {"chat_id": cid, "text": f"🔗 <b>Your Invite Link:</b>\n<code>https://t.me/{uname}?start=ref_{uid}</code>\n\n👥 Total Invites: <b>{cnt}</b>", "parse_mode": "HTML"})
            elif data == "stats":
                tg(tok, "sendMessage", {"chat_id": cid, "text": f"📊 <b>@{uname} Stats</b>\n👥 Users: <b>{len(cfg.get('users', []))}</b>\n🎭 Plan: <b>{tier}</b>", "parse_mode": "HTML"})
            elif data == "vip":
                plans = cfg.get("plans", [])
                kb = [[{"text": f"💎 {p['name']} — ₹{p['price']}", "callback_data": f"buy:{i}"}] for i, p in enumerate(plans)]
                tg(tok, "sendMessage", {"chat_id": cid, "text": "👑 <b>Choose a VIP Plan:</b>", "parse_mode": "HTML", "reply_markup": {"inline_keyboard": kb}})
            elif data.startswith("buy:"):
                idx = int(data.split(":")[1])
                p = cfg.get("plans", [])[idx]
                upi = cfg.get("upi", "")
                if not upi:
                    tg(tok, "sendMessage", {"chat_id": cid, "text": "⚠️ Owner ne abhi UPI set nahi kiya hai (/setupi)."})
                else:
                    uri = f"upi://pay?pa={upi}&pn={uname}&am={p['price']}&cu=INR"
                    qr = "https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=" + urllib.parse.quote(uri)
                    tg(tok, "sendPhoto", {"chat_id": cid, "photo": qr, "caption": f"💎 <b>{p['name']}</b>\n💰 Amount: <b>₹{p['price']}</b>\n\nScan QR karke pay karo aur screenshot yahan bhejo.", "parse_mode": "HTML"})
            elif data == "help":
                tg(tok, "sendMessage", {"chat_id": cid, "text": f"ℹ️ <b>@{uname}</b>\nDirect message bhejo ya /start dabao." , "parse_mode": "HTML"})
            return "OK", 200

        msg = upd.get("message") or {}
        if not msg: return "OK", 200
        uid, cid = str(msg["from"]["id"]), msg["chat"]["id"]
        txt = (msg.get("text") or "").strip()

        if uid not in cfg["users"]:
            cfg["users"].append(uid)
            if txt.startswith("/start ref_"):
                rid = txt.replace("/start ref_", "", 1).strip()
                if rid and rid != uid:
                    cfg["refs"][rid] = cfg["refs"].get(rid, 0) + 1
            save_bot(b)

        if txt.startswith("/start"):
            kb = [[{"text": "📊 Stats", "callback_data": "stats"}, {"text": "ℹ️ Help", "callback_data": "help"}]]
            if tier in ("Pro", "Pro Max"):
                kb.insert(0, [{"text": "🔗 Refer & Earn", "callback_data": "ref"}])
            if tier == "Pro Max":
                kb.insert(0, [{"text": "💎 VIP Plans", "callback_data": "vip"}])
            tg(tok, "sendMessage", {"chat_id": cid, "text": cfg.get("welcome", f"Welcome to @{uname}!"), "parse_mode": "HTML", "reply_markup": {"inline_keyboard": kb}})
        elif txt == "/admin":
            if not b["owner_id"]:
                b["owner_id"] = uid
                save_bot(b)
            if str(b["owner_id"]) != uid:
                tg(tok, "sendMessage", {"chat_id": cid, "text": "❌ Sirf bot owner /admin khol sakta hai."})
            else:
                panel = (f"⚙️ <b>Owner Panel (@{uname})</b>\n👥 Users: <b>{len(cfg['users'])}</b> | Edition: <b>{tier}</b>\n\n"
                         "<code>/setwelcome Hello!</code>\n<code>/setupi name@upi</code>\n<code>/addplan 30 Days|99</code>\n"
                         "<code>/addreply hi|Hello bro!</code>\n<code>/broadcast Your message</code>")
                tg(tok, "sendMessage", {"chat_id": cid, "text": panel, "parse_mode": "HTML"})
        elif str(b["owner_id"]) == uid and txt.startswith("/setwelcome "):
            cfg["welcome"] = txt.replace("/setwelcome ", "", 1)
            save_bot(b); tg(tok, "sendMessage", {"chat_id": cid, "text": "✅ Welcome message updated!"})
        elif str(b["owner_id"]) == uid and txt.startswith("/setupi "):
            cfg["upi"] = txt.replace("/setupi ", "", 1).strip()
            save_bot(b); tg(tok, "sendMessage", {"chat_id": cid, "text": "✅ UPI ID saved!"})
        elif str(b["owner_id"]) == uid and txt.startswith("/addplan ") and "|" in txt:
            nm, pr = txt.replace("/addplan ", "", 1).split("|", 1)
            cfg["plans"].append({"name": nm.strip(), "price": pr.strip()})
            save_bot(b); tg(tok, "sendMessage", {"chat_id": cid, "text": f"✅ Plan added: {nm.strip()} (₹{pr.strip()})"})
        elif str(b["owner_id"]) == uid and txt.startswith("/addreply ") and "|" in txt:
            k, v = txt.replace("/addreply ", "", 1).split("|", 1)
            cfg["kws"][k.strip().lower()] = v.strip()
            save_bot(b); tg(tok, "sendMessage", {"chat_id": cid, "text": f"✅ Auto-reply set for '{k.strip()}'!"})
        elif str(b["owner_id"]) == uid and txt.startswith("/broadcast "):
            btxt = txt.replace("/broadcast ", "", 1)
            for u in cfg["users"]: tg(tok, "sendMessage", {"chat_id": u, "text": btxt})
            tg(tok, "sendMessage", {"chat_id": cid, "text": f"✅ Broadcast sent to {len(cfg['users'])} users."})
        elif msg.get("photo") and b["owner_id"] and str(b["owner_id"]) != uid:
            tg(tok, "forwardMessage", {"chat_id": b["owner_id"], "from_chat_id": cid, "message_id": msg["message_id"]})
            tg(tok, "sendMessage", {"chat_id": cid, "text": "✅ Screenshot owner ko bhej diya gaya hai, verification ka wait karo."})
        elif txt.lower() in cfg.get("kws", {}):
            tg(tok, "sendMessage", {"chat_id": cid, "text": cfg["kws"][txt.lower()]})
        elif tier == "Downloader" and (txt.startswith("http://") or txt.startswith("https://")):
            tg(tok, "sendMessage", {"chat_id": cid, "text": "📥 Link receive ho gaya! Download link open karo:\n" + txt})
    except Exception:
        pass
    return "OK", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
