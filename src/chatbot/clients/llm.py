"""
clients/llm.py – Gọi Qwen4 (Strata, trên máy chạy Qwen4) để viết câu trả lời.

Strata cung cấp API giống hệt OpenAI ở địa chỉ .../v1, nên ta dùng luôn thư viện
`openai` chính thức, chỉ đổi base_url và api_key.

Đã kiểm tra trên server thật (16/12/2026):
    - `reasoning_effort="off"` tắt chế độ suy nghĩ -> trả lời nhanh hơn ~5 lần.
    - Strata hiện KHÔNG nhận ảnh (/health trả "images": false). Muốn gửi ảnh
      phải khởi động lại Strata với cờ --vision.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass

from openai import OpenAI

from chatbot.config import settings


@dataclass
class ToolCall:
    """Một lần model yêu cầu gọi công cụ (ví dụ run_sql với tham số database, sql)."""

    id: str
    name: str
    arguments: str          # chuỗi JSON model sinh ra

    def args(self) -> dict:
        """Tham số dạng dict. Model viết JSON hỏng -> trả {} (công cụ sẽ báo lỗi cho model sửa)."""
        try:
            v = json.loads(self.arguments or "{}")
            return v if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}

    def to_message(self) -> dict:
        """Dạng để ghi lại vào lịch sử hội thoại gửi cho model (chuẩn OpenAI)."""
        return {"id": self.id, "type": "function", "function": {"name": self.name, "arguments": self.arguments}}


class LLMClient:
    """Bọc gọn các lệnh gọi Qwen4 để phần còn lại của chương trình không cần biết chi tiết API."""

    def __init__(self) -> None:
        # Thư viện openai chỉ là "khách HTTP"; server thật là Strata nên api_key chỉ là chỗ điền cho đủ
        self.client = OpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key or "none",
            timeout=300,       # câu trả lời dài có thể mất vài chục giây
            max_retries=1,
        )
        self.model = settings.llm_model

    def _params(self) -> dict:
        """Tham số sinh chữ dùng chung cho cả gọi thường và gọi stream."""
        extra: dict = {"top_k": settings.llm_top_k}
        effort = settings.llm_reasoning_effort.strip().lower()
        if effort:
            # Cách 1: tham số reasoning_effort (Qwen4 hỗ trợ off/low/high/xhigh)
            extra["reasoning_effort"] = effort
        if effort == "off":
            # Cách 2 (dự phòng): báo cho chat template tắt suy nghĩ.
            # Gửi cả hai để chắc chắn tắt, dù server hiểu cách nào.
            extra["chat_template_kwargs"] = {"enable_thinking": False}
        return dict(
            model=self.model,
            temperature=settings.llm_temperature,
            top_p=settings.llm_top_p,
            presence_penalty=settings.llm_presence_penalty,
            max_tokens=settings.llm_max_tokens,
            # extra_body: các tham số không có trong chuẩn OpenAI, SDK gửi nguyên văn
            extra_body=extra,
        )

    def complete(self, messages: list[dict], temperature: float = 0.0, max_tokens: int = 256) -> str:
        """
        Gọi ngắn, ít sáng tạo (temperature 0) – dùng cho việc phụ như viết lại
        câu hỏi nối tiếp thành câu hỏi đầy đủ.
        """
        p = self._params()
        p.update(temperature=temperature, max_tokens=max_tokens, presence_penalty=0.0)
        resp = self.client.chat.completions.create(messages=messages, **p)
        return (resp.choices[0].message.content or "").strip()

    def stream_events(self, messages: list[dict], tools: list[dict] | None = None) -> Iterator[tuple[str, object]]:
        """
        Gửi hội thoại (có thể kèm danh sách công cụ) và trả về lần lượt:
            ("text", "mẩu chữ")          – chữ model đang viết, hiện dần lên giao diện
            ("tool_calls", [ToolCall])   – (cuối cùng, nếu có) model muốn gọi công cụ
        Khi stream, tham số của lệnh gọi công cụ đến thành nhiều mẩu nhỏ, phải
        ghép lại theo chỉ số (index) của từng lệnh.
        """
        # tool_choice="auto": model tự quyết trả lời luôn hay gọi công cụ; không có tools thì không gửi gì
        extra = {"tools": tools, "tool_choice": "auto"} if tools else {}
        stream = self.client.chat.completions.create(messages=messages, stream=True, **extra, **self._params())
        calls: dict[int, ToolCall] = {}
        for event in stream:
            if not event.choices:   # mẩu không chứa lựa chọn nào (ví dụ mẩu thống kê cuối) -> bỏ qua
                continue
            delta = event.choices[0].delta
            if delta.content:
                yield "text", delta.content
            # Mỗi mẩu chỉ mang một đoạn của tên/tham số; ghép nối dần theo tc.index
            for tc in delta.tool_calls or []:
                c = calls.setdefault(tc.index, ToolCall(id="", name="", arguments=""))
                if tc.id:
                    c.id = tc.id
                if tc.function and tc.function.name:
                    c.name += tc.function.name
                if tc.function and tc.function.arguments:
                    c.arguments += tc.function.arguments
        if calls:
            out = [calls[i] for i in sorted(calls)]
            for i, c in enumerate(out):
                c.id = c.id or f"call_{i}"
            yield "tool_calls", out

    def chat(self, messages: list[dict]) -> str:
        """Gửi hội thoại, chờ trả lời đầy đủ rồi trả về chuỗi văn bản."""
        resp = self.client.chat.completions.create(messages=messages, **self._params())
        return resp.choices[0].message.content or ""

    def chat_stream(self, messages: list[dict]) -> Iterator[str]:
        """
        Gửi hội thoại và trả về TỪNG MẨU chữ ngay khi model sinh ra.
        Dùng cho giao diện để người dùng thấy chữ hiện dần, không phải chờ.
        """
        stream = self.client.chat.completions.create(messages=messages, stream=True, **self._params())
        for event in stream:
            if not event.choices:
                continue
            piece = event.choices[0].delta.content
            if piece:
                yield piece

    def health(self) -> dict:
        """Kiểm tra server còn sống: liệt kê model đang nạp."""
        models = self.client.models.list()
        return {"ok": True, "models": [m.id for m in models.data]}
