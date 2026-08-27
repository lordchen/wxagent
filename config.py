"""集中配置：自动探测微信数据路径，可用 config.json 覆盖。

默认自动探测 macOS 微信 4.x 的沙箱容器数据目录，无需手动改路径。
如需指定账号，在同目录放一个 config.json：

    {"db_storage": "/path/to/xwechat_files/xxx_yyyy/db_storage"}
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

# 微信 macOS 沙箱容器
CONTAINER = Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents"
XWECHAT = CONTAINER / "xwechat_files"

# 解密产物输出目录
DECRYPTED_DIR = Path("/tmp/wechat_decrypted")

# 缓存的 passphrase（32 字节 hex，私钥，不要分发）
PASSPHRASE_FILE = HERE / "passphrase.txt"

CONFIG_FILE = HERE / "config.json"

MSG_DB = DECRYPTED_DIR / "message_0.db"
CONTACT_DB = DECRYPTED_DIR / "contact.db"


def _override(key):
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text()).get(key)
        except (json.JSONDecodeError, OSError):
            pass
    return None


def get_db_storage():
    """账号的 db_storage 目录（自动探测，或 config.json 覆盖）。"""
    v = _override("db_storage")
    if v:
        p = Path(v).expanduser()
        if p.exists():
            return p
    dirs = sorted(XWECHAT.glob("*/db_storage"))
    if not dirs:
        raise SystemExit(f"未找到 db_storage 目录：{XWECHAT}（可用 config.json 指定）")
    return dirs[0]


def get_keyinfo_db():
    """登录态 key_info.db（明文，供研究/离线推导用，可无）。"""
    v = _override("keyinfo_db")
    if v:
        p = Path(v).expanduser()
        if p.exists():
            return p
    files = sorted(XWECHAT.glob("all_users/login/*/key_info.db"))
    return files[0] if files else None


def get_wechat_app():
    """微信 .app 路径（制作调试副本用）。"""
    v = _override("wechat_app")
    if v:
        p = Path(v).expanduser()
        if p.exists():
            return p
    app = Path("/Applications/WeChat.app")
    return app if app.exists() else None
