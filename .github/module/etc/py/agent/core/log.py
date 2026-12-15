"""MỘT tệp log duy nhất cho mọi thứ: <cache>/agent.log (~/.cache/ai-agent/agent.log).

Ghi: lượt chat, tin nhắn giữa các thành viên, lần gọi API, công cụ, quyết định duyệt, cảnh báo/lỗi.
KHÔNG ghi API key. Màn hình chỉ hiện tiến trình ngắn (core/ui.py); log đầy đủ chỉ nằm trong tệp này.
Xem log: tail -n 50 ~/.cache/ai-agent/agent.log

Định dạng (mỗi lượt chat là một khối):
    ══════════════════════════════════════════════════════════════
     2026-12-04  ·  lượt 20261204-120103  ·  dịch file README.md
    ══════════════════════════════════════════════════════════════
    12:01:03  ›  user      → maker     dịch file README.md sang tiếng Anh
    12:01:04  ·  maker                 gpt-6.2-sol  2.1s · read_file · vào 1,240 ra 85
    12:01:10  ⚠  maker                 gpt-6.2-sol  lần 1/4 lỗi: 429 -> thử lại sau 1.0s
    12:01:12  ✔  maker     → user      đã dịch xong
    12:01:12  ─  tổng kết              9.2s · Checker báo chưa đạt 0 lần
                                     │ maker    3 lần · vào 2,000 ra 400
Cột: giờ (đến giây) | biểu tượng | thành viên | "→ người nhận" | nội dung. Nội dung nhiều dòng thụt vào sau "│".
Biểu tượng: · thường   › yêu cầu   ✔ xong/đạt   ⚠ cảnh báo   ✖ lỗi   ▸ bắt đầu công cụ   ─ tổng kết.
Log ghi nguyên văn, không cắt bớt nội dung và không tự xóa phần cũ.
"""
import os
import time

from .config import cache_dir

_WHO = 8   # độ rộng cột thành viên
_TO = 8    # độ rộng cột người nhận
_BODY = 8 + 2 + 1 + 2 + _WHO + 1 + 2 + _TO + 2   # cột bắt đầu của nội dung
_CONT = " " * (_BODY - 2) + "│ "                # tiền tố các dòng tiếp theo của một mục
_BAR = "═" * 62


def path():
    return os.path.join(cache_dir(), "agent.log")


def _emit(text):
    """Ghi nguyên văn `text` (đã có xuống dòng) vào tệp log."""
    try:
        with open(path(), "a", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass  # không ghi được log thì thôi, không làm hỏng công việc chính


def _write(icon, who, to, msg):
    lines = str(msg).splitlines() or [""]
    arrow = "→ " if to else "  "
    head = f"{time.strftime('%H:%M:%S')}  {icon}  {who:<{_WHO}} {arrow}{to:<{_TO}}  {lines[0]}"
    out = [head.rstrip()] + [(_CONT + ln).rstrip() for ln in lines[1:]]
    _emit("\n".join(out) + "\n")


def turn(turn_id, task):
    """Mở đầu một lượt chat bằng một khung có ngày, mã lượt và yêu cầu (một dòng)."""
    one = " ".join(str(task).split())
    _emit(f"\n{_BAR}\n {time.strftime('%Y-%m-%d')}  ·  lượt {turn_id}  ·  {one}\n{_BAR}\n")


def say(msg, who="", to="", icon="·"):
    _write(icon, who, to, msg)


def ok(msg, who="", to=""):
    _write("✔", who, to, msg)


def warn(msg, who="", to=""):
    _write("⚠", who, to, msg)


def fail(msg, who="", to=""):
    _write("✖", who, to, msg)


def done(msg):
    """Dòng tổng kết cuối lượt."""
    _write("─", "tổng kết", "", msg)
