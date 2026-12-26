"""
chat/summary.py – Tự tóm tắt các lượt hội thoại CŨ.

Ý tưởng ("cửa sổ trượt + tóm tắt"):
    Cuộc trò chuyện có T lượt, giữ nguyên văn N = MEMORY_MAX_TURNS lượt gần nhất.
    Các lượt 1 .. T−N được gộp dần vào một bản tóm tắt (cột Summary).
    SummarizedTurns = S nghĩa là Summary đã bao gồm lượt 1..S.

    Sau mỗi lượt mới, nếu T − N > S (có lượt vừa "rơi" ra khỏi cửa sổ) thì:
        Summary mới = Qwen4( Summary cũ + các lượt S+1 .. T−N )
    -> mỗi lượt chỉ tốn thêm 1 lần gọi model ngắn (vài giây), chạy NỀN sau khi
       đã trả lời người dùng, nên người dùng không phải chờ.

Khi hỏi, model nhận: Summary (trong system prompt) + N lượt gần nhất nguyên văn.
Prompt tóm tắt: prompts/summary_vi.txt (sửa không cần đổi code).
"""

from __future__ import annotations

import logging

from chatbot.clients.llm import LLMClient
from chatbot.config import PROJECT_ROOT
from chatbot.query.memory import clean_answer

log = logging.getLogger(__name__)

# Prompt hệ thống cho việc tóm tắt, đọc một lần khi nạp module
SUMMARY_SYSTEM = (PROJECT_ROOT / "prompts" / "summary_vi.txt").read_text(encoding="utf-8")
SUMMARY_MAX_CHARS = 2500       # tóm tắt dài hơn thì cắt (tránh phình prompt theo thời gian)


def turns_to_summarize(turn_count: int, summarized_turns: int, keep_turns: int) -> tuple[int, int] | None:
    """
    Các lượt cần gộp vào tóm tắt: (từ lượt, đến lượt) hoặc None nếu chưa cần.
    Ví dụ giữ 10 lượt: có 12 lượt, đã tóm tắt 0 -> (1, 2); đã tóm tắt 2 -> None.
    """
    upto = turn_count - max(0, keep_turns)      # lượt cuối cùng đã rơi khỏi cửa sổ giữ nguyên văn
    if upto <= summarized_turns:
        return None
    return summarized_turns + 1, upto


def format_turns(messages: list[dict], answer_chars: int = 1200) -> str:
    """Các tin nhắn -> chữ cho prompt tóm tắt (kèm ghi chú CSDL nếu câu trả lời lấy số từ SQL)."""
    lines = []
    for m in messages:
        if m["role"] == "user":
            lines.append(f"[Lượt {m['turn']}] Người dùng: {m['content']}")
        else:
            # Ghi chú CSDL giúp tóm tắt nhớ "số này lấy từ SQL" (cần tra lại khi dùng)
            dbs = sorted({s.get("database") for s in (m.get("meta") or {}).get("sql") or [] if s.get("database")})
            tag = f" (số liệu từ CSDL {', '.join(dbs)})" if dbs else ""
            lines.append(f"[Lượt {m['turn']}] Trợ lý{tag}: {clean_answer(m['content'], answer_chars)}")
    return "\n".join(lines)


def summarize(llm: LLMClient, old_summary: str, messages: list[dict]) -> str:
    """Gộp tóm tắt cũ với các lượt mới -> tóm tắt mới. Lỗi thì ném ra (bên gọi sẽ thử lại lần sau)."""
    user = (f"TÓM TẮT CŨ:\n{old_summary.strip() or '(chưa có)'}\n\n"
            f"CÁC LƯỢT MỚI CẦN ĐƯA VÀO TÓM TẮT:\n{format_turns(messages)}\n\nBản tóm tắt mới:")
    # temperature=0: tóm tắt cần ổn định, không sáng tạo
    out = llm.complete([{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}],
                       temperature=0.0, max_tokens=700).strip()
    if not out:          # rỗng mà lưu lại sẽ làm mất ngữ cảnh cũ -> coi là lỗi, lần sau thử lại
        raise ValueError("model trả về tóm tắt rỗng")
    return out if len(out) <= SUMMARY_MAX_CHARS else out[: SUMMARY_MAX_CHARS - 1] + "…"
