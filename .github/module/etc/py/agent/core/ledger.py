"""Sổ thay đổi: (hiện không còn tool nào ghi vào đây; giữ lại để tương thích) từng được các tool file ghi mỗi thao tác THÀNH CÔNG trong lượt.

Không phụ thuộc trí nhớ của model nên luôn đúng và không thể bị bỏ sót. Dùng để:
  - đính kèm dưới câu trả lời cuối cho người dùng ("Thay đổi thực tế", render_user)
  - cho Checker đối chiếu với báo cáo của Maker (render_model)
Giới hạn: chỉ có thay đổi qua tool file. Thay đổi bằng lệnh shell hoặc script do shell chạy không được ghi.
"""
_entries = []
_made = []   # đường dẫn do lệnh shell tạo trong lượt này (chỉ để triage biết 'của chính mình'; không in ra phần Thay đổi thực tế)

_VI = {"created": "tạo mới", "edited": "sửa", "overwritten": "ghi đè", "deleted": "xóa", "moved": "chuyển/đổi tên",
       "copied": "sao chép", "mkdir": "tạo thư mục", "restored": "khôi phục"}
_EN = {"created": "created", "edited": "edited", "overwritten": "overwrote", "deleted": "deleted", "moved": "moved",
       "copied": "copied", "mkdir": "created folder", "restored": "restored"}


def diff_counts(old, new):
    """(số dòng thêm, số dòng bớt) giữa hai văn bản, tính trên toàn bộ nội dung (không cắt)."""
    import difflib
    plus = minus = 0
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            plus += 1
        elif line.startswith("-") and not line.startswith("---"):
            minus += 1
    return plus, minus


def reset():
    """Bắt đầu lượt mới."""
    del _entries[:]
    del _made[:]


def note_created(path):
    """Nhớ một tệp/thư mục do lệnh shell vừa tạo trong lượt này: sau đó xóa/sửa nó không làm mất dữ liệu cũ."""
    if path not in _made:
        _made.append(path)


def record(action, path, plus=0, minus=0, times=1, backup="", to="", note=""):
    """Ghi một thay đổi. Cùng (action, path) thì cộng dồn số dòng và số lần (một tệp sửa nhiều lần chỉ một dòng)."""
    for e in _entries:
        if e["action"] == action == "edited" and e["path"] == path:
            e["plus"] += plus
            e["minus"] += minus
            e["times"] += times
            e["backup"] = backup or e["backup"]
            return
    _entries.append({"action": action, "path": path, "plus": plus, "minus": minus, "times": times,
                     "backup": backup, "to": to, "note": note})


def created_paths():
    """Đường dẫn tạo mới trong lượt này (tệp, thư mục, nơi đích của copy/move): việc sửa/xóa chúng không làm mất dữ liệu cũ."""
    out = list(_made)
    for e in _entries:
        if e["action"] in ("created", "mkdir"):
            out.append(e["path"])
        elif e["action"] in ("copied", "moved") and e["to"] and not e["backup"]:
            out.append(e["to"])
    return out


def entries():
    return [dict(e) for e in _entries]


def _detail(e, vi):
    bits = []
    if e["action"] in ("moved", "copied"):
        bits.append(f"→ {e['to']}" if vi else f"to {e['to']}")
    if e["plus"] or e["minus"]:
        bits.append(f"+{e['plus']} -{e['minus']} " + ("dòng" if vi else "lines"))
    if e["action"] == "edited" and e["times"] > 1:
        bits.append(f"{e['times']} " + ("lần sửa" if vi else "edits"))
    if e["backup"]:
        bits.append(("sao lưu: " if vi else "backup: ") + e["backup"])
    if e["note"]:
        bits.append(e["note"])
    return " (" + "; ".join(bits) + ")" if bits else ""


def _render(vi):
    names = _VI if vi else _EN
    return "\n".join(f"- {names[e['action']]}: {e['path']}{_detail(e, vi)}" for e in _entries)


def render_user():
    """Khối văn bản (tiếng Việt) đính kèm dưới câu trả lời cuối. Rỗng nếu không có thay đổi nào."""
    if not _entries:
        return ""
    return ("**Thay đổi thực tế** (hệ thống tự ghi; chỉ gồm thay đổi qua công cụ file, "
            "không gồm thay đổi do lệnh shell hoặc script):\n" + _render(True))


def render_model():
    """Danh sách (tiếng Anh) cho Checker. Rỗng nếu không có thay đổi nào."""
    if not _entries:
        return ""
    return ("Changes recorded by the system (file tools only; changes made through shell commands or scripts "
            "are NOT listed here):\n" + _render(False))
