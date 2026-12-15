#!/usr/bin/env python3
"""Ai.py - điểm vào của agent: nối 3 thành viên: Maker, Checker, Keeper.

    python Ai.py "Xin chào"          # chạy một yêu cầu
    python Ai.py "câu hỏi" "quy tắc" # kèm quy tắc riêng cho yêu cầu này
    python Ai.py --check             # liệt kê từng thành viên đang dùng API/model nào
    python Ai.py --models [thành viên] [từ lọc]   # hỏi API: những model nào dùng được
    python Ai.py --ping [thành viên]              # gọi thật API một câu ngắn: thông không, chậm không, bị chặn không
    python Ai.py --help              # trợ giúp

Cấu hình bằng biến môi trường (đặt bằng export ở shell, xem env.example). Màn hình hiện tiến trình ngắn (stderr) rồi câu trả lời (stdout; thêm 2>/dev/null để chỉ lấy câu trả lời);
log đầy đủ nằm trong ~/.cache/ai-agent/agent.log.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import team  # noqa: E402
import tools  # noqa: E402
from core import approval, bus, journal, ledger, llm, log, memory, notes, projectdocs, ui  # noqa: E402
from core.config import env, env_int  # noqa: E402

HELP = """Ai.py - agent gồm 3 thành viên + công cụ

Thành viên
  Maker   (MAKER_*)   làm việc bằng công cụ và trả lời bạn (đúng ngôn ngữ bạn hỏi)
  Checker (CHECKER_*) đọc kết quả thật; sai thì bảo Maker làm lại; duyệt việc rủi ro
  Keeper  (KEEPER_*)  ghi nhớ 3 tầng, tìm lịch sử khi Maker / Checker hỏi
  Luồng: bạn -> Maker -> Checker -> (sai: Maker làm lại) -> trả lời bạn
  Checker báo chưa đạt FAIL_MAX lần (3) thì chính Checker tự làm tiếp rồi trả lời bạn
  Công cụ (không phải thành viên): thư mục tools/ (shell, web_search, web_fetch, view_image, project_docs)

Dùng
  python Ai.py "câu hỏi"             chạy một yêu cầu
  python Ai.py "câu hỏi" "quy tắc"   quy tắc cho Maker và Checker (đặt mỗi tham số trong ngoặc kép)
  RULES="quy tắc" python Ai.py ...   quy tắc cho mọi lần chạy
  python Ai.py --check               kiểm tra cấu hình từng thành viên
  python Ai.py --ping                gọi thật API từng thành viên bằng một câu ngắn (tốn vài token): báo thông / lỗi / bị tường bảo vệ web chặn
  python Ai.py --models              hỏi API của từng thành viên: liệt kê các model dùng được (đánh dấu model đang đặt)
  python Ai.py --models maker gpt    chỉ thành viên maker, chỉ model có chữ "gpt" (nhiều từ lọc = phải có đủ)
  python Ai.py --help                trợ giúp này

