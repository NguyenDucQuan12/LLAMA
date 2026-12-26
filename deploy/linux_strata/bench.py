"""
bench.py – Đo tốc độ Qwen4 qua API (TTFT, token/giây, tải đồng thời).

    sudo python3 bench.py

Thông số đo: BƯỚC 7 trong config.py (số người đồng thời, độ dài prompt, số token
trả lời, có chạy thêm benchmark chuẩn của Strata không).
Kết quả lưu ở /opt/ai/logs/bench (JSON + CSV), tên có nhãn strata-<context>-p<parallel>
để so sánh giữa các cấu hình. Mục tiêu của kế hoạch: >= 60 token/giây cho 1 người.
Xem:  sudo ls -lt /opt/ai/logs/bench | head

Đo lúc KHÔNG có ai dùng chatbot: benchmark chiếm Strata (1 request mỗi lúc).
"""
import json
import sys

from common import (AI_ROOT, BIN_DIR, STRATA, VENV_PY, as_svc, cfg, die, log, need_conf,
                    need_root, read_key, sl)

need_root()
conf = need_conf()
url = sl.base_url(conf)

# Tên mô hình lấy từ /v1/models (cũng là cách kiểm tra Strata đang chạy, key đúng)
status, _, body = sl.http_get(url + "/v1/models", read_key(), timeout=10)
if status != 200:
    die(f"Strata chưa chạy hoặc sai key (GET /v1/models trả mã {status}). Chạy health.py.")
model = json.loads(body)["data"][0]["id"]
log(f"Mô hình: {model}")

# bench_api.py chỉ dùng thư viện chuẩn: chưa có venv (CAI_EXPORTER = False) thì dùng python3 hệ thống
python = str(VENV_PY) if VENV_PY.exists() else sys.executable
out_dir = AI_ROOT / "logs" / "bench"
label = f"strata-{conf.get('STRATA_CONTEXT') or '64k'}-p{conf.get('STRATA_PARALLEL') or '1'}"
as_svc([python, str(BIN_DIR / "bench_api.py"),
        "--url", url + "/v1", "--key-env", "STRATA_API_KEY", "--model", model,
        "--concurrency", cfg.BENCH_SO_NGUOI, "--prompt-tokens", cfg.BENCH_PROMPT_TOKENS,
        "--max-tokens", str(cfg.BENCH_MAX_TOKENS), "--label", label, "--out", str(out_dir)],
       with_key=True)

if cfg.BENCH_CHAY_THEM_STRATA:
    log("Benchmark chuẩn của Strata (nên chạy ngay sau khi vừa khởi động lại engine)")
    as_svc([str(STRATA), "bench", "run", "--url", url], with_key=True, cwd=out_dir, check=False)
log(f"Kết quả ở {out_dir}")
