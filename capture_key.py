#!/usr/bin/env python3
"""Capture WeChat 4.x DB keys by hooking CommonCrypto CCKeyDerivationPBKDF.

Usage:
  capture_key.py spawn <path/to/signed/WeChat.app/Contents/MacOS/WeChat>
  capture_key.py attach <pid>

Captured rows are written to /tmp/wechat_pbkdf2.jsonl and printed.
"""
import json
import sys
import time
from pathlib import Path

import frida

LOG_PATH = "/tmp/wechat_pbkdf2.jsonl"

FRIDA_JS = r"""
'use strict';

const LOG_PATH = '__LOG_PATH__';
const seen = {};

function hexFromPointer(ptr, len, maxLen) {
  if (ptr.isNull() || len <= 0 || len > maxLen) return null;
  try {
    const bytes = new Uint8Array(ptr.readByteArray(len));
    let out = '';
    for (let i = 0; i < bytes.length; i++) out += ('0' + bytes[i].toString(16)).slice(-2);
    return out;
  } catch (e) { return null; }
}

function appendLine(obj) {
  try {
    const f = new File(LOG_PATH, 'a');
    f.write(JSON.stringify(obj) + '\n');
    f.flush();
    f.close();
  } catch (e) { send({ type: 'error', msg: 'log write failed: ' + e }); }
}

function isInteresting(rounds, saltHex, dkLen) {
  if (!saltHex || dkLen < 32 || dkLen > 128) return false;
  return rounds === 256000 || rounds === 2 || rounds === 1;
}

function installHookAt(address, owner) {
  Interceptor.attach(address, {
    onEnter: function (args) {
      this.password = args[1];
      this.passwordLen = args[2].toInt32();
      this.salt = args[3];
      this.saltLen = args[4].toInt32();
      this.prf = args[5].toInt32();
      this.rounds = args[6].toInt32();
      this.derivedKey = args[7];
      this.derivedKeyLen = args[8].toInt32();
    },
    onLeave: function (retval) {
      const saltHex = hexFromPointer(this.salt, this.saltLen, 128);
      if (!isInteresting(this.rounds, saltHex, this.derivedKeyLen)) return;
      const dkHex = hexFromPointer(this.derivedKey, this.derivedKeyLen, 128);
      if (!dkHex) return;
      const passwordHex = hexFromPointer(this.password, this.passwordLen, 1024);
      const key = [this.rounds, saltHex, dkHex].join(':');
      if (seen[key]) return;
      seen[key] = true;
      const item = {
        owner: owner, rounds: this.rounds, prf: this.prf,
        password_len: this.passwordLen, password: passwordHex,
        salt_len: this.saltLen, salt: saltHex,
        dk_len: this.derivedKeyLen, dk: dkHex, ts: Date.now()
      };
      appendLine(item);
      send({ type: 'pbkdf2', data: item });
    }
  });
}

function tryInstall() {
  for (const m of Process.enumerateModules()) {
    let exps = [];
    try { exps = m.enumerateExports(); } catch (e) { continue; }
    for (const e of exps) {
      if (e.name === 'CCKeyDerivationPBKDF') {
        installHookAt(e.address, m.name);
        send({ type: 'status', msg: 'Hook installed on ' + m.name + '!' + e.name });
        return true;
      }
    }
  }
  return false;
}

let attempts = 0;
function loop() {
  attempts++;
  if (tryInstall()) return;
  if (attempts === 1 || attempts % 10 === 0) {
    send({ type: 'status', msg: 'waiting for CCKeyDerivationPBKDF (' + attempts + ')' });
  }
  setTimeout(loop, 500);
}

send({ type: 'status', msg: 'script loaded' });
loop();
"""


def on_message(message, data):
    if message.get("type") == "send":
        p = message.get("payload", {})
        if p.get("type") == "pbkdf2":
            item = p["data"]
            # write full data from the (non-sandboxed) Python side
            try:
                with open(LOG_PATH, "a") as f:
                    f.write(json.dumps(item) + "\n")
            except OSError as e:
                print(f"  [ERROR] log write failed: {e}", flush=True)
            print(f"  [PBKDF2] rounds={item['rounds']} salt={item['salt'][:32]}... "
                  f"dk_len={item['dk_len']} dk={item['dk'][:32]}...", flush=True)
        elif p.get("type") == "status":
            print(f"  [status] {p['msg']}", flush=True)
        else:
            print(f"  [frida] {p}", flush=True)
    elif message.get("type") == "error":
        print(f"  [ERROR] {message.get('description', message)}", flush=True)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    mode = sys.argv[1]
    duration = int(sys.argv[3]) if len(sys.argv) > 3 else 0

    device = frida.get_local_device()

    if mode == "spawn":
        wechat_bin = sys.argv[2]
        print(f"Spawning {wechat_bin} ...", flush=True)
        pid = device.spawn([wechat_bin])
        # spawn gating: attach while suspended, install the hook, then resume.
        # persist_timeout (ms) is raised for WeChat's huge process.
        session = None
        gated = False
        try:
            session = device.attach(pid, persist_timeout=30000)
            gated = True
            print("attached (gated, suspended)", flush=True)
        except Exception as e:
            print(f"gated attach failed ({type(e).__name__}), falling back", flush=True)
            device.resume(pid)
            for _ in range(60):
                try:
                    session = device.attach(pid, persist_timeout=30000)
                    gated = False
                    break
                except Exception:
                    time.sleep(0.25)
        if session is None:
            print("failed to attach", flush=True)
            sys.exit(1)
    elif mode == "attach":
        pid = int(sys.argv[2])
        print(f"Attaching to pid {pid} ...", flush=True)
        session = device.attach(pid)
    else:
        print(f"unknown mode {mode}")
        sys.exit(2)

    js = FRIDA_JS.replace("__LOG_PATH__", LOG_PATH)
    script = session.create_script(js)
    script.on("message", on_message)
    script.load()

    if mode == "spawn" and gated:
        # hook is now installed (script.load ran synchronously while suspended)
        device.resume(pid)
        print("resumed (hook already installed)", flush=True)

    print("\n  Capturing PBKDF2 calls...\n", flush=True)
    if duration > 0:
        try:
            time.sleep(duration)
        except KeyboardInterrupt:
            pass
    else:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    session.detach()
    print(f"\n  Log: {LOG_PATH}", flush=True)


if __name__ == "__main__":
    main()
