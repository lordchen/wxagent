---
name: wechat-decrypt
description: 解密、导出、分析用户自己的 macOS 微信 4.x 本地聊天数据（抓密钥、AES 解密、按日期/群导出、Web 工作台）。当用户想读取/导出/搜索/分析自己的微信聊天记录时使用。
---

# 微信本地数据解密

仅限用户**本人设备上、本人账号**的数据。passphrase 是私钥，不要外传。

## 前置

- 依赖装在仓库根的 `.venv`。首次：`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- 所有脚本在仓库根目录运行，`passphrase.txt` 也在仓库根。

## 工作流程

### 1. 解密数据库（passphrase 有效期内直接解）

```bash
.venv/bin/python decrypt_latest.py
```

用缓存的 `passphrase.txt` 派生每库密钥，AES-256-CBC 解密到 `/tmp/wechat_decrypted/`。若报「key does not match / passphrase rotated」，说明已轮换，走第 2 步。

### 2. 抓 passphrase（首次 / 每约 3 天轮换后）

passphrase 只在登录时算一次，需可调试副本 + 一次重启：

1. 制作调试副本（仅首次）：`bash tools/prepare_debug_copy.sh`
2. 退出微信，运行：
   `python capture_key.py spawn ~/Desktop/WeChat-debug.app/Contents/MacOS/WeChat 90`
3. 把抓到的 32 字节 `password`（hex）写入 `passphrase.txt`

### 3. 导出 / 分析

```bash
.venv/bin/python export.py <日期> [群名]    # 群名支持部分匹配，可省略
# 例：.venv/bin/python export.py 2026-08-26 旅行搭子
# 例：.venv/bin/python export.py 昨天
```

输出 Markdown 文件，并打印类型分布、活跃会话、小时分布。

### 4. Web 工作台（可选）

```bash
bash start_workbench.sh      # 浏览器打开 http://127.0.0.1:8765
```

提供概览、记录（日期+群+关键词查询）、分析、密钥管理。

## 注意

- 解密产物在 `/tmp/wechat_decrypted/`（系统重启清空）
- 解密结果为私密聊天记录，不要外传
- 仅限本人数据，勿用于他人
