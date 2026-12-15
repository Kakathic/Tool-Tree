"""Lớp an toàn cho lệnh shell: block (chặn) | confirm (hỏi Checker) | ok.

  block    : danh sách chặn cứng, không ai duyệt được (rm -rf /, mkfs, dd...).
  confirm  : lệnh có thể xóa/ghi đè: rm, mv, kill, pip uninstall, pkg remove, hoặc REDIRECT GHI FILE THẬT (>, >>, >|, &>).
  ok       : còn lại chạy thẳng.

Nhận diện redirect bằng cách duyệt từng ký tự (không dùng regex trên cả chuỗi), nên các trường hợp sau KHÔNG bị hỏi nhầm:
  - dấu > nằm trong dấu nháy:            python3 -c "print(1 > 0)"      echo "a -> b"
  - dấu > trong thân heredoc:            python3 - <<'EOF' ... if a > b ... EOF
  - dấu > trong chú thích:               ls  # ghi chú > gì đó
  - gộp luồng, bỏ ra thiết bị rỗng:      2>&1    >&2    >/dev/null    2>/dev/null
  - phép toán trong $(( ))               echo $((3 > 2))
Ngược lại vẫn bắt các redirect nằm trong $(...) hoặc `...` (kể cả khi nằm trong dấu nháy kép) và >(...).
Từ khóa rm/mv/kill chỉ khớp khi đứng riêng một từ, nên "python3 rm.py", "kill_all.py" không bị hỏi nhầm.
Giới hạn: guard chỉ đọc chữ của LỆNH, không đọc bên trong script .py/.sh được chạy.
"""
import re

BLOCK = [
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\*)",
    r"\bmkfs\b", r"\bdd\s+if=", r":\(\)\s*\{", r">\s*/dev/sd",
    r"\bshutdown\b", r"\breboot\b", r"\bchmod\s+-R\s+777\s+/",
]

# Từ khóa đứng riêng một từ: trước nó không phải ký tự tên tệp/đường dẫn (trừ /bin/, /usr/bin/), sau nó không phải . - hay chữ
_W = r"(?:(?<![\w./-])|(?<=/bin/)|(?<=/usr/bin/))"
_E = r"(?![\w.-])"
CONFIRM = [
    _W + r"rm" + _E, _W + r"mv" + _E, _W + r"(?:kill|killall|pkill)" + _E,
    r"\bpip3?\s+uninstall\b", r"\bpkg\s+(remove|uninstall)\b",
    # xóa/chuyển hàng loạt bằng find hoặc xargs cũng rủi ro như rm/mv
    r"\bfind\b[^;&|\n]*\s-delete\b",
    r"\bfind\b[^|&\n]*\s-(?:exec|execdir|ok|okdir)\s+(?:\S*/)?(?:rm|mv)(?![\w.-])",
    r"\bxargs\b[^;&|\n]*\s(?:\S*/)?(?:rm|mv)(?![\w.-])",
]

SAFE_SINKS = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/zero"}
_META = set(" \t\r\n;|&<>()")


def _skip_heredocs(cmd, i, pending):
    """cmd[i] là '\\n' đầu tiên sau khi khai báo heredoc: bỏ qua thân heredoc, trả về vị trí ngay sau dòng kết thúc."""
    lines = cmd[i + 1:].split("\n")
    pos = i + 1
    n = 0
    for delim, dash in pending:
        while n < len(lines):
            line = lines[n]
            n += 1
            pos += len(line) + 1
            if (line.strip("\t") if dash else line) == delim:
                break
    return min(pos, len(cmd))


def _word(cmd, i):
    """Đọc một từ shell từ vị trí i (bỏ nháy đơn giản). Trả về (từ, vị trí sau từ)."""
    out = []
    n = len(cmd)
    while i < n and cmd[i] not in _META:
        c = cmd[i]
        if c in "'\"":
            j = cmd.find(c, i + 1)
            j = n if j < 0 else j
            out.append(cmd[i + 1:j])
            i = j + 1
        elif c == "\\" and i + 1 < n:
            out.append(cmd[i + 1])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out), i


def writes_file(cmd):
    """True nếu lệnh có redirect ghi vào một tệp thật (hoặc không chắc chắn là an toàn)."""
    n = len(cmd)
    stack = ["N"]          # N: mã lệnh | S: nháy đơn | D: nháy kép | C: $( ) | P: ( ) | B: `...`
    pending = []           # heredoc đã khai báo, thân bắt đầu sau dấu xuống dòng kế tiếp
    i = 0
    while i < n:
        c, top = cmd[i], stack[-1]
        if top == "S":
            if c == "'":
                stack.pop()
            i += 1
            continue
        if top == "D":
            if c == "\\":
                i += 2
                continue
            if c == '"':
                stack.pop()
            elif cmd.startswith("$((", i):
                j = cmd.find("))", i + 3)
                i = n if j < 0 else j + 2
                continue
            elif cmd.startswith("$(", i):
                stack.append("C")
                i += 2
                continue
            elif c == "`":
                stack.append("B")
            i += 1
            continue
        # các trạng thái mã lệnh: N, C, P, B
        if c == "\\":
            i += 2
            continue
        if c == "'":
            stack.append("S")
        elif c == '"':
            stack.append("D")
        elif c == "`":
            if top == "B":
                stack.pop()
            else:
                stack.append("B")
        elif c == "#" and (i == 0 or cmd[i - 1] in " \t\n;|&("):
            j = cmd.find("\n", i)
            i = n if j < 0 else j
            continue
        elif cmd.startswith("$((", i):
            j = cmd.find("))", i + 3)
            i = n if j < 0 else j + 2
            continue
        elif cmd.startswith("$(", i):
            stack.append("C")
            i += 2
            continue
        elif c == "(":
            stack.append("P")
        elif c == ")":
            if top in ("C", "P"):
                stack.pop()
        elif c == "\n" and pending:
            i = _skip_heredocs(cmd, i, pending)
            pending = []
            continue
        elif cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
            j = i + 2
            dash = j < n and cmd[j] == "-"
            j += 1 if dash else 0
            while j < n and cmd[j] in " \t":
                j += 1
            delim, j = _word(cmd, j)
            if delim:
                pending.append((delim, dash))
            i = j
            continue
        elif c == ">":
            if cmd.startswith(">(", i):
                return True                       # >(...) ghi vào một tiến trình
            j = i + 1
            if j < n and cmd[j] in ">|":
                j += 1
            if j < n and cmd[j] == "&":           # >&2 / >&- : gộp hoặc đóng luồng, không ghi tệp
                k = j + 1
                if k < n and (cmd[k].isdigit() or cmd[k] == "-"):
                    while k < n and cmd[k].isdigit():
                        k += 1
                    i = k + 1 if k < n and cmd[k] == "-" else k
                    continue
                j += 1                            # >&tệp : ghi vào tệp
            while j < n and cmd[j] in " \t":
                j += 1
            target, j = _word(cmd, j)
            if target not in SAFE_SINKS:
                return True
            i = j
            continue
        i += 1
    return False


def check(cmd):
    for p in BLOCK:
        if re.search(p, cmd):
            return "block"
    if writes_file(cmd):
        return "confirm"
    for p in CONFIRM:
        if re.search(p, cmd):
            return "confirm"
    return "ok"
