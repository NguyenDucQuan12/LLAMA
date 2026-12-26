"""
bench_embed.py – Đo tốc độ server embedding và ước tính thời gian nạp tài liệu.

Chạy trên máy chạy embedding (Linux), trong thư mục chứa docker-compose.yml, SAU khi
"docker compose up -d" (script đọc khoá trong .env nằm cạnh nó):

    python3 bench_embed.py

Script gửi các lô 16 đoạn, mỗi đoạn ~500 token (giống cách chatbot gửi khi nạp:
CHUNK_MAX_TOKENS=512, BATCH_SIZE=16), đo thời gian rồi in:
    - số chiều vector (4B = 2560, 0.6B = 1024) để biết đang chạy đúng model;
    - số giây cho mỗi đoạn;
    - thời gian ước tính để nhúng SO_DOAN đoạn.
Chỉ dùng thư viện có sẵn của Python 3, không cần cài thêm gì.

Lưu ý: số này chỉ là thời gian EMBEDDING. Tổng thời gian "chatbot ingest" còn có
đọc tệp + OCR trên máy nạp (máy gõ lệnh "chatbot ingest"), thường lâu hơn nhiều.
"""

# =============================================================================
# CẤU HÌNH – sửa nếu cần
# =============================================================================
URL = "http://127.0.0.1:8001/v1/embeddings"   # server embedding trong docker-compose
SO_DOAN = 1812        # số đoạn cần nạp ("chatbot status" trên máy nạp cho biết số hiện có)
SO_LO_DO = 3          # số lô đo; lô đầu thường chậm hơn (khởi động) nên không tính
DOAN_MOI_LO = 16      # giống BATCH_SIZE của chatbot (src/chatbot/clients/embedder.py)
# =============================================================================

import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def read_key() -> str:
    """Lấy EMBED_API_KEY từ tệp .env nằm cạnh script (tệp docker-compose dùng)."""
    env = Path(__file__).with_name(".env")
    if not env.exists():
        raise SystemExit("[LỖI] Chưa có tệp .env (chép từ .env.example rồi điền).")
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("EMBED_API_KEY="):
            key = line.split("=", 1)[1].strip()
            if key:
                return key
    raise SystemExit("[LỖI] EMBED_API_KEY trong .env đang trống.")


def call(body: bytes, key: str) -> tuple[float, dict]:
    """Gửi một lô, trả về (số giây, kết quả JSON)."""
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    })
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=3600) as resp:
        data = json.load(resp)
    return time.perf_counter() - t0, data


def main() -> None:
    key = read_key()

    # Đoạn văn mẫu tiếng Việt ~500 token. Thêm số thứ tự để mỗi đoạn khác nhau
    # (tránh server dùng lại kết quả của đoạn trùng).
    sample = "Quy trình kiểm tra nhãn sản phẩm trước khi xuất kho gồm các bước sau đây. " * 28
    body = json.dumps({
        "model": "bench",
        "input": [f"Đoạn {i}. {sample}" for i in range(DOAN_MOI_LO)],
    }).encode("utf-8")

    times = []
    for i in range(SO_LO_DO):
        try:
            dt, data = call(body, key)
        except urllib.error.HTTPError as e:
            hint = " (sai khoá: EMBED_API_KEY khác khoá của server)" if e.code == 401 else ""
            raise SystemExit(f"[LỖI] Server trả mã {e.code}{hint}: {e.read()[:300]!r}")
        except urllib.error.URLError as e:
            raise SystemExit(f"[LỖI] Không kết nối được {URL}: {e.reason}. "
                             "Kiểm tra: docker compose ps / docker compose logs embed")
        dim = len(data["data"][0]["embedding"])
        tokens = data.get("usage", {}).get("prompt_tokens", 0)
        times.append(dt)
        print(f"Lô {i + 1}/{SO_LO_DO}: {dt:6.1f} giây cho {DOAN_MOI_LO} đoạn "
              f"(~{tokens // DOAN_MOI_LO} token/đoạn, vector {dim} chiều)")

    # Bỏ lô đầu (khởi động) nếu đo từ 2 lô trở lên
    used = times[1:] if len(times) > 1 else times
    per_chunk = sum(used) / len(used) / DOAN_MOI_LO
    total = per_chunk * SO_DOAN
    print()
    print(f"Trung bình: {per_chunk:.2f} giây/đoạn")
    print(f"Ước tính nhúng {SO_DOAN} đoạn: {total / 60:.0f} phút (~{total / 3600:.1f} giờ)")


if __name__ == "__main__":
    main()
