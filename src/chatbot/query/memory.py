"""
query/memory.py – Bộ nhớ hội thoại: giúp chatbot hiểu câu hỏi NỐI TIẾP.

Ví dụ:
    Lượt 1: "Nguyễn Đức Quân là ai?"               -> trả lời thông tin
    Lượt 2: "Thời gian OT của anh ấy tháng này?"   -> "anh ấy" = Nguyễn Đức Quân

Có HAI cơ chế, bổ trợ nhau:

1. VIẾT LẠI CÂU HỎI (rewrite) – quan trọng nhất
   Việc TÌM KIẾM (embedding + BM25) chỉ nhìn thấy câu hỏi. Câu "thời gian OT
   của anh ấy" không chứa chữ "Nguyễn Đức Quân" nên sẽ tìm sai. Vì vậy trước khi
   tìm, ta nhờ Qwen4 viết lại câu hỏi thành câu ĐẦY ĐỦ, tự hiểu được
   (prompt ở prompts/rewrite_vi.txt):
       "Thời gian OT của Nguyễn Đức Quân tháng này là bao nhiêu?"
   Câu viết lại này dùng để tìm tài liệu. Tắt bằng MEMORY_REWRITE=false.

2. GỬI KÈM LỊCH SỬ khi viết câu trả lời
   MEMORY_MAX_TURNS lượt hỏi–đáp gần nhất được gửi kèm cho model, mỗi câu trả
   lời cũ cắt còn MEMORY_MAX_ANSWER_CHARS ký tự và bỏ phần "Nguồn", bỏ số [n]
   (số [n] cũ chỉ tới nguồn của lượt trước, giữ lại sẽ làm model trích nhầm).
   Câu trả lời cũ nào lấy số liệu từ SQL được chú thích thêm câu SQL đã chạy
   (tra trong trace): nếu không, model thấy lượt trước "trả lời có số mà không
   cần công cụ" và bắt chước – BỊA số cho câu hỏi tiếp theo (đã gặp khi đo
   bằng chatbot eval-chat). Có chú thích, model biết phải tra lại CSDL và dùng lại
   được điều kiện cũ (khoảng ngày, mã trạm...).

Bộ nhớ lưu tối đa bao nhiêu?
    - Có lưu vào SQL Server (CHAT_STORE_ENABLED=true, xem chatbot/chat/): mọi lượt
      được lưu vĩnh viễn (tới khi hết hạn thì bị vô hiệu hoá, không xoá). Model
      nhận MEMORY_MAX_TURNS lượt gần nhất (mặc định 10) nguyên văn + 1 bản TÓM
      TẮT các lượt cũ hơn (tự cập nhật sau mỗi lượt, xem chat/summary.py).
    - Không lưu (Open WebUI, CLI không có --user): lịch sử nằm ở giao diện và
      được gửi lên mỗi lần hỏi; chỉ dùng MEMORY_MAX_TURNS lượt gần nhất.
    Ước lượng: 10 lượt × (câu hỏi + 1500 ký tự trả lời) ≈ 6–7 nghìn token, nhỏ
    so với 64K của Qwen4.

Kiểm tra bộ nhớ có tốt không: xem docs/HUONG_DAN.md, mục "Bộ nhớ hội thoại"
(chatbot chat --debug, chatbot eval-chat, chatbot traces).
"""

from __future__ import annotations

import logging
import re

from chatbot.clients.llm import LLMClient
from chatbot.config import PROJECT_ROOT, settings

log = logging.getLogger(__name__)

_CITE_RE = re.compile(r"\s?\[\d+\]")   # "[3]" kèm khoảng trắng đứng trước (nếu có)
# Câu trả lời trong lịch sử có thể kèm phần nguồn (API cho Open WebUI nối vào cuối),
# cảnh báo, hoặc khối chi tiết dev -> cắt bỏ trước khi đưa lại cho model.
_FOOTER_MARKERS = ("\n---\n**Nguồn", "\n\n---\n", "\n> ⚠️", "\n⚠️", "\n> ℹ️")

# Prompt viết lại câu hỏi: sửa trong prompts/rewrite_vi.txt (không cần sửa code)
REWRITE_SYSTEM = (PROJECT_ROOT / "prompts" / "rewrite_vi.txt").read_text(encoding="utf-8")


