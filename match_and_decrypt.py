#!/usr/bin/env python3
"""Match captured PBKDF2 keys to WeChat DBs and decrypt them.

Reads /tmp/wechat_pbkdf2.jsonl (from capture_key.py), then for each DB file:
  1. match a captured derived-key by salt (DB first 16 bytes)
  2. otherwise derive the key from each captured password + this DB's salt
Then decrypt to a sibling plaintext file.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from decrypt import verify_key, decrypt_file  # noqa: E402

DB_STORAGE = config.get_db_storage()
LOG = Path("/tmp/wechat_pbkdf2.jsonl")

PRFS = ["sha512", "sha256", "sha1", "sha384", "sha224"]


def load_captured():
    rows = []
    if not LOG.exists():
        return rows
    for line in LOG.read_text().splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if item.get("type") == "pbkdf2" or "dk" in item:
            rows.append(item)
    return rows


def derive(password_bytes, salt_bytes, rounds, prf="sha512"):
    return hashlib.pbkdf2_hmac(prf, password_bytes, salt_bytes, rounds, dklen=32)


def find_key(db_path, captured):
    salt = db_path.read_bytes()[:16]
    salt_hex = salt.hex()

    # 1. direct dk match by salt
    for item in captured:
        if item.get("salt") == salt_hex and item.get("dk"):
            dk = bytes.fromhex(item["dk"])[:32]
            if len(dk) == 32 and verify_key(db_path, dk):
                return dk, "direct-dk"

    # 2. derive from captured password + this salt
    tried_pw = set()
    for item in captured:
        pw = item.get("password")
        if not pw:
            continue
        try:
            pw_bytes = bytes.fromhex(pw)
        except ValueError:
            continue
        if pw_bytes in tried_pw:
            continue
        tried_pw.add(pw_bytes)
        rounds = item.get("rounds") or 256000
        for prf in PRFS:
            dk = derive(pw_bytes, salt, rounds, prf)
            if verify_key(db_path, dk):
                return dk, f"derived (prf={prf})"
    return None, None


def main():
    captured = load_captured()
    print(f"{len(captured)} captured PBKDF2 rows")

    dbs = sorted(DB_STORAGE.rglob("*.db"))
    dbs = [p for p in dbs if not p.name.endswith(("-wal", "-shm")) and p.stat().st_size >= 4096]

    out_dir = Path("/tmp/wechat_decrypted")
    out_dir.mkdir(exist_ok=True)

    for db in dbs:
        key, how = find_key(db, captured)
        if key is None:
            continue
        out = out_dir / db.name
        n = decrypt_file(db, key, out)
        print(f"OK {db.relative_to(DB_STORAGE)} -> {out} ({n} pages, via {how})")


if __name__ == "__main__":
    main()
