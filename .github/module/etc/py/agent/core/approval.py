"""Duyệt hành động có rủi ro (ghi đè/sửa tệp, lệnh có thể mất dữ liệu).

Không hỏi người dùng. MẶC ĐỊNH là kiểm tra cơ bản, KHÔNG gọi model: chỉ giữ
  1. danh sách chặn cứng (core/guard.py: rm -rf /, mkfs, dd...), xử lý ở tools/shell.py trước khi tới đây;
  2. sao lưu tự động trước khi ghi đè/xóa (core/backup.py + triage.snapshot_all).
Mọi hành động còn lại được duyệt ngay và ghi vào nhật ký hành động (core/journal.py).
STRICT_APPROVE=1 bật lại chế độ cũ: Checker (team/checker.py, hàm approve), được đăng ký khi bắt đầu mỗi lượt
(core/bus.py), duyệt từng hành động; chưa có người duyệt hoặc người duyệt lỗi thì TỪ CHỐI.
Lý do trả về là tiếng Anh vì do model đọc.

Các lần bị chặn cứng trong lượt được nhớ lại (rejected()) để Keeper rút bài học sau lượt. Các lần Checker không duyệt chỉ ghi vào
declined(): phán quyết của Checker có thể sai, nên không biến thành bài học dài hạn.
Mọi quyết định (kể cả không có người duyệt hoặc người duyệt lỗi) đều ghi vào nhật ký hành động (core/journal.py).
"""
from . import journal, ui
from .config import env

_approver = None
_rejected = []   # chỉ việc bị chặn cứng: Keeper được học từ đây
_declined = []   # việc Checker không duyệt: có thể là phán quyết sai, nên KHÔNG đưa cho Keeper rút bài học


def set_approver(fn):
    global _approver
    _approver = fn


def reset():
    """Bắt đầu lượt mới: xóa danh sách bị từ chối của lượt trước."""
    del _rejected[:]
    del _declined[:]


def note_rejection(text):
    """Ghi nhớ một hành động bị từ chối/chặn trong lượt này (tối đa 10 mục, mỗi mục ngắn)."""
    if len(_rejected) < 10:
        _rejected.append(" ".join(str(text).split())[:300])


def note_declined(text):
    """Ghi nhớ một hành động Checker không duyệt (chỉ để xem lại, không dùng để rút bài học)."""
    if len(_declined) < 10:
        _declined.append(" ".join(str(text).split())[:300])


def rejected():
    """Hành động bị chặn cứng trong lượt này (Keeper rút bài học từ đây)."""
    return list(_rejected)


def declined():
    return list(_declined)


def auto(kind, detail, summary, reason):
    """Hành động đã được tự đánh giá là an toàn (core/triage.py): không gọi Checker, chỉ ghi nhật ký."""
    what = summary or " ".join(str(detail).split())[:200]
    journal.approval(kind, what, True, "auto-approved locally: " + reason, auto=True)
    ui.step("✔", f"Tự duyệt ({kind}): {ui.short(what, 120)}", "")
    return True, reason


def request(kind, detail, summary="", why_asked=""):
    """Trả về (được_duyệt: bool, lý_do: str).
    `detail`: nội dung đầy đủ cho người duyệt đọc. `summary`: một dòng tóm tắt có sẵn để ghi log."""
    what = summary or " ".join(str(detail).split())[:200]
    if env("STRICT_APPROVE") != "1":
        reason = "basic check passed (not on the hard-block list; existing files are backed up automatically)"
        journal.approval(kind, what, True, reason, auto=True)
        ui.step("✔", f"Duyệt cơ bản ({kind}): {ui.short(what, 120)}", "")
        return True, reason
    if why_asked:
        detail = f"(Local pre-check could not auto-approve this: {why_asked})\n{detail}"
    if _approver is None:
        reason = "no Checker available to approve"
        journal.approval(kind, what, False, reason)
        return False, reason
    try:
        ok, reason = _approver(kind, detail, summary)
        ok, reason = bool(ok), str(reason)
    except Exception as e:
        reason = f"the Checker could not decide: {e}"
        journal.approval(kind, what, False, reason)
        return False, reason
    journal.approval(kind, what, ok, reason)
    if not ok:
        note_declined(f"{kind} rejected: {summary or str(detail).strip()[:120]} | reason: {reason}")
    return ok, reason
