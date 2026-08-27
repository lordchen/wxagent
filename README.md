# WeChat 4.x (macOS) 本地数据解密工具

解密**你自己**的 macOS 微信 4.x 本地聊天数据库，导出/搜索/分析聊天记录，并提供本地 Web 工作台。

> ⚠️ 仅限本人设备上、本人账号的数据。passphrase 是你的数据私钥，**不要分发**。

## 原理

微信 4.1+ 不再在内存里缓存明文数据库密钥，只保留一个 32 字节的 **passphrase**。真正的每个库密钥由 `PBKDF2-HMAC-SHA512(passphrase, 库首16字节salt, 256000轮)` 派生，再用 AES-256-CBC 逐页解密（页大小 4096、保留 80 字节 IV+HMAC）。消息内容（文本/图片等）存储时经过 ZSTD 压缩。

因此流程是：**抓 passphrase → 派生每库密钥 → AES 解密 → 导出/浏览**。passphrase 每约 3 天轮换一次。

## 环境要求

- macOS（微信 4.x 已登录）
- Python 3.9+
- Frida（抓密钥用，需要制作可调试的微信副本）

## 安装

```bash
cd wechat-decrypt
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 使用

### 1. 制作可调试的微信副本（仅首次，一次）

微信带 Hardened Runtime，Frida 无法直接 attach。需要复制一份并保留 entitlements、加上 `get-task-allow` 后 ad-hoc 重签名：

```bash
bash tools/prepare_debug_copy.sh
```

会在 `~/Desktop/WeChat-debug.app` 生成可调试副本。

### 2. 抓取 passphrase（每约 3 天轮换后需重抓）

退出微信，用 Frida spawn 门控在登录瞬间 hook 系统符号 `CCKeyDerivationPBKDF`：

```bash
python capture_key.py spawn ~/Desktop/WeChat-debug.app/Contents/MacOS/WeChat 90
```

抓到后，把输出的 32 字节 `password`（hex）写入 `passphrase.txt`。

### 3. 解密数据库（passphrase 有效期内无需重抓）

```bash
python decrypt_latest.py
```

解密产物输出到 `/tmp/wechat_decrypted/`。

### 4. 导出 / 分析聊天记录

```bash
# 指定日期（默认今天）
python export.py 2026-08-26

# 指定日期 + 指定群（群名支持部分匹配）
python export.py 2026-08-26 旅行搭子

# 也支持 今天 / 昨天
python export.py 昨天 Malawium
```

导出为 Markdown 文件 `日期_群名.md`，并在终端打印简单分析（类型分布、活跃会话、小时分布）。

### 5. 本地 Web 工作台

```bash
bash start_workbench.sh
```

浏览器打开 http://127.0.0.1:8765 ，提供：
- **概览**：消息总量、解密库、密钥状态、一键解密
- **记录**：按日期 + 群 + 关键词查询
- **分析**：类型分布、活跃会话、小时分布
- **密钥**：passphrase 状态与更新说明

## 配置

默认自动探测 `~/Library/Containers/com.tencent.xinWeChat/.../xwechat_files/*/db_storage`。多账号或自定义路径时，在同目录放 `config.json`：

```json
{"db_storage": "/path/to/xwechat_files/xxx_yyyy/db_storage"}
```

## 目录结构

```
decrypt.py            AES-CBC 解密核心 + 密钥验证
capture_key.py        Frida 抓 passphrase（spawn 门控）
decrypt_latest.py     用缓存 passphrase 解密所有库
export.py             导出 / 分析聊天记录
workbench.py          Flask Web 工作台
config.py             路径集中配置
tools/                辅助脚本（制作调试副本等）
research/             逆向调查用的中间脚本（非正式工具）
```

## 免责声明

本工具仅用于提取**本人设备上本人账号**的数据库，不涉及服务器通信、不修改微信行为。请遵守当地法律法规，勿用于他人数据。
