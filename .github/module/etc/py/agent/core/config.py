"""Đọc cấu hình chỉ từ biến môi trường của shell (export KEY=giá_trị). Không đọc tệp .env."""
import os
import re


def cache_dir():
    """Thư mục dữ liệu giống pip: $CACHE_DIR, hoặc $XDG_CACHE_HOME/ai-agent, hoặc ~/.cache/ai-agent.
    Chứa agent.log (log), memory.db (lịch sử chat), notes.md, summary.md."""
    base = os.environ.get("CACHE_DIR", "").strip()
    if not base:
        xdg = os.environ.get("XDG_CACHE_HOME", "").strip() or "~/.cache"
        base = os.path.join(xdg, "ai-agent")
    base = os.path.expanduser(base)
    os.makedirs(base, exist_ok=True)
    return base


def session_id():
    """Id phiên chat do app truyền vào qua biến CHAT_ID (đã lọc ký tự). Trống nếu chạy tay ngoài chat."""
    return re.sub(r"[^0-9A-Za-z_-]", "", os.environ.get("CHAT_ID", "").strip())[:64]


def session_dir():
    """Thư mục dữ liệu RIÊNG của phiên chat hiện tại: <cache>/sessions/<CHAT_ID>.
    Chứa memory.db (lịch sử), summary.md (tóm tắt) và actions.jsonl (nhật ký hành động) của riêng phiên đó,
    nên mỗi cuộc trò chuyện có trí nhớ ngắn hạn riêng và hai phiên chạy cùng lúc không ghi chồng nhau.
    Ghi nhớ cố định (notes.md), bài học (lessons.md) và agent.log vẫn dùng chung ở cache_dir().
    Không có CHAT_ID (chạy tay) hoặc SESSION_SHARE=1: dùng chung như trước, tức cache_dir()."""
    sid = session_id()
    if not sid or os.environ.get("SESSION_SHARE", "").strip() == "1":
        return cache_dir()
    d = os.path.join(cache_dir(), "sessions", sid)
    os.makedirs(d, exist_ok=True)
    return d


def env(name, default=""):
    return os.environ.get(name, default).strip()


def env_int(name, default):
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def flag(name):
    """Biến bật/tắt: =1 là bật."""
    return env(name) == "1"
