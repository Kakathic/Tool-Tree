"""Tự đánh giá trước khi xin Checker duyệt: hành động rõ ràng an toàn và KHÔNG làm mất dữ liệu thì tự duyệt tại chỗ
(không gọi API); chỉ trường hợp không chắc hoặc nguy hiểm mới gửi cho Checker, kèm lý do vì sao cần xem.

Nguyên tắc: tự duyệt chỉ khi hành động (1) nằm trong thư mục được phép, (2) không đụng tệp nhạy cảm, (3) khôi phục được
(có bản sao lưu .bak, hoặc được chụp sao vào thùng rác trước khi chạy, hoặc chỉ tạo/ghi thêm), (4) nhỏ và đơn giản.
Gặp bất kỳ điều gì chưa hiểu hết (lệnh nhiều dòng, heredoc, $(...), ký tự đại diện, biến...) thì HỎI Checker, không đoán.
Mọi quyết định tự duyệt đều ghi vào nhật ký hành động (ghi rõ AUTO-APPROVED), nên Checker và bạn kiểm tra lại được.

Cấu hình: AUTO_APPROVE=0 tắt hẳn (mọi thứ qua Checker như trước); AUTO_MAX_LINES (150) số dòng đổi tối đa của một lần sửa
được tự duyệt; AUTO_SNAPSHOT_MB (5) cỡ tệp tối đa được chụp sao trước khi lệnh shell ghi đè/xóa.
Văn bản gửi cho model bằng tiếng Anh.
"""
import os
import re
import shlex
import shutil
import time
from collections import namedtuple

from . import guard, ledger
from .config import cache_dir, env, env_int
from .util import safe_path

Result = namedtuple("Result", "auto reason backups")

SENSITIVE_NAMES = {".bashrc", ".zshrc", ".profile", ".bash_profile", ".bash_login", "authorized_keys", "known_hosts",
                   "id_rsa", "id_ed25519", "id_ecdsa", "memory.db", "credentials", "credentials.json", "secrets.json"}
SENSITIVE_SUFFIX = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".db", ".sqlite", ".sqlite3", ".kdbx", ".gpg")
SENSITIVE_DIRS = {".ssh", ".gnupg", ".git", "trash"}
DISPOSABLE_SUFFIX = (".pyc", ".pyo", ".bak")
_SEP = {";", "&&", "||", "|", "&", "|&"}
_PUNCT = set("();<>|&")


def _ask(why=""):
    return Result(False, why, [])


def enabled():
    return env("AUTO_APPROVE", "1") != "0"


def _backups_on():
    return env("BACKUP", "1") != "0"


def _sensitive(path):
    parts = [x for x in path.replace("\\", "/").split("/") if x]
    name = parts[-1].lower() if parts else ""
    if any(d in SENSITIVE_DIRS for d in parts[:-1]) or name in SENSITIVE_DIRS:
        return True
    if name in SENSITIVE_NAMES or name.endswith(SENSITIVE_SUFFIX):
        return True
    return name.startswith(".env") and not name.endswith((".example", ".sample"))


def _created(path):
    """Tệp/thư mục do chính yêu cầu này tạo ra (đã ghi trong sổ thay đổi): sửa, xóa, ghi đè là việc của chính mình."""
    return any(path == m or path.startswith(m.rstrip(os.sep) + os.sep) for m in ledger.created_paths())


def _scratch(path):
    """Nằm trong tmp/ của thư mục làm việc (thư mục nháp của Maker, bỏ đi được): xóa/ghi đè không mất dữ liệu của người dùng."""
    root = os.path.join(safe_path("."), "tmp") + os.sep
    return path.startswith(root) and len(path) > len(root)


def _disposable_here(path):
    return _created(path) or _scratch(path)


def made_here(path):
    """Tệp/thư mục do chính yêu cầu này tạo ra (kể cả đích của copy): ghi đè hay sửa nó không làm mất dữ liệu cũ."""
    return _created(path)


def _size_ok(path):
    try:
        return os.path.isfile(path) and os.path.getsize(path) <= env_int("AUTO_SNAPSHOT_MB", 5) * 1024 * 1024
    except OSError:
        return False


def _binary(path):
    try:
        with open(path, "rb") as f:
            return b"\0" in f.read(4096)
    except OSError:
        return False


def _count_files(path, cap):
    if not os.path.isdir(path):
        return 1
    n = 0
    for _root, _dirs, files in os.walk(path):
        n += len(files) + 1
        if n > cap:
            break
    return n


