"""Hàm dùng chung: kiểm tra đường dẫn tệp, mô tả môi trường cho prompt."""
import os
import re
import shutil

from .config import cache_dir, env, env_int


def safe_path(p):
    """Đường dẫn tệp phải nằm trong $FILES_DIR (mặc định: thư mục hiện tại)."""
    base = os.path.realpath(env("FILES_DIR") or os.getcwd())
    full = os.path.realpath(os.path.join(base, os.path.expanduser(str(p))))
    if os.path.commonpath([base, full]) != base:
        raise ValueError(f"the path is outside the allowed folder {base}: {p}")
    return full


class WithImages(str):
    """Kết quả của công cụ gồm chữ + ảnh cho model xem. Là một str (mọi xử lý chuỗi sẵn có không đổi); ảnh nằm ở `.images`
    = [{"mime": "image/png", "data": <base64>, "name": "a.png"}]."""

    def __new__(cls, text, images):
        obj = super().__new__(cls, text)
        obj.images = list(images)
        return obj


def files_base():
    """Thư mục gốc được phép (realpath của $FILES_DIR, mặc định thư mục hiện tại)."""
    return os.path.realpath(env("FILES_DIR") or os.getcwd())


def trash_root():
    """Thùng rác: <CACHE_DIR>/trash/<thời điểm>/<tên mã hóa>. Chỉ trả đường dẫn, không tạo thư mục."""
    return os.path.join(cache_dir(), "trash")


def trash_move(path, stamp):
    """Chuyển `path` vào thùng rác (không mất hẳn) và trả về nơi lưu. Tên = đường dẫn tương đối với thư mục gốc,
    dấu / đổi thành __. Trùng tên trong cùng một thời điểm thì thêm .2, .3 (không ghi đè mục đã có)."""
    dest_dir = os.path.join(trash_root(), stamp)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.relpath(path, files_base()).replace(os.sep, "__"))
    n, first = 1, dest
    while os.path.lexists(dest):
        n += 1
        dest = f"{first}.{n}"
    shutil.move(path, dest)
    return dest


def trash_decode(name):
    """Tên trong thùng rác -> (đường dẫn gốc ĐOÁN tuyệt đối, chắc chắn không).
    Không chắc khi phần còn lại không khớp thư mục nào đang có mà vẫn chứa __ ghép hai chữ (vd x__y.txt: có thể là x/y.txt
    mà x đã bị xóa); dấu __ kiểu __init__ thì không tính. Mã hóa __ không đảo ngược chắc chắn được (vd __init__.py),
    nên đi theo các thư mục đang có thật; phần còn lại coi là một tên tệp. Người gọi phải cho người dùng thấy đường dẫn đoán."""
    base = files_base()

    def walk(cur, rest):
        try:
            names = sorted(os.listdir(cur), key=len, reverse=True)
        except OSError:
            names = []
        for e in names:
            if rest == e:
                return [e]
            if rest.startswith(e + "__") and os.path.isdir(os.path.join(cur, e)):
                tail = walk(os.path.join(cur, e), rest[len(e) + 2:])
                if tail:
                    return [e] + tail
        return None

    parts = walk(base, name)
    sure = parts is not None
    if parts is None and name.rsplit(".", 1)[-1].isdigit():  # hậu tố .2 khi trùng tên trong cùng một thời điểm
        name = name.rsplit(".", 1)[0]
        parts = walk(base, name)
    if parts is None:  # lấy phần đầu khớp thư mục thật, phần còn lại coi là tên tệp
        cur, rest, parts = base, name, []
        while True:
            try:
                hit = next((e for e in sorted(os.listdir(cur), key=len, reverse=True)
                            if rest.startswith(e + "__") and os.path.isdir(os.path.join(cur, e))), None)
            except OSError:
                hit = None
            if not hit:
                break
            parts.append(hit)
            cur, rest = os.path.join(cur, hit), rest[len(hit) + 2:]
        parts.append(rest)
        sure = "__" not in re.sub(r"__[A-Za-z0-9]+__", "", rest)
    return os.path.join(base, *parts), sure


def cwd_listing(limit=None):
    """Tên các mục ở cấp đầu của thư mục hiện tại (thư mục có dấu /), tối đa LIST_CWD_N (mặc định 40; 0 = tắt)."""
    n = env_int("LIST_CWD_N", 40) if limit is None else limit
    if n <= 0:
        return ""
    try:
        names = sorted(os.listdir(os.getcwd()), key=lambda x: (not os.path.isdir(x), x.lower()))
    except OSError:
        return ""
    shown = [x + ("/" if os.path.isdir(x) else "") for x in names[:n]]
    return " ".join(shown) + (f" (+{len(names) - n} more)" if len(names) > n else "")


def environment_text():
    """Mô tả môi trường chạy cho prompt của các thành viên (đường dẫn lấy từ cấu hình thật, không viết cứng)."""
    base = env("FILES_DIR") or os.getcwd()
    listing = cwd_listing()
    return (
        "Environment: this agent runs on an Android device (Linux environment, Termux; no root and no sudo). "
        "The tools are real and run on this device, so no extra permission is needed to use them. "
        f"view_image only works inside this folder: {base}. project_docs only reads AGENT.md/SKILL.md of another project folder. "
        "The shell tool is your main tool: use it to list, read, search, compare, copy, move and delete files (ls, cat, sed -n, head, tail, grep, find, diff, cp, mv, rm, mkdir). It is not limited to that folder; only a short list of catastrophic commands is blocked and existing files are backed up automatically. "
        "When the user names a folder or file, work in exactly that path; never search the whole working folder "
        "(it is refused: it takes minutes), always search a specific subfolder. "
        "Shell commands run without keyboard input. "
        f"Shell commands already START in the current folder {os.getcwd()}: do not cd to it again, use relative paths, and cd only to go somewhere else. "
        + (f"Its top-level contents: {listing}. Look there first for the folder the user means instead of searching the whole home." if listing else "")
    )
