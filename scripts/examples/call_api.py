r"""
call_api.py – Ví dụ ĐẦY ĐỦ gọi REST API của chatbot (/api/v1) bằng Python.

Dùng để:
  - thử API sau khi chạy "chatbot api" (kiểm tra khoá/token, xem dữ liệu trả về);
  - làm mẫu để chép vào chương trình của bạn (lớp ChatbotClient bên dưới).

Chạy (trên bất kỳ máy nào có Python + httpx; máy chatbot đã có sẵn trong .venv):
    .\.venv\Scripts\python scripts\examples\call_api.py

Sửa các biến trong khối "CẤU HÌNH" trước khi chạy. Script làm lần lượt:
    1. GET  /health                         dịch vụ có chạy không
    2. GET  /me                             khoá/token có hợp lệ không, ai đang gọi
    3. POST /ask                            hỏi một câu KHÔNG lưu (tự gửi lịch sử)
    4. POST /conversations                  tạo cuộc trò chuyện mới (có lưu)
    5. POST /conversations/{id}/messages    hỏi (chờ trả lời xong)
    6. POST /conversations/{id}/messages    hỏi tiếp, stream – chữ hiện dần
    7. GET  /conversations/{id}             xem lại toàn bộ tin nhắn
    8. PATCH /conversations/{id}            đổi tiêu đề
    9. GET  /conversations                  danh sách cuộc trò chuyện
   10. POST /conversations/{id}/disable     vô hiệu hoá (chỉ khi DISABLE_AT_END = True)

Hướng dẫn chi tiết từng tham số: docs/HUONG_DAN.md, mục 4.
"""

from __future__ import annotations

import json
import sys

import httpx

# ============================== CẤU HÌNH ======================================
# Địa chỉ API: máy chạy "chatbot api" + cổng (mặc định 8090), kết thúc bằng /api/v1
API_URL = "http://127.0.0.1:8090/api/v1"

# Chế độ xác thực của API (API_AUTH_MODE trong .env của máy chatbot):
#   "api_key"     -> AUTH_TOKEN = RAG_API_KEY (để "" nếu .env không đặt RAG_API_KEY);
#                    BẮT BUỘC gửi USER_ID (mã người dùng do chương trình của bạn quản lý)
#   "app_session" -> AUTH_TOKEN = token đăng nhập của app desktop (bảng AuthSessions);
#                    USER_ID bị API bỏ qua (lấy từ token)
AUTH_MODE = "api_key"
AUTH_TOKEN = ""
USER_ID = "quan.nd"

# Câu hỏi thử
QUESTION_1 = "Tuần trước trạm kiểm tra nhãn nào có tỉ lệ NG cao nhất?"
QUESTION_2 = "Lỗi ở trạm đó chủ yếu là lỗi gì?"          # hỏi tiếp – dùng ngữ cảnh câu 1

# Chỉ tìm tài liệu trong các thư mục cấp 1 này của Documents (None = tìm tất cả)
DEPARTMENTS: list[str] | None = None

DISABLE_AT_END = False    # True = vô hiệu hoá cuộc trò chuyện thử ở bước cuối
TIMEOUT_SECONDS = 300     # câu hỏi cần tra SQL nhiều lần có thể mất 1–2 phút
# ==============================================================================


class ApiError(Exception):
    """Lỗi HTTP từ API: status = mã HTTP, detail = thông báo tiếng Việt của API."""

    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status, self.detail = status, detail


