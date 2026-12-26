"""
evaluate_chat.py – Đánh giá hội thoại NHIỀU LƯỢT (eval/conversations.yaml).

Lệnh:   chatbot eval-chat
        chatbot eval-chat --only C3        (chỉ chạy một hội thoại)

Trả lời câu hỏi "chatbot có nhớ hội thoại tốt không?" bằng con số:
    - Viết lại đúng : câu hỏi nối tiếp ("anh ấy", "trạm đó") được viết lại có
                      chứa đúng tên/mã từ lượt trước (rewrite_must_contain).
    - Đủ ý         : câu trả lời chứa các chuỗi bắt buộc.
    - Trích đúng tệp: câu trả lời trích dẫn tệp mong đợi.
    - Dùng SQL đúng : model có/không gọi run_sql như mong đợi.
Kết quả chi tiết lưu ở data/eval/chat-<thời gian>.json. Mỗi lượt cũng được
ghi trace (phiên "eval-chat-<id>") -> xem lại bằng "chatbot traces".

Khi một lượt sai:
    - Sai ở "viết lại"  -> sửa REWRITE_SYSTEM trong query/memory.py, hoặc tăng
                           MEMORY_MAX_TURNS nếu ngữ cảnh nằm ở lượt xa.
    - Viết lại đúng mà trả lời sai -> lỗi ở tìm kiếm / SQL: xem trace của lượt đó.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import yaml

from chatbot.config import PROJECT_ROOT, settings


def _norm(s: str) -> str:
    """Chuẩn hoá để so chuỗi (chữ thường, "," -> ".", bỏ khoảng trắng); giống evaluate._norm."""
    return s.lower().replace(",", ".").replace(" ", "")


def _check(turn: dict, ans) -> dict:
    """Chấm một lượt. Mỗi tiêu chí: True/False, hoặc None nếu lượt không yêu cầu."""
    # Chỉ tiêu chí nào lượt khai báo mới có khoá trong kết quả -> tổng kết không đếm lượt không yêu cầu
    r: dict = {}
    if turn.get("rewrite_must_contain"):
        r["rewrite_ok"] = all(_norm(x) in _norm(ans.standalone) for x in turn["rewrite_must_contain"])
    if turn.get("must_contain"):
        r["contains_ok"] = all(_norm(x) in _norm(ans.text) for x in turn["must_contain"])
    # must_contain: phải có TẤT CẢ chuỗi; must_contain_any: chỉ cần MỘT trong số đó
    if turn.get("must_contain_any"):
        r["contains_any_ok"] = any(_norm(x) in _norm(ans.text) for x in turn["must_contain_any"])
    if turn.get("expect_files"):
        exp = [e.lower() for e in turn["expect_files"]]
        r["files_ok"] = any(any(e in h.chunk.file_path.lower() for e in exp) for h in ans.cited_hits)
    # expect_sql: true/false -> so với việc model có gọi công cụ run_sql hay không (kiểm "không dùng SQL khi không cần")
    if "expect_sql" in turn:
        used = any(t["name"] == "run_sql" for t in ans.tools)
        r["sql_ok"] = used == bool(turn["expect_sql"])
    return r


def run_eval_chat(file: str, only: str | None = None) -> int:
    """
    Chạy các hội thoại trong tệp YAML: mỗi hội thoại là chuỗi lượt, history tích luỹ như chat thật.
    `only` = chỉ chạy hội thoại có id này. Trả về 0.
    """
    from chatbot.query.answer import QAEngine

    path = Path(file) if Path(file).is_absolute() else PROJECT_ROOT / file
    convs = yaml.safe_load(path.read_text(encoding="utf-8"))
    if only:
        convs = [c for c in convs if str(c["id"]) == only]
    engine = QAEngine()
    results = []

    for conv in convs:
        print(f"\n===== {conv['id']}: {conv.get('name', '')} =====")
        history: list[dict] = []   # mỗi hội thoại bắt đầu với lịch sử rỗng
        for i, turn in enumerate(conv["turns"], 1):
            q = turn["q"]
            ans = engine.ask(q, history=history, session=f"eval-chat-{conv['id']}")
            checks = _check(turn, ans)
            row = {"conv": conv["id"], "turn": i, "question": q, "standalone": ans.standalone,
                   "answer": ans.text, "tools": ans.tools, "warnings": ans.warnings,
                   "timings": {k: round(v, 2) for k, v in ans.timings.items()},
                   "trace_id": ans.trace_id, **checks}
            results.append(row)
            # Thêm lượt này vào lịch sử để lượt sau có thể hỏi nối tiếp ("anh ấy", "trạm đó"...)
            history += [{"role": "user", "content": q}, {"role": "assistant", "content": ans.text}]

            marks = " ".join(f"{k.replace('_ok', '')}:{'✓' if v else '✗'}" for k, v in checks.items())
            print(f"\nLượt {i}: {q}")
            if ans.standalone != q:
                print(f"  viết lại -> {ans.standalone}")
            for t in ans.tools:
                if t["name"] == "run_sql":
                    res = t.get("result") or {}
                    print(f"  SQL [{res.get('database')}]: {' '.join(res.get('sql', '').split())[:160]}"
                          + (f"  => LỖI {res['error'][:100]}" if res.get("error") else f"  => {res.get('row_count')} dòng"))
                else:
                    print(f"  {t['name']}: {json.dumps(t.get('args'), ensure_ascii=False)}")
            print(f"  {marks or '(không có tiêu chí chấm)'}  | {ans.timings.get('tổng', 0):.1f}s | trace #{ans.trace_id}")
            print("  " + ans.text.replace("\n", "\n  ")[:600])

    # Tổng kết
    print("\n===== TỔNG KẾT =====")
    for key, label in (("rewrite_ok", "Viết lại câu hỏi đúng ngữ cảnh"), ("contains_ok", "Câu trả lời đủ ý"),
                       ("contains_any_ok", "Câu trả lời có ý chính"), ("files_ok", "Trích dẫn đúng tệp"),
                       ("sql_ok", "Dùng SQL đúng lúc")):
        vals = [r[key] for r in results if key in r]
        if vals:
            print(f"{label:<32}: {sum(vals)}/{len(vals)}")

    out = settings.data_path / "eval" / f"chat-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"llm": settings.llm_model, "memory_max_turns": settings.memory_max_turns,
            "memory_rewrite": settings.memory_rewrite, "agent_max_steps": settings.agent_max_steps,
            "sql_enabled": settings.sql_enabled}
    out.write_text(json.dumps({"config": meta, "results": results}, ensure_ascii=False, indent=2, default=str),
                   encoding="utf-8")
    print(f"\nChi tiết: {out}")
    return 0
