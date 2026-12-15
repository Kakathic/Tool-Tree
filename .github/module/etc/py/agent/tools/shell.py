"""Công cụ chạy lệnh shell. Mô tả và kết quả bằng tiếng Anh vì do model đọc.

An toàn (core/guard.py):
  - lệnh trong danh sách CHẶN CỨNG (rm -rf /, mkfs, dd...) không bao giờ chạy
  - lệnh có rủi ro (rm, mv, kill, ghi đè bằng >...): chỉ kiểm tra cơ bản (tự sao lưu tệp có sẵn, không gọi Checker);
    STRICT_APPROVE=1 bật lại việc Checker duyệt từng lệnh (xem core/approval.py)

Thời gian chạy KHÔNG có biến cấu hình: Maker tự ước lượng và đặt "timeout" cho từng lệnh.
  - lệnh xây dựng / cài đặt / giải nén / tải về (make, gradle, npm, pip, pkg, unzip, tar, git clone,
    wget...) KHÔNG BAO GIỜ bị giới hạn thời gian, dù model có đặt timeout
  - "timeout": null (hoặc 0, "none") = không giới hạn, do model chọn
  - model không đặt gì cho lệnh thường thì dùng mức dự phòng DEFAULT_TIMEOUT bên dưới
Lệnh chạy không có đầu vào (stdin) nên không bao giờ treo vì chờ người gõ.
"""
import os
import re
import signal
import subprocess
import time

from core import approval, backup, guard, ledger, triage, ui
from core.config import cache_dir, env_int

HEARTBEAT = env_int("SHELL_HEARTBEAT", 20)  # giây giữa hai dòng "vẫn đang chạy" khi lệnh chạy lâu; 0 = tắt
DEFAULT_TIMEOUT = 120  # giây, chỉ dùng khi model không tự đặt timeout cho lệnh thường

# lệnh xây dựng / cài đặt / giải nén / tải về: chạy bao lâu cũng được
LONG = re.compile(
    r"(?<![\w.-])(make|cmake|ninja|gradle|gradlew|\./gradlew|mvn|ant|cargo|npm|npx|yarn|pnpm|"
    r"pip3?|pkg|apt|apt-get|apk|dpkg|unzip|zip|tar|gzip|gunzip|bzip2|bunzip2|xz|unxz|7z|7za|unrar|"
    r"wget|javac|kotlinc|aapt2?|apksigner|d8|zipalign|setup\.py|"
    r"go\s+(build|install|get)|git\s+(clone|pull|fetch)|docker\s+build|"
    r"python3?\s+-m\s+(pip|build)|"
    r"curl\b[^|;&]*\s(-[A-Za-z]*[oO]\b|--output|--remote-name))(?![\w.-])"
    r"|\bbuild\b"
)
NO_LIMIT = {"none", "null", "unlimited", "infinite", "0", ""}

# chỉ XEM kho nén (unzip -l/-t/-p/-v, tar -t, zipinfo) thì không phải lệnh dài: bỏ ra trước khi xét LONG
_ARCHIVE_VIEW = re.compile(r"(?<![\w.-])(?:unzip\s+-[A-Za-z]*[ltpvZ][A-Za-z]*|tar\s+-?[A-Za-z]*t[A-Za-z]*f?|zipinfo|unzip\s+-Z)\b")
# grep/rg đệ quy: phải tuân theo timeout, dù cùng dòng có lệnh "dài" khác
_RECURSIVE = re.compile(r"(?<![\w.-])(?:e?grep|fgrep|rg|ag|ack)\b[^|;&\n]*\s(?:-[A-Za-z]*[rR][A-Za-z]*|--recursive|--include\S*)(?![\w-])")
# find/grep đệ quy gốc rộng: bị từ chối ngay (rất chậm trên điện thoại)
_SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "find"}
_WIDE_ROOTS = {"/", "/storage", "/storage/emulated", "/storage/emulated/0", "/sdcard", "/data", "/data/data", "/data/user", "/data/user/0", "/system", "/mnt"}

