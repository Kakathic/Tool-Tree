"""Nhật ký hành động: <cache>/actions.jsonl (mỗi dòng một JSON). Ghi MỌI việc agent làm, để người kiểm tra
(Checker, một agent khác hoặc bạn) biết chính xác agent đã làm gì và chỉ ra chỗ sai.

Không có dòng hướng dẫn đầu tệp: mọi dòng đều là bản ghi thật (tên trường đầy đủ). Các loại bản ghi:
  turn      mở đầu một lượt: request = yêu cầu của người dùng
  tool      một lời gọi công cụ: actor (ai gọi), tool, action (lệnh/đường dẫn), status, seconds, result (tóm tắt)
  approval  một lần xin duyệt hành động rủi ro: decided_by (local = quy tắc tự duyệt, checker), approved, reason
  verdict   kết luận của Checker: passed (đạt hay không) và redo (cần sửa gì)
  event     việc quan trọng khác: đổi model mạnh, Checker tiếp quản, câu trả lời cuối
Ghi do chương trình (toolrun, approval, Ai.py), không phụ thuộc trí nhớ của model. Không ghi key (che bằng [hidden]);
nội dung tệp không được chép vào (chỉ có đường dẫn, số dòng, số byte).
Tự cắt bớt phần cũ khi quá ACTIONS_MAX_KB (mặc định 2048). (Tệp cũ còn dòng meta ở đầu vẫn đọc được: dòng đó bị bỏ qua.)
Đọc được cả tệp cũ dùng tên trường viết tắt (t, n, who, do, secs, ok, why, task).
Checker đọc qua công cụ read_actions và bản tóm tắt gửi kèm khi kiểm tra.
"""
import json
import os
import re
import threading
import time

from .config import cache_dir, env_int, session_dir

CHANGING = {"shell"}  # công cụ có thể làm đổi thứ gì đó
_KEY = re.compile(r"sk-[\w-]{8,}|AIza[\w-]{20,}|gh[pousr]_\w{20,}|xox[abprs]-[\w-]{10,}")
_lock = threading.Lock()
_turn = ""
_n = 0
_trimmed = False


def path():
    return os.path.join(session_dir(), "actions.jsonl")


def _clean(v, n=0):
    """Che key; giữ nguyên nội dung (kể cả xuống dòng). Chỉ cắt khi vượt ACTIONS_FIELD_CHARS (mặc định 20000), và nói rõ đã cắt."""
    s = _KEY.sub("[hidden]", str(v).strip())
    limit = env_int("ACTIONS_FIELD_CHARS", 20000)
    return s if limit <= 0 or len(s) <= limit else s[:limit] + f"…(cut, {len(s) - limit} more characters)"


