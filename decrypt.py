#!/usr/bin/env python3
"""WeChat 4.x (Mac) database decryption.

Scheme (reverse-engineered, matches extract_keys.py `try_decrypt_page`):
  - SQLite page_size = 4096, reserved_bytes_per_page = 80
  - per page:  IV(16 bytes) stored at [4016:4032], HMAC(64) at [4032:4096]
  - page 1:   bytes [0:16] = plaintext salt (replaces "SQLite format 3\0"),
              bytes [16:4016] = AES-256-CBC ciphertext
  - page N>1: bytes [0:4016] = AES-256-CBC ciphertext
  - key = PBKDF2-HMAC-SHA512(password, salt, 256000) -> 32 bytes
"""
from __future__ import annotations

import struct
from pathlib import Path

from Crypto.Cipher import AES

PAGE_SIZE = 4096
RESERVE = 80
IV_SIZE = 16
DATA_SIZE = PAGE_SIZE - RESERVE  # 4016 usable bytes per SQLite page


def verify_key(db_path: str | Path, key: bytes) -> bool:
    """Return True if `key` (32 bytes) decrypts page 1 to a valid SQLite header."""
    if len(key) != 32:
        return False
    with open(db_path, "rb") as f:
        page = f.read(PAGE_SIZE)
    if len(page) < PAGE_SIZE:
        return False

    enc_start = 16
    enc_size = PAGE_SIZE - RESERVE - enc_start  # 4000
    iv = page[PAGE_SIZE - RESERVE:PAGE_SIZE - RESERVE + IV_SIZE]
    dec = AES.new(key, AES.MODE_CBC, iv).decrypt(page[enc_start:enc_start + enc_size])

    rebuilt = bytearray(b"SQLite format 3\x00") + bytearray(dec)
    page_size = struct.unpack(">H", rebuilt[16:18])[0]
    write_version = rebuilt[18]
    read_version = rebuilt[19]
    reserved = rebuilt[20]
    max_payload = rebuilt[21]
    min_payload = rebuilt[22]
    leaf_payload = rebuilt[23]
    return (
        page_size == PAGE_SIZE
        and write_version in (1, 2)
        and read_version in (1, 2)
        and reserved == RESERVE
        and max_payload == 64
        and min_payload == 32
        and leaf_payload == 32
    )


def decrypt_file(db_path: str | Path, key: bytes, out_path: str | Path) -> int:
    """Decrypt the whole DB into a plaintext SQLite file (reserved bytes stripped).

    Returns the number of pages written.
    """
    if len(key) != 32:
        raise ValueError("key must be 32 bytes")
    db_path = Path(db_path)
    out_path = Path(out_path)
    data = db_path.read_bytes()

    total_pages = len(data) // PAGE_SIZE
    out = bytearray()

    for pg in range(total_pages):
        page = data[pg * PAGE_SIZE:(pg + 1) * PAGE_SIZE]
        iv = page[PAGE_SIZE - RESERVE:PAGE_SIZE - RESERVE + IV_SIZE]
        if pg == 0:
            # page 1: skip 16-byte salt, decrypt the rest
            enc = page[16:DATA_SIZE]
            plain = bytearray(b"SQLite format 3\x00")
            plain += AES.new(key, AES.MODE_CBC, iv).decrypt(enc)
        else:
            plain = bytearray(AES.new(key, AES.MODE_CBC, iv).decrypt(page[:DATA_SIZE]))
        # keep the 80-byte reserved region so the output stays a valid
        # page_size=4096, reserved=80 SQLite file readable by plain sqlite3.
        out += plain[:DATA_SIZE] + page[DATA_SIZE:PAGE_SIZE]

    out_path.write_bytes(out)
    return total_pages


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 4:
        print("usage: decrypt.py <db> <key_hex> <out>")
        sys.exit(2)
    db, key_hex, out = sys.argv[1], sys.argv[2], sys.argv[3]
    key = bytes.fromhex(key_hex)
    if not verify_key(db, key):
        print("BAD KEY: page 1 does not decrypt to a valid SQLite header")
        sys.exit(1)
    n = decrypt_file(db, key, out)
    print(f"OK: decrypted {n} pages -> {out}")
