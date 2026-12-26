"""
cli.py – Các lệnh dòng lệnh của hệ thống. Sau khi cài (pip install -r requirements.txt), gõ:

    chatbot check                      kiểm tra cấu hình + kết nối tới Strata, embedding, rerank, Qdrant
    chatbot ingest                     nạp tài liệu mới / đã đổi trong Documents/
    chatbot ingest --rebuild           xoá hết và nạp lại từ đầu
    chatbot ingest --match "OT Plan"   chỉ nạp các tệp có đường dẫn chứa "OT Plan"
    chatbot ingest --match "AVPE-0008" --force   nạp lại tệp đó dù không đổi (sau khi chỉnh cách chia đoạn)
    chatbot status                     liệt kê các tệp đã nạp, số đoạn, tệp lỗi
    chatbot ask "câu hỏi"              hỏi một câu, in câu trả lời + nguồn
    chatbot ask "câu hỏi" --show-chunks   in thêm các đoạn tìm được (để gỡ lỗi)
    chatbot search "câu hỏi"           chỉ tìm kiếm (không gọi Qwen4), xem đoạn nào được chọn
    chatbot search "câu hỏi" --all     [dev] xem TOÀN BỘ 40 ứng viên: điểm RRF, điểm rerank, chọn/loại vì sao
    chatbot chat [--debug]             trò chuyện nhiều lượt trong cửa sổ lệnh (có bộ nhớ hội thoại)
    chatbot chat --user quan --continue   trò chuyện CÓ LƯU vào SQL Server, tiếp tục cuộc gần nhất
    chatbot conversations --user quan  liệt kê cuộc trò chuyện đã lưu (--show ID, --sweep, --disable ID)
    chatbot chunks "tên tệp"           [dev] xem tài liệu đã được chia đoạn ra sao (--preview để chia thử)
    chatbot traces [--show N]          [dev] xem chi tiết các lượt hỏi gần đây (viết lại, rerank, SQL)
    chatbot sql                        [dev] xem mô tả CSDL mà model nhận được
    chatbot sql --db X "SELECT ..."    [dev] chạy thử một câu SELECT qua lớp bảo vệ
    chatbot eval                       chạy bộ câu hỏi đánh giá eval/questions.yaml
    chatbot eval-chat                  chạy bộ hội thoại nhiều lượt eval/conversations.yaml
    chatbot ui                         mở giao diện web Gradio (http://127.0.0.1:7860)
    chatbot api                        chạy API kiểu OpenAI cho Open WebUI (cổng 8090)

Nếu chưa kích hoạt .venv, thay "chatbot" bằng ".venv\\Scripts\\chatbot".
"""

from __future__ import annotations

import argparse
import logging
import sys


