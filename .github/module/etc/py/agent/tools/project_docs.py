"""Công cụ nạp hướng dẫn của một project ở thư mục KHÁC do Maker đề xuất: đọc AGENT.md và liệt kê/đọc SKILL.md ở đó.
Chỉ đọc các tệp tên AGENT.md/SKILL.md; KHÔNG cho công cụ tệp vào thư mục đó (vùng làm việc $FILES_DIR không đổi).
Thư mục phải nằm trong vùng làm việc hoặc liên quan đến đường dẫn người dùng đã nêu; nếu không thì hỏi Checker (xem core/projectdocs.py).
Mô tả/kết quả bằng tiếng Anh."""
import os

from core import approval, projectdocs
from core.config import env_int

NAME = "project_docs"
DESC = (
    "Load a project's own guidance from a folder you choose (it can be outside the working folder). folder alone returns its "
    "AGENT.md and a list of its SKILL.md files (name, description); add skill (a name from that list) to read one SKILL.md in "
    "full. Reads only those files: it does not let the file tools into that folder. The folder must be one the user named "
    "(or its project root); otherwise it is only allowed after a basic check (not a system folder)."
)
PARAMS = {
    "type": "object",
    "properties": {
        "folder": {"type": "string", "description": "Project folder to load AGENT.md / SKILL.md from."},
        "skill": {"type": "string", "description": "Name of one skill from the list, to read its full SKILL.md."},
    },
    "required": ["folder"],
}


def run(args):
    if not isinstance(args, dict) or not str(args.get("folder") or "").strip():
        return '[project_docs] "folder" is required'
    folder = os.path.realpath(os.path.expanduser(str(args["folder"]).strip()))
    if not os.path.isdir(folder):
        return f"[project_docs] there is no such folder: {folder}"
    why = projectdocs.blocked(folder)
    if why:
        return f"[project_docs] refused: {why} ({folder})"
    if not projectdocs.enabled():
        return "[project_docs] project guidance is turned off (PROJECT_DOCS=0)"
    if projectdocs.authorized(folder):
        approval.auto("read project docs", folder, f"read AGENT.md/SKILL.md in {folder}", "the folder is in the working area or named by the user")
    else:
        ok, reason = approval.request("read project docs", f"Read only AGENT.md and SKILL.md files in {folder} (the Maker proposed this folder).",
                                      f"read AGENT.md/SKILL.md in {folder}", "the folder is neither in the working area nor named by the user")
        if not ok:
            return f"[project_docs] the Checker rejected it: {reason}"
    if args.get("skill"):
        text, err = projectdocs.read_skill(folder, args["skill"])
        return f"[project_docs] {err}" if err else f"[project_docs] SKILL.md of {args['skill']} in {folder}:\n{text}"
    out = projectdocs.prompt_text("maker", root=folder, via_tool=True)
    if not out:
        return f"[project_docs] no AGENT.md or SKILL.md found in {folder} (searched {env_int('DOCS_SCAN_DEPTH', 4)} levels deep)"
    return f"[project_docs] folder: {folder}\n{out}"
