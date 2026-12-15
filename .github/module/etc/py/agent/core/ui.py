"""Màn hình: mọi bước hiện ra như một AI đang làm việc, rồi đến câu trả lời cuối.

Tiến trình đi ra stderr; CHỈ câu trả lời đi ra stdout. Nên `python Ai.py "..." 2>/dev/null`
hoặc đưa vào pipe thì chỉ nhận câu trả lời sạch. Log đầy đủ (giờ, model, token...) vẫn nằm trong agent.log.

    ▶ Bạn: sao chép README                      bạn gửi gì cho AI
    ⠹ Maker đang làm việc... 3s                 AI đang chờ model (quay vòng, vẽ đè bằng \\r)
    › Maker: Mình sẽ đọc README.md rồi...       lời AI nói kèm lúc gọi công cụ
    ▸ Đọc: README.md                            việc đang làm (Đọc/Ghi/Sửa/Tìm/Chạy/Tệp)
      ↳ đọc tệp /abs/README.md: dòng 1-120/120  kết quả của việc đó
    ✉ Maker → Keeper: tìm lần dịch trước        tin giữa các AI (và câu trả lời)
    ✖ Checker → Maker (làm lại 1/2): ...        ✔ Checker: đạt      ⚠ cảnh báo      ↑ đổi model

Giữa các mục có dòng trống cho thoáng (LOG_GAP, mặc định 1; 0 = sát nhau). Kết quả "↳" luôn dính liền dưới việc của nó.
Hiệu ứng quay vòng chạy chậm (LIVE_SPEED ms mỗi khung, mặc định 250).
"""
import contextlib
import sys
import threading
import time

from .config import env, env_int

_lock = threading.Lock()
SAY_MAX = 500
MSG_MAX = 240
_DOING = {"maker": "đang làm việc...", "checker": "đang kiểm tra...", "keeper": "đang xem bộ nhớ..."}


def short(v, n=160):
    t = " ".join(str(v).split())
    return t if len(t) <= n else t[:n - 1] + "…"


_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_spin = {"on": False, "text": "", "t0": 0.0, "drawn": 0, "n": 0}
_st = {"out": False, "blank": 0}  # đã in gì chưa, và đang có bao nhiêu dòng trống liền cuối


def _gap():
    """Số dòng trống giữa các mục trên màn hình (LOG_GAP, mặc định 1, tối đa 3)."""
    return max(0, min(env_int("LOG_GAP", 1), 3))


def _delay():
    """Giây nghỉ giữa hai khung của hiệu ứng quay (LIVE_SPEED ms, mặc định 250, giới hạn 50-2000)."""
    return max(50, min(env_int("LIVE_SPEED", 250), 2000)) / 1000


def live():
    """Có vẽ hiệu ứng quay vòng bằng \\r không. LIVE=1 ép bật (app không báo là terminal), LIVE=0 ép tắt,
    không đặt thì tự nhận: bật khi stderr là terminal, hoặc khi chạy trong [[chat]] của app (có CHAT_ID; app hiểu \\r)."""
    v = env("LIVE")
    if v == "1":
        return True
    if v == "0":
        return False
    return bool(env("CHAT_ID")) or sys.stderr.isatty()


def _erase():
    """Xóa dòng hiệu ứng đang vẽ để dòng tiếp theo không bị lẫn. Chỉ dùng \\r và dấu cách (không dùng mã ANSI)
    nên app đơn giản cũng hiểu: về đầu dòng, ghi đè bằng dấu cách, về đầu dòng lần nữa."""
    if _spin["drawn"]:
        sys.stderr.write("\r" + " " * _spin["drawn"] + "\r")
        _spin["drawn"] = 0


def _err(text, tight=False, gap=None):
    """In một mục ra stderr. Trước mục có chèn dòng trống cho thoáng; tight=True thì dính liền mục trước."""
    with _lock:
        _erase()
        n = 0 if tight else (_gap() if gap is None else gap)
        if _st["out"]:
            for _ in range(max(0, n - _st["blank"])):
                print(file=sys.stderr)
        print(text, file=sys.stderr, flush=True)
        _st.update(out=True, blank=0)