def _trim(p):
    limit = env_int("ACTIONS_MAX_KB", 2048) * 1024
    try:
        if os.path.getsize(p) <= limit:
            return
        with open(p, "rb") as f:
            f.seek(-(limit // 2), os.SEEK_END)
            f.readline()  # bỏ dòng bị cắt dở
            tail = f.read()
        with open(p, "wb") as f:
            f.write(tail)
    except OSError:
        pass


def _add(rec):
    global _n, _trimmed
    with _lock:
        if rec["type"] in ("tool", "approval"):
            _n += 1
            rec["step"] = _n
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": _turn, **rec}
        try:
            p = path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if not _trimmed:
                _trim(p)
                _trimmed = True
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass  # không ghi được nhật ký thì thôi, không làm hỏng công việc chính


def start(turn, task):
    """Mở đầu một lượt mới."""
    global _turn, _n
    _turn, _n = str(turn), 0
    _add({"type": "turn", "request": _clean(task)})


def tool(who, name, do, status, secs, result):
    _add({"type": "tool", "actor": who, "tool": name, "action": _clean(do), "status": status,
          "seconds": round(secs, 2), "result": _clean(result)})


def approval(kind, what, ok, why, auto=False):
    _add({"type": "approval", "decided_by": "local" if auto else "checker", "kind": kind, "what": _clean(what),
          "approved": bool(ok), "reason": _clean(why)})


def verdict(ok, redo=""):
    _add({"type": "verdict", "actor": "checker", "passed": bool(ok), "redo": _clean(redo)})


def event(who, what):
    _add({"type": "event", "actor": who, "what": _clean(what)})


# ---- đọc -------------------------------------------------------------------------------------------------

_OLD = {"t": "time", "n": "step", "do": "action", "secs": "seconds"}


def _norm(e):
    """Bản ghi theo tên trường cũ (t, n, who, do, secs, ok, why, task) -> tên mới."""
    ty = e.get("type")
    if "who" in e:
        e["decided_by" if ty == "approval" else "actor"] = e.pop("who")
    if ty == "approval":
        if "ok" in e:
            e["approved"] = e.pop("ok")
        if "why" in e:
            e["reason"] = e.pop("why")
        e.pop("auto", None)
    elif ty == "verdict" and "ok" in e:
        e["passed"] = e.pop("ok")
    elif ty == "turn" and "task" in e:
        e["request"] = e.pop("task")
    for old, new in _OLD.items():
        if old in e:
            e.setdefault(new, e.pop(old))
    return e


def _rows():
    """Mọi bản ghi (trừ meta) trong phần cuối tệp (<= 4 MB), cũ -> mới, đã đổi sang tên trường mới."""
    try:
        with open(path(), "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - 4_000_000))
            if size > 4_000_000:
                f.readline()
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    rows = []
    for line in raw.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("type") != "meta":
            rows.append(_norm(e))
    return rows


def _load(turn=None):
    """Các mục của một lượt (mặc định lượt hiện tại, hoặc lượt mới nhất trong tệp)."""
    rows = _rows()
    want = str(turn) if turn else (_turn or (rows[-1].get("turn") if rows else ""))
    return [e for e in rows if e.get("turn") == want]


def _fmt(e, cap=0):
    """Một mục thành chữ. Lệnh/kết quả nhiều dòng được giữ nguyên, các dòng sau thụt vào 4 khoảng trắng.
    cap > 0: mục dài hơn cap ký tự bị cắt và ghi rõ (chỉ dùng cho bản tóm tắt gửi Checker; read_actions có đủ)."""
    s = _fmt_raw(e).replace("\n", "\n    ")
    if cap and len(s) > cap:
        s = s[:cap] + f"…(cut, {len(s) - cap} more characters; read_actions has the full text)"
    return s


def _fmt_raw(e):
    ty, t = e.get("type"), (e.get("time") or "")[-8:]
    if ty == "turn":
        return f"turn {e.get('turn')}: {e.get('request', '')}"
    if ty == "tool":
        res = f" → {e['result']}" if e.get("result") else ""
        return f"#{e.get('step')} {t} {e.get('actor')} {e.get('tool')} [{e.get('status')} {e.get('seconds', 0):.1f}s] {e.get('action', '')}{res}"
    if ty == "approval":
        auto = e.get("decided_by") == "local"
        return (f"#{e.get('step')} {t} approval [{'AUTO-APPROVED' if auto and e.get('approved') else 'APPROVED' if e.get('approved') else 'REJECTED'}] "
                f"{e.get('kind')}: {e.get('what')} — {e.get('reason')}")
    if ty == "verdict":
        return f"{t} checker verdict [{'OK' if e.get('passed') else 'REDO'}]" + ("" if e.get("passed") else f" {e.get('redo')}")
    return f"{t} {e.get('actor')}: {e.get('what')}"


def _keep(e, only, tool_name, who):
    ty = e.get("type")
    if tool_name or who:
        if ty != "tool":
            return False
        if tool_name and e.get("tool") != tool_name:
            return False
        if who and e.get("actor") != who:
            return False
    if only == "errors":
        return ((ty == "tool" and e.get("status") != "ok") or (ty == "approval" and not e.get("approved"))
                or (ty == "verdict" and not e.get("passed")))
    if only == "changes":
        if ty == "tool":
            return e.get("tool") in CHANGING or e.get("status") != "ok"
        return ty in ("approval", "verdict", "event")
    return True


def lines(turn=None, only="all", tool_name="", who="", limit=60):
    """Dòng chữ các hành động của một lượt. only: all | changes (gồm mọi thứ có thể làm đổi gì đó, lỗi, duyệt, kết luận) | errors.
    Quá `limit` mục thì chỉ lấy `limit` mục cuối và nói rõ."""
    es = [e for e in _load(turn) if _keep(e, only, tool_name, who)]
    if not es:
        return "(no actions recorded)"
    head = []
    if len(es) > limit:
        head = [f"(showing the last {limit} of {len(es)} entries)"]
        es = es[-limit:]
    return "\n".join(head + [_fmt(e) for e in es])


def digest(max_lines=40):
    """Bản tóm tắt cho Checker: mọi hành động của Maker có thể làm đổi gì đó, mọi lỗi/từ chối/duyệt/kết luận;
    các lần đọc thành công chỉ đếm. Rỗng nếu Maker chưa gọi công cụ nào."""
    es = _load()
    maker_tools = [e for e in es if e.get("type") == "tool" and e.get("actor") == "maker"]
    if not maker_tools:
        return ""
    reads = sum(1 for e in maker_tools if e.get("tool") not in CHANGING and e.get("status") == "ok")
    body = [e for e in es if _keep(e, "changes", "", "") and not (e.get("type") == "tool" and e.get("actor") != "maker")]
    head = []
    if len(body) > max_lines:
        head = [f"(showing the last {max_lines} of {len(body)} entries)"]
        body = body[-max_lines:]
    return ("Actions recorded by the system for this request (the Maker's tool calls that can change something or that failed, "
            "plus approvals and earlier verdicts; successful read-only calls are only counted: " + str(reads) +
            "; use read_actions for everything):\n" + "\n".join(head + [_fmt(e, env_int("DIGEST_ENTRY_CHARS", 1500)) for e in body]))


def recent_actions(n_turns=2, exclude="", entry_chars=120, total_chars=1500, max_per_turn=12):
    """Cho Maker: việc đã làm ở `n_turns` lượt gần nhất (trừ lượt `exclude`), lấy từ nhật ký do chương trình ghi.
    Mỗi lượt gồm yêu cầu (cắt ngắn) và các lời gọi công cụ của Maker có thể làm đổi gì đó hoặc bị lỗi, mỗi lời gọi một dòng
    (lần đọc thành công bị bỏ). Tổng không quá `total_chars`: lượt cũ bị bỏ trước. "" nếu n_turns <= 0 hoặc chưa có gì."""
    if n_turns <= 0:
        return ""
    order, by_turn = [], {}
    for e in _rows():
        t = e.get("turn")
        if not t or t == str(exclude):
            continue
        if t not in by_turn:
            order.append(t)
            by_turn[t] = {"request": "", "acts": []}
        if e.get("type") == "turn":
            by_turn[t]["request"] = str(e.get("request", ""))
        elif e.get("type") == "tool" and e.get("actor") == "maker" and (e.get("tool") in CHANGING or e.get("status") != "ok"):
            by_turn[t]["acts"].append(e)

    def one_line(s, n):
        s = " ".join(str(s).split())
        return s if len(s) <= n else s[:n] + "…"

    blocks = []
    for t in order[-n_turns:]:
        acts = by_turn[t]["acts"]
        if not acts:
            continue
        head = f"turn {t} (request: {one_line(by_turn[t]['request'], 80)})"
        extra = [f"(+{len(acts) - max_per_turn} earlier actions not shown)"] if len(acts) > max_per_turn else []
        body = [f"  {e.get('tool')} [{e.get('status')}] {one_line(e.get('action', ''), entry_chars)}" for e in acts[-max_per_turn:]]
        blocks.append("\n".join([head] + extra + body))
    out, used = [], 0
    for b in reversed(blocks):  # từ mới đến cũ, hết chỗ thì bỏ lượt cũ
        if out and used + len(b) > total_chars:
            break
        if not out and len(b) > total_chars:
            b = b[:total_chars] + "…(cut)"
        out.insert(0, b)
        used += len(b)
    return "\n".join(out)
