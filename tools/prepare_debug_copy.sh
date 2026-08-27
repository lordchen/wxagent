#!/bin/bash
# Prepare a debuggable copy of WeChat.app: preserve entitlements, add
# get-task-allow, ad-hoc re-sign, so frida can attach while the copy still
# accesses the same sandbox container and login state.
set -euo pipefail

SRC="/Applications/WeChat.app"
DST="$HOME/Desktop/WeChat-debug.app"
ENT="$HOME/Desktop/wechat-ents.plist"

echo "[1/4] extracting entitlements"
codesign -d --entitlements :- "$SRC" 2>/dev/null > "$ENT"
# ensure get-task-allow is present (idempotent)
if ! grep -q "get-task-allow" "$ENT"; then
  # insert before the final </dict>
  /usr/libexec/PlistBuddy -c "Add :com.apple.security.get-task-allow bool true" "$ENT"
fi
echo "  entitlements -> $ENT"
/usr/libexec/PlistBuddy -c "Print" "$ENT" 2>/dev/null | grep -E "get-task-allow|app-sandbox|application-identifier" || true

echo "[2/4] copying app (this is ~500MB, takes a bit)"
if [ -d "$DST" ]; then
  rm -rf "$DST"
fi
cp -R "$SRC" "$DST"

echo "[3/4] ad-hoc re-signing (--deep, may take a minute)"
codesign --force --deep --sign - --entitlements "$ENT" "$DST" 2>&1 | tail -5

echo "[4/4] verifying"
codesign -dv --entitlements :- "$DST" 2>/dev/null | grep -E "get-task-allow|app-sandbox" || echo "  (entitlement dump via -d; checking below)"
echo "  ---"
codesign -d --entitlements :- "$DST" 2>/dev/null | grep -E "get-task-allow|app-sandbox|application-identifier"
echo "DONE: $DST"