def _tick():
    while True:
        time.sleep(_delay())
        with _lock:
            if not _spin["on"]:
                return
            _spin["n"] += 1
            secs = int(time.monotonic() - _spin["t0"])
            line = f"{_FRAMES[_spin['n'] % len(_FRAMES)]} {_spin['text']} {secs}s"
            sys.stderr.write("\r" + line.ljust(_spin["drawn"]))  # ljust: xóa phần thừa của lần vẽ trước dài hơn
            sys.stderr.flush()
            _spin["drawn"] = max(_spin["drawn"], len(line))


@contextlib.contextmanager
def waiting(who):
    """AI đang chờ model trả lời. Khi live(): một dòng quay vòng, vẽ đè bằng \\r, có số giây, xóa khi xong
    (dòng khác in ra giữa chừng thì hiệu ứng vẽ lại ngay bên dưới). Ngược lại (pipe, tệp): in một dòng thường."""
    text = f"{_cap(who)} {_DOING.get(who, 'đang xử lý...')}"
    if not live():
        _err(f"… {text}")
        yield
        return
    with _lock:
        _erase()
        if _st["out"]:  # chừa dòng trống phía trên dòng quay cho thoáng
            pad = max(0, _gap() - _st["blank"])
            sys.stderr.write("\n" * pad)
            sys.stderr.flush()
            _st["blank"] += pad
        _spin.update(on=True, text=text, t0=time.monotonic())
    threading.Thread(target=_tick, daemon=True).start()
    try:
        yield
    finally:
        with _lock:
            _spin["on"] = False
            _erase()


def _cap(who):
    return str(who).capitalize()


def _who(who):
    return "" if who in ("", "maker") else _cap(who) + ": "


def step(icon, text, who="maker"):
    _err(f"{icon} {_who(who)}{short(text, 200)}")


def user(task, rules=""):
    """Điều bạn gửi cho AI ở đầu lượt."""
    _err(f"▶ Bạn: {short(task, 400)}")
    if rules:
        _err(f"▶ Bạn (quy tắc): {short(rules, 300)}", tight=True)


def speak(who, text):
    """Lời AI nói kèm lúc gọi công cụ (nhiều dòng thì thụt vào hai ký tự)."""
    lines = [ln.rstrip() for ln in str(text).strip().splitlines() if ln.strip()]
    body = "\n  ".join(lines)
    if len(body) > SAY_MAX:
        body = body[:SAY_MAX - 1] + "…"
    if body:
        _err(f"› {_cap(who)}: {body}")


def msg(sender, to, text):
    """Tin giữa các thành viên (và câu trả lời)."""
    _err(f"✉ {_cap(sender)} → {_cap(to)}: {short(text, MSG_MAX)}")


def tool_step(who, name, a):
    """Một dòng cho mỗi lời gọi công cụ, dạng 'Việc: đối tượng'."""
    a = a if isinstance(a, dict) else {}
    if name == "shell":
        cmd = str(a.get("command") or a.get("cmd") or "").strip().splitlines() or [""]
        t = f"Chạy: {short(cmd[0], 100)}" + (f" (+{len(cmd) - 1} dòng)" if len(cmd) > 1 else "")
    elif name == "read_actions":
        t = "Xem: nhật ký hành động"
    else:
        t = f"Dùng: {name}"
    step("▸", t, who)


def tool_result(text, secs=0.0):
    """Kết quả của việc vừa làm, thụt vào dưới dòng việc."""
    _err(f"  ↳ {short(text, 110)}" + (f" ({secs:.1f}s)" if secs >= 1 else ""), tight=True)


def tool_fail(who, name, res):
    first = (str(res).strip().splitlines() or [""])[0]
    step("✖", f"{name}: {short(first, 120)}", who)


def answer(text):
    """Câu trả lời cuối: cách mục trước một dòng trống (stderr), nội dung ra stdout, không có đường kẻ."""
    with _lock:
        _erase()
        if _st["out"]:
            pad = max(0, max(1, _gap()) - _st["blank"])
            sys.stderr.write("\n" * pad)
            sys.stderr.flush()
        print(text, flush=True)
        _st.update(out=True, blank=0)


def footer(text):
    _err(text)