def _setup_console() -> None:
    """Cửa sổ dòng lệnh Windows mặc định không in được tiếng Việt -> ép UTF-8."""
    # stdin cũng phải UTF-8: khi gõ câu hỏi qua ống dẫn (pipe) hoặc Git Bash,
    # nếu không chữ có dấu bị đọc sai ("Máy" -> "MÃ¡y")
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Bớt log rườm rà của thư viện
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "openai", "easyocr", "transformers", "docling", "docling_core", "rapidocr", "RapidOCR"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# --------------------------------------------------------------------------- #
# Từng lệnh
# --------------------------------------------------------------------------- #
def cmd_check(_args) -> int:
    """Kiểm tra lần lượt từng dịch vụ, in OK/LỖI và gợi ý sửa."""
    from chatbot.config import settings

    print("Cấu hình đang dùng:\n" + settings.describe() + "\n")
    ok_all = True

    def run(name: str, fn, hint: str):
        nonlocal ok_all
        try:
            print(f"[ OK ] {name}: {fn()}")
        except Exception as e:  # noqa: BLE001
            ok_all = False
            print(f"[LỖI] {name}: {e.__class__.__name__}: {e}\n       -> {hint}")

    from chatbot.clients.embedder import EmbedderClient
    from chatbot.clients.llm import LLMClient
    from chatbot.clients.reranker import RerankerClient
    from chatbot.index.store import VectorStore

    run("Qwen4 (Strata)", lambda: LLMClient().health(),
        "Kiểm tra máy chạy Qwen4 đang bật Strata, LLM_BASE_URL và API_KEY trong .env")
    run("Embedding", lambda: EmbedderClient().health(),
        f"Chạy scripts\\model_servers\\start.py trên máy có server embedding ({settings.where(settings.embed_url)}, "
        "EMBED_URL trong .env), hoặc sửa EMBED_URL trỏ đúng máy đó")
    run("Rerank", lambda: RerankerClient().health(),
        f"Chạy start.py trên máy có server rerank ({settings.where(settings.rerank_url)}, RERANK_URL); "
        "hoặc đặt RERANK_ENABLED=false để tạm chạy không rerank")
    if settings.pdf_device != "cpu":
        def pdf_gpu() -> dict:
            """PDF_DEVICE=cuda/auto: torch có thật sự dùng được GPU không (không thì ingest tự quay về CPU)."""
            import torch
            if not torch.cuda.is_available():
                raise RuntimeError(f"torch {torch.__version__} KHÔNG dùng được GPU (CUDA của torch: "
                                   f"{torch.version.cuda or 'không có – đang là bản CPU'}) -> ingest sẽ đọc PDF bằng CPU")
            free, total = torch.cuda.mem_get_info()
            return {"torch": torch.__version__, "cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0),
                    "VRAM trống": f"{free / 2**30:.1f}/{total / 2**30:.1f} GB"}

        run(f"Đọc PDF/OCR bằng GPU (PDF_DEVICE={settings.pdf_device})", pdf_gpu,
            "Cần torch bản CUDA hợp với driver: 'CUDA Version' trong nvidia-smi phải >= số cuXXX của torch "
            "(cu126 = 12.6). Hoặc đặt PDF_DEVICE=cpu")

    def qdrant_check() -> dict:
        store = VectorStore()
        if not store.exists():
            raise store.missing_error()      # liệt kê collection đang có + cách sửa
        return {"collection": store.collection, "points": store.count()}

    run("Qdrant", qdrant_check,
        "Qdrant lưu tệp (QDRANT_URL trống): tắt giao diện/tiến trình khác đang mở data/qdrant. Server: kiểm tra QDRANT_URL. "
        "Lần đầu (chưa nạp) thì báo thiếu collection là bình thường: chạy 'chatbot ingest'")
    if settings.sql_enabled:
        from chatbot.sql.db import health as sql_health
        run("SQL Server", sql_health,
            "Kiểm tra SQL_SERVER, SQL_DATABASES, đã chạy scripts/sql/01_readonly_user.sql chưa; "
            "SQL_AUTH=sql cần bật Mixed Mode và khởi động lại SQL Server")
    if settings.chat_store_enabled:
        from chatbot.chat.store import ChatStore
        run("Lưu hội thoại", lambda: ChatStore().health(),
            "Chạy scripts/sql/02_chat_db.sql (docs/HUONG_DAN.md, mục Lưu hội thoại); kiểm tra CHAT_DB_NAME, CHAT_DB_USER")
    if settings.api_auth_mode == "app_session":
        from chatbot.api.auth import check_connection
        run("Xác thực app desktop", check_connection,
            "Kiểm tra APP_AUTH_SERVER/DB/USER/PASSWORD; CSDL của app cần có procedure tra token và login có quyền "
            "EXECUTE (APP_AUTH_METHOD=procedure), hoặc quyền SELECT AuthSessions+Users (=query). "
            "Xem docs/HUONG_DAN.md, mục 5.4")
    return 0 if ok_all else 1


def cmd_ingest(args) -> int:
    """chatbot ingest: nạp tài liệu vào Qdrant. Trả về 1 nếu có tệp lỗi (để script/CI biết), 0 nếu êm."""
    from chatbot import logfiles
    from chatbot.ingest.pipeline import run_ingest

    print(f"Nhật ký lần nạp này: {logfiles.current_path('ingest')}")
    r = run_ingest(rebuild=args.rebuild, match=args.match, force=args.force)
    lines = [f"Xong trong {r.seconds:.0f} giây: nạp {len(r.added)} tệp ({r.chunks} đoạn), "
             f"bỏ qua {r.skipped} tệp không đổi, xoá {len(r.removed)} tệp, lỗi {len(r.failed)} tệp."]
    lines += [f"  LỖI {path}: {err}" for path, err in r.failed]
    print("\n" + "\n".join(lines))
    logfiles.file_log.info("\n".join(lines))    # tóm tắt cũng vào tệp log (chạy bằng Task Scheduler vẫn xem được)
    return 1 if r.failed else 0


