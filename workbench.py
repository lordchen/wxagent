#!/usr/bin/env python3
"""Local WeChat chat workbench — browse, search, analyze decrypted chats."""
import hashlib
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from flask import Flask, jsonify, render_template, request

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import config  # noqa: E402
import decrypt  # noqa: E402
from export import (  # noqa: E402
    CONTACT_DB,
    MSG_DB,
    TZ,
    build_contact_map,
    build_table_map,
    parse_content,
    type_name,
)

DB_STORAGE = config.get_db_storage()
DECRYPTED_DIR = config.DECRYPTED_DIR
PASSPHRASE_FILE = config.PASSPHRASE_FILE

app = Flask(__name__)

# caches (lazy)
_contact = None
_table_conv = None


def get_maps():
    global _contact, _table_conv
    if _contact is None:
        _contact = build_contact_map()
        _table_conv = build_table_map(_contact)
    return _contact, _table_conv


def load_passphrase():
    if not PASSPHRASE_FILE.exists():
        return None
    try:
        return bytes.fromhex(PASSPHRASE_FILE.read_text().strip())
    except ValueError:
        return None


def derive_key(passphrase, salt, rounds=256000):
    return hashlib.pbkdf2_hmac("sha512", passphrase, salt, rounds, dklen=32)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status")
def status():
    passphrase = load_passphrase()
    decrypted = []
    if DECRYPTED_DIR.exists():
        for p in sorted(DECRYPTED_DIR.glob("*.db")):
            decrypted.append({
                "name": p.name,
                "size_mb": round(p.stat().st_size / 1024 / 1024, 1),
                "mtime": p.stat().st_mtime,
            })
    # total messages + latest date
    total_msgs = 0
    latest = None
    if Path(MSG_DB).exists():
        try:
            mc = sqlite3.connect(MSG_DB)
            _, table_conv = get_maps()
            for table in table_conv:
                try:
                    total_msgs += mc.execute(f"select count(*) from [{table}]").fetchone()[0]
                    m = mc.execute(f"select max(create_time) from [{table}]").fetchone()[0]
                    if m and (latest is None or m > latest):
                        latest = m
                except sqlite3.Error:
                    continue
        except sqlite3.Error:
            pass
    from datetime import datetime
    latest_date = datetime.fromtimestamp(latest, TZ).strftime("%Y-%m-%d %H:%M") if latest else None
    return jsonify({
        "passphrase_loaded": passphrase is not None,
        "passphrase_prefix": passphrase.hex()[:8] if passphrase else None,
        "decrypted": decrypted,
        "total_messages": total_msgs,
        "latest_date": latest_date,
    })


@app.route("/api/decrypt", methods=["POST"])
def do_decrypt():
    passphrase = load_passphrase()
    if passphrase is None:
        return jsonify({"ok": False, "error": "passphrase.txt 不存在"}), 400
    DECRYPTED_DIR.mkdir(exist_ok=True)
    results = []
    dbs = sorted(DB_STORAGE.rglob("*.db"))
    dbs = [p for p in dbs if not p.name.endswith(("-wal", "-shm")) and p.stat().st_size >= 4096]
    ok = fail = 0
    for db in dbs:
        with open(db, "rb") as f:
            salt = f.read(16)
        key = derive_key(passphrase, salt)
        if not decrypt.verify_key(db, key):
            results.append({"name": str(db.relative_to(DB_STORAGE)), "status": "skip"})
            fail += 1
            continue
        out = DECRYPTED_DIR / db.name
        try:
            n = decrypt.decrypt_file(db, key, out)
            results.append({"name": str(db.relative_to(DB_STORAGE)), "status": "ok", "pages": n})
            ok += 1
        except Exception as e:
            results.append({"name": str(db.relative_to(DB_STORAGE)), "status": "error", "error": str(e)})
            fail += 1
    # refresh caches
    global _contact, _table_conv
    _contact = _table_conv = None
    return jsonify({"ok": True, "decrypted": ok, "skipped": fail, "results": results})


@app.route("/api/conversations")
def conversations():
    contact, table_conv = get_maps()
    mc = sqlite3.connect(MSG_DB)
    out = []
    for table, conv in table_conv.items():
        disp = contact.get(conv, conv)
        try:
            n = mc.execute(f"select count(*) from [{table}]").fetchone()[0]
        except sqlite3.Error:
            n = 0
        out.append({"name": disp, "username": conv, "count": n})
    out.sort(key=lambda x: -x["count"])
    return jsonify(out)


@app.route("/api/messages")
def messages():
    date = request.args.get("date") or None
    group = request.args.get("group") or None
    q = request.args.get("q") or None
    limit = int(request.args.get("limit", 200))
    offset = int(request.args.get("offset", 0))

    contact, table_conv = get_maps()
    mc = sqlite3.connect(MSG_DB)
    rows = []
    for table, conv in table_conv.items():
        disp = contact.get(conv, conv)
        if group and group.lower() not in disp.lower() and group.lower() not in conv.lower():
            continue
        sql = f"select create_time, local_type, message_content from [{table}]"
        where = []
        params = []
        if date:
            where.append("date(create_time,'unixepoch','localtime') = ?")
            params.append(date)
        if where:
            sql += " where " + " and ".join(where)
        sql += " order by create_time desc"
        try:
            for ct, lt, content in mc.execute(sql, params):
                text = ""
                if lt == 1:
                    _, text = parse_content(content)
                    if q and q.lower() not in text.lower():
                        continue
                else:
                    if q:
                        continue  # search only text messages
                rows.append((ct, disp, lt, text))
        except sqlite3.Error:
            continue

    rows.sort(key=lambda r: -r[0])
    total = len(rows)
    page = rows[offset:offset + limit]
    from datetime import datetime
    items = [{
        "time": datetime.fromtimestamp(ct, TZ).strftime("%Y-%m-%d %H:%M"),
        "conv": conv,
        "type": type_name(lt),
        "is_text": lt == 1,
        "text": text,
    } for ct, conv, lt, text in page]
    return jsonify({"total": total, "items": items})


@app.route("/api/analyze")
def analyze():
    date = request.args.get("date") or None
    contact, table_conv = get_maps()
    mc = sqlite3.connect(MSG_DB)
    type_counter = Counter()
    conv_counter = Counter()
    hour_counter = Counter()
    total = 0
    for table, conv in table_conv.items():
        disp = contact.get(conv, conv)
        sql = f"select create_time, local_type from [{table}]"
        params = []
        if date:
            sql += " where date(create_time,'unixepoch','localtime') = ?"
            params = [date]
        try:
            for ct, lt in mc.execute(sql, params):
                total += 1
                type_counter[type_name(lt)] += 1
                conv_counter[disp] += 1
                hour_counter[(ct + 8 * 3600) % 86400 // 3600] += 1
        except sqlite3.Error:
            continue
    return jsonify({
        "total": total,
        "types": dict(type_counter.most_common()),
        "top_convs": dict(conv_counter.most_common(15)),
        "hours": {f"{h:02d}": hour_counter[h] for h in sorted(hour_counter)},
    })


if __name__ == "__main__":
    print("微信聊天工作台启动: http://127.0.0.1:8765")
    app.run(host="127.0.0.1", port=8765, debug=False, threaded=True)
