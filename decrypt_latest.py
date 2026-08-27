#!/usr/bin/env python3
"""Decrypt WeChat DBs using the cached passphrase — no WeChat restart needed.

Works until the passphrase rotates (~every 3 days). When decryption starts
failing with "BAD KEY", re-run capture_key.py (one restart) to refresh
passphrase.txt, then run this again.
"""
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config  # noqa: E402
from decrypt import verify_key, decrypt_file  # noqa: E402

PASSPHRASE_FILE = config.PASSPHRASE_FILE
DB_STORAGE = config.get_db_storage()
OUT_DIR = config.DECRYPTED_DIR


def load_passphrase():
    return bytes.fromhex(PASSPHRASE_FILE.read_text().strip())


def derive_key(passphrase, salt, rounds=256000):
    return hashlib.pbkdf2_hmac("sha512", passphrase, salt, rounds, dklen=32)


def main():
    passphrase = load_passphrase()
    OUT_DIR.mkdir(exist_ok=True)

    dbs = sorted(DB_STORAGE.rglob("*.db"))
    dbs = [p for p in dbs if not p.name.endswith(("-wal", "-shm")) and p.stat().st_size >= 4096]

    ok = fail = 0
    for db in dbs:
        salt = db.read_bytes()[:16]
        key = derive_key(passphrase, salt)
        if not verify_key(db, key):
            rel = db.relative_to(DB_STORAGE)
            print(f"SKIP {rel}: key does not match (passphrase may have rotated)")
            fail += 1
            continue
        out = OUT_DIR / db.name
        n = decrypt_file(db, key, out)
        rel = db.relative_to(DB_STORAGE)
        print(f"OK   {rel} -> {out} ({n} pages)")
        ok += 1

    print(f"\n{ok} decrypted, {fail} skipped")
    if fail:
        print("Passphrase has rotated — run capture_key.py once to refresh passphrase.txt")


if __name__ == "__main__":
    main()