def cmd_status(_args) -> int:
    """chatbot status: liệt kê tệp trong sổ ghi (registry SQLite) kèm số đoạn và lỗi nạp."""
    from chatbot.config import settings
    from chatbot.index.store import VectorStore
    from chatbot.ingest.scan import Registry

    col = settings.collection_name
    rows = Registry(settings.registry_path).summary(col)
    print(f"Collection {col}: {VectorStore().count()} đoạn, {len(rows)} tệp trong sổ ghi\n")
    for path, chunks, status, err in rows:
        mark = "ok " if status == "ok" else "LỖI"
        print(f"  [{mark}] {chunks:4d} đoạn  {path}" + (f"\n          {err}" if err else ""))
    return 0


def _print_hits(hits, full: bool) -> None:
    """In các đoạn tìm được (điểm rerank, điểm RRF, tệp, vị trí); full=True in thêm nội dung (cắt 1500 ký tự)."""
    for i, h in enumerate(hits, 1):
        c = h.chunk
        rr = f"rerank={h.rerank_score:.3f}" if h.rerank_score is not None else "rerank=-"
        print(f"\n[{i}] {rr} rrf={h.fusion_score:.4f}  {c.file_path}  {c.location}  {c.section_path}")
        if full:
            print("    " + c.text.replace("\n", "\n    ")[:1500])


def cmd_search(args) -> int:
    """chatbot search: chỉ tìm kiếm (hybrid + rerank), KHÔNG gọi LLM; --all in cả ứng viên bị loại."""
    from chatbot.config import settings
    from chatbot.query.retrieve import Retriever, trace_rows
    from chatbot.trace import format_candidates

    r = Retriever()
    hits = r.retrieve(args.question, args.dept, top_n=args.top)
    if r.last_warning:
        print("CẢNH BÁO:", r.last_warning)
    if args.all:
        # [dev] Toàn bộ ứng viên, sắp theo điểm rerank: thấy được đoạn nào bị loại và vì sao
        print(f"\n{len(r.last_trace)} ứng viên (RETRIEVE_TOP_K={settings.retrieve_top_k}), giữ tối đa "
              f"{args.top or settings.rerank_top_n} "
              f"đoạn có điểm rerank >= {settings.rerank_min_score}:\n")
        print(format_candidates(trace_rows(r.last_trace), limit=100))
        print("\nCác đoạn được CHỌN (đưa cho Qwen4):")
    _print_hits(hits, full=True)
    return 0


def _print_answer(ans, debug: bool = False) -> None:
    """In câu trả lời + nguồn (+ chi tiết dev)."""
    from chatbot.query.answer import format_sources_md
    from chatbot.trace import format_candidates

    print("\n" + ans.text + "\n")
    # Câu SQL chỉ in khi DEV_MODE=true hoặc chạy với --debug
    src = format_sources_md(ans.sources, ans.cited or None, show_sql=debug or None).replace("**", "")
    if src:
        print("Nguồn:\n" + src)
    for w in ans.warnings:
        print("CẢNH BÁO:", w)
    if debug:
        print("\n----- [debug] -----")
        print(f"Lịch sử dùng: {ans.history_turns} lượt | Câu hỏi để tìm: {ans.standalone}")
        print("Thời gian: " + ", ".join(f"{k}={v:.1f}s" for k, v in ans.timings.items()))
        for r in ans.retrievals:
            print(f"\nTìm tài liệu ({r['by']}): \"{r['query']}\"")
            print(format_candidates(r["candidates"], limit=15))
        for t in ans.tools:
            if t["name"] == "run_sql":
                res = t.get("result") or {}
                print(f"\nSQL [{res.get('database')}] ({res.get('seconds')}s):\n{res.get('sql')}")
                print(f"=> LỖI: {res['error']}" if res.get("error") else f"=> {res.get('row_count')} dòng")
            elif t["name"] == "search_documents":
                print(f"\nModel tìm thêm: {t.get('args')} -> {t.get('result')}")
        print(f"Trace #{ans.trace_id} (xem lại: chatbot traces --show {ans.trace_id})")


def cmd_ask(args) -> int:
    """chatbot ask: hỏi một câu, không nhớ hội thoại (history rỗng); session="cli" chỉ để gắn nhãn trace."""
    from chatbot.query.answer import QAEngine

    ans = QAEngine().ask(args.question, args.dept, session="cli")
    _print_answer(ans, debug=args.debug)
    if args.show_chunks:
        _print_hits(ans.hits, full=True)
    return 0


