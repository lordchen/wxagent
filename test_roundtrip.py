#!/usr/bin/env python3
"""Round-trip test for decrypt.py WITHOUT touching WeChat.

Builds a synthetic WeChat-format encrypted DB from a known key, then checks
decrypt.py decrypts it back correctly. Validates the reverse-engineered scheme:
  page_size=4096, reserve=80, page1=[salt(16)|ct(4000)|iv(16)|reserved(64)],
  pageN=[ct(4016)|iv(16)|reserved(64)], AES-256-CBC.
"""
import os
import random
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decrypt import verify_key, decrypt_file, PAGE_SIZE, RESERVE, IV_SIZE, DATA_SIZE
from Crypto.Cipher import AES

random.seed(1234)


def make_plain_page(pg_index):
    """Build a 4016-byte plaintext page. Page 0 has a valid SQLite header."""
    data = bytearray(random.getrandbits(8) for _ in range(DATA_SIZE))
    if pg_index == 0:
        data[0:16] = b"SQLite format 3\x00"
        struct.pack_into(">H", data, 16, PAGE_SIZE)   # page size
        data[18] = 1   # write version
        data[19] = 1   # read version
        data[20] = RESERVE  # reserved bytes per page
        data[21] = 64  # max payload fraction
        data[22] = 32  # min payload fraction
        data[23] = 32  # leaf payload fraction
    return bytes(data)


def encrypt_page(plain, key, pg_index, salt):
    """Encrypt one 4016-byte plaintext page into a 4096-byte stored page."""
    iv = os.urandom(IV_SIZE)
    if pg_index == 0:
        ct = AES.new(key, AES.MODE_CBC, iv).encrypt(plain[16:])  # 4000 bytes
        page = salt + ct + iv + bytes(RESERVE - IV_SIZE)  # 16+4000+16+64=4096
    else:
        ct = AES.new(key, AES.MODE_CBC, iv).encrypt(plain)  # 4016 bytes
        page = ct + iv + bytes(RESERVE - IV_SIZE)
    assert len(page) == PAGE_SIZE
    return page


def main():
    key = os.urandom(32)
    salt = os.urandom(16)
    pages = 5

    enc = bytearray()
    plains = []
    for i in range(pages):
        p = make_plain_page(i)
        plains.append(p)
        enc += encrypt_page(p, key, i, salt)

    db = "/tmp/roundtrip_test.db"
    out = "/tmp/roundtrip_test_decrypted.db"
    with open(db, "wb") as f:
        f.write(enc)

    # 1. verify_key: right key True, wrong key False
    assert verify_key(db, key), "verify_key should accept correct key"
    assert not verify_key(db, os.urandom(32)), "verify_key should reject wrong key"
    print("PASS verify_key (right key accepted, wrong key rejected)")

    # 2. decrypt_file round-trip
    n = decrypt_file(db, key, out)
    assert n == pages, f"expected {pages} pages, got {n}"
    dec = open(out, "rb").read()
    assert len(dec) == pages * PAGE_SIZE, "decrypted size mismatch"
    for i in range(pages):
        dpage = dec[i * PAGE_SIZE:(i + 1) * PAGE_SIZE]
        assert dpage[:DATA_SIZE] == plains[i], f"page {i} content mismatch"
        # reserved region is arbitrary metadata (IV+HMAC), just check its size
        assert len(dpage[DATA_SIZE:]) == RESERVE, f"page {i} reserved size mismatch"
    print(f"PASS decrypt_file round-trip ({pages} pages, {len(dec)} bytes)")

    os.unlink(db)
    os.unlink(out)
    print("\nALL ROUND-TRIP TESTS PASSED")


if __name__ == "__main__":
    main()