API: mỗi thành viên một bộ biến riêng, tiền tố = tên thành viên viết HOA (MAKER_, CHECKER_, KEEPER_)
  <TÊN>_API    anthropic | openai | openrouter | groq | gemini | deepseek | mistral
  <TÊN>_KEY    API key          <TÊN>_MODEL  tên model
  <TÊN>_URL    (tùy chọn) đổi địa chỉ mặc định / máy chủ riêng
  <TÊN>_BROWSER=1 (tùy chọn) gửi header giống trình duyệt, cho dịch vụ sau Cloudflare/WAF; hoặc <TÊN>_USER_AGENT,
               <TÊN>_COOKIE (vd cf_clearance), <TÊN>_HEADERS='{"Tên":"giá trị"}' (JSON, ghi đè cuối). Không giả được dấu vân tay TLS
  <TÊN>_MODELS_URL (tùy chọn) địa chỉ danh sách model cho --models, khi không suy ra được từ <TÊN>_URL
  <TÊN>_TOKENS (0: Anthropic dùng 16000, dịch vụ khác theo mức của nhà cung cấp)  <TÊN>_HTTP_TIMEOUT (120 giây)
  <TÊN>_RETRIES (3 lần, 0 = tắt) <TÊN>_RETRY_WAIT (1 giây, gấp đôi mỗi lần): tự thử lại khi API lỗi tạm thời
  Ví dụ: CHECKER_API=anthropic CHECKER_KEY=sk-ant-... CHECKER_MODEL=claude-sonnet-5-5
  <TÊN>_MODEL_HARD (tùy chọn, hợp với MAKER_): model mạnh hơn, cùng API/KEY; Maker chuyển sang nó từ lần làm lại đầu tiên
                    (Checker báo chưa đạt), nên việc dễ chạy model rẻ, chỉ việc khó mới tốn hơn
  <TÊN>_THINK  (tùy chọn) chế độ suy nghĩ: low | medium | high | số token (Anthropic) | off. Chưa đặt: Gemini tự suy nghĩ theo model, dịch vụ khác mức medium
               (dịch vụ báo 400 không nhận thì tự bỏ). Chỉ áp cho lượt làm việc/kiểm tra, không áp cho lời gọi công cụ bắt buộc.
               Giao thức openai gửi reasoning_effort (dịch vụ không hỗ trợ có thể báo lỗi 400: khi đó bỏ biến này)
  CONTEXT_MAX (80000 ký tự, 0 = tắt) / CONTEXT_KEEP (6): hội thoại dài quá ngưỡng thì kết quả công cụ cũ được thay bằng một dòng tóm tắt

Kiểm duyệt kết quả: FAIL_MAX (3) số lần kiểm duyệt báo chưa đạt; lần cuối thì Checker tự làm (dùng đủ công cụ) thay Maker.
  Checker có công cụ run_check: chạy lệnh kiểm tra CHỈ-ĐỌC (py_compile, unittest, pytest, ls, grep, git diff...) để xem kết quả
  thật khi chạy, không dùng shell, không ghi/xóa được. CHECK_ALLOW=lệnh1,lệnh2 thêm lệnh cho phép (tự chịu rủi ro); CHECK_TIMEOUT (60 giây).
  CHECKER_OFF=1 bỏ bước kiểm tra kết quả (nhanh hơn, hợp việc đơn giản); duyệt việc rủi ro chỉ kiểm tra cơ bản (STRICT_APPROVE=1 để Checker duyệt như cũ).
  Hỏi đáp đơn giản (Maker không dùng công cụ) tự bỏ qua kiểm duyệt. Cả ba thành viên đều bắt buộc có trong team/.

