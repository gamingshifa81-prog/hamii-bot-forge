import os, zlib, time, sqlite3, threading, tempfile, hashlib

raw_db = os.environ.get("DATABASE_URL", "").strip().strip("'\"")
if raw_db.lower().startswith("psql "):
    raw_db = raw_db[5:].strip().strip("'\"")
if raw_db.lower().startswith("postgres://"):
    DATABASE_URL = "postgresql://" + raw_db[11:]
elif raw_db.lower().startswith("postgresql://"):
    DATABASE_URL = "postgresql://" + raw_db[13:]
else:
    DATABASE_URL = ""

USE_PG = bool(DATABASE_URL)
_LOCK = threading.Lock()
_LAST_HASH = ""

def _conn():
    import psycopg2
    return psycopg2.connect(DATABASE_URL)

def _init():
    if not USE_PG: return
    c = _conn()
    try:
        with c:
            with c.cursor() as cur:
                cur.execute("CREATE TABLE IF NOT EXISTS hamii_vault (k TEXT PRIMARY KEY, v BYTEA, ts BIGINT)")
    finally:
        c.close()

def restore_all(db_file="cloner_data.db"):
    if not USE_PG: return False
    _init()
    c = _conn()
    try:
        with c.cursor() as cur:
            cur.execute("SELECT k, v FROM hamii_vault")
            for k, v in cur.fetchall():
                raw = zlib.decompress(bytes(v))
                if k == "db_gz":
                    with open(db_file, "wb") as f: f.write(raw)
                elif k.startswith("file:"):
                    p = k[5:]
                    if os.path.dirname(p): os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "wb") as f: f.write(raw)
        return True
    except Exception as e:
        print("Neon restore err:", e)
        return False
    finally:
        c.close()

def save_db(db_file="cloner_data.db", force=False):
    global _LAST_HASH
    if not USE_PG or not os.path.exists(db_file): return
    with _LOCK:
        tmp = tempfile.mktemp(suffix=".db")
        try:
            src = sqlite3.connect(db_file, timeout=20)
            dst = sqlite3.connect(tmp)
            src.backup(dst)
            dst.close(); src.close()
            raw = open(tmp, "rb").read()
            h = hashlib.md5(raw).hexdigest()
            if not force and h == _LAST_HASH: return
            comp = zlib.compress(raw, 6)
            import psycopg2
            c = _conn()
            try:
                with c:
                    with c.cursor() as cur:
                        cur.execute("INSERT INTO hamii_vault (k,v,ts) VALUES (%s,%s,%s) ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v, ts=EXCLUDED.ts",
                                    ("db_gz", psycopg2.Binary(comp), int(time.time())))
                _LAST_HASH = h
            finally:
                c.close()
        except Exception as e:
            print("Neon save_db err:", e)
        finally:
            if os.path.exists(tmp): os.remove(tmp)

def save_db_async(db_file="cloner_data.db"):
    threading.Thread(target=save_db, args=(db_file, True), daemon=True).start()

def save_file(rel_path):
    if not USE_PG or not os.path.exists(rel_path): return
    try:
        import psycopg2
        comp = zlib.compress(open(rel_path, "rb").read(), 6)
        c = _conn()
        try:
            with c:
                with c.cursor() as cur:
                    cur.execute("INSERT INTO hamii_vault (k,v,ts) VALUES (%s,%s,%s) ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v, ts=EXCLUDED.ts",
                                ("file:" + rel_path, psycopg2.Binary(comp), int(time.time())))
        finally:
            c.close()
    except Exception as e:
        print("Neon save_file err:", e)

def delete_file(rel_path):
    if not USE_PG: return
    try:
        c = _conn()
        try:
            with c:
                with c.cursor() as cur:
                    cur.execute("DELETE FROM hamii_vault WHERE k=%s", ("file:" + rel_path,))
        finally:
            c.close()
    except Exception:
        pass

def start_auto_sync(db_file="cloner_data.db", interval=30):
    if not USE_PG: return
    def _loop():
        while True:
            time.sleep(interval)
            save_db(db_file, False)
    threading.Thread(target=_loop, daemon=True).start()