def _change_ok(name, old, new):
    """Một lần sửa của tệp có sẵn (có bản sao lưu) có đủ nhỏ và hợp lý để tự duyệt không. Trả về lý do hỏi, hoặc ""."""
    plus, minus = ledger.diff_counts(old, new)
    if plus + minus > env_int("AUTO_MAX_LINES", 150):
        return f"large change in {name} (+{plus} -{minus} lines)"
    old_lines = len(old.splitlines())
    if old_lines >= 20 and minus > 0.6 * old_lines:
        return f"the change removes most of {name} ({minus} of {old_lines} lines)"
    if old.strip() and not new.strip():
        return f"the change empties {name}"
    return ""


# ---- edit_file / write_file ----------------------------------------------------------------------------------

def edit(changes):
    """changes: [(đường dẫn, nội dung cũ, nội dung mới, số lần sửa)]."""
    if not enabled():
        return _ask()
    for path, old, new, _n in changes:
        name = os.path.basename(path)
        if _sensitive(path):
            return _ask(f"{name} is a sensitive file")
        if _created(path):
            continue
        if not _backups_on():
            return _ask("backups are switched off (BACKUP=0), so the edit could not be undone")
        why = _change_ok(name, old, new)
        if why:
            return _ask(why)
    return Result(True, "small edit of a non-sensitive file; a .bak backup is kept (or the file was made in this request)", [])


def overwrite(path, old_text, new_text):
    """Ghi đè tệp có sẵn bằng write_file."""
    if not enabled():
        return _ask()
    name = os.path.basename(path)
    if _sensitive(path):
        return _ask(f"{name} is a sensitive file")
    if _created(path):
        return Result(True, "rewrites a file that was made in this request", [])
    if not _backups_on():
        return _ask("backups are switched off (BACKUP=0), so the overwrite could not be undone")
    if _binary(path):
        return _ask(f"{name} looks like a binary file")
    if os.path.getsize(path) > 1024 * 1024:
        return _ask(f"{name} is larger than 1 MB")
    why = _change_ok(name, old_text, new_text)
    if why:
        return _ask(why)
    return Result(True, "overwrite of a small non-sensitive text file; a .bak backup is kept", [])



def undo(path):
    """Khôi phục `path` từ .bak hoặc thùng rác. Bản đang có (nếu có) được chuyển vào thùng rác trước nên làm lại được."""
    if not enabled():
        return _ask()
    if _sensitive(path):
        return _ask(f"{os.path.basename(path)} is a sensitive file")
    return Result(True, "restores a backup; the version being replaced (if any) goes to the trash first, so it can be undone", [])


# ---- shell -----------------------------------------------------------------------------------------------------

def _resolve(tok, cd_seen):
    """Đường dẫn trong lệnh -> đường dẫn tuyệt đối trong thư mục cho phép. Trả về (đường dẫn, lý do hỏi)."""
    if cd_seen:
        return None, "a relative path after cd cannot be resolved"
    if any(c in tok for c in "*?[$~{"):
        return None, f"'{tok}' uses wildcards or variables"
    try:
        return safe_path(tok), ""
    except Exception:
        return None, f"'{tok}' is outside the allowed folder"


def _redirect(op, tgt, cd_seen, backups):
    """Một redirect ghi ra tệp. Trả về lý do hỏi, hoặc "" nếu an toàn."""
    if not tgt:
        return "a redirect without a target"
    if tgt in guard.SAFE_SINKS:
        return ""
    p, why = _resolve(tgt, cd_seen)
    if why:
        return why
    if _sensitive(p):
        return f"it writes to the sensitive file {os.path.basename(p)}"
    if os.path.isdir(p):
        return f"{os.path.basename(p)} is a folder"
    if op.endswith(">>") or not os.path.exists(p) or _created(p):
        return ""  # ghi thêm, tệp mới, hoặc tệp chính yêu cầu này tạo: không mất gì
    if not _backups_on():
        return "it overwrites an existing file and backups are switched off (BACKUP=0)"
    if not _size_ok(p):
        return f"it overwrites {os.path.basename(p)}, which is too large or not a regular file to back up"
    backups.append(p)
    return ""


def _split_flags(args, allowed):
    flags, paths, end = "", [], False
    for a in args:
        if not end and a == "--":
            end = True
        elif not end and a.startswith("-") and len(a) > 1:
            if not re.fullmatch(r"-[a-zA-Z]+", a) or any(c not in allowed for c in a[1:]):
                return None, None
            flags += a[1:]
        else:
            paths.append(a)
    return flags, paths


def _rm(args, cd_seen, backups):
    flags, paths = _split_flags(args, "frRvi")
    if flags is None:
        return "an unusual rm option"
    for a in paths:
        p, why = _resolve(a, cd_seen)
        if why:
            return why
        if _sensitive(p):
            return f"it deletes the sensitive path {os.path.basename(p)}"
        if not os.path.lexists(p) or _disposable_here(p):
            continue
        name = os.path.basename(p)
        if name == "__pycache__" or name.endswith(DISPOSABLE_SUFFIX):
            continue
        if os.path.isdir(p) and not os.path.islink(p):
            return f"it deletes the folder {name}"
        if _backups_on() and _size_ok(p):
            backups.append(p)
            continue
        return f"it deletes {name}, which cannot be backed up first"
    return ""


