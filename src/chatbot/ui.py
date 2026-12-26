"""
ui.py – Giao diện web hỏi đáp (Gradio).

Chạy:   chatbot ui                  -> chỉ máy chạy chatbot mở được http://127.0.0.1:7860
        chatbot ui --host 0.0.0.0   -> máy khác trong mạng LAN mở http://<IP máy chạy chatbot>:7860

Tab "Hỏi đáp":
    - Cột trái (khi CHAT_STORE_ENABLED=true): ô "Mã người dùng" (trình duyệt tự
                 nhớ), danh sách cuộc trò chuyện đã lưu trong SQL Server, nút
                 "Cuộc trò chuyện mới". Mở lại trang hôm sau -> cuộc gần nhất tự
                 hiện lại, hỏi tiếp được (chatbot nhớ 10 lượt gần nhất + tóm tắt
                 các lượt cũ hơn). Cuộc trò chuyện quá CHAT_RETENTION_DAYS ngày bị
                 vô hiệu hoá (không xoá) và biến khỏi danh sách.
    - Giữa     : khung trò chuyện. Chatbot NHỚ các lượt trước, nên hỏi tiếp kiểu
                 "còn anh ấy thì sao?" được. Không lưu SQL Server thì "Xoá trò
                 chuyện" = bắt đầu lại, chatbot quên hết.
                 Trong lúc tra CSDL / tìm thêm, khung trả lời hiện trạng thái.
    - Bên phải : chọn phòng ban để giới hạn phạm vi tìm, danh sách NGUỒN của câu
                 trả lời gần nhất (bấm tên tệp để mở tệp gốc).
    - DEV_MODE=true: thêm mục "Chi tiết (dev)" dưới câu trả lời: câu hỏi đã
                 viết lại, bảng rerank, câu SQL, thời gian từng bước.

Các tab "Dev" (chỉ khi DEV_MODE=true):
    - Chia đoạn         : chọn một tệp -> xem từng đoạn, số token, cảnh báo.
    - Tìm kiếm & rerank : gõ câu hỏi -> xem 40 ứng viên, điểm, chọn/loại vì sao.
    - Trace             : chi tiết các lượt hỏi gần đây.
    - CSDL              : mô tả CSDL model nhận được + chạy thử câu SELECT.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import gradio as gr

from chatbot.config import settings
from chatbot.query.answer import QAEngine, format_sources_md
from chatbot.query.retrieve import trace_rows

SOURCES_PLACEHOLDER = "_Nguồn của câu trả lời sẽ hiện ở đây._"
CAND_COLS = ["RRF", "rerank", "trạng thái", "tệp", "vị trí", "mục", "đoạn #", "nội dung (đầu đoạn)"]


def _gradio_file_link(p: Path) -> str:
    """URL để Gradio phục vụ tệp gốc (thư mục Documents được cho phép khi launch)."""
    return "/gradio_api/file=" + quote(p.as_posix(), safe="/:")


def _cand_table(rows: list[dict]) -> list[list]:
    """Đổi danh sách ứng viên (dict) thành các dòng bảng, thứ tự cột khớp CAND_COLS."""
    return [[r["rrf_rank"], r["rerank"], r["status"], r["file"], r["location"], r["section"], r["chunk"], r["preview"]]
            for r in rows]


def _dev_details(ans) -> tuple[str, list[list]]:
    """Phần "Chi tiết (dev)" của một câu trả lời: chữ tóm tắt + bảng rerank của lần tìm đầu."""
    md = [f"**Lịch sử dùng:** {ans.history_turns} lượt  ·  **Trace:** #{ans.trace_id}  ·  "
          + "  ·  ".join(f"{k}: {v:.1f}s" for k, v in ans.timings.items())]
    if ans.standalone != ans.question:
        md.append(f"**Câu hỏi đã viết lại (dùng để tìm):** {ans.standalone}")
    for t in ans.tools:
        if t["name"] == "run_sql":
            r = t.get("result") or {}
            status = f"❌ {r['error']}" if r.get("error") else f"{r.get('row_count')} dòng, {r.get('seconds')}s"
            md.append(f"**SQL** `{r.get('database')}` → {status}\n```sql\n{r.get('sql', '')}\n```")
        else:
            md.append(f"**{t['name']}** `{t.get('args')}` → {t.get('result')}")
    if len(ans.retrievals) > 1:
        md.append("Model đã tìm thêm: " + "; ".join(f"“{r['query']}”" for r in ans.retrievals[1:])
                  + " (bảng dưới là lần tìm đầu tiên; xem đủ ở tab Dev › Trace)")
    rows = _cand_table(ans.retrievals[0]["candidates"]) if ans.retrievals else []
    return "\n\n".join(md), rows


def _conv_label(c: dict) -> str:
    """Nhãn một cuộc trò chuyện trong danh sách: tiêu đề · giờ nhắn cuối · số lượt."""
    when = c["last_activity_at"].strftime("%d/%m %H:%M") if c.get("last_activity_at") else ""
    title = (c.get("title") or "(cuộc trò chuyện mới)")[:45]
    return f"{title} · {when} · {c['turn_count']} lượt"


def build_app() -> gr.Blocks:
    """Dựng toàn bộ giao diện Gradio (các hàm xử lý sự kiện là hàm lồng bên trong, dùng chung engine/svc)."""
    engine = QAEngine()
    departments = engine.retriever.store.list_departments()
    dev = settings.dev_mode
    stored = settings.chat_store_enabled
    svc = None
    if stored:
        from chatbot.chat.service import service
        svc = service(engine)

    # ------------------------------------------------------------------ #
    # Hội thoại đã lưu (SQL Server)
    # ------------------------------------------------------------------ #
    # svc = dịch vụ hội thoại (None khi không lưu SQL Server -> lịch sử chỉ nằm trên màn hình)
    def conv_choices(user: str) -> list[tuple[str, str]]:
        """Danh sách (nhãn, id) cuộc trò chuyện của người dùng cho ô chọn; trống nếu chưa nhập mã."""
        user = (user or "").strip()
        if not (svc and user):
            return []
        return [(_conv_label(c), c["id"]) for c in svc.list(user, limit=50)]

    def load_conversation(user: str, conv_id: str):
        """Chọn một cuộc trò chuyện trong danh sách -> hiện lại toàn bộ tin nhắn."""
        if not (svc and conv_id):
            return [], "", SOURCES_PLACEHOLDER
        try:
            conv, msgs = svc.history(conv_id, (user or "").strip() or None)
        except Exception as e:  # noqa: BLE001
            return [{"role": "assistant", "content": f"Lỗi: {e}"}], "", SOURCES_PLACEHOLDER
        chat = [{"role": m["role"], "content": m["content"]} for m in msgs]
        note = (f"_Cuộc trò chuyện “{conv['title'] or ''}” – {conv['turn_count']} lượt, tạo "
                f"{conv['created_at']:%d/%m/%Y}" + (f", hết hạn {conv['expires_at']:%d/%m/%Y}" if conv["expires_at"] else "")
                + ". Chatbot nhớ " + f"{settings.memory_max_turns} lượt gần nhất"
                + (" + tóm tắt các lượt cũ hơn" if conv["summary"] else "") + "._")
        return chat, conv["id"], note

    def on_user(user: str):
        """Đổi mã người dùng -> lưu vào trình duyệt, nạp danh sách, mở cuộc gần nhất."""
        user = (user or "").strip()
        choices = conv_choices(user)
        conv_id = choices[0][1] if choices else ""
        chat, conv_id, note = load_conversation(user, conv_id) if conv_id else ([], "", SOURCES_PLACEHOLDER)
        return user, gr.update(choices=choices, value=conv_id or None), conv_id, chat, note

    def on_pick(user: str, conv_id: str):
        """Chọn cuộc trò chuyện trong danh sách -> nạp tin nhắn vào khung chat."""
        chat, conv_id, note = load_conversation(user, conv_id)
        return conv_id, chat, note

    def new_conversation():
        """Nút "Cuộc trò chuyện mới": xoá mã cuộc hiện tại, khung chat, nguồn, chi tiết dev."""
        return "", gr.update(value=None), [], SOURCES_PLACEHOLDER, "", []

    # ------------------------------------------------------------------ #
    # Tab Hỏi đáp
    # ------------------------------------------------------------------ #
    def respond(message: str, history: list[dict], depts: list[str], user: str, conv_id: str,
                request: gr.Request):
        """
        Chạy mỗi khi người dùng gửi câu hỏi. Là "generator": mỗi lần yield,
        Gradio cập nhật màn hình -> chữ hiện dần.
        - Có lưu SQL Server: lịch sử lấy từ CSDL (tóm tắt + 10 lượt gần nhất), câu
          hỏi/trả lời được lưu lại; chưa có cuộc trò chuyện thì tự tạo.
        - Không lưu: `history` trên màn hình được gửi cho engine để hiểu câu hỏi nối tiếp.
        """
        # gr.update() không tham số = "giữ nguyên" thành phần đó. Thứ tự trả về luôn khớp `outs` ở dưới:
        # (chat, box, sources, dev_info, dev_cands, conv_state, conv_dd)
        keep = (gr.update(), gr.update(), gr.update())      # sources, dev_info, dev_cands: giữ nguyên
        message = (message or "").strip()
        user = (user or "").strip()
        if not message:
            yield (history, gr.update(), *keep, conv_id, gr.update())
            return
        if svc and not user:
            yield (history + [{"role": "assistant", "content": "Hãy nhập **Mã người dùng** ở cột trái trước "
                                                               "(để lưu và mở lại cuộc trò chuyện sau)."}],
                   gr.update(), *keep, conv_id, gr.update())
            return
        # Hiện ngay câu hỏi + chữ "Đang tìm..." rồi cập nhật dần ở vòng for bên dưới
        previous = list(history)          # lịch sử TRƯỚC câu hỏi này
        session = getattr(request, "session_hash", "") or ""
        history = history + [{"role": "user", "content": message},
                             {"role": "assistant", "content": "🔎 Đang tìm..."}]
        yield (history, "", *keep, conv_id, gr.update())

        try:
            ans = None
            if svc:
                if not conv_id:
                    conv_id = svc.create(user, channel="ui")["id"]
                events = svc.ask_stream(conv_id, message, user, depts or None)
            else:
                events = engine.run(message, depts or None, history=previous, session=f"ui-{session[:8]}")
            for kind, value in events:
                if kind in ("status", "text") and value:
                    history[-1]["content"] = value
                    yield (history, "", *keep, conv_id, gr.update())
                elif kind == "done":
                    ans = value
            # Xong: hiển thị nguồn, cảnh báo, chi tiết dev (câu SQL chỉ hiện khi DEV_MODE=true)
            sources = format_sources_md(ans.sources, ans.cited or None, link_fn=_gradio_file_link)
            if ans.warnings:
                sources = "\n\n".join(f"⚠️ {w}" for w in ans.warnings) + "\n\n" + sources
            dev_md, dev_rows = _dev_details(ans) if dev else ("", [])
            dd = gr.update(choices=conv_choices(user), value=conv_id) if svc else gr.update()
            yield (history, "", sources or "_Không có nguồn._", dev_md, dev_rows, conv_id, dd)
        except Exception as e:  # noqa: BLE001 – hiện lỗi cho người dùng thay vì treo giao diện
            from chatbot.chat.store import ChatStoreError
            if isinstance(e, ChatStoreError):
                history[-1]["content"] = f"⚠️ {e}"
            else:
                history[-1]["content"] = (f"Lỗi: {e.__class__.__name__}: {e}\n\n"
                                          f"Chạy `chatbot check` để kiểm tra các dịch vụ.")
            yield (history, "", *keep, conv_id, gr.update())

    # ------------------------------------------------------------------ #
    # Tab Dev
    # ------------------------------------------------------------------ #
    def dev_find_files(pattern: str):
        """Tab Chia đoạn: lọc tệp theo tên, nạp vào ô chọn tệp."""
        from chatbot.dev.chunks import find_files
        files = [f.rel_path for f in find_files(pattern or "")]
        return gr.update(choices=files, value=files[0] if files else None), f"{len(files)} tệp khớp."

    def dev_show_chunks(rel_path: str, preview: bool, max_tokens, rows):
        from chatbot.dev import chunks as ck
        if not rel_path:
            return "Chọn một tệp trước.", [], ""
        src = next((f for f in ck.find_files(rel_path) if f.rel_path == rel_path), None)
        if src is None:
            return "Không tìm thấy tệp.", [], ""
        rep = ck.build_report(src, preview=preview, store=engine.retriever.store,
                              chunk_max_tokens=int(max_tokens) if preview and max_tokens else None,
                              excel_rows_per_chunk=int(rows) if preview and rows else None)
        s = rep.stats
        head = (f"**{rep.rel_path}** · nguồn: `{rep.origin or 'chưa nạp'}` · {s['đoạn']} đoạn · token min/TB/max "
                f"{s['token_min']}/{s['token_tb']}/{s['token_max']} (giới hạn {settings.chunk_max_tokens}) · quá dài "
                f"{s['quá_dài']} · rất ngắn {s['rất_ngắn']} · nghi rác OCR {s['nghi_rác_OCR']} · trùng {s['trùng']}")
        if rep.settings_used:
            head += "\n\nTham số: " + ", ".join(f"`{k}={v}`" for k, v in rep.settings_used.items())
        if rep.infos:
            head += f"\n\nBáo cáo đầy đủ: `{ck.save_markdown(rep)}`"
        table = [[i.chunk.chunk_index, i.chunk.location, i.chunk.section_path, i.tokens, i.chars,
                  f"{i.noise:.0%}", ", ".join(i.flags), i.chunk.text] for i in rep.infos]
        return head, table, ""

    def dev_pick_chunk(table, evt: gr.SelectData):
        """Bấm vào một dòng -> hiện toàn văn đoạn đó bên dưới."""
        try:
            row = evt.index[0]
            data = table.values.tolist() if hasattr(table, "values") else table
            return f"Đoạn #{data[row][0]} – {data[row][1]} {data[row][2]}\n\n{data[row][-1]}"
        except Exception:  # noqa: BLE001
            return ""

    def dev_search(question: str, depts: list[str], top_n):
        if not (question or "").strip():
            return "Nhập câu hỏi.", []
        r = engine.retriever
        hits = r.retrieve(question, depts or None, top_n=int(top_n or settings.rerank_top_n))
        rows = trace_rows(r.last_trace, preview_chars=400)
        msg = (f"{len(rows)} ứng viên (RETRIEVE_TOP_K={settings.retrieve_top_k}) → giữ {len(hits)} đoạn "
               f"(top {int(top_n)}, ngưỡng rerank {settings.rerank_min_score}). Bảng sắp theo điểm rerank; "
               f"cột RRF = thứ hạng trước rerank.")
        if r.last_warning:
            msg = "⚠️ " + r.last_warning + "\n\n" + msg
        return msg, _cand_table(rows)

    def dev_traces():
        """Tab Trace: 50 lượt hỏi gần nhất (rỗng nếu tắt TRACE_ENABLED)."""
        if engine.traces is None:
            return []
        return [[t["id"], t["ts"], t.get("session"), t["question"],
                 t["standalone"] if t.get("standalone") != t["question"] else "",
                 ",".join(x["name"] for x in t.get("tools") or [])] for t in engine.traces.recent(50)]

    def dev_trace_detail(trace_id):
        """Văn bản chi tiết của một trace theo số."""
        from chatbot.trace import format_trace
        if engine.traces is None or not trace_id:
            return ""
        t = engine.traces.get(int(trace_id))
        return format_trace(t) if t else f"Không có trace #{trace_id}"

    def dev_pick_trace(table, evt: gr.SelectData):
        """Bấm một dòng trong danh sách trace -> hiện chi tiết."""
        try:
            data = table.values.tolist() if hasattr(table, "values") else table
            tid = int(data[evt.index[0]][0])
            return tid, dev_trace_detail(tid)
        except Exception:  # noqa: BLE001
            return gr.update(), gr.update()

    def dev_sql_run(db: str, sql: str):
        """Tab CSDL: chạy thử câu SELECT qua lớp guard + quyền chỉ-đọc, trả kết quả dạng chữ."""
        from chatbot.sql.db import run_query
        if not settings.sql_enabled:
            return "SQL đang tắt (SQL_ENABLED=false)."
        res = run_query(db, sql)
        return f"({res.seconds:.2f}s)\n{res.as_text()}"

    # ------------------------------------------------------------------ #
    # Bố cục
    # ------------------------------------------------------------------ #
    with gr.Blocks(title="Hỏi đáp tài liệu nội bộ") as app:
        gr.Markdown("## Hỏi đáp tài liệu nội bộ\nTrả lời dựa trên tài liệu trong thư mục Documents"
                    + (" và dữ liệu SQL Server" if settings.sql_enabled else "")
                    + ", có ghi nguồn [1], [2]... Chatbot nhớ các lượt hỏi trước trong cùng cuộc trò chuyện"
                    + (" và lưu lại để hôm sau hỏi tiếp." if stored else "."))
        # Mã người dùng lưu trong trình duyệt (localStorage) -> mở lại trang không phải gõ lại
        user_saved = gr.BrowserState("", storage_key="chatbot_user")
        conv_state = gr.State("")         # mã cuộc trò chuyện đang mở ("" = chưa có / cuộc mới)
        with gr.Tab("Hỏi đáp"):
            with gr.Row():
                with gr.Column(scale=1, min_width=230, visible=stored):
                    user_box = gr.Textbox(label="Mã người dùng", placeholder="ví dụ: quan.nd",
                                          info="Nhấn Enter để mở các cuộc trò chuyện đã lưu")
                    new_btn = gr.Button("➕ Cuộc trò chuyện mới")
                    conv_dd = gr.Radio([], label="Cuộc trò chuyện đã lưu (mới nhất trên cùng)")
                    gr.Markdown(f"<small>Lưu tối đa {settings.chat_retention_days} ngày; quá hạn sẽ bị vô hiệu "
                                f"hoá (không xoá).</small>")
                with gr.Column(scale=3):
                    chat = gr.Chatbot(height=560, label="Trò chuyện")
                    box = gr.Textbox(placeholder="Nhập câu hỏi rồi nhấn Enter...", show_label=False, autofocus=True)
                    with gr.Row():
                        send = gr.Button("Gửi", variant="primary")
                        clear = gr.Button("Xoá trò chuyện (bắt đầu lại)", visible=not stored)
                    with gr.Accordion("Chi tiết (dev)", open=False, visible=dev):
                        dev_info = gr.Markdown()
                        dev_cands = gr.Dataframe(headers=CAND_COLS, wrap=True, interactive=False,
                                                 label="Ứng viên của lần tìm đầu tiên (sắp theo điểm rerank)")
                with gr.Column(scale=2):
                    depts = gr.CheckboxGroup(departments, label="Chỉ tìm trong (bỏ trống = tất cả)")
                    sources = gr.Markdown(SOURCES_PLACEHOLDER, label="Nguồn")
                    gr.Markdown(f"<small>Model: {settings.llm_model} · Embedding: {settings.embed_model} "
                                f"({settings.where(settings.embed_url)}) · Rerank: "
                                f"{settings.rerank_model if settings.rerank_enabled else 'tắt'} · Nhớ "
                                f"{settings.memory_max_turns} lượt · SQL: "
                                f"{', '.join(settings.sql_database_list) if settings.sql_enabled else 'tắt'}</small>")

            # outs/ins: thứ tự phải khớp tham số vào / giá trị yield của hàm respond
            outs = [chat, box, sources, dev_info, dev_cands, conv_state, conv_dd]
            ins = [box, chat, depts, user_box, conv_state]
            box.submit(respond, ins, outs)
            send.click(respond, ins, outs)
            clear.click(lambda: ([], SOURCES_PLACEHOLDER, "", []), None, [chat, sources, dev_info, dev_cands])
            if stored:
                user_outs = [user_saved, conv_dd, conv_state, chat, sources]
                user_box.submit(on_user, [user_box], user_outs)
                # blur = rời ô nhập cũng nạp danh sách (không bắt buộc nhấn Enter)
                user_box.blur(on_user, [user_box], user_outs)
                conv_dd.input(on_pick, [user_box, conv_dd], [conv_state, chat, sources])
                new_btn.click(new_conversation, None, [conv_state, conv_dd, chat, sources, dev_info, dev_cands])
                # Mở trang: lấy mã người dùng đã nhớ -> nạp danh sách + mở cuộc gần nhất
                app.load(lambda u: (u, *on_user(u)[1:]), [user_saved],
                         [user_box, conv_dd, conv_state, chat, sources])

        if dev:
            with gr.Tab("Dev › Chia đoạn"):
                gr.Markdown("Xem một tài liệu đã được chia đoạn ra sao. **Chia thử** = chia lại ngay bằng cấu hình "
                            "hiện tại (+ giá trị thử bên dưới), KHÔNG ghi vào Qdrant – PDF scan cần OCR nên có thể "
                            "mất vài phút. Bấm một dòng để xem toàn văn đoạn.")
                with gr.Row():
                    pat = gr.Textbox(label="Lọc tên tệp", placeholder="ví dụ AVPE-0008, OT Plan", scale=2)
                    find = gr.Button("Tìm tệp", scale=0)
                file_dd = gr.Dropdown(label="Tệp", choices=[], interactive=True)
                with gr.Row():
                    preview = gr.Checkbox(label="Chia thử (preview)", value=False)
                    mt = gr.Number(label="Thử CHUNK_MAX_TOKENS", value=settings.chunk_max_tokens, precision=0)
                    rw = gr.Number(label="Thử EXCEL_ROWS_PER_CHUNK", value=settings.excel_rows_per_chunk, precision=0)
                    show = gr.Button("Xem cách chia", variant="primary")
                ck_info = gr.Markdown()
                ck_table = gr.Dataframe(headers=["#", "vị trí", "mục", "token", "ký tự", "nhiễu", "cảnh báo", "nội dung"],
                                        wrap=True, interactive=False, max_height=500)
                ck_full = gr.Textbox(label="Toàn văn đoạn đã chọn", lines=12)
                find.click(dev_find_files, [pat], [file_dd, ck_info])
                pat.submit(dev_find_files, [pat], [file_dd, ck_info])
                show.click(dev_show_chunks, [file_dd, preview, mt, rw], [ck_info, ck_table, ck_full])
                ck_table.select(dev_pick_chunk, [ck_table], [ck_full])

            with gr.Tab("Dev › Tìm kiếm & rerank"):
                gr.Markdown("Gõ câu hỏi để xem TOÀN BỘ ứng viên: thứ hạng sau tìm kết hợp (RRF), điểm reranker "
                            "(0–1) và đoạn nào được chọn đưa cho Qwen4, đoạn nào bị loại vì sao. Không gọi Qwen4.")
                with gr.Row():
                    sq = gr.Textbox(label="Câu hỏi", scale=3)
                    stop = gr.Number(label="Giữ top N", value=settings.rerank_top_n, precision=0, scale=0)
                    sbtn = gr.Button("Tìm", variant="primary", scale=0)
                s_info = gr.Markdown()
                s_table = gr.Dataframe(headers=CAND_COLS, wrap=True, interactive=False, max_height=600)
                sbtn.click(dev_search, [sq, depts, stop], [s_info, s_table])
                sq.submit(dev_search, [sq, depts, stop], [s_info, s_table])

            with gr.Tab("Dev › Trace"):
                gr.Markdown("Mỗi câu hỏi được ghi lại (data/traces.sqlite): câu viết lại, ứng viên, SQL, thời gian.")
                tr_reload = gr.Button("Tải lại danh sách")
                tr_table = gr.Dataframe(headers=["id", "thời gian", "phiên", "câu hỏi", "viết lại", "công cụ"],
                                        wrap=True, interactive=False, max_height=350)
                with gr.Row():
                    tr_id = gr.Number(label="Trace số", precision=0)
                    tr_show = gr.Button("Xem chi tiết")
                tr_detail = gr.Textbox(label="Chi tiết", lines=25)
                tr_reload.click(dev_traces, None, [tr_table])
                tr_show.click(dev_trace_detail, [tr_id], [tr_detail])
                tr_table.select(dev_pick_trace, [tr_table], [tr_id, tr_detail])

            if settings.sql_enabled:
                with gr.Tab("Dev › CSDL"):
                    gr.Markdown("Phần mô tả CSDL mà model nhận được (sửa ở `config/db_descriptions.yaml`, khởi động "
                                "lại để cập nhật), và ô chạy thử câu SELECT qua lớp bảo vệ (chỉ đọc).")
                    with gr.Row():
                        db_dd = gr.Dropdown(settings.sql_database_list, value=settings.sql_database_list[0], label="CSDL")
                        run_btn = gr.Button("Chạy", variant="primary")
                    sql_box = gr.Code(language="sql", label="Câu SELECT", value="SELECT TOP 10 * FROM ...")
                    sql_out = gr.Textbox(label="Kết quả", lines=12)
                    run_btn.click(dev_sql_run, [db_dd, sql_box], [sql_out])
                    with gr.Accordion("Mô tả CSDL gửi cho model", open=False):
                        schema_md = gr.Textbox(lines=25, show_label=False)
                    app.load(lambda: engine.sql_prompt(), None, [schema_md])
    return app


def launch(host: str = "127.0.0.1", port: int = 7860) -> None:
    """Dựng giao diện và chạy server web. Tự mở trình duyệt khi chỉ nghe ở 127.0.0.1."""
    app = build_app()
    # allowed_paths: cho phép Gradio phục vụ tệp trong Documents để bấm mở nguồn.
    # Chỉ thư mục này được phép, không lộ tệp nào khác trên máy.
    app.queue().launch(server_name=host, server_port=port, allowed_paths=[str(settings.docs_path)],
                       inbrowser=host == "127.0.0.1")
