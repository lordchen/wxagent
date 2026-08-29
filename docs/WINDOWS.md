# Windows 支持说明（待办 + 接入指引）

> 状态：**macOS 版已完成**；Windows 版待办。解密/导出核心跨平台可复用，缺「抓 passphrase」和「路径适配」。

## 当前状态

| 脚本 | Windows 可用性 |
|---|---|
| `decrypt.py` | ✅ 跨平台（AES-256-CBC 解密核心，理论上直接复用） |
| `export.py` | ✅ 跨平台（读解密后的 SQLite） |
| `workbench.py` | ✅ 跨平台（Flask Web 工作台） |
| `capture_key.py` | ❌ macOS 专用（hook CommonCrypto `CCKeyDerivationPBKDF`） |
| `config.py` | ❌ macOS 专用（硬编码 macOS 容器路径） |

## 已知加密原理（Windows 与 macOS 一致，都是 WCDB 加密）

- 页面 4096 字节，保留 80 字节 = IV(16) + HMAC(64)
- 第 1 页前 16 字节是 salt，`[4016:4032]` 是 IV
- 每库密钥 = `PBKDF2-HMAC-SHA512(passphrase, 库首16字节salt, 256000轮)` → 32 字节
- AES-256-CBC 逐页解密（`decrypt.py` 已实现这套逻辑）
- 消息内容 `message_content` 是 ZSTD 压缩（魔数 `28B52FFD`）
- passphrase（32 字节）每约 3 天轮换一次

## Windows 与 macOS 的关键差异：抓 passphrase

macOS 用 Frida hook 系统符号 `CCKeyDerivationPBKDF`。Windows 没有这个，需换方法：

- **微信 4.0.x**：内存里明文缓存 `x'<64位hex>'` 密钥，直接内存扫描即可
- **微信 4.1+**：内存只留 passphrase（不缓存明文密钥），需 hook Windows 加密函数
  （`BCryptGenerateSymmetricKey` / CNG，或 OpenSSL `PKCS5_PBKDF2`），
  或运行时只读扫描 `Config.Cipher` 相关对象

## 参考现成工具（直接读它们的实现）

- [wechat-dump-rs](https://github.com/0xlane/wechat-dump-rs) — Windows 4.x，Rust
- [wcdb-key-tool](https://github.com/TANGandXUE/wcdb-key-tool) — 三平台；Windows 走 runtime Config.Cipher 扫描
- [ZedeX/weixin-decrypte-script](https://github.com/ZedeX/weixin-decrypte-script) — Windows 4.x 指南，含内存扫描原理

## 待办清单

1. 写 `capture_key_windows.py`：Windows 版抓 passphrase（参考上面工具，选一条路线）
2. 给 `config.py` 加 Windows 路径支持：
   `C:\Users\<user>\Documents\xwechat_files\<wxid>\db_storage`
3. 用 `decrypt.py` 验证：拿到 passphrase 后，现有解密逻辑能否解开 Windows 的库
4. `export.py` / `workbench.py` 保持跨平台，尽量不改

## 给后续开发者的任务提示词

```text
clone https://github.com/lordchen/wxagent.git 后，阅读现有代码，
把「抓密钥」这一步适配到 Windows 微信 4.x：

1. 参考 wechat-dump-rs / wcdb-key-tool 的 Windows 实现，写 capture_key_windows.py
   （微信 4.0.x 内存扫 x'...'；4.1+ hook BCrypt/CNG 或扫描 Config.Cipher）
2. config.py 增加 Windows 数据目录支持
3. 用 decrypt.py 验证 Windows 库能否解开
4. 提交并 push，附 Windows 使用说明

约束：仅限用户本人数据；passphrase 是私钥不提交；不修改微信行为、不接触服务器。
```

## 约束（全平台通用）

- 仅限用户**本人设备、本人账号**的数据
- passphrase 是私钥，不要提交/分发
- 不修改微信行为、不接触微信服务器
