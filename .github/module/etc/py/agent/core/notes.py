"""Ghi nhớ tầng 1, 2 và bài học (tệp nhỏ, luôn được nhét vào prompt của Maker).

  notes.md    tầng 1: ghi nhớ cố định (về người dùng, quy tắc, dự án)
  summary.md  tầng 2: tóm tắt gần đây (đang làm gì, xong gì, còn dở gì)
  lessons.md  bài học: quy tắc rút ra từ lỗi đã gặp (Checker báo sai, hành động bị từ chối) để không lặp lại

Maker chỉ ĐỌC. Việc GHI do Keeper phụ trách (team/keeper.py, hàm update).
Các tệp nằm trong thư mục cache (~/.cache/ai-agent, đổi bằng CACHE_DIR).
Giới hạn: NOTES_MAX (mặc định 1500 ký tự), SUMMARY_MAX (mặc định 800), LESSONS_MAX (mặc định 800).
"""
import os
import re

from .config import cache_dir, env_int, session_dir

SECRET = re.compile(r"sk-[\w-]{8,}|AIza[\w-]{20,}|gh[pousr]_\w{20,}|xox[abprs]-[\w-]{10,}|mật khẩu|password|passwd|api[ _-]?key|secret", re.I)

LABELS = {"notes": "ghi nhớ", "lessons": "bài học"}


def _dir(name="notes"):
    """summary.md theo phiên chat (session_dir); notes.md và lessons.md dùng chung (cache_dir)."""
    return session_dir() if name == "summary" else cache_dir()


def _limit(name):
    if name == "notes":
        return env_int("NOTES_MAX", 1500)
    if name == "lessons":
        return env_int("LESSONS_MAX", 800)
    return env_int("SUMMARY_MAX", 800)


def where(name):
    """Đường dẫn tệp của 'notes', 'summary' hoặc 'lessons'."""
    return os.path.join(_dir(name), name + ".md")


def limit(name):
    return _limit(name)


def read(name):
    """name: 'notes', 'summary' hoặc 'lessons'. Chưa có thì trả về chuỗi rỗng."""
    try:
        with open(os.path.join(_dir(name), name + ".md"), encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def _write(name, text):
    if text.strip() == read(name):  # không đổi thì không ghi lại tệp
        return
    os.makedirs(_dir(name), exist_ok=True)
    with open(os.path.join(_dir(name), name + ".md"), "w", encoding="utf-8") as f:
        f.write(text.strip() + "\n" if text.strip() else "")


def _norm(s):
    return str(s).strip().lstrip("-").strip()


def _apply_lines(name, add, remove, warns):
    """Thêm/xóa dòng của tệp dạng danh sách (notes, lessons); vượt giới hạn thì bỏ dòng cũ nhất."""
    lines = [l for l in read(name).splitlines() if l.strip()]

    rm = {_norm(x) for x in remove}
    lines = [l for l in lines if _norm(l) not in rm]
    have = {_norm(l) for l in lines}

    for a in add:
        a = _norm(a)
        if not a or a in have:
            continue
        if SECRET.search(a):
            warns.append(f"bỏ qua một dòng có vẻ là bí mật: {a[:25]}...")
            continue
        lines.append("- " + a)
        have.add(a)

    cap = _limit(name)
    while len("\n".join(lines)) > cap and len(lines) > 1:
        warns.append(f"{LABELS.get(name, name)} vượt giới hạn, bỏ dòng cũ nhất")
        lines.pop(0)
    _write(name, "\n".join(lines))


def apply(add, remove, summary, lessons_add=(), lessons_remove=()):
    """Áp thay đổi Keeper đề xuất. Trả về danh sách cảnh báo (nếu có)."""
    warns = []
    _apply_lines("notes", add, remove, warns)
    if lessons_add or lessons_remove:
        _apply_lines("lessons", lessons_add, lessons_remove, warns)
    if summary is not None:
        _write("summary", str(summary).strip()[:_limit("summary")])
    return warns