class ChatbotClient:
    """
    Lớp gọi REST API của chatbot – có thể chép nguyên vào chương trình của bạn.

    Mỗi hàm tương ứng một endpoint. Lỗi HTTP (4xx/5xx) -> ném ApiError với
    mã và thông báo của API (ví dụ 410 "Cuộc trò chuyện đã bị vô hiệu hoá").
    """

    def __init__(self, base_url: str, token: str = "", user_id: str | None = None,
                 timeout: float = 300):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/") + "/", headers=headers, timeout=timeout)
        # Chế độ api_key: mọi yêu cầu có user_id; app_session: API bỏ qua giá trị này
        self.user_id = user_id

    # ---------------- tiện ích ----------------
    def _call(self, method: str, path: str, **kw) -> dict:
        """Gửi yêu cầu, trả JSON; lỗi -> ApiError (lấy "detail" trong JSON lỗi của API)."""
        r = self.http.request(method, path, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ApiError(r.status_code, json.dumps(detail, ensure_ascii=False) if not isinstance(detail, str) else detail)
        return r.json()

    def _uid(self, body: dict | None = None) -> dict:
        """Thêm user_id (nếu có) vào thân JSON / tham số URL."""
        d = dict(body or {})
        if self.user_id:
            d["user_id"] = self.user_id
        return d

    # ---------------- endpoint ----------------
    def health(self) -> dict:
        """GET /health – không cần khoá."""
        return self._call("GET", "health")

    def me(self) -> dict:
        """GET /me – ai đang gọi; 401 nếu khoá/token sai."""
        return self._call("GET", "me")

    def ask(self, question: str, history: list[dict] | None = None,
            departments: list[str] | None = None) -> dict:
        """POST /ask – hỏi một câu, KHÔNG lưu. history: [{"role": "user"|"assistant", "content": "..."}]."""
        return self._call("POST", "ask", json={"question": question, "history": history or [],
                                                "departments": departments})

    def create_conversation(self, title: str | None = None, channel: str = "api") -> dict:
        """POST /conversations – tạo cuộc trò chuyện mới; trả về thông tin cuộc (có "id")."""
        return self._call("POST", "conversations", json=self._uid({"title": title, "channel": channel}))

    def list_conversations(self, include_disabled: bool = False, limit: int = 50) -> list[dict]:
        """GET /conversations – danh sách cuộc của người dùng, mới hoạt động nhất trước."""
        params = self._uid({"include_disabled": include_disabled, "limit": limit})
        return self._call("GET", "conversations", params=params)["items"]

    def get_conversation(self, conv_id: str, last_turns: int | None = None) -> dict:
        """GET /conversations/{id} – {"conversation": {...}, "messages": [...]}."""
        params = self._uid({"last_turns": last_turns} if last_turns else {})
        return self._call("GET", f"conversations/{conv_id}", params=params)

    def send(self, conv_id: str, question: str, departments: list[str] | None = None) -> dict:
        """POST /conversations/{id}/messages – hỏi tiếp, chờ trả lời xong (có lưu, có nhớ ngữ cảnh)."""
        body = self._uid({"question": question, "departments": departments})
        return self._call("POST", f"conversations/{conv_id}/messages", json=body)

    def send_stream(self, conv_id: str, question: str, departments: list[str] | None = None,
                    on_status=print, on_text=None) -> dict:
        """
        Như send() nhưng stream (Server-Sent Events): chữ hiện dần.
        on_status(text): dòng trạng thái ("🔎 Đang tìm trong tài liệu...")
        on_text(full_text): gọi mỗi khi câu trả lời thay đổi, nhận TOÀN BỘ chữ hiện có
        Trả về kết quả cuối cùng (giống send()).
        """
        body = self._uid({"question": question, "departments": departments, "stream": True})
        answer, final = "", None
        with self.http.stream("POST", f"conversations/{conv_id}/messages", json=body) as r:
            if r.status_code >= 400:     # 404/403/410 được trả TRƯỚC khi luồng bắt đầu
                r.read()
                raise ApiError(r.status_code, r.json().get("detail", r.text))
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
                    if event == "status" and on_status:
                        on_status(data["text"])
                    elif event == "delta":            # NỐI phần chữ mới
                        answer += data["text"]
                        if on_text:
                            on_text(answer)
                    elif event == "reset":            # hiếm: THAY toàn bộ chữ
                        answer = data["text"]
                        if on_text:
                            on_text(answer)
                    elif event == "done":
                        final = data
                    elif event == "error":
                        raise ApiError(data.get("status", 500), data.get("detail", ""))
        return final or {"answer": answer}

    def rename(self, conv_id: str, title: str) -> dict:
        """PATCH /conversations/{id} – đổi tiêu đề (1–200 ký tự)."""
        return self._call("PATCH", f"conversations/{conv_id}", json=self._uid({"title": title}))

    def disable(self, conv_id: str, reason: str = "Người dùng tắt") -> dict:
        """POST /conversations/{id}/disable – vô hiệu hoá (không xoá); hỏi tiếp sau đó -> 410."""
        return self._call("POST", f"conversations/{conv_id}/disable", json=self._uid({"reason": reason}))


def print_answer(r: dict) -> None:
    """In câu trả lời + các nguồn ĐƯỢC TRÍCH + cảnh báo."""
    print(r["answer"])
    for s in r.get("sources", []):
        if not s["cited"]:
            continue
        if s["type"] == "document":
            print(f"  [{s['n']}] {s['file']}" + (f" – {s['location']}" if s["location"] else ""))
        else:
            print(f"  [{s['n']}] CSDL {s['database']} ({s['rows']} dòng)")
    for w in r.get("warnings", []):
        print("  ⚠", w)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")       # in tiếng Việt trên cửa sổ lệnh Windows
    c = ChatbotClient(API_URL, AUTH_TOKEN, USER_ID if AUTH_MODE == "api_key" else None, TIMEOUT_SECONDS)
    try:
        print("1. health:", c.health())
        print("2. me    :", c.me())

        print("\n3. /ask (không lưu) ------------------------------------")
        r1 = c.ask(QUESTION_1, departments=DEPARTMENTS)
        print_answer(r1)
        # Hỏi tiếp không lưu: tự gửi lịch sử (câu hỏi + câu trả lời trước)
        history = [{"role": "user", "content": QUESTION_1}, {"role": "assistant", "content": r1["answer"]}]
        print_answer(c.ask(QUESTION_2, history=history, departments=DEPARTMENTS))

        print("\n4. Tạo cuộc trò chuyện --------------------------------")
        conv = c.create_conversation(title="Thử API", channel="api")
        print("   id =", conv["id"], "| hết hạn:", conv["expires_at"])

        print("\n5. Hỏi (chờ xong) -------------------------------------")
        print_answer(c.send(conv["id"], QUESTION_1, DEPARTMENTS))

        print("\n6. Hỏi tiếp (stream) ----------------------------------")
        shown = {"n": 0}

        def show(full: str) -> None:
            """In phần chữ mới (đơn giản cho cửa sổ lệnh; giao diện thật thì vẽ lại toàn bộ)."""
            print(full[shown["n"]:], end="", flush=True)
            shown["n"] = len(full)

        final = c.send_stream(conv["id"], QUESTION_2, DEPARTMENTS,
                              on_status=lambda t: print(f"   ({t})"), on_text=show)
        print(f"\n   -> lượt {final.get('turn')}, trích nguồn {final.get('cited')}")

        print("\n7. Xem lại tin nhắn -----------------------------------")
        h = c.get_conversation(conv["id"])
        for m in h["messages"]:
            print(f"   [{m['turn']}] {m['role']:9}: {m['content'][:80]!r}")

        print("\n8. Đổi tiêu đề:", c.rename(conv["id"], "Tỉ lệ NG theo trạm")["title"])

        print("\n9. Danh sách cuộc trò chuyện:")
        for it in c.list_conversations(limit=5):
            print(f"   {it['id']}  {it['title']!r}  {it['turn_count']} lượt  (hoạt động {it['last_activity_at']})")

        if DISABLE_AT_END:
            print("\n10. Vô hiệu hoá:", c.disable(conv["id"], "Thử API xong")["is_active"])
    except ApiError as e:
        print(f"\nLỖI {e.status}: {e.detail}")
        hints = {401: "Sai AUTH_TOKEN (RAG_API_KEY hoặc token app desktop).",
                 400: "Chế độ api_key cần USER_ID.",
                 410: "Cuộc trò chuyện đã bị vô hiệu hoá / hết hạn -> tạo cuộc mới.",
                 503: "Chưa bật CHAT_STORE_ENABLED hoặc không tra được token (CSDL app)."}
        if e.status in hints:
            print("   ->", hints[e.status])
        return 1
    except httpx.TransportError as e:
        print(f"\nKhông kết nối được {API_URL}: {type(e).__name__}. Đã chạy 'chatbot api' chưa? Đúng IP/cổng chưa?")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
