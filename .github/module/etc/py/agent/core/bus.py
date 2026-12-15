"""Đường truyền giữa các thành viên: thành viên nào cũng có thể gửi tin cho thành viên khác và nhận trả lời.
Các thành viên nói chuyện với nhau bằng tiếng Anh (chỉ Maker trả lời người dùng bằng ngôn ngữ của họ).

thành viên nào có hàm reply(message, sender) thì hỏi được:
  bộ nhớ -> tìm trong kho rồi gửi lại phần cần thiết (Maker và Checker đều hỏi được)
Maker và Checker không có reply: chúng nói chuyện với nhau qua vòng làm việc - kiểm duyệt trong Ai.py.

Tin giữa các thành viên chỉ ghi vào agent.log, KHÔNG lưu vào kho lịch sử (tầng 3 chỉ có
yêu cầu của người dùng và câu trả lời cuối, xem Ai.py).
"""
from . import approval, journal, ledger, llm, log, ui

_reg = {}
_turn = ""
_task = ""
_rules = ""


def start(reg, turn, task, rules=""):
    """Bắt đầu một lượt chat mới: đăng ký người duyệt, nhớ quy tắc của lượt này."""
    global _reg, _turn, _task, _rules
    _reg, _turn, _task, _rules = reg, turn, task, rules
    approval.reset()
    llm.reset_usage()
    ledger.reset()
    journal.start(turn, task)
    rev = reg.get("checker")
    approval.set_approver(rev.approve if rev and hasattr(rev, "approve") else None)


def task():
    return _task


def rules():
    """Hướng dẫn bổ sung/quy tắc người dùng đặt cho lượt này ("" nếu không có). Maker và Checker đọc."""
    return _rules


def recent_history(n):
    """Vài mục lịch sử mới nhất của các lượt trước (cũ -> mới), lấy thẳng từ Keeper, không qua API.
    "" nếu n <= 0, chưa có lịch sử hoặc không có Keeper."""
    keeper = _reg.get("keeper")
    if n <= 0 or keeper is None or not hasattr(keeper, "recent_text"):
        return ""
    return keeper.recent_text(n, _turn)


def recent_actions(n):
    """Việc Maker đã làm ở n lượt trước (từ nhật ký hành động, không qua API). "" nếu n <= 0 hoặc chưa có."""
    return journal.recent_actions(n, exclude=_turn)


def others(me):
    """Các thành viên khác mà `me` có thể hỏi (có hàm reply): [(tên, mô tả cách hỏi)]."""
    return [(n, getattr(m, "ASK_DESC", m.DESC)) for n, m in _reg.items() if n != me and hasattr(m, "reply")]


def send(sender, to, message):
    """`sender` gửi `message` cho thành viên `to`, trả về câu trả lời (luôn là chuỗi, tiếng Anh)."""
    if to == sender:
        return f"[bus] you cannot send a message to yourself ({sender})"
    if to not in _reg or not hasattr(_reg[to], "reply"):
        return f"[bus] there is no team member named '{to}' for you. Available: {', '.join(n for n, _ in others(sender))}"

    log.say(message, sender, to)
    ui.msg(sender, to, message)
    try:
        reply = _reg[to].reply(message, sender)
    except llm.LLMError as e:
        reply = f"[API error from {to}] {e}"
    log.say(reply, to, sender)
    ui.msg(to, sender, reply)
    return reply