def _mv(args, cd_seen, backups):
    flags, paths = _split_flags(args, "fnvi")
    if flags is None or len(paths) != 2:
        return "mv with unusual options or several sources"
    resolved = []
    for a in paths:
        p, why = _resolve(a, cd_seen)
        if why:
            return why
        if _sensitive(p):
            return f"a sensitive path is involved ({os.path.basename(p)})"
        resolved.append(p)
    src, dst = resolved
    if not os.path.lexists(src):
        return ""
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    if os.path.lexists(dst) and not _created(dst):
        if os.path.isfile(dst) and _backups_on() and _size_ok(dst):
            backups.append(dst)
            return ""
        return f"it would replace the existing {os.path.basename(dst)}"
    return ""


_FIND_DEL = re.compile(r"(?:^|\s)-delete\b|\s-(?:exec|execdir|ok|okdir)\s+(?:\S*/)?(?:rm|mv)(?![\w.-])")


def _find(args, cd_seen):
    """find có -delete hoặc -exec rm/mv: chỉ tự duyệt khi mọi thư mục bắt đầu tìm là của chính lượt này hoặc nằm trong tmp/."""
    if not _FIND_DEL.search(" " + " ".join(args)):
        return ""
    starts = []
    for a in args:
        if a.startswith(("-", "(", "!")):
            break
        starts.append(a)
    if not starts:
        starts = ["."]
    for a in starts:
        p, why = _resolve(a, cd_seen)
        if why:
            return why
        if _sensitive(p):
            return f"it deletes inside the sensitive path {os.path.basename(p)}"
        if not os.path.lexists(p) or _disposable_here(p):
            continue
        return f"find would delete or move files inside {os.path.basename(p) or a}, which is not scratch space made in this request"
    return ""


def _strip_assignments(argv):
    while argv and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", argv[0]):
        argv = argv[1:]
    return argv


_SCRATCH_REDIRECT = re.compile(r"(?:&>>?|\d*>>?\|?)\s*(?!&)([^\s;|&<>()]+)")
_SCRATCH_BAD = re.compile(r"\b(?:tee|cp|install|dd|truncate|ln|chmod|chown|rsync|curl|wget|eval)\b|\bsed\s+-\w*i|\b(?:cd|pushd|popd)\b")


def _scratch_only(cmd):
    """Lệnh phức tạp (nhiều dòng, $(...), ${...}) mà MỌI chỗ ghi tệp đều là redirect vào tmp/ (thư mục nháp của Maker) và không có
    rm/mv/kill, tee/cp/sed -i, cd...: tự duyệt, vì đây chỉ là lệnh kiểm tra/chuẩn bị. Có gì chưa chắc thì trả None (hỏi Checker)."""
    if re.search(r"<<(?!<)|>\(|`|>&(?![\d-])", cmd) or _SCRATCH_BAD.search(cmd):
        return None
    if any(re.search(p, cmd) for p in guard.CONFIRM):
        return None
    scratch = os.path.join(safe_path("."), "tmp") + os.sep
    targets = [t for t in _SCRATCH_REDIRECT.findall(cmd) if t not in guard.SAFE_SINKS]
    if not targets:
        return None
    backups = []
    for t in targets:
        if not re.fullmatch(r"[A-Za-z0-9_./-]+", t) or ".." in t.split("/"):
            return None
        p, why = _resolve(t, False)
        if why or not p.startswith(scratch) or _redirect(">", t, False, backups):
            return None
    return Result(True, "a multi-line check command that only reads and writes scratch files under tmp/", backups)