def cmd_chat(args) -> int:
    """
    Trò chuyện nhiều lượt.
        không --user : lịch sử chỉ giữ trong bộ nhớ của lệnh này (/new để bắt đầu lại)
        --user X     : LƯU vào SQL Server; --continue = tiếp tục cuộc gần nhất của X,
                       --conv ID = tiếp tục đúng cuộc đó. Thoát rồi chạy lại vẫn nhớ.
    """
    import uuid

    from chatbot.config import settings
    from chatbot.query.answer import QAEngine

    engine = QAEngine()
    if args.user:
        return _chat_stored(engine, args)
    history: list[dict] = []
    session = f"cli-{uuid.uuid4().hex[:8]}"
    print(f"Trò chuyện (nhớ {settings.memory_max_turns} lượt gần nhất). Gõ /new để bắt đầu lại, /exit để thoát.")
    while True:
        try:
            q = input("\nBạn> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not q:
            continue
        if q in ("/exit", "/quit"):
            return 0
        if q == "/new":
            history, session = [], f"cli-{uuid.uuid4().hex[:8]}"
            print("(đã xoá lịch sử)")
            continue
        ans = engine.ask(q, args.dept, history=history, session=session)
        _print_answer(ans, debug=args.debug)
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": ans.text}]


def _chat_stored(engine, args) -> int:
    """chatbot chat --user X: hội thoại lưu trong SQL Server (xem chatbot/chat/service.py)."""
    from chatbot.chat.service import service
    from chatbot.chat.store import ChatStoreError

    svc = service(engine)
    conv = None
    if args.conv:
        conv = svc.open(args.conv, args.user, for_write=True)
    elif args.continue_:
        items = svc.list(args.user, limit=1)
        conv = items[0] if items else None
    if conv is None:
        conv = svc.create(args.user, channel="cli")
        print(f"Cuộc trò chuyện MỚI {conv['id']} của '{args.user}'.")
    else:
        print(f"Tiếp tục cuộc trò chuyện {conv['id']} – \"{conv['title']}\" ({conv['turn_count']} lượt, "
              f"đã tóm tắt {conv['summarized_turns']} lượt đầu).")
        for m in svc.store.messages(conv["id"], limit_turns=2):
            who = "Bạn" if m["role"] == "user" else "Bot"
            print(f"  [{m['turn']}] {who}: {' '.join(m['content'].split())[:150]}")
    print("Gõ /new để tạo cuộc mới, /exit để thoát.")
    try:
        while True:
            try:
                q = input("\nBạn> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not q:
                continue
            if q in ("/exit", "/quit"):
                return 0
            if q == "/new":
                conv = svc.create(args.user, channel="cli")
                print(f"(cuộc trò chuyện mới {conv['id']})")
                continue
            try:
                ans = svc.ask(conv["id"], q, args.user, args.dept)
            except ChatStoreError as e:
                print(f"LỖI: {e}")
                return 1
            _print_answer(ans, debug=args.debug)
            print(f"(đã lưu lượt {ans.turn} – cuộc {conv['id'][:8]})")
    finally:
        svc.wait_background()      # chờ việc tóm tắt nền xong rồi mới thoát


def cmd_conversations(args) -> int:
    """Quản lý hội thoại đã lưu: liệt kê, xem, quét hết hạn, vô hiệu hoá, tóm tắt ngay."""
    from chatbot.chat.service import service
    from chatbot.config import settings

    svc = service()
    if args.sweep:
        n = svc.sweep_if_due(force=True)
        print(f"Đã vô hiệu hoá {n} cuộc trò chuyện quá {settings.chat_retention_days} ngày "
              f"(tính từ {settings.chat_retention_from}). Dữ liệu KHÔNG bị xoá.")
        return 0
    if args.disable:
        c = svc.disable(args.disable, reason=args.reason)
        print(f"Đã vô hiệu hoá {c['id']}: {c['disabled_reason']}")
        return 0
    if args.summarize:
        print("Đã cập nhật tóm tắt." if svc.summarize_now(args.summarize) else "Chưa cần tóm tắt (hoặc lỗi, xem log).")
        return 0
    if args.show:
        conv, msgs = svc.history(args.show)
        print(f"{conv['id']}  người dùng={conv['user_id']}  kênh={conv['channel']}  "
              f"{'HOẠT ĐỘNG' if conv['is_active'] else 'ĐÃ VÔ HIỆU HOÁ: ' + str(conv['disabled_reason'])}")
        print(f"Tiêu đề: {conv['title']}\nTạo: {conv['created_at']}  ·  Nhắn cuối: {conv['last_activity_at']}  ·  "
              f"Hết hạn: {conv['expires_at'] or 'không'}")
        print(f"{conv['turn_count']} lượt, tóm tắt đã gồm {conv['summarized_turns']} lượt đầu.")
        if conv["summary"]:
            print("\n--- Tóm tắt ---\n" + conv["summary"])
        print("\n--- Tin nhắn ---")
        for m in msgs:
            who = "Bạn" if m["role"] == "user" else "Bot"
            print(f"[{m['turn']}] {who} ({m['created_at']}): {m['content']}")
            if args.debug and m["role"] == "assistant" and (m["meta"] or {}).get("sql"):
                for s in m["meta"]["sql"]:
                    print(f"      SQL [{s['database']}]: {' '.join(s['sql'].split())}")
        return 0
    if not args.user:
        print("Cần --user <mã người dùng> (hoặc --show ID, --sweep, --disable ID).")
        return 1
    items = svc.list(args.user, include_disabled=args.all, limit=args.limit)
    for c in items:
        state = "" if c["is_active"] else f"  [vô hiệu: {c['disabled_reason']}]"
        print(f"{c['id']}  {c['last_activity_at']}  {c['turn_count']:>3} lượt  {c['title'] or '(chưa có tiêu đề)'}{state}")
    print(f"\n{len(items)} cuộc trò chuyện. Chi tiết: chatbot conversations --show <id>")
    return 0


def cmd_chunks(args) -> int:
    """chatbot chunks [dev]: xem tài liệu được chia đoạn ra sao (đã nạp hoặc chia thử --preview)."""
    from chatbot.dev import chunks as ck

    if args.export:
        print(f"Đã xuất đoạn của {ck.export_all_from_qdrant()} tệp ra data/chunks/")
        return 0
    files = ck.find_files(args.pattern or "")
    if not files:
        print(f"Không có tệp nào trong Documents khớp '{args.pattern}'.")
        return 1
    # Giá trị None = không ghi đè; chỉ có tác dụng khi --preview (xem preview_chunks)
    overrides = dict(chunk_max_tokens=args.max_tokens, excel_rows_per_chunk=args.rows,
                     excel_max_chars=args.max_chars, pdf_ocr_engine=args.ocr_engine)
    if len(files) > 1:
        # Nhiều tệp: bảng thống kê để tìm tệp chia đoạn có vấn đề
        if args.preview and len(files) > 3:
            print(f"{len(files)} tệp khớp – --preview chỉ chạy khi khớp tối đa 3 tệp (chuyển đổi PDF/OCR rất lâu).")
            return 1
        print(f"{'đoạn':>5} {'tok TB':>6} {'tok max':>7} {'dài':>4} {'ngắn':>4} {'OCR?':>4}  tệp")
        store = None   # tạo VectorStore một lần, dùng chung cho mọi tệp (chỉ cần khi không --preview)
        for f in files:
            if not args.preview and store is None:
                from chatbot.index.store import VectorStore
                store = VectorStore()
            rep = ck.build_report(f, preview=args.preview, store=store, **overrides)
            s = rep.stats
            print(f"{s['đoạn']:>5} {s['token_tb']:>6} {s['token_max']:>7} {s['quá_dài']:>4} {s['rất_ngắn']:>4} "
                  f"{s['nghi_rác_OCR']:>4}  {f.rel_path}" + ("" if rep.infos else "  (chưa nạp)"))
        print("\nXem chi tiết một tệp: chatbot chunks \"<tên tệp>\"")
        return 0
    rep = ck.build_report(files[0], preview=args.preview, **overrides)
    print(ck.report_text(rep, full=args.full))
    if rep.infos:
        print(f"\nBáo cáo đầy đủ (toàn văn mọi đoạn): {ck.save_markdown(rep)}")
    return 0


def cmd_traces(args) -> int:
    """chatbot traces [dev]: liệt kê lượt hỏi gần đây (--last, --session) hoặc xem chi tiết một lượt (--show N)."""
    from chatbot.trace import TraceStore, format_trace

    ts = TraceStore()
    if args.show:
        t = ts.get(args.show)
        print(format_trace(t) if t else f"Không có trace #{args.show}")
        return 0
    # recent() trả mới nhất trước; đảo lại để lượt mới nhất nằm cuối, sát dấu nhắc lệnh
    for t in reversed(ts.recent(args.last, args.session)):
        rw = f"  ->  {t['standalone']}" if t.get("standalone") and t["standalone"] != t["question"] else ""
        tools = ",".join(x["name"] for x in t.get("tools") or [])
        print(f"#{t['id']:<4} {t['ts']}  [{t.get('session') or '-'}] {t['question'][:70]}{rw[:80]}"
              + (f"  (công cụ: {tools})" if tools else ""))
    print("\nChi tiết: chatbot traces --show <số>")
    return 0


def cmd_sql(args) -> int:
    """chatbot sql [dev]: không có câu SELECT -> in prompt/cấu trúc CSDL model nhận; có -> chạy thử qua lớp bảo vệ chỉ-đọc."""
    from chatbot.config import settings

    if not settings.sql_enabled:
        print("SQL đang tắt (SQL_ENABLED=false trong .env).")
        return 1
    if not args.query:
        print(_sql_prompt_only())
        return 0
    from chatbot.sql.db import run_query
    db = args.db or settings.sql_database_list[0]
    res = run_query(db, args.query)
    print(f"CSDL {db} ({res.seconds:.2f}s)\n{res.as_text()}")
    return 0 if res.ok else 1


def _sql_prompt_only() -> str:
    """Phần prompt SQL (hướng dẫn + cấu trúc CSDL) đúng như model nhận được."""
    from chatbot.config import settings
    from chatbot.query.answer import SQL_PROMPT
    from chatbot.sql.db import catalog
    return (SQL_PROMPT.replace("{max_rows}", str(settings.sql_max_rows))
            .replace("{max_queries}", str(settings.sql_max_queries))
            .replace("{schema}", catalog().prompt_text()))


def cmd_eval_chat(args) -> int:
    """chatbot eval-chat: chạy bộ hội thoại nhiều lượt (xem evaluate_chat.py)."""
    from chatbot.evaluate_chat import run_eval_chat

    return run_eval_chat(args.file, args.only)


def cmd_eval(args) -> int:
    """chatbot eval: chạy bộ câu hỏi đánh giá; --retrieval-only bỏ bước gọi LLM (xem evaluate.py)."""
    from chatbot.evaluate import run_eval

    return run_eval(args.file, answer=not args.retrieval_only)


def cmd_ui(args) -> int:
    """chatbot ui: mở giao diện web Gradio (import muộn để các lệnh khác không phải tải gradio)."""
    from chatbot import power
    from chatbot.ui import launch

    power.hold_if_always("giao diện web")   # KEEP_AWAKE=always -> Windows không tự ngủ khi đang chạy
    launch(host=args.host, port=args.port)
    return 0


def _api_log_config() -> dict:
    """
    Cấu hình log cho uvicorn: vẫn in ra cửa sổ dòng lệnh như cũ, và GHI THÊM ra tệp
    logs\\<ngày>\\api.log (sang ngày mới tự chuyển thư mục, xem logfiles.py). Lỗi kèm traceback
    của API, kể cả lỗi xảy ra giữa lúc stream câu trả lời, đều nằm trong tệp này -> đóng cửa sổ
    rồi vẫn xem lại được. (uvicorn tự cấu hình lại logger khi khởi động, nên phải đưa tệp log vào
    log_config của nó thay vì dùng logfiles.setup() như các lệnh khác.)
    """
    import copy

    from uvicorn.config import LOGGING_CONFIG

    from chatbot import logfiles

    cfg = copy.deepcopy(LOGGING_CONFIG)
    # Handler tự đổi thư mục theo ngày + bật faulthandler (dấu vết khi sập) vào cùng tệp
    cfg["handlers"]["file"] = {"class": "chatbot.logfiles.DailyFileHandler", "name": "api"}
    for name in ("uvicorn", "uvicorn.access"):
        cfg["loggers"][name]["handlers"].append("file")
    # Dòng bắt đầu/kết thúc lệnh (logfiles.file_log): chỉ ghi tệp
    cfg["loggers"][logfiles.file_log.name] = {"handlers": ["file"], "level": "INFO", "propagate": False}
    # Log của chatbot (logging.getLogger(__name__)) đi lên root: in ra màn hình + ghi tệp
    cfg["root"] = {"level": "INFO", "handlers": ["default", "file"]}
    return cfg


def cmd_api(args) -> int:
    """chatbot api: chạy REST API (FastAPI + uvicorn) kiểu OpenAI, log ghi thêm ra logs\\<ngày>\\api.log."""
    import uvicorn

    from chatbot import logfiles, power

    print(f"Log ghi thêm vào: {logfiles.LOGS_DIR}\\<ngày>\\api.log (hôm nay: {logfiles.current_path('api')})")
    power.hold_if_always("API")
    # Bỏ handler của basicConfig để log không bị in 2 lần (root đã có handler "default" của uvicorn)
    for h in list(logging.getLogger().handlers):
        logging.getLogger().removeHandler(h)
    uvicorn.run("chatbot.api.server:app", host=args.host, port=args.port, log_config=_api_log_config())
    return 0


# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    """Điểm vào của lệnh `chatbot` (khai báo trong pyproject.toml): dựng argparse, gọi cmd_* tương ứng, trả mã thoát."""
    _setup_console()
    p = argparse.ArgumentParser(prog="chatbot", description="Hỏi đáp tài liệu nội bộ (Qwen4 + Qdrant)")
    # Mỗi lệnh con gắn hàm xử lý qua set_defaults(fn=...); cuối main chỉ việc gọi args.fn(args)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="kiểm tra kết nối các dịch vụ").set_defaults(fn=cmd_check)

    s = sub.add_parser("ingest", help="nạp tài liệu vào Qdrant")
    s.add_argument("--rebuild", action="store_true", help="xoá hết và nạp lại từ đầu")
    s.add_argument("--match", help="chỉ nạp tệp có đường dẫn chứa chuỗi này")
    s.add_argument("--force", action="store_true",
                   help="nạp lại cả tệp không đổi (sau khi chỉnh cách chia đoạn; nên dùng cùng --match)")
    s.set_defaults(fn=cmd_ingest)

    sub.add_parser("status", help="liệt kê tệp đã nạp").set_defaults(fn=cmd_status)

    for name, fn, helptext in (("ask", cmd_ask, "hỏi một câu"), ("search", cmd_search, "chỉ tìm kiếm, không gọi Qwen4")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("question")
        s.add_argument("--dept", nargs="*", help="chỉ tìm trong các phòng ban (thư mục cấp 1) này")
        if name == "ask":
            s.add_argument("--show-chunks", action="store_true", help="in các đoạn đã dùng")
            s.add_argument("--debug", action="store_true", help="[dev] in câu viết lại, bảng rerank, SQL")
        else:
            s.add_argument("--top", type=int, default=None, help="số đoạn giữ lại (mặc định RERANK_TOP_N)")
            s.add_argument("--all", action="store_true", help="[dev] in toàn bộ ứng viên kèm điểm và lý do chọn/loại")
        s.set_defaults(fn=fn)

    s = sub.add_parser("chat", help="trò chuyện nhiều lượt (có bộ nhớ hội thoại)")
    s.add_argument("--dept", nargs="*")
    s.add_argument("--debug", action="store_true", help="[dev] in chi tiết mỗi lượt")
    s.add_argument("--user", help="mã người dùng -> LƯU hội thoại vào SQL Server (CHAT_STORE_ENABLED=true)")
    # "continue" là từ khoá Python nên lưu vào thuộc tính continue_
    s.add_argument("--continue", dest="continue_", action="store_true", help="tiếp tục cuộc trò chuyện gần nhất")
    s.add_argument("--conv", help="tiếp tục cuộc trò chuyện có mã này")
    s.set_defaults(fn=cmd_chat)

    s = sub.add_parser("conversations", help="quản lý hội thoại đã lưu trong SQL Server")
    s.add_argument("--user", help="liệt kê cuộc trò chuyện của người dùng này")
    s.add_argument("--all", action="store_true", help="liệt kê cả cuộc đã vô hiệu hoá")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--show", metavar="ID", help="xem tóm tắt + toàn bộ tin nhắn của một cuộc")
    s.add_argument("--debug", action="store_true", help="[dev] cùng --show: in cả câu SQL đã dùng")
    s.add_argument("--sweep", action="store_true", help="vô hiệu hoá ngay các cuộc quá CHAT_RETENTION_DAYS")
    s.add_argument("--disable", metavar="ID", help="vô hiệu hoá một cuộc (không xoá)")
    s.add_argument("--reason", default="Quản trị viên tắt", help="lý do khi --disable")
    s.add_argument("--summarize", metavar="ID", help="[dev] cập nhật tóm tắt ngay")
    s.set_defaults(fn=cmd_conversations)

    s = sub.add_parser("chunks", help="[dev] xem tài liệu được chia đoạn ra sao")
    s.add_argument("pattern", nargs="?", default="", help="một phần đường dẫn/tên tệp trong Documents")
    s.add_argument("--full", action="store_true", help="in toàn văn từng đoạn")
    s.add_argument("--preview", action="store_true", help="chia lại ngay bằng cấu hình hiện tại (không ghi Qdrant)")
    s.add_argument("--max-tokens", type=int, help="thử CHUNK_MAX_TOKENS khác (cùng --preview)")
    s.add_argument("--rows", type=int, help="thử EXCEL_ROWS_PER_CHUNK khác (cùng --preview)")
    s.add_argument("--max-chars", type=int, help="thử EXCEL_MAX_CHARS khác (cùng --preview)")
    s.add_argument("--ocr-engine", choices=["easyocr", "rapidocr", "auto"], help="thử bộ OCR khác (cùng --preview)")
    s.add_argument("--export", action="store_true", help="xuất đoạn của mọi tệp từ Qdrant ra data/chunks/")
    s.set_defaults(fn=cmd_chunks)

    s = sub.add_parser("traces", help="[dev] xem chi tiết các lượt hỏi gần đây")
    s.add_argument("--last", type=int, default=20)
    s.add_argument("--session", help="chỉ phiên này (ví dụ eval-chat-C3)")
    s.add_argument("--show", type=int, help="in chi tiết trace số N")
    s.set_defaults(fn=cmd_traces)

    s = sub.add_parser("sql", help="[dev] xem mô tả CSDL / chạy thử câu SELECT")
    s.add_argument("query", nargs="?", help="câu SELECT; bỏ trống = in mô tả CSDL model nhận được")
    s.add_argument("--db", help="tên CSDL (mặc định: CSDL đầu tiên trong SQL_DATABASES)")
    s.set_defaults(fn=cmd_sql)

    s = sub.add_parser("eval-chat", help="chạy bộ hội thoại nhiều lượt")
    s.add_argument("--file", default="eval/conversations.yaml")
    s.add_argument("--only", help="chỉ chạy hội thoại có id này (ví dụ C3)")
    s.set_defaults(fn=cmd_eval_chat)

    s = sub.add_parser("eval", help="chạy bộ câu hỏi đánh giá")
    s.add_argument("--file", default="eval/questions.yaml")
    s.add_argument("--retrieval-only", action="store_true", help="chỉ đo tìm kiếm, không gọi Qwen4")
    s.set_defaults(fn=cmd_eval)

    s = sub.add_parser("ui", help="giao diện web Gradio")
    s.add_argument("--host", default="127.0.0.1", help="0.0.0.0 để máy khác trong mạng truy cập")
    s.add_argument("--port", type=int, default=7860)
    s.set_defaults(fn=cmd_ui)

    s = sub.add_parser("api", help="API kiểu OpenAI cho Open WebUI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8090)  # tránh 8080 (Apache đang dùng cổng này trên laptop)
    s.set_defaults(fn=cmd_api)

    args = p.parse_args(argv)
    return _run_logged(args)


def _run_logged(args) -> int:
    """
    Chạy lệnh đã chọn, ghi nhật ký ra logs\\<hôm nay>\\<tên lệnh>.log (xem logfiles.py):
      - mọi log in trên màn hình cũng vào tệp; thêm faulthandler (dấu vết khi thư viện C làm sập);
      - lỗi không lường trước: traceback vào cả màn hình lẫn tệp, mã thoát 1;
      - luôn ghi dòng "Kết thúc ... (mã thoát N)": lần chạy nào trong tệp thiếu dòng này
        là tiến trình đã chết đột ngột.
    """
    import time

    from chatbot import logfiles
    from chatbot.config import settings

    logfiles.cleanup(settings.log_keep_days)      # xoá thư mục log quá LOG_KEEP_DAYS ngày
    if args.cmd != "api":                          # api: uvicorn tự cấu hình log (_api_log_config)
        logfiles.setup(args.cmd)
        logfiles.start_banner(args.cmd)
    log = logging.getLogger("chatbot.cli")
    t0, code = time.time(), 1
    try:
        code = args.fn(args)
        return code
    except KeyboardInterrupt:
        log.warning("Đã dừng bằng Ctrl+C")
        code = 130
        return code
    except Exception as e:
        # Lỗi nghiệp vụ hội thoại (không có / người khác / đã vô hiệu hoá) -> in gọn, không in traceback
        from chatbot.chat.store import ChatStoreError
        if isinstance(e, ChatStoreError):
            print(f"LỖI: {e}")
            logfiles.file_log.error("LỖI: %s", e)
            return 1
        log.exception("Lỗi không lường trước khi chạy 'chatbot %s'", args.cmd)
        return 1
    finally:
        logfiles.file_log.info("Kết thúc 'chatbot %s' sau %.0f giây (mã thoát %s)",
                               args.cmd, time.time() - t0, code)


if __name__ == "__main__":
    sys.exit(main())
