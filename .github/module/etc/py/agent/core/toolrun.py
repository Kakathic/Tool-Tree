"""Chạy lời gọi công cụ kiểu native function calling - dùng chung cho Maker và Checker.

Công cụ khai báo bằng JSON schema (specs). model trả về danh sách lời gọi {"id","name","args"}; mỗi lời gọi
có đúng một kết quả quay lại theo id. Lời gọi chỉ đọc (READ_ONLY) đứng liền nhau thì chạy song song,
còn lại chạy lần lượt theo thứ tự model đưa ra. Kết quả luôn là chuỗi (lỗi cũng là chuỗi để model tự xử lý).
Văn bản gửi cho model bằng tiếng Anh.

Log: mỗi lời gọi chỉ ghi hai dòng ngắn (describe: làm gì, summarize: kết quả ra sao), không chép lại nội dung tệp/lệnh dài.
Công cụ nói chuyện với thành viên khác (ask_keeper, ask_keeper) không ghi ở đây vì core/bus.py đã ghi tin nhắn.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from . import journal, log, ui
from .config import env_int
from .util import WithImages

# Công cụ im lặng khi thành công (hiện không có); lỗi luôn được ghi. Kết quả đã
# được thể hiện ở log của bước nghiệp vụ/model.
QUIET_SUCCESS = set()


GENERIC = {
    "type": "object",
    "properties": {"input": {"type": "string", "description": "The tool input."}},
    "required": ["input"],
}


def _short(v, n=200):
    """Gộp khoảng trắng. KHÔNG cắt chữ (log và nhật ký phải đủ); LOG_CUT=N (>0) bật lại việc cắt ở N ký tự để log gọn hơn."""
    t = " ".join(str(v).split())
    cut = env_int("LOG_CUT", 0)
    return t if cut <= 0 or len(t) <= cut else t[:cut - 1] + "…"


def _shell_output(name, res, a):
    """Đầu ra của lệnh shell để ghi vào log: LOG_SHELL_LINES dòng CUỐI (mặc định 40; 0 = tắt), mỗi dòng tối đa 300 ký tự.
    Dòng cuối thường là kết quả/lỗi quan trọng nhất; phần bị bớt có ghi rõ số dòng."""
    n = env_int("LOG_SHELL_LINES", 40)
    if name != "shell" or n <= 0:
        return ""
    cmd = str(a.get("command") or a.get("cmd") or "").strip()
    body = res[len(f"$ {cmd}\n"):] if res.startswith(f"$ {cmd}\n") else res
    lines = [x.rstrip() for x in body.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return "\n(no output)"
    cut = len(lines) - n
    lines = [x if len(x) <= 300 else x[:299] + "…" for x in lines[-n:]]
    return "\n" + (f"[… {cut} earlier lines not shown (LOG_SHELL_LINES={n})]\n" if cut > 0 else "") + "\n".join(lines)


def describe(name, a):
    """Câu tóm tắt có sẵn cho một lời gọi: lệnh, đường dẫn, mẫu tìm..."""
    if name == "shell":
        cmd = str(a.get("command") or a.get("cmd") or "").strip()  # đủ lệnh, giữ nguyên các dòng
        try:  # giới hạn THỰC TẾ shell sẽ áp dụng (có thể khác số Maker xin, ví dụ lệnh build/giải nén không giới hạn)
            from tools import shell as _sh
            eff, asked = _sh._timeout(a, cmd), a.get("timeout")
        except Exception:
            return cmd
        if eff is None:
            return cmd + "  [no time limit" + (f"; asked {asked}s but this is a build/unpack/download command" if asked not in (None, "", 0, "0") else "") + "]"
        return cmd + f"  [timeout {eff:g}s]"
    if name == "view_image":
        return _short(", ".join([str(a["path"])] if a.get("path") else [] + [str(x) for x in (a.get("paths") or [])]) or "?", 200)
    if name == "web_fetch":
        u = str(a.get("url", ""))
        return _short(u.split("?")[0].split("#")[0], 160) + (f" start={a.get('start')}" if a.get("start") else "")
    if name == "project_docs":
        return f"{a.get('folder', '')}" + (f" skill={a['skill']}" if a.get("skill") else "")
    return _short(json.dumps(a, ensure_ascii=False, default=str), 200)


def summarize(name, res, a):
    """Câu tóm tắt có sẵn cho kết quả của một lời gọi."""
    lines = res.splitlines() or [""]
    first = lines[0]
    if res.startswith(("Error", "[tool error]")) or "rejected" in first or "BLOCKED" in first:
        return _short(res, 300)
    if name == "shell":
        cmd = str(a.get("command") or a.get("cmd") or "").strip()
        body = res[len(f"$ {cmd}\n"):] if res.startswith(f"$ {cmd}\n") else res
        code = re.search(r"\[exit code (\d+)\]", body)
        status = f"exit {code.group(1)}" if code else "hết giờ" if "[timed out" in body else "ok"
        out = [x for x in body.splitlines() if x.strip() and not x.startswith(("[exit code", "[timed out"))]
        return f"{status}, {len(out)} dòng" + (f": {_short(out[-1], 120)}" if out else "")
    return _short(first, 200)


def _status(name, res):
    """Trạng thái một lời gọi cho nhật ký hành động: ok | error | rejected | blocked | fail (lệnh thoát khác 0) | timeout."""
    first = (res.splitlines() or [""])[0]
    if res.startswith(("Error", "[tool error]")):
        return "error"
    if "BLOCKED" in first:
        return "blocked"
    if "rejected" in first:
        return "rejected"
    if name == "shell":
        if "[timed out" in res:
            return "timeout"
        if "[exit code" in res:
            return "fail"
    return "ok"


def _journal(who, name, args, status, secs, res):
    """Ghi một lời gọi vào nhật ký hành động (lỗi ghi nhật ký không được làm hỏng việc chính)."""
    try:
        a = args if isinstance(args, dict) else {}
        result = _short(res, 300) if status != "ok" else summarize(name, res, a)
        journal.tool(who, name, describe(name, a), status, secs, result)
    except Exception as e:
        log.warn(f"không ghi được nhật ký hành động: {e}", who)


def specs(tools, extra=()):
    """Danh sách khai báo gửi cho model: công cụ trong tools/ + các công cụ thêm (mỗi cái có "run")."""
    out = [{"name": n, "description": m.DESC, "parameters": getattr(m, "PARAMS", GENERIC)} for n, m in tools.items()]
    out += [{k: v for k, v in e.items() if k != "run"} for e in extra]
    return out


def _is_read_only(tools, c):
    return not c.get("invalid") and getattr(tools.get(c["name"]), "READ_ONLY", False)


def _call(who, tools, extra, schemas, c, cache=None):
    name, args = c["name"], c["args"]
    bad = None
    if name not in schemas:
        bad = f"Error: there is no tool named '{name}'. Available: {', '.join(schemas) or '(none)'}"
    elif c.get("invalid"):
        bad = ("Error: the arguments of this call were not valid JSON (the reply may have been cut off). "
               "Send the call again with complete, valid arguments.")
    else:
        missing = [k for k in schemas[name].get("required", []) if k not in args]
        if missing:
            bad = f"Error: tool '{name}' is missing required argument(s): {', '.join(missing)}."
    if bad:
        log.fail(f"{name}: {_short(bad, 200)}", who)
        _journal(who, name, args, "error", 0.0, bad)
        return bad
    if cache is not None:
        cache["n"] = cache.get("n", 0) + 1
    quiet = name in extra or name in QUIET_SUCCESS
    if name not in extra or name == "read_actions":
        ui.tool_step(who, name, args)  # màn hình: một dòng cho mỗi việc (ask_keeper và run_check có dòng riêng ở bus/checkrun)
    started = time.monotonic()
    if not quiet:
        log.say(f"{name}  {describe(name, args)}", who, icon="▸")
    try:
        if name in extra:
            res = extra[name](args)
        elif hasattr(tools[name], "PARAMS"):
            res = tools[name].run(args)
        else:
            res = tools[name].run(args.get("input", args))
        images = getattr(res, "images", None)  # công cụ xem ảnh trả về chữ kèm ảnh
        res = str(res)
    except Exception as e:
        res, images = f"[tool error] {e}", None
    elapsed = time.monotonic() - started
    _journal(who, name, args, _status(name, res), elapsed, res)
    failed =res.startswith(("Error", "[tool error]")) or "rejected" in res.splitlines()[0] if res.splitlines() else True
    if failed:
        # Lỗi luôn phải xuất hiện, kể cả với công cụ vốn im lặng khi thành công.
        log.fail(f"{name}  lỗi sau {elapsed:.2f}s ({describe(name, args)}): {_short(res, 500)}", who)
        if name not in extra:
            ui.tool_fail(who, name, res)
    if not failed and (name not in extra or name == "read_actions"):
        ui.tool_result(summarize(name, res, args), elapsed)
    if not failed and not quiet:  # kết quả luôn có trong log (trước đây chỉ ghi khi không hiện ra màn hình)
        log.ok(f"{name}  {elapsed:.2f}s  {summarize(name, res, args)}" + _shell_output(name, res, args), who)
    if images and not failed:
        return WithImages(res, images)
    return res


def run_calls(who, tools, calls, extra=(), cache=None):
    """Chạy `calls`. Trả về danh sách kết quả cùng thứ tự.
    `cache`: dict riêng của MỘT cuộc hội thoại (để bỏ qua việc đọc lại tệp chưa đổi); None = tắt.
    `extra`: các công cụ thêm dạng {"name","description","parameters","run": hàm(args)->str}."""
    handlers = {e["name"]: e["run"] for e in extra}
    schemas = {s["name"]: s["parameters"] for s in specs(tools, extra)}
    results = [None] * len(calls)
    i = 0
    while i < len(calls):
        j = i
        if _is_read_only(tools, calls[i]):
            while j + 1 < len(calls) and _is_read_only(tools, calls[j + 1]):
                j += 1
        group = list(range(i, j + 1))
        if len(group) > 1:
            with ThreadPoolExecutor(max_workers=min(len(group), 16)) as ex:
                for k, r in zip(group, ex.map(lambda k: _call(who, tools, handlers, schemas, calls[k], cache), group)):
                    results[k] = r
        else:
            results[i] = _call(who, tools, handlers, schemas, calls[i], cache)
        i = j + 1
    return results