def _parse(cmd):
    """Tách lệnh một dòng thành các đoạn [(argv, [(toán tử >, đích)])]. Trả về (segs, lý do lỗi)."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return None, "the command could not be parsed"

    segs, argv, reds, i = [], [], [], 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t in _SEP:
            segs.append((argv, reds))
            argv, reds = [], []
        elif t in (">", ">>", ">|", "&>", "&>>"):
            if argv and re.fullmatch(r"\d+", argv[-1]) and t in (">", ">>", ">|"):
                argv.pop()  # "2>file": số 2 là mô tả luồng, không phải đối số
            reds.append((t, nxt))
            i += 1
        elif t in (">&", "<&"):
            if argv and re.fullmatch(r"\d+", argv[-1]):
                argv.pop()
            if not (re.fullmatch(r"\d+|-", nxt)):
                reds.append((">", nxt))  # >&tệp
            i += 1
        elif t == "<":
            i += 1  # đọc từ tệp: không ghi gì
        elif t and all(c in _PUNCT for c in t):
            return None, f"the operator '{t}' is not understood by the local check"
        else:
            argv.append(t)
        i += 1
    segs.append((argv, reds))
    return segs, ""


def shell(cmd):
    """cmd: lệnh mà guard.check đã xếp vào 'confirm'. Trả về Result; backups = tệp cần chụp sao TRƯỚC khi chạy lệnh."""
    if not enabled():
        return _ask()
    if any(x in cmd for x in ("\n", "<<", "`", "$(", "<(", ">(", "${")):
        return _scratch_only(cmd) or _ask("a complex command (several lines, heredoc or substitution)")
    segs, err = _parse(cmd)
    if err:
        return _ask(err)

    cd_seen, backups = False, []
    for argv, reds in segs:
        argv = _strip_assignments(argv)
        name = os.path.basename(argv[0]) if argv else ""
        if name in ("cd", "pushd", "popd"):
            cd_seen = True
            continue
        for op, tgt in reds:
            why = _redirect(op, tgt, cd_seen, backups)
            if why:
                return _ask(why)
        if name == "rm":
            why = _rm(argv[1:], cd_seen, backups)
        elif name == "mv":
            why = _mv(argv[1:], cd_seen, backups)
        elif name == "find":
            why = _find(argv[1:], cd_seen)
        else:
            text = " ".join(argv)
            why = f"'{name}' needs review" if any(re.search(p, text) for p in guard.CONFIRM) else ""
        if why:
            return _ask(why)
    return Result(True, "only writes new files or appends, or its overwrites and deletions are backed up first", backups)


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")


def _topmost_missing(p):
    """mkdir -p a/b/c khi chưa có a: thư mục cao nhất sẽ được tạo là a."""
    while True:
        parent = os.path.dirname(p)
        if not parent or parent == p or os.path.lexists(parent):
            return p
        p = parent


def paths_to_create(cmd):
    """Các đường dẫn CHƯA tồn tại mà lệnh có vẻ sắp tạo (mkdir, touch, redirect > >>, cp/mv tới đích mới, unzip -d).
    Chỉ để biết 'do chính lượt này tạo'; có gì không chắc thì bỏ qua. Không bao giờ ném lỗi."""
    found = []
    try:
        skip, lines = None, []
        for ln in cmd.split("\n"):
            if skip is not None:
                if ln.strip() == skip:
                    skip = None
                continue
            m = _HEREDOC.search(ln)
            if m:
                skip = m.group(2)
                ln = _HEREDOC.sub("", ln)
            lines.append(ln)
        for ln in lines:
            if "$(" in ln or "`" in ln:
                continue
            segs, err = _parse(ln)
            if err:
                continue
            cd_seen = False
            for argv, reds in segs:
                argv = _strip_assignments(argv)
                name = os.path.basename(argv[0]) if argv else ""
                if name in ("cd", "pushd", "popd"):
                    cd_seen = True
                    continue
                if cd_seen:
                    continue
                args = argv[1:]
                cands = [(t, False) for _op, t in reds if t and t not in guard.SAFE_SINKS]
                if name in ("mkdir", "touch"):
                    cands += [(a, name == "mkdir") for a in args if not a.startswith("-")]
                elif name in ("cp", "mv"):
                    paths = [a for a in args if not a.startswith("-")]
                    if len(paths) >= 2:
                        dp, why = _resolve(paths[-1], False)
                        if not why and os.path.isdir(dp):
                            cands += [(os.path.join(paths[-1], os.path.basename(x.rstrip("/"))), False) for x in paths[:-1]]
                        else:
                            cands.append((paths[-1], False))
                elif name == "unzip" and "-d" in args and args.index("-d") + 1 < len(args):
                    cands.append((args[args.index("-d") + 1], True))
                for tok, top in cands:
                    p, why = _resolve(tok, False)
                    if why or _sensitive(p) or os.path.lexists(p):
                        continue
                    found.append(_topmost_missing(p) if top else p)
    except Exception:
        return []
    return list(dict.fromkeys(found))


def snapshot_all(paths):
    """Chụp sao các tệp vào thùng rác (<CACHE_DIR>/trash/<thời điểm>/) trước khi lệnh shell ghi đè/xóa chúng.
    Trả về danh sách nơi lưu. Lỗi OSError nếu không chụp được (khi đó phải hỏi Checker)."""
    if not paths:
        return []
    base = os.path.realpath(env("FILES_DIR") or os.getcwd())
    dest_dir = os.path.join(cache_dir(), "trash", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(dest_dir, exist_ok=True)
    out = []
    for p in paths:
        dest = os.path.join(dest_dir, os.path.relpath(p, base).replace(os.sep, "__"))
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = f"{dest}.{n}"
        shutil.copy2(p, dest)
        out.append(dest)
    return out
