"""run_check: lệnh KIỂM TRA chỉ-đọc cho Checker (xem kết quả thật khi chạy, không chỉ đọc tệp).

An toàn nhờ thiết kế, không nhờ dò lệnh nguy hiểm:
  - KHÔNG dùng shell: lệnh được tách bằng shlex rồi chạy trực tiếp (không mở rộng $(...), `...`, >, ;, &&).
  - Chỉ cho phép tên lệnh trong danh sách trắng; mỗi lệnh có thêm điều kiện riêng (find không -delete/-exec,
    git chỉ status/diff/log/show..., python chỉ -m py_compile|unittest|pytest, node --check, sh/bash -n).
  - Chỉ cho ghép bằng dấu | (đường ống). Có thời gian chờ và giới hạn cỡ đầu ra.
  - CHECK_ALLOW=lệnh1,lệnh2 thêm lệnh vào danh sách trắng (tự chịu rủi ro). CHECK_TIMEOUT: giây mặc định (60).
Văn bản gửi cho model bằng tiếng Anh.
"""
import glob
import os
import shlex
import subprocess
import time

from . import log, ui
from .config import env, env_int

SIMPLE = {
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "stat", "file", "diff", "cmp", "cut", "tr", "nl",
    "du", "df", "pwd", "echo", "which", "tree", "sha256sum", "md5sum", "basename", "dirname", "realpath",
    "readlink", "jq", "true",
}
FIND_BAD = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
GIT_OK = {"status", "diff", "log", "show", "ls-files", "rev-parse", "branch"}
PY_MODULES = {"py_compile", "unittest", "pytest"}
MAX_OUT = 6000


def _extra():
    return {x.strip() for x in env("CHECK_ALLOW").split(",") if x.strip()}


def allowed_text():
    """Mô tả ngắn các lệnh được phép (đưa vào mô tả công cụ)."""
    names = ", ".join(sorted(SIMPLE | _extra()))
    return (f"{names}; find (no -delete/-exec); git status|diff|log|show|ls-files|rev-parse; "
            "python/python3 -m py_compile|unittest|pytest; node --check FILE; sh/bash -n FILE. "
            "Pipes (|) are allowed; redirects, ;, && and command substitution are not.")


def _tokens(cmd):
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    return list(lex)


def _segments(cmd):
    """Chia lệnh thành các đoạn (danh sách đối số) nối bằng |. Ném ValueError nếu có toán tử không cho phép."""
    toks = _tokens(cmd)
    segs, cur = [], []
    for t in toks:
        if t == "|":
            if not cur:
                raise ValueError("empty command before |")
            segs.append(cur)
            cur = []
        elif t and all(ch in "();<>|&" for ch in t):
            raise ValueError(f"the operator '{t}' is not allowed (only | pipes are); redirects and command chaining are blocked")
        else:
            cur.append(t)
    if not cur:
        raise ValueError("the command is empty" if not segs else "empty command after |")
    segs.append(cur)
    return segs


def _check_segment(argv):
    """Trả về None nếu đoạn lệnh được phép, không thì câu giải thích vì sao bị từ chối."""
    name = os.path.basename(argv[0])
    args = argv[1:]
    if name in SIMPLE or name in _extra():
        return None
    if name == "find":
        bad = [a for a in args if a in FIND_BAD]
        return f"find with {bad[0]} is not allowed" if bad else None
    if name == "git":
        if not args or args[0] not in GIT_OK:
            return "git is limited to: " + ", ".join(sorted(GIT_OK))
        if any(a.startswith("--output") for a in args):
            return "git --output writes a file"
        if args[0] == "branch" and any(not a.startswith("-") or a in ("-d", "-D", "-m", "-M", "-c", "-C") for a in args[1:]):
            return "git branch is allowed only to list branches"
        return None
    if name in ("python", "python3"):
        rest = [a for a in args if a not in ("-I", "-B", "-E", "-s", "-u")]
        if len(rest) >= 2 and rest[0] == "-m" and rest[1] in PY_MODULES:
            return None
        return "python is limited to: -m py_compile | -m unittest | -m pytest"
    if name == "node":
        return None if len(args) == 2 and args[0] in ("--check", "-c") else "node is limited to: --check FILE"
    if name in ("sh", "bash"):
        return None if len(args) == 2 and args[0] == "-n" else "sh/bash is limited to: -n FILE (syntax check)"
    return f"'{name}' is not allowed in run_check. Allowed: " + allowed_text()


def _expand(argv):
    """Mở rộng ký tự đại diện (*, ?, [) vì không có shell; không khớp tệp nào thì giữ nguyên."""
    out = [argv[0]]
    for a in argv[1:]:
        if not a.startswith("-") and any(c in a for c in "*?["):
            hits = sorted(glob.glob(a))
            out.extend(hits or [a])
        else:
            out.append(a)
    return out


def _kill(procs):
    for p in procs:
        try:
            p.kill()
        except OSError:
            pass


def run(args):
    """Công cụ run_check(command, timeout?). Trả về chuỗi (lỗi cũng là chuỗi để model tự xử lý)."""
    cmd = str(args.get("command", "")).strip()
    if not cmd:
        return "Error: the command is empty."
    try:
        segs = _segments(cmd)
    except ValueError as e:
        return f"Error: {e}"
    for seg in segs:
        why = _check_segment(seg)
        if why:
            return f"Error: {why}"
    try:
        limit = float(args.get("timeout") or env_int("CHECK_TIMEOUT", 60))
    except (TypeError, ValueError):
        limit = float(env_int("CHECK_TIMEOUT", 60))
    limit = min(max(limit, 1.0), 300.0)

    log.say(f"run_check: {' '.join(cmd.split())[:200]}", "checker")
    ui.step("▸", f"Chạy kiểm tra: {ui.short(cmd, 100)}", "checker")
    cwd = env("FILES_DIR") or os.getcwd()
    procs, prev = [], None
    try:
        for i, seg in enumerate(segs):
            last = i == len(segs) - 1
            p = subprocess.Popen(
                _expand(seg), cwd=cwd, stdin=prev.stdout if prev else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT if last else subprocess.DEVNULL,
                text=True, errors="replace",
            )
            if prev:
                prev.stdout.close()  # để đoạn trước nhận SIGPIPE khi đoạn sau đóng
            procs.append(p)
            prev = p
    except OSError as e:
        _kill(procs)
        return f"Error: could not start the command: {e}"

    started = time.monotonic()
    note = ""
    try:
        out, _ = procs[-1].communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        _kill(procs)
        out, _ = procs[-1].communicate()
        note = f"\n[timed out after {limit:g}s and was stopped]"
    for p in procs[:-1]:
        try:
            p.wait(timeout=max(1.0, limit - (time.monotonic() - started)))
        except subprocess.TimeoutExpired:
            _kill([p])
    code = procs[-1].returncode
    if code not in (0, None) and not note:
        note = f"\n[exit code {code}]"
    if len(out) > MAX_OUT:
        out = out[:MAX_OUT] + f"\n[output trimmed: {len(out) - MAX_OUT} more characters]"
    return f"$ {cmd}\n{out}{note}".rstrip()
