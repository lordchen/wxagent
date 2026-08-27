#!/usr/bin/env python3
"""导出指定日期/群聊的微信消息到 Markdown + 简单分析。"""
import hashlib
import sqlite3
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import zstandard

import config

DCTX = zstandard.ZstdDecompressor()
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

MSG_DB = str(config.MSG_DB)
CONTACT_DB = str(config.CONTACT_DB)
TZ = timezone(timedelta(hours=8))

TYPE_NAMES = {
    1: "文本", 3: "图片", 34: "语音", 43: "视频", 47: "表情",
    49: "链接/文件", 10000: "系统", 10002: "系统", 37: "好友请求",
}

APP_SUBTYPE = {
    5: "链接", 6: "文件", 19: "合并转发", 33: "小程序",
    36: "引用", 51: "视频号", 57: "引用回复",
}


def type_name(lt):
    """WeChat 4.x packs app-message subtype as (subtype<<32)|49."""
    if lt in TYPE_NAMES:
        return TYPE_NAMES[lt]
    base = lt & 0xFFFFFFFF
    sub = lt >> 32
    if base == 49:
        return APP_SUBTYPE.get(sub, f"卡片({sub})")
    if lt >= 10000:
        return "系统"
    return f"类型{lt}"


def build_contact_map():
    cc = sqlite3.connect(CONTACT_DB)
    name = {}
    for username, remark, nick, alias in cc.execute(
        "select username, remark, nick_name, alias from contact"
    ):
        name[username] = remark or nick or alias or username
    return name


def build_table_map(contact):
    mc = sqlite3.connect(MSG_DB)
    tables = [r[0] for r in mc.execute(
        "select name from sqlite_master where type='table' and name like 'Msg_%'"
    )]
    hash_to_user = {}
    # md5(username) -> username (verified 452/452)
    for username in contact:
        hash_to_user[hashlib.md5(username.encode()).hexdigest()] = username
    table_conv = {}
    for t in tables:
        h = t[4:]
        u = hash_to_user.get(h)
        table_conv[t] = u or h  # fall back to hash if unknown
    return table_conv


def parse_content(content):
    """Return (sender, text). ZSTD-decompresses WeChat's compressed content."""
    if not content:
        return None, ""
    if isinstance(content, bytes):
        if content[:4] == ZSTD_MAGIC:
            try:
                content = DCTX.decompress(content, max_output_size=10_000_000).decode(
                    "utf-8", errors="replace"
                )
            except Exception:
                content = content.decode("utf-8", errors="replace")
        else:
            content = content.decode("utf-8", errors="replace")

    # 1) binary-header messages: find "username:\\n" anywhere, skipping binary prefix
    m = re.search(r"([A-Za-z0-9_@.\-一-鿿]{1,60})[:：]\n", content)
    if m:
        sender = m.group(1)
        rest = content[m.end():]
        # strip trailing binary metadata (control chars / replacement chars)
        rest = re.split(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f�]", rest)[0].strip()
        return sender, rest

    # 2) plain messages: "sender:\\ntext" at the start
    if "\n" in content:
        head, rest = content.split("\n", 1)
        if head.endswith(":") or head.endswith("："):
            return head[:-1], rest.strip()
    return None, content.strip()


def resolve_date(s):
    if not s or s in ("today", "今天"):
        return datetime.now(TZ).strftime("%Y-%m-%d")
    if s in ("yesterday", "昨天"):
        return (datetime.now(TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
    return s  # assume YYYY-MM-DD


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else None
    group = sys.argv[2] if len(sys.argv) > 2 else None
    date = resolve_date(date)

    contact = build_contact_map()
    table_conv = build_table_map(contact)

    mc = sqlite3.connect(MSG_DB)
    rows = []  # (create_time, conv_display, sender_display, local_type, text)
    for table, conv in table_conv.items():
        conv_disp = contact.get(conv, conv)
        if group and group.lower() not in conv_disp.lower():
            continue
        try:
            cur = mc.execute(
                f"select create_time, local_type, message_content from [{table}] "
                f"where date(create_time,'unixepoch','localtime') = ?",
                (date,),
            )
            for ct, lt, content in cur.fetchall():
                if lt == 1:
                    sender, text = parse_content(content)
                else:
                    sender, text = None, ""
                if sender:
                    sender_disp = contact.get(sender, sender)
                elif lt in (10000, 10002):
                    sender_disp = "系统"
                else:
                    sender_disp = ""  # unknown sender (non-text), don't mislabel
                rows.append((ct, conv_disp, sender_disp, lt, text))
        except sqlite3.Error:
            continue

    rows.sort(key=lambda r: r[0])

    # --- analysis ---
    total = len(rows)
    type_counter = Counter(r[3] for r in rows)
    conv_counter = Counter(r[1] for r in rows)
    sender_counter = Counter(r[2] for r in rows if r[2])
    hour_counter = Counter()
    for ct, *_ in rows:
        hour_counter[(ct + 8 * 3600) % 86400 // 3600] += 1  # UTC+8

    text_rows = [r for r in rows if r[3] == 1]

    print("=" * 60)
    print(f"聊天记录分析 - {date}" + (f"（群：{group}）" if group else ""))
    print("=" * 60)
    print(f"总消息数: {total}")
    print(f"文本消息: {len(text_rows)}")
    print(f"涉及会话数: {len(conv_counter)}")
    print()
    print("消息类型分布:")
    for lt, c in type_counter.most_common():
        print(f"  {type_name(lt)}: {c}")
    print()
    print("最活跃的会话 (Top 10):")
    for conv, c in conv_counter.most_common(10):
        print(f"  {conv}: {c}")
    print()
    print("最活跃的发言者 (Top 10):")
    for sender, c in sender_counter.most_common(10):
        print(f"  {sender}: {c}")
    print()
    print("按小时分布 (本地时间):")
    for h in sorted(hour_counter):
        bar = "█" * (hour_counter[h] // 2)
        print(f"  {h:02d}时: {hour_counter[h]:3d} {bar}")

    # --- export markdown ---
    fname = f"{date}.md" if not group else f"{date}_{group}.md"
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
    by_conv = defaultdict(list)
    for ct, conv_disp, sender_disp, lt, text in rows:
        by_conv[conv_disp].append((ct, sender_disp, lt, text))

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# 微信聊天记录 - {date}" + (f"（{group}）" if group else "") + "\n\n")
        f.write(f"总消息 {total} 条，涉及 {len(by_conv)} 个会话\n\n")
        for conv, msgs in sorted(by_conv.items(), key=lambda kv: -len(kv[1])):
            f.write(f"\n## {conv} ({len(msgs)} 条)\n\n")
            for ct, sender_disp, lt, text in msgs:
                t = datetime.fromtimestamp(ct, TZ).strftime("%H:%M")
                if lt == 1:
                    f.write(f"- **{t}** {sender_disp}: {text}\n")
                elif sender_disp:
                    f.write(f"- **{t}** {sender_disp}: [{type_name(lt)}]\n")
                else:
                    f.write(f"- **{t}** [{type_name(lt)}]\n")

    print()
    print(f"已导出到: {out_path}")


if __name__ == "__main__":
    main()