Bộ nhớ
  Tầng 1 ghi nhớ cố định (notes.md): khi bạn bảo nhớ, hoặc thông tin lâu dài (tên, sở thích, quy tắc, dự án)
  Tầng 2 tóm tắt (summary.md): chỉ việc quan trọng (đang làm, đã xong, còn dở)
  Nhật ký hành động (actions.jsonl): mọi việc agent làm trong từng lượt, do chương trình ghi (không phụ thuộc trí nhớ của model):
  công cụ nào, làm gì, kết quả (ok/error/fail/rejected/blocked), lần xin duyệt và lý do, kết luận của Checker, câu trả lời cuối.
  Checker đọc nó khi kiểm tra (công cụ read_actions) nên chỉ ra được việc báo cáo khai sai hoặc giấu. Không ghi key; ACTIONS_MAX_KB (2048) giới hạn cỡ tệp.
  Bài học (lessons.md): quy tắc rút ra từ lỗi thật của lượt (Checker báo sai, hành động bị từ chối/chặn), luôn nằm trong prompt của Maker
  để không lặp lại sai lầm cũ. LESSONS_MAX giới hạn ký tự (800). LEARN=0 tắt luôn phần này.
  Tầng 3 lịch sử chat (memory.db): chỉ yêu cầu của bạn và câu trả lời cuối; vài mục mới nhất tự vào prompt của Maker (RECENT_N), còn lại Maker / Checker hỏi Keeper
  Tin giữa các thành viên chỉ nằm trong agent.log. Lượt không đáng lưu (chào hỏi, hỏi đáp đơn giản...) bị bỏ qua, có ghi lý do vào log.
  LEARN=0 tắt cập nhật tầng 1-2 sau mỗi lượt   NOTES_MAX / SUMMARY_MAX giới hạn ký tự (1500 / 800)
  RECENT_N (4, 0 = tắt): số mục lịch sử mới nhất của các lượt trước đưa thẳng vào prompt của Maker (mỗi mục cắt 300 ký tự,
  chỉ đọc memory.db, không gọi API); Maker cần thêm chi tiết thì hỏi Keeper. Checker không nhận mục này.
  RECENT_ACTIONS (2, 0 = tắt): Maker còn thấy việc nó đã làm ở chừng đó lượt trước (lệnh, sửa/ghi tệp, lỗi; lấy từ actions.jsonl,
  mỗi dòng cắt 120 ký tự, tổng khoảng 1500 ký tự, không gọi API) để hiểu "tệp lúc nãy", "lệnh đó".

Chạy
  Không giới hạn số bước, số tin hay thời gian (Ctrl+C để dừng tay).
  Lệnh shell: Maker tự đặt timeout; build/cài/giải nén/tải về không giới hạn, lệnh thường mặc định 120 giây.
  REVIEW_ALL=1 kiểm duyệt cả khi chỉ đọc/tìm   MAX_STEPS=40 số vòng công cụ tối đa mỗi lần   AUTO_APPROVE=0 tắt tự duyệt hành động an toàn (mọi việc rủi ro qua Checker)   SEARCH_ROOT=1 cho tìm kiếm cả thư mục làm việc
  FILES_DIR thư mục cho phép đọc/ghi tệp (mặc định: thư mục hiện tại)
  MARKDOWN=0 bỏ hướng dẫn Maker trả lời bằng Markdown   COLOR=0 bỏ hướng dẫn màu ANSI (mặc định cả hai bật)
  Việc rủi ro (xóa, ghi đè, sửa tệp...) do Checker duyệt, không hỏi bạn; lệnh trong danh sách chặn cứng thì không ai duyệt được.

Chạy trong [[chat]] của app Tool-Tree (app đặt biến CHAT_ID cho mỗi cuộc trò chuyện): tiến trình ra stderr, câu trả lời ra stdout
  (bật fold-stderr = true ở [[chat]] để app gom tiến trình vào khối nhật ký tự thu gọn khi có câu trả lời, lỗi thì mở sẵn).
  Có CHAT_ID thì memory.db, summary.md, actions.jsonl nằm riêng ở <CACHE_DIR>/sessions/<CHAT_ID>/ (mỗi phiên một trí nhớ ngắn hạn,
  hai phiên chạy cùng lúc không ghi chồng nhau); notes.md, lessons.md, agent.log vẫn dùng chung. SESSION_SHARE=1 tắt việc tách này.
  Có CHAT_ID thì dòng "đang làm việc..." tự quay vòng bằng \\r (không cần LIVE=1).

Dữ liệu và log (CACHE_DIR, mặc định ~/.cache/ai-agent): agent.log, memory.db, notes.md, summary.md
  LIVE=1 ép dòng "đang làm việc..." quay vòng bằng \\r (0 = tắt, trống = tự nhận terminal)   LIVE_SPEED ms mỗi khung quay (250)   LOG_GAP dòng trống giữa các mục trên màn hình (1, 0 = sát nhau)

