"""
evaluate.py – Chạy bộ câu hỏi đánh giá (eval/questions.yaml) và chấm điểm tự động.

Lệnh:   chatbot eval                     (tìm kiếm + trả lời, chậm hơn)
        chatbot eval --retrieval-only    (chỉ đo tìm kiếm, nhanh)

Với mỗi câu hỏi, đo:
    - rank_before : đoạn đúng đầu tiên đứng thứ mấy trong 40 ứng viên TRƯỚC rerank
                    (None = không có trong 40 -> lỗi ở bước tìm kiếm / chia đoạn)
    - rank_after  : thứ hạng SAU rerank trong các đoạn đưa cho Qwen4
                    (None = bị rerank loại -> lỗi ở reranker / ngưỡng điểm)
    - contains    : câu trả lời có đủ các chuỗi must_contain không
    - cites_ok    : câu trả lời có trích một nguồn thuộc tệp đúng không
Kết quả chi tiết lưu ở data/eval/<thời gian>.json để so sánh giữa các lần chạy
(đổi model, cỡ đoạn, prompt... thì chạy lại và so).
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import yaml

from chatbot.config import PROJECT_ROOT, settings


def _norm(s: str) -> str:
    """Chuẩn hoá để so chuỗi: chữ thường, dấu phẩy thập phân -> dấu chấm, bỏ khoảng trắng."""
    return s.lower().replace(",", ".").replace(" ", "")


def _first_rank(hits, expected: list[str]) -> int | None:
    """Vị trí (1, 2, ...) của đoạn đầu tiên thuộc một trong các tệp/thư mục mong đợi."""
    exp = [e.lower().replace("\\", "/") for e in expected]
    for i, h in enumerate(hits, 1):
        if any(e in h.chunk.file_path.lower() for e in exp):
            return i
    return None


def run_eval(file: str, answer: bool = True) -> int:
    """
    Chạy toàn bộ câu hỏi trong tệp YAML, in từng dòng + tổng kết, lưu JSON vào data/eval/.
    answer=False: chỉ đo tìm kiếm. Trả về 0.
    """
    from chatbot.query.answer import QAEngine

    path = Path(file) if Path(file).is_absolute() else PROJECT_ROOT / file
    items = yaml.safe_load(path.read_text(encoding="utf-8"))
    engine = QAEngine()
    retr = engine.retriever
    results = []

    for it in items:
        q, expected = it["question"], it.get("expected_paths") or []
        t0 = time.time()
        # Tách 2 bước để đo riêng: cands = ứng viên TRƯỚC rerank (RRF), hits = SAU rerank + lọc ngưỡng
        cands = retr.candidates(q)
        hits = retr.rerank(q, list(cands))
        t_retr = time.time() - t0
        r = {
            "id": it["id"], "type": it.get("type", ""), "question": q, "has_expected": bool(expected),
            "rank_before": _first_rank(cands, expected) if expected else None,
            "rank_after": _first_rank(hits, expected) if expected else None,
            "top_files": [f"{h.chunk.file_name} {h.chunk.location}" for h in hits],
            "seconds_retrieval": round(t_retr, 2),
        }
        if answer:
            t1 = time.time()
            # Chạy đúng luồng thật (có thể gọi công cụ tìm thêm / SQL), dùng lại các đoạn vừa tìm
            ans = engine.ask(q, hits=hits, session="eval")
            r["seconds_answer"] = round(time.time() - t1, 2)
            r["answer"] = ans.text
            r["warnings"] = ans.warnings
            r["tools"] = [t["name"] for t in ans.tools]
            must = it.get("must_contain") or []
            # contains/cites_ok = None khi câu hỏi không khai báo tiêu chí (không tính vào tổng kết)
            r["contains"] = all(_norm(m) in _norm(ans.text) for m in must) if must else None
            r["cites_ok"] = _first_rank(ans.cited_hits, expected) is not None if expected else None
        results.append(r)
        _print_row(r, answer)

    _print_summary(results, answer)
    out = settings.data_path / "eval" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Lưu kèm cấu hình lúc chạy để về sau so sánh giữa các lần (đổi model, cỡ đoạn, ngưỡng...)
    meta = {"embed_model": settings.embed_model, "rerank_model": settings.rerank_model,
            "rerank_enabled": settings.rerank_enabled, "llm": settings.llm_model,
            "chunk_max_tokens": settings.chunk_max_tokens, "top_k": settings.retrieve_top_k,
            "top_n": settings.rerank_top_n, "min_score": settings.rerank_min_score}
    out.write_text(json.dumps({"config": meta, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nChi tiết: {out}")
    return 0


def _fmt(v) -> str:
    """Giá trị chấm -> chữ: None "-", True ✓, False ✗, còn lại (thứ hạng) in số. Kiểm True/False bằng `is` vì True == 1."""
    return "-" if v is None else ("✓" if v is True else "✗" if v is False else str(v))


def _print_row(r: dict, answer: bool) -> None:
    """In kết quả một câu hỏi (một dòng số liệu, kèm đoạn đầu câu trả lời nếu có chạy LLM)."""
    line = (f"Câu {r['id']:>3} | trước rerank: {_fmt(r['rank_before']):>3} | sau rerank: "
            f"{_fmt(r['rank_after']):>3} | {r['seconds_retrieval']:.1f}s")
    if answer:
        line += f" | đủ ý: {_fmt(r['contains'])} | trích đúng tệp: {_fmt(r['cites_ok'])} | {r['seconds_answer']:.1f}s"
    print(line)
    if answer:
        print("      " + r["answer"].replace("\n", "\n      ")[:800])


def _print_summary(results: list[dict], answer: bool) -> None:
    """In tổng kết số câu đạt từng tiêu chí."""
    # Chỉ tính phần tìm kiếm trên các câu CÓ tệp đáp án (câu "không có trong tài liệu" thì bỏ)
    with_exp = [r for r in results if r["has_expected"]]
    print("\n===== TỔNG KẾT =====")
    print(f"Tìm thấy tệp đúng trong {settings.retrieve_top_k} ứng viên : "
          f"{sum(r['rank_before'] is not None for r in with_exp)}/{len(with_exp)}")
    print(f"Tệp đúng còn lại sau rerank (top {settings.rerank_top_n}) : "
          f"{sum(r['rank_after'] is not None for r in with_exp)}/{len(with_exp)}")
    if answer:
        auto = [r for r in results if r["contains"] is not None]
        print(f"Câu trả lời đủ ý (chấm tự động)       : {sum(r['contains'] for r in auto)}/{len(auto)}")
        cited = [r for r in results if r["cites_ok"] is not None]
        print(f"Trích dẫn đúng tệp                     : {sum(r['cites_ok'] for r in cited)}/{len(cited)}")
