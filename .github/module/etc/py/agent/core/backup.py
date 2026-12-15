"""Bản sao lưu `FILE.bak` = tệp NGUYÊN BẢN trước lần chạy Ai.py này.

Vì sao: sửa một tệp nhiều lần mà mỗi lần lại chép đè lên .bak thì .bak chỉ còn là bản "trước lần sửa cuối", bản gốc mất.
Ở đây hệ thống tự làm, không phụ thuộc Maker nhớ:
  - trước mỗi lệnh shell có dấu hiệu ghi tệp (sed -i, >, tee, cp, mv, python, bash...), đọc sẵn nội dung các tệp CÓ SẴN mà lệnh nhắc tới
  - sau lệnh, tệp nào nội dung đã đổi mà trong lần chạy này chưa có .bak thì ghi nội dung cũ ra `FILE.bak` (đè .bak của lần chạy trước nếu có)
  - từ đó các lần sửa tiếp theo của cùng tệp không đụng tới .bak nữa
Bỏ qua: tệp mới tạo trong lần chạy này (không có bản gốc), tệp nhạy cảm (.env, khóa...), tệp .bak, tệp quá lớn (AUTO_SNAPSHOT_MB, mặc định 5),
liên kết, thư mục. BACKUP=0 tắt hẳn.
Giới hạn: chỉ thấy tệp được NHẮC TÊN trong lệnh; tệp mà script tự mở bên trong (ví dụ bash patch.sh sửa nhiều tệp khác) thì không thấy.
"""
import os
import re
import time

from . import triage
from .config import env, env_int

_done = {}   # đường dẫn tệp -> đường dẫn .bak đã lưu trong lần chạy này (theo tiến trình, không theo lượt)
MAX_FILES = 40
MAX_TOTAL = 100 * 1024 * 1024

# lệnh có thể ghi tệp: redirect, sed -i, tee, cp, mv, ngôn ngữ/kịch bản (python, bash...), công cụ sửa tại chỗ
_WRITE = re.compile(
    r">|\bsed\s+(?:-[A-Za-z]*i|--in-place)|\bperl\s+-[A-Za-z]*i|\bawk\s+-i\b"
    r"|(?<![\w./-])(?:tee|cp|mv|install|patch|ed|truncate|dd|rsync|jq|python3?|bash|sh|source|node|ruby|php|git|make|gradle|zip|7z|unzip|tar)(?![\w.-])"
    r"|(?<![\w])\./")
_TOKEN = re.compile(r"[^\s'\"`=;|&<>(){}\[\]$,:*?]+")


def reset():
    _done.clear()


def enabled():
    return env("BACKUP", "1") != "0"


def _candidates(cmd):
    out = []
    for t in _TOKEN.findall(cmd):
        if t.startswith("-") or t.endswith((".bak", "/")) or ("/" not in t and "." not in t):
            continue
        p = os.path.abspath(os.path.expanduser(t)) if t.startswith("~") else os.path.abspath(t)
        if p in out or p in _done:
            continue
        try:
            if os.path.islink(p) or not os.path.isfile(p):
                continue
        except OSError:
            continue
        if triage._sensitive(p) or triage._created(p):
            continue
        out.append(p)
        if len(out) >= MAX_FILES:
            break
    return out


def before(cmd):
    """Gọi TRƯỚC khi chạy lệnh. Trả về {đường dẫn: nội dung cũ} của các tệp có thể bị lệnh sửa (rỗng nếu lệnh không ghi tệp)."""
    if not enabled() or not _WRITE.search(cmd):
        return {}
    limit = env_int("AUTO_SNAPSHOT_MB", 5) * 1024 * 1024
    saved, total = {}, 0
    for p in _candidates(cmd):
        try:
            size = os.path.getsize(p)
            if size > limit or total + size > MAX_TOTAL:
                continue
            with open(p, "rb") as f:
                saved[p] = (f.read(), os.stat(p))
            total += size
        except OSError:
            continue
    return saved


def after(saved):
    """Gọi SAU khi lệnh chạy xong (kể cả quá giờ/lỗi). Trả về danh sách .bak vừa tạo."""
    made = []
    for p, (data, st) in saved.items():
        try:
            if p in _done or not os.path.isfile(p):
                continue
            with open(p, "rb") as f:
                if f.read() == data:
                    continue
            bak = p + ".bak"
            with open(bak, "wb") as f:
                f.write(data)
            try:
                os.chmod(bak, st.st_mode & 0o7777)
                os.utime(bak, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass
            _done[p] = bak
            made.append(bak)
        except OSError:
            continue   # không ghi được .bak (thư mục chỉ đọc...): bỏ qua, không làm hỏng lệnh
    return made