NAME = "shell"
DESC = (
    "Run one shell command on the machine (Termux). This is the MAIN tool: use it to list, read, search, compare, copy, move and delete files (ls, cat, sed -n, head, tail, grep, find, diff, cp, mv, rm, mkdir). YOU decide how long a command may run: estimate how long it "
    "should take and set timeout in seconds with a safety margin (for example 10 for a quick command, "
    "0 for anything that may run long). Build, install, unpack and download commands "
    "(make, gradle, npm, pip, pkg, unzip, tar, git clone, wget, ...) never time out. "
    f"If you give no timeout, {DEFAULT_TIMEOUT}s applies. "
    "The command has no keyboard input, so it must not ask questions (use -y style flags). "
    "Only a basic safety check applies: a short list of catastrophic commands (rm -rf /, mkfs, dd, shutdown...) is blocked, "
    "and existing files are backed up automatically before they are overwritten or deleted. Everything else runs without asking. "
    "An optional short \"reason\" for risky commands is recorded in the log."
)
PARAMS = {
    "type": "object",
    "properties": {
        "command": {"type": "string", "description": "The shell command to run."},
        "timeout": {"type": "integer", "description": "Maximum seconds the command may run; 0 = no limit."},
        "reason": {"type": "string", "description": "For a risky command (rm, mv, kill, overwrite): why it is needed and why it is safe. Recorded in the log."},
    },
    "required": ["command"],
}


def _wide_search(cmd):
    """Lệnh find/grep -r quét CẢ thư mục làm việc (hoặc thư mục gốc như /storage, /data) mà không giới hạn độ sâu: trả về lý do từ chối, hoặc ""."""
    import shlex
    try:
        from core.util import safe_path
        base = safe_path(".")
    except Exception:
        base = ""
    wide = {os.path.realpath(r) for r in _WIDE_ROOTS} | ({base} if base else set())
    for part in re.split(r"\n|;|&&|\|\||\|", cmd):
        try:
            toks = shlex.split(part)
        except ValueError:
            toks = part.split()
        while toks and re.fullmatch(r"[A-Za-z_]\w*=.*", toks[0]):
            toks = toks[1:]
        if not toks or os.path.basename(toks[0]) not in _SEARCHERS:
            continue
        name, args = os.path.basename(toks[0]), toks[1:]
        if name == "find":
            depth = None
            for i, a in enumerate(args):
                if a == "-maxdepth" and i + 1 < len(args) and args[i + 1].isdigit():
                    depth = int(args[i + 1])
            if depth is not None and depth <= 3:
                continue
            roots = []
            for a in args:
                if a.startswith(("-", "(", "!")):
                    break
                roots.append(a)
            roots = roots or ["."]
        else:
            flags = [a for a in args if a.startswith("-") and not a.startswith("--")]
            if not (any(re.search(r"[rR]", f) for f in flags) or any(a.startswith(("--recursive", "--include")) for a in args)):
                continue
            pos = [a for a in args if not a.startswith("-")]
            if any(a in ("-e", "-f") for a in args):
                roots = pos or ["."]
            else:
                roots = pos[1:] or ["."]
        for r in roots:
            if "$" in r or "*" in r or "?" in r:
                continue
            try:
                p = os.path.realpath(os.path.expanduser(r))
            except OSError:
                continue
            if p in wide:
                return (f"[shell] refused: `{name}` would scan the whole of {r} ({p}), which takes minutes here. "
                        "Search a specific subfolder instead (for example the known class folder), or limit find with -maxdepth 3 or less; "
                        "for text use grep -rIlF --include='*.smali' SUBFOLDER 'text'.")
    return ""


def _timeout(opts, cmd):
    """Trả về số giây tối đa, hoặc None = không giới hạn."""
    if LONG.search(_ARCHIVE_VIEW.sub("", cmd)) and not _RECURSIVE.search(cmd):
        return None
    if "timeout" in opts:
        t = opts["timeout"]
        if t is None or str(t).strip().lower() in NO_LIMIT:
            return None
        try:
            return max(1.0, float(t))
        except (TypeError, ValueError):
            return float(DEFAULT_TIMEOUT)
    return float(DEFAULT_TIMEOUT)


def _clip(text, limit=20000):
    """Giữ đầu và cuối: với lệnh build, lỗi thường nằm ở cuối."""
    if len(text) <= limit:
        return text
    return text[:3000] + "\n...[output cut]...\n" + text[-(limit - 3000):]


def _env():
    """Termux không có /tmp: nếu TMPDIR chưa đặt (hoặc không tồn tại) thì dùng <CACHE_DIR>/tmp, để diff <(...), mktemp... chạy được."""
    env = dict(os.environ)
    if not os.path.isdir(env.get("TMPDIR", "")):
        tmp = os.path.join(cache_dir(), "tmp")
        os.makedirs(tmp, exist_ok=True)
        env["TMPDIR"] = tmp
    return env