Công việc có thể đưa bằng tham số hoặc biến TASK=công việc (quy tắc riêng: tham số thứ 2 hoặc RULES=...).
"""


def run_turn(reg, task, rules=""):
    """Maker làm việc -> Checker kiểm tra -> sai thì Maker làm lại.
    Kiểm duyệt báo chưa đạt FAIL_MAX lần (mặc định 3) thì Checker tự làm tiếp thay Maker.
    Trả về (câu trả lời, danh sách lỗi Checker đã báo): Keeper dùng danh sách này để rút bài học.
    Lần làm lại đầu tiên Maker chuyển sang MAKER_MODEL_HARD (nếu đã đặt)."""
    sess = reg["maker"].Session(task, rules)
    answer = sess.step()
    if team.is_off("checker"):
        return answer, []
    checker = reg["checker"]
    fail_max = max(1, env_int("FAIL_MAX", 3))
    problems = []
    for i in range(fail_max):
        if not sess.needs_review():
            break  # hỏi đáp đơn giản: không có gì để kiểm tra
        verdict = checker.review(task, rules, answer)
        journal.verdict(verdict["ok"], verdict["redo"])
        if verdict["ok"]:
            log.ok(f"đạt{' (sau ' + str(i) + ' lần làm lại)' if i else ''}", "checker", "maker")
            ui.step("✔", f"Checker: đạt{' (sau ' + str(i) + ' lần làm lại)' if i else ''}", "")
            break
        problems.append(verdict["redo"])
        if len(problems) >= fail_max:
            log.warn(f"chưa đạt {fail_max} lần, Checker tự làm thay Maker: {verdict['redo']}", "checker")
            journal.event("checker", f"took over the work after {fail_max} failed checks")
            ui.step("⚠", f"Checker chưa duyệt sau {fail_max} lần, tự làm thay Maker", "")
            answer = checker.takeover(task, rules, answer, problems)
            break
        log.say(f"làm lại {i + 1}/{fail_max - 1}: {verdict['redo']}", "checker", "maker")
        ui.step("✖", f"Checker → Maker (làm lại {i + 1}/{fail_max - 1}): {ui.short(verdict['redo'], 300)}", "")
        stronger = sess.escalate() if hasattr(sess, "escalate") else ""
        if stronger:
            log.say(f"làm lại bằng model mạnh hơn: {stronger}", "maker")
            journal.event("maker", f"redoing with the stronger model {stronger}")
            ui.step("↑", f"Maker chuyển sang model mạnh hơn: {stronger}", "")
        answer = sess.step("The Checker checked your work and says it is not done yet: " + verdict["redo"]
                           + "\nFix exactly this, then give your final answer again.")
    return answer, problems


def converse(task, reg, rules="", show=None):
    """Một lượt: lưu lời bạn -> Maker làm, Checker kiểm tra -> lưu câu trả lời -> show(câu trả lời) -> cập nhật ghi nhớ.
    `rules` là hướng dẫn bổ sung/quy tắc của riêng lượt này (có thể rỗng), dành cho Maker và Checker.
    `show` được gọi ngay khi có câu trả lời, trước bước cập nhật ghi nhớ (bước này có thể chậm), nên bạn không phải chờ."""
    mem = reg["keeper"]
    t0 = time.monotonic()
    turn = time.strftime("%Y%m%d-%H%M%S")
    log.turn(turn, task)
    bus.start(reg, turn, task, rules)
    log.say(task, "user", "maker", icon="›")
    projectdocs.set_task_paths(task)  # chỉ đường dẫn trong tin nhắn của người dùng; công cụ project_docs dựa vào đây
    docs = projectdocs.summary()
    if docs not in ("không có", "tắt (PROJECT_DOCS=0)"):
        log.say(f"nạp tài liệu trong project: {docs}", "maker")
    if rules:
        log.say(f"quy tắc: {rules}", "user")
    ui.user(task, rules)
    mem.save(turn, "user", task)  # tầng 3 chỉ lưu yêu cầu + câu trả lời; quy tắc KHÔNG lưu: chỉ Maker và kiểm duyệt dùng
    answer, problems = run_turn(reg, task, rules)
    changes = ledger.render_user()  # sổ thay đổi do các công cụ file tự ghi: luôn đúng, không phụ thuộc trí nhớ của model
    if changes:
        answer = answer.rstrip() + "\n\n" + changes
    log.ok(answer, "maker", "user")
    journal.event("maker", "final answer: " + answer)
    mem.save(turn, "assistant", answer)
    if show:
        show(answer)
    mem.update(task, answer, problems, approval.rejected())  # cập nhật ghi nhớ tầng 1, 2 và bài học
    usage = llm.usage_summary()
    verdict_txt = "Checker tắt (không kiểm tra kết quả)" if team.is_off("checker") else f"Checker báo chưa đạt {len(problems)} lần"
    log.done(f"{time.monotonic() - t0:.1f}s · {verdict_txt}" + (f"\n{usage}" if usage else ""))
    t_in, t_out = llm.usage_totals()
    ui.footer(f"{time.monotonic() - t0:.1f}s" + (f" · token vào {t_in:,} ra {t_out:,}" if t_in or t_out else ""))
    return answer


def _key_text(p):
    if p["key"]:
        tail = p["key"][-4:] if len(p["key"]) > 8 else ""
        return f"có (…{tail})" if tail else "có"
    return "không cần (máy chủ riêng)" if p["key_optional"] else "(chưa đặt)"


def check(reg):
    """--check: liệt kê đầy đủ cấu hình từng thành viên. Trả về True nếu thành viên nào cũng đủ."""
    ready = 0
    print("=== CÁC THÀNH VIÊN ===")
    for name, mod in reg.items():
        n = name.upper()
        p = llm.profile(name)
        print(f"\n{name} [{mod.ROLE}] - {mod.DESC}")
        proto = f" (giao thức {p['proto']})" if p["proto"] else ""
        print(f"  API     : {p['api'] or '(chưa đặt)'}{proto}   <{n}_API>")
        src = "tự đặt" if p["own_url"] else ("mặc định của dịch vụ" if p["url"] else "chưa có")
        print(f"  URL     : {p['url'] or '(chưa có)'}\n            ({src}; ghi đè bằng <{n}_URL>)")
        print(f"  Model   : {p['model'] or '(chưa đặt)'}   <{n}_MODEL>")
        if p["model_hard"]:
            print(f"  Model mạnh khi làm lại: {p['model_hard']}   <{n}_MODEL_HARD>")
        print(f"  Suy nghĩ: {p['think'] or ('tự động theo model' if p['api'] == 'gemini' else 'tắt')}   <{n}_THINK>")
        print(f"  Key     : {_key_text(p)}   <{n}_KEY>")
        extra = [f"tokens={p['tokens'] or ('16000' if p['proto'] == 'anthropic' else 'mức của nhà cung cấp')}", f"http_timeout={p['timeout']}s",
                 f"thử lại={p['retries']} lần (chờ {p['retry_wait']:g}s, gấp đôi mỗi lần)"]
        print(f"  Giới hạn: {', '.join(extra)}")
        if p["extra_headers"]:
            print(f"  Header thêm: {', '.join(sorted(p['extra_headers']))}   (giá trị không hiện; <{n}_BROWSER/_USER_AGENT/_COOKIE/_HEADERS>)")
        if p["problems"]:
            print("  ✗ CHƯA ĐỦ: " + "; ".join(p["problems"]))
        else:
            print("  ✓ sẵn sàng")
            ready += 1

    print("\n=== TƯƠNG TÁC GIỮA CÁC THÀNH VIÊN ===")
    for name, mod in reg.items():
        if mod.ROLE == "maker":
            print(f"- {name}: làm việc bằng công cụ, trả lời bạn; hỏi được bộ nhớ; làm lại khi kiểm duyệt báo sai")
        elif mod.ROLE == "checker":
            if team.is_off("checker"):
                print(f"- {name}: ⏸ bỏ bước kiểm tra kết quả (CHECKER_OFF=1); việc rủi ro chỉ kiểm tra cơ bản")
            else:
                print(f"- {name}: đọc kết quả thật sau khi Maker xong; sai thì bảo làm lại "
                      f"(chưa đạt {env_int('FAIL_MAX', 3)} lần, FAIL_MAX, thì tự làm); duyệt việc rủi ro; hỏi được bộ nhớ")
        else:
            print(f"- {name}: chỉ trả lời khi được hỏi, không chủ động hỏi thành viên khác")
    print("  Số bước / số tin: không giới hạn")
    print("  Làm nhiều việc cùng lúc: Maker gọi nhiều công cụ trong một lượt (function calling; chỉ đọc thì song song)")
    print("  Thời gian lệnh shell: Maker tự đặt; build/cài/giải nén/tải về không giới hạn")
    print("  Ngôn ngữ: các thành viên nói chuyện với nhau bằng tiếng Anh; chỉ Maker trả lời bạn, đúng ngôn ngữ bạn đã hỏi")
    print("  Duyệt việc rủi ro: do Checker quyết định (lệnh trong danh sách chặn cứng thì không ai duyệt được)")
    print(f"  Tài liệu trong project (AGENT.md, SKILL.md): {projectdocs.summary()}")

    print("\n=== CÔNG CỤ (không phải thành viên) ===")
    for name, mod in tools.load().items():
        print(f"- {name}: {mod.DESC.splitlines()[0]}")

    print("\n=== BỘ NHỚ ===")
    print(f"  Tầng 3 (lịch sử chat: yêu cầu + câu trả lời): {memory.db_path()}")
    print(f"  Tầng 1 (ghi nhớ cố định): {notes.where('notes')}  tối đa {notes.limit('notes')} ký tự, "
          f"hiện {len(notes.read('notes'))}")
    print(f"  Tầng 2 (tóm tắt gần đây): {notes.where('summary')}  tối đa {notes.limit('summary')} ký tự, "
          f"hiện {len(notes.read('summary'))}")
    print(f"  Bài học từ lỗi đã gặp: {notes.where('lessons')}  tối đa {notes.limit('lessons')} ký tự, "
          f"hiện {len(notes.read('lessons'))}")
    print(f"  Tự cập nhật tầng 1-2 và bài học sau mỗi lượt: {'tắt (LEARN=0)' if env('LEARN', '1') == '0' else 'bật'}")

    print("\n=== LOG ===")
    lp = log.path()
    size = os.path.getsize(lp) if os.path.exists(lp) else 0
    print(f"  Một tệp log duy nhất: {lp}  ({size // 1024} KB)")
    print(f"  Thư mục dữ liệu chung: {os.path.dirname(lp)}   (đổi bằng CACHE_DIR)")

    total = len(reg)
    print(f"\n=== TỔNG: {ready}/{total} thành viên sẵn sàng ===")
    if ready < total:
        print("Gợi ý: biến phải được EXPORT mới tới được chương trình. Nếu dùng `source tệp`, tệp cần dòng `export KEY=giá_trị`, "
              "hoặc nạp bằng: set -a; source tệp; set +a")
    return ready == total


def _norm(model_id):
    return model_id[7:] if model_id.startswith("models/") else model_id  # Gemini trả "models/ten"


def show_models(reg, args):
    """--models [thành viên] [từ lọc]: hỏi API từng thành viên. Thành viên dùng chung máy chủ + key chỉ hỏi một lần.
    Trả về True nếu mọi lần hỏi thành công."""
    chosen = [a for a in args if a in reg] or list(reg)
    words = [a.lower() for a in args if a not in reg]
    groups, ok = {}, True
    for name in chosen:
        p = llm.profile(name)
        bad = [x for x in p["problems"] if not x.startswith(f"thiếu {name.upper()}_MODEL")]
        if bad:
            print(f"\n{name}: ✗ CHƯA ĐỦ: {'; '.join(bad)}")
            ok = False
            continue
        groups.setdefault((llm.models_url(p) or p["url"], p["key"]), []).append(p)

    for (url, _key), members in groups.items():
        names = ", ".join(m["name"] for m in members)
        print(f"\n=== {names} [{members[0]['api']}] ===\n{llm.models_url(members[0]) or url}")
        try:
            models = llm.list_models(members[0])
        except llm.LLMError as e:
            print(f"  ✗ {e}")
            ok = False
            continue
        used = {}
        for m in members:
            for var, val in ((f"{m['name'].upper()}_MODEL", m["model"]), (f"{m['name'].upper()}_MODEL_HARD", m["model_hard"])):
                if val:
                    used.setdefault(_norm(val), []).append(var)
        shown = [m for m in models if all(w in (m["id"] + " " + m["name"]).lower() for w in words)]
        for m in shown:
            tag = f"   ◀ {', '.join(used[_norm(m['id'])])}" if _norm(m["id"]) in used else ""
            print(f"  {_norm(m['id'])}" + (f"  - {m['name']}" if m["name"] else "") + tag)
        print(f"  ({len(models)} model" + (f", lọc còn {len(shown)}" if words else "") + ")")
        have = {_norm(m["id"]) for m in models}
        for val, vars_ in used.items():
            if val not in have:
                print(f"  ⚠ {', '.join(vars_)}='{val}' không có trong danh sách (sai tên, hoặc máy chủ không liệt kê)")
    return ok


def ping(reg, args):
    """--ping [thành viên]: gọi thật một câu rất ngắn tới API của từng thành viên (tốn vài token) và báo kết quả.
    Trả về True nếu mọi thành viên đã chọn đều trả lời."""
    chosen = [a for a in args if a in reg] or list(reg)
    ok = True
    for name in chosen:
        p = llm.profile(name)
        print(f"\n{name}: {p['api'] or '?'} / {p['model'] or '?'}  {p['url']}")
        if p["problems"]:
            print("  ✗ CHƯA ĐỦ: " + "; ".join(p["problems"]))
            ok = False
            continue
        t0 = time.monotonic()
        try:
            out = llm.ask(name, "Reply with the single word: ok", "ping")
            print(f"  ✓ trả lời sau {time.monotonic() - t0:.1f}s: {' '.join(out.split())[:60]!r}")
        except llm.LLMError as e:
            print(f"  ✗ {e}")
            ok = False
    return ok


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("--help", "-h", "help"):
        print(HELP)
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("--check", "-c"):
        sys.exit(0 if check(team.load()) else 1)

    if len(sys.argv) > 1 and sys.argv[1] == "--ping":
        sys.exit(0 if ping(team.load(), [a.strip() for a in sys.argv[2:]]) else 1)
    if len(sys.argv) > 1 and sys.argv[1] in ("--models", "-m"):
        sys.exit(0 if show_models(team.load(), [a.strip() for a in sys.argv[2:]]) else 1)

    reg = team.load()

    for need in ("maker", "checker", "keeper"):
        if need not in reg:
            sys.exit(f"Thiếu thành viên '{need}' trong thư mục team/")

    # tham số 1 = câu hỏi/công việc; tham số 2 trở đi = hướng dẫn bổ sung, quy tắc (mỗi tham số trong ngoặc kép)
    args = [a.strip() for a in sys.argv[1:]]
    task = (args[0] if args else "") or env("TASK")
    rules = " ".join(a for a in args[1:] if a) or env("RULES")
    if not task:
        sys.exit('Thiếu công việc. Ví dụ: python Ai.py "Xin chào"  (xem --help)')

    try:
        converse(task, reg, rules, show=ui.answer)
    except llm.LLMError as e:
        sys.exit(f"[lỗi API] {e}")


if __name__ == "__main__":
    main()
