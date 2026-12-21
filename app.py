import os, json, subprocess, signal, time
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)
DATA_FILE = "bots.json"
BOTS_DIR = "hosted_bots"
os.makedirs(BOTS_DIR, exist_ok=True)
PROCS = {}

def load_bots():
    if not os.path.exists(DATA_FILE):
        return []
    try:
        return json.load(open(DATA_FILE))
    except:
        return []

def save_bots(bots):
    json.dump(bots, open(DATA_FILE, "w"), indent=2)

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HAMII BOT FORGE — 24/7 Hosting</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,-apple-system,sans-serif}
  body{background:#09040f;color:#f3e8ff;min-height:100vh;padding:18px}
  .wrap{max-width:680px;margin:0 auto}
  .card{background:#140b24;border:1px solid #4c1d95;border-radius:16px;padding:18px;margin-bottom:16px;box-shadow:0 0 24px rgba(139,92,246,.18)}
  h1{font-size:1.45rem;color:#c084fc;margin-bottom:4px;letter-spacing:.5px}
  .gold{color:#fbbf24}
  .sub{font-size:.88rem;color:#a78bfa;margin-bottom:14px}
  label{display:block;font-size:.8rem;color:#c4b5fd;margin:10px 0 4px}
  input,select,textarea{width:100%;padding:11px 12px;border-radius:10px;border:1px solid #5b21b6;background:#0d0618;color:#fff;font-size:.92rem;outline:none}
  input:focus,textarea:focus{border-color:#a855f7}
  .btn{width:100%;margin-top:14px;padding:12px;border:none;border-radius:10px;font-weight:700;font-size:.95rem;cursor:pointer;background:linear-gradient(90deg,#7c3aed,#ec4899);color:#fff}
  .btn-sm{padding:6px 12px;font-size:.78rem;border:none;border-radius:8px;cursor:pointer;font-weight:600}
  .green{background:#16a34a;color:#fff}
  .red{background:#dc2626;color:#fff}
  .blue{background:#2563eb;color:#fff}
  .bot-row{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:12px;background:#0d0618;border:1px solid #3b0764;border-radius:12px;margin-top:10px;flex-wrap:wrap}
  .badge{font-size:.72rem;padding:3px 8px;border-radius:99px;font-weight:700}
  .on{background:#14532d;color:#4ade80}
  .off{background:#450a0a;color:#f87171}
  .stats{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:16px}
  .stat{background:#140b24;border:1px solid #3b0764;border-radius:12px;padding:12px;text-align:center}
  .stat b{display:block;font-size:1.3rem;color:#fbbf24}
  .stat span{font-size:.75rem;color:#a78bfa}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>⚡ HAMII <span class="gold">BOT FORGE</span></h1>
    <p class="sub">24/7 Cloud Hosting Panel • Hosted on Render</p>
    <div class="stats">
      <div class="stat"><b id="total">0</b><span>Hosted Bots</span></div>
      <div class="stat"><b id="online">0</b><span>Live Now</span></div>
    </div>
  </div>

  <div class="card">
    <h2 style="font-size:1.05rem;color:#e9d5ff;margin-bottom:6px">🚀 Deploy New Bot</h2>
    <label>Bot Name</label>
    <input id="name" placeholder="e.g. My File Store Bot">
    <label>Bot Token (@BotFather)</label>
    <input id="token" placeholder="123456789:AAF...">
    <label>Bot Type</label>
    <select id="tier">
      <option value="Normal">Normal</option>
      <option value="Pro">Pro</option>
      <option value="Pro Max">Pro Max</option>
      <option value="Downloader">Downloader</option>
    </select>
    <label>Upload Python Script (.py) — Optional</label>
    <input id="file" type="file" accept=".py">
    <button class="btn" onclick="addBot()">⚡ Save &amp; Launch Bot</button>
    <p id="msg" style="margin-top:10px;font-size:.85rem;color:#fbbf24"></p>
  </div>

  <div class="card">
    <h2 style="font-size:1.05rem;color:#e9d5ff">🤖 Active Bots</h2>
    <div id="list"></div>
  </div>
</div>

<script>
async function loadBots(){
  const r = await fetch('/api/bots');
  const bots = await r.json();
  document.getElementById('total').innerText = bots.length;
  document.getElementById('online').innerText = bots.filter(b=>b.running).length;
  const el = document.getElementById('list');
  if(!bots.length){ el.innerHTML='<p class="sub" style="margin-top:10px">Abhi koi bot host nahi hai.</p>'; return; }
  el.innerHTML = bots.map(b=>`
    <div class="bot-row">
      <div>
        <div style="font-weight:700">${b.name} <span class="badge ${b.running?'on':'off'}">${b.running?'LIVE':'STOPPED'}</span></div>
        <div style="font-size:.75rem;color:#a78bfa">${b.tier} • ID: ${b.id}</div>
      </div>
      <div style="display:flex;gap:6px">
        ${b.running
          ? `<button class="btn-sm blue" onclick="act('${b.id}','stop')">Stop</button>`
          : `<button class="btn-sm green" onclick="act('${b.id}','start')">Start</button>`}
        <button class="btn-sm red" onclick="act('${b.id}','delete')">Delete</button>
      </div>
    </div>`).join('');
}

async function addBot(){
  const fd = new FormData();
  fd.append('name', document.getElementById('name').value.trim());
  fd.append('token', document.getElementById('token').value.trim());
  fd.append('tier', document.getElementById('tier').value);
  const f = document.getElementById('file').files[0];
  if(f) fd.append('file', f);
  const r = await fetch('/api/add', {method:'POST', body:fd});
  const d = await r.json();
  document.getElementById('msg').innerText = d.message || d.error;
  if(d.ok){
    document.getElementById('name').value='';
    document.getElementById('token').value='';
    document.getElementById('file').value='';
    loadBots();
  }
}

async function act(id, action){
  await fetch(`/api/${action}/${id}`, {method:'POST'});
  loadBots();
}
loadBots();
setInterval(loadBots, 8000);
</script>
</body>
</html>"""

@app.route("/")
def home():
    return render_template_string(HTML)

@app.route("/ping")
def ping():
    return "OK", 200

@app.route("/api/bots")
def api_bots():
    bots = load_bots()
    for b in bots:
        p = PROCS.get(b["id"])
        b["running"] = bool(p and p.poll() is None)
    return jsonify(bots)

@app.route("/api/add", methods=["POST"])
def api_add():
    name = request.form.get("name", "").strip()
    token = request.form.get("token", "").strip()
    tier = request.form.get("tier", "Normal")
    if not name or ":" not in token:
        return jsonify({"ok": False, "error": "Sahi Bot Name aur @BotFather Token daalo!"}), 400
    bid = str(int(time.time()))
    f = request.files.get("file")
    script_path = os.path.join(BOTS_DIR, f"{bid}.py")
    if f and f.filename.endswith(".py"):
        f.save(script_path)
    bots = load_bots()
    bots.append({"id": bid, "name": name, "token": token, "tier": tier, "has_file": os.path.exists(script_path)})
    save_bots(bots)
    return jsonify({"ok": True, "message": f"✅ {name} save ho gaya! Ab Start button dabao."})

@app.route("/api/start/<bid>", methods=["POST"])
def api_start(bid):
    path = os.path.join(BOTS_DIR, f"{bid}.py")
    if os.path.exists(path) and (bid not in PROCS or PROCS[bid].poll() is not None):
        PROCS[bid] = subprocess.Popen(["python3", "-u", path])
    return jsonify({"ok": True})

@app.route("/api/stop/<bid>", methods=["POST"])
def api_stop(bid):
    p = PROCS.pop(bid, None)
    if p and p.poll() is None:
        p.terminate()
    return jsonify({"ok": True})

@app.route("/api/delete/<bid>", methods=["POST"])
def api_delete(bid):
    p = PROCS.pop(bid, None)
    if p and p.poll() is None:
        p.terminate()
    path = os.path.join(BOTS_DIR, f"{bid}.py")
    if os.path.exists(path):
        os.remove(path)
    bots = [b for b in load_bots() if b["id"] != bid]
    save_bots(bots)
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