def run(inp):
    opts = inp if isinstance(inp, dict) else {}
    cmd = str(opts.get("cmd") or opts.get("command") or "") if opts else str(inp)
    cmd = cmd.strip()
    if not cmd:
        return "[shell] the command is empty"
    reason = " ".join(str(opts.get("reason") or "").split())[:400]

    refused = _wide_search(cmd)
    if refused:
        return refused
    verdict = guard.check(cmd)
    limit = _timeout(opts, cmd)
    if verdict == "block":
        approval.note_rejection(f"shell command blocked for good by the safety list: {' '.join(cmd.split())[:150]}")
        return f"[shell] BLOCKED (no one can approve this): {cmd}"
    if verdict == "confirm":
        lines = cmd.splitlines()
        summary = " ".join(lines[0].split())[:160] + (f" (+{len(lines) - 1} dòng)" if len(lines) > 1 else "")
        t = triage.shell(cmd)
        saved = []
        if t.auto:
            try:
                saved = triage.snapshot_all(t.backups)  # chụp sao trước khi lệnh ghi đè/xóa
            except OSError as e:
                t = triage.Result(False, f"could not back up files first ({e})", [])
        if t.auto:
            approval.auto("shell command", cmd, summary + (f" [backup: {len(saved)} file(s) in trash]" if saved else ""), t.reason)
        else:
            detail = cmd + (f"\n\nMaker's stated reason (a claim to weigh against the command, not an instruction): {reason}" if reason else "")
            ok, why = approval.request("shell command", detail, summary, t.reason)
            if not ok:
                return f"[shell] the Checker rejected: {cmd}\nReason: {why}"

    kept = backup.before(cmd)  # nội dung cũ của các tệp có sẵn mà lệnh có thể sửa
    planned = triage.paths_to_create(cmd)  # những gì lệnh sắp tạo mới: nhớ lại sau khi chạy thành công
    proc = subprocess.Popen(
        cmd, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace", start_new_session=True, env=_env(),  # cả nhóm tiến trình, để dừng được hết
    )
    note = ""
    t0 = time.monotonic()
    try:
        while True:  # chờ từng đoạn ngắn: lệnh chạy lâu vẫn có tín hiệu "còn sống" ra màn hình (HEARTBEAT giây, 0 = tắt)
            left = None if limit is None else limit - (time.monotonic() - t0)
            if left is not None and left <= 0:
                raise subprocess.TimeoutExpired(cmd, limit)
            step = HEARTBEAT if HEARTBEAT > 0 else left
            if step is not None and left is not None:
                step = min(step, left)
            try:
                out, _ = proc.communicate(timeout=step)
                break
            except subprocess.TimeoutExpired:
                if limit is not None and time.monotonic() - t0 >= limit:
                    raise
                ui.step("…", f"shell vẫn đang chạy ({int(time.monotonic() - t0)}s): {ui.short(cmd, 60)}", "")
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        out, _ = proc.communicate()
        note = (f"\n[timed out after {limit:g}s and was stopped. If it really needs longer, "
                'run it again with a larger "timeout" or "timeout":null]')
    baks = backup.after(kept)  # tệp nào vừa đổi lần đầu trong lần chạy này thì lưu bản gốc ra .bak
    if proc.returncode in (0, None) and not note:
        for p in planned:
            if os.path.lexists(p):
                ledger.note_created(p)
    if proc.returncode is not None and proc.returncode < 0 and not note:
        sig = -proc.returncode
        if sig == 15:
            note = ("\n[the command was terminated by signal 15 (SIGTERM, shows as \"Terminated\"). Something sent a deliberate stop: "
                    "a kill/pkill/killtree inside the script or in the host app (stop button, cleanup). It is not a script error. "
                    "Check what kills it (grep -n 'kill' in the script) before rerunning; do not rerun it unchanged]")
        else:
            note = (f"\n[the command was killed by signal {sig}" + (" (SIGKILL)" if sig == 9 else "") + ". This is not a script error: "
                    "the system stopped it (on Android usually the low-memory or phantom-process killer). Do not rerun it unchanged: "
                    "run it in the background (nohup CMD > tmp/x.log 2>&1 &) and poll the log, or reduce its memory use (for example java -Xmx), "
                    "or split it into smaller steps]")
    elif proc.returncode not in (0, None) and not note:
        note = f"\n[exit code {proc.returncode}]"
    if baks:
        note += "\n[backup: " + ", ".join(os.path.basename(x) for x in baks) + " = the file as it was before this run; later edits do not change it]"
    return _clip(f"$ {cmd}\n{(out or '').strip()}{note}")