def text_of(content) -> str:
    """
    Lấy phần chữ của một tin nhắn. Mỗi giao diện gửi một kiểu:
        "chuỗi"                                     (OpenAI cơ bản, CLI)
        [{"type": "text", "text": "..."}, ...]      (Open WebUI, Gradio 6)
        {"text": "..."} hoặc component Gradio       (một số phiên bản Gradio)
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return str(content.get("text") or content.get("content") or "")
    if isinstance(content, (list, tuple)):
        return " ".join(text_of(p) for p in content if not (isinstance(p, dict) and p.get("type") not in (None, "text")))
    return str(getattr(content, "text", "") or "")


def strip_footer(text: str) -> str:
    """Bỏ phần "Nguồn" / cảnh báo mà giao diện hoặc API nối vào cuối câu trả lời."""
    for m in _FOOTER_MARKERS:
        i = text.find(m)
        if i > 0:   # i > 0: dấu hiệu ở đầu chuỗi thì giữ lại, tránh cắt hết nội dung
            text = text[:i]
    return text.strip()


def clean_answer(text: str, max_chars: int) -> str:
    """Câu trả lời cũ -> bỏ phần nguồn/cảnh báo, bỏ số [n], cắt độ dài."""
    text = _CITE_RE.sub("", strip_footer(text)).strip()
    # Cắt dài thì thay ký tự cuối bằng "…" để tổng vẫn đúng max_chars
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


def trim_history(messages: list[dict] | None, max_turns: int | None = None,
                 max_answer_chars: int | None = None) -> list[dict]:
    """
    Chuẩn hoá lịch sử từ giao diện thành [{"role": "user"/"assistant", "content": str}, ...]
    chỉ gồm max_turns lượt GẦN NHẤT. Bỏ tin nhắn hệ thống, tin rỗng, tin trạng
    thái ("Đang tìm...") và câu trả lời lỗi.
    """
    max_turns = settings.memory_max_turns if max_turns is None else max_turns
    max_answer_chars = max_answer_chars or settings.memory_max_answer_chars
    if not messages or max_turns <= 0:
        return []
    out: list[dict] = []
    for m in messages:   # m có thể là dict hoặc đối tượng có thuộc tính role/content (tuỳ giao diện)
        role = m.get("role") if isinstance(m, dict) else getattr(m, "role", None)
        content = m.get("content") if isinstance(m, dict) else getattr(m, "content", None)
        if role not in ("user", "assistant"):
            continue
        text = text_of(content).strip()
        if role == "assistant":
            if not text or text.startswith(("Lỗi:", "🔎", "⏳")):
                continue
            note = m.get("note", "") if isinstance(m, dict) else ""
            text = clean_answer(text, max_answer_chars)
            if note:
                # Chú thích (ví dụ câu SQL đã dùng) đặt ĐẦU để không bị cắt mất
                text = f"{note}\n{text}"
        if not text:
            continue
        # Hai tin cùng vai liền nhau (ví dụ câu hỏi bị lỗi không có trả lời) -> giữ tin sau
        if out and out[-1]["role"] == role:
            out[-1] = {"role": role, "content": text}
        else:
            out.append({"role": role, "content": text})
    # Lịch sử phải kết thúc bằng câu trả lời (câu hỏi hiện tại được truyền riêng)
    while out and out[-1]["role"] == "user":
        out.pop()
    # Giữ max_turns cặp (user, assistant) cuối
    keep = out[-2 * max_turns:]   # 1 lượt = 2 tin (hỏi + đáp)
    # Cắt có thể rơi vào giữa cặp -> bỏ tin assistant mồ côi ở đầu để lịch sử bắt đầu bằng user
    while keep and keep[0]["role"] != "user":
        keep = keep[1:]
    return keep


# Tiền tố chú thích câu SQL gắn vào câu trả lời cũ; dùng chung để nhận biết/tách chú thích
# (answer.sql_note tạo ra, format_history tách ra). Đổi chuỗi này phải đổi cả hai nơi dùng.
SQL_NOTE_PREFIX = "(Số liệu của câu trả lời này lấy bằng run_sql"


def format_history(history: list[dict], answer_chars: int = 600) -> str:
    """
    Lịch sử dạng chữ cho prompt viết lại câu hỏi. Chú thích SQL (nếu có) được
    chuyển xuống SAU câu trả lời: viết lại cần nhất là tên/mã trong câu trả lời
    (ví dụ "ST-03"), không để câu SQL dài chiếm hết số ký tự cho phép.
    """
    lines = []
    for m in history:
        if m["role"] == "user":
            lines.append(f"Người dùng: {m['content']}")
            continue
        text, note = m["content"], ""
        if text.startswith(SQL_NOTE_PREFIX):
            note, _, text = text.partition("\n")   # dòng đầu = chú thích, phần còn lại = câu trả lời
        lines.append(f"Trợ lý: {clean_answer(text, answer_chars)}")
        if note:
            lines.append(f"   {note[:400]}")   # giới hạn 400 ký tự cho chú thích
    return "\n".join(lines)


def rewrite_question(llm: LLMClient, history: list[dict], question: str, summary: str = "") -> str:
    """
    Viết lại câu hỏi nối tiếp thành câu hỏi độc lập. Không có lịch sử (và không
    có tóm tắt), tắt MEMORY_REWRITE, hoặc gọi model lỗi -> trả nguyên câu hỏi.
    `summary`: tóm tắt các lượt cũ hơn lịch sử (khi hội thoại dài hơn MEMORY_MAX_TURNS lượt).
    """
    if not (history or summary) or not settings.memory_rewrite:
        return question
    ctx = f"TÓM TẮT PHẦN ĐẦU CUỘC TRÒ CHUYỆN:\n{summary.strip()}\n\n" if summary else ""
    hist = format_history(history) if history else "(không có)"
    msgs = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": f"{ctx}LỊCH SỬ GẦN NHẤT:\n{hist}\n\nCÂU HỎI MỚI: {question}\n\nCâu hỏi viết lại:"},
    ]
    try:
        out = llm.complete(msgs, temperature=0.0, max_tokens=200)
    except Exception as e:  # noqa: BLE001 – viết lại lỗi thì dùng câu gốc, không làm hỏng câu trả lời
        log.warning("Viết lại câu hỏi lỗi (%s), dùng câu gốc", e)
        return question
    # Chỉ lấy dòng đầu; nếu rỗng hoặc dài bất thường (so với câu gốc) thì coi như model trả sai -> dùng câu gốc
    # Model đôi khi thêm tiền tố / ngoặc kép -> dọn
    out = out.strip().splitlines()[0].strip() if out.strip() else ""
    out = re.sub(r"^(câu hỏi( viết lại| độc lập)?\s*:\s*)", "", out, flags=re.IGNORECASE).strip().strip('"“”\'')
    if not out or len(out) > 3 * len(question) + 300:
        return question
    return out
