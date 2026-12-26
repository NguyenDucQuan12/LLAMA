#!/usr/bin/env python3
"""bench_api: do toc do qua API tuong thich OpenAI (Strata, llama-swap, LiteLLM).

Chi dung thu vien chuan Python, chay tren Linux va Windows.

Do cho moi muc dong thoi (1, 2, 4, 8 ...) va moi do dai prompt (2K, 8K ... token):
  * TTFT: thoi gian tu luc gui toi token dau tien (stream)
  * toc do sinh (token/giay) cua tung request, sau token dau
  * tong thong luong, so request loi

Vi du:
  python bench_api.py --url http://127.0.0.1:8080/v1 --key-env STRATA_API_KEY \
      --model qwen4-35b-a3b --concurrency 1,2,4,8 --prompt-tokens 2000,8000 \
      --max-tokens 256 --out ../../logs/bench

So token cua prompt la uoc luong (khoang 4 ky tu/token); so token sinh ra lay tu
truong usage khi may chu tra ve, neu khong thi dem so manh stream.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import http.client
import json
import os
import statistics
import sys
import time
import urllib.parse
from datetime import datetime

FILLER = (
    "Bao cao van hanh he thong noi bo: may chu suy luan chay mo hinh ngon ngu lon, "
    "nhat ky ghi lai so request, do tre, muc dung bo nho va nhiet do card do hoa. "
    "The internal operations report lists request counts, latency, memory use and GPU temperature. "
)


def make_prompt(n_tokens: int, salt: int) -> str:
    # Moi request co tien to rieng de may chu khong dung lai cache cua request khac.
    body = (FILLER * (n_tokens * 4 // len(FILLER) + 1))[: n_tokens * 4]
    return (f"[ma phien {salt}-{time.time_ns()}]\n{body}\n\n"
            "Tom tat doan tren trong 5 gach dau dong bang tieng Viet.")


def one_request(url: str, key: str | None, model: str, prompt: str, max_tokens: int,
                timeout: float, no_think: bool) -> dict:
    u = urllib.parse.urlparse(url.rstrip("/") + "/chat/completions")
    conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(u.hostname, u.port or (443 if u.scheme == "https" else 80), timeout=timeout)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.7,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if no_think:
        payload["chat_template_kwargs"] = {"enable_thinking": False, "reasoning_effort": "off"}
        payload["reasoning_effort"] = "off"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    t0 = time.perf_counter()
    first = None
    chunks = 0
    usage = None
    err = None
    try:
        conn.request("POST", u.path, body=json.dumps(payload), headers=headers)
        resp = conn.getresponse()
        if resp.status != 200:
            err = f"HTTP {resp.status}: {resp.read(300).decode(errors='replace')}"
        else:
            buf = b""
            while True:
                data = resp.read1(65536) if hasattr(resp, "read1") else resp.read(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line.startswith(b"data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == b"[DONE]":
                        continue
                    try:
                        obj = json.loads(raw)
                    except ValueError:
                        continue
                    if obj.get("usage"):
                        usage = obj["usage"]
                    for ch in obj.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):
                            if first is None:
                                first = time.perf_counter()
                            chunks += 1
    except (OSError, http.client.HTTPException) as exc:
        err = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    t1 = time.perf_counter()
    out_tokens = (usage or {}).get("completion_tokens") or chunks
    gen_time = (t1 - first) if first else None
    return {
        "ok": err is None and first is not None,
        "error": err,
        "ttft_s": (first - t0) if first else None,
        "total_s": t1 - t0,
        "prompt_tokens": (usage or {}).get("prompt_tokens"),
        "completion_tokens": out_tokens,
        "decode_tok_s": (max(out_tokens - 1, 0) / gen_time) if gen_time and gen_time > 0 else None,
    }


def pct(values, p):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    k = (len(values) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--key-env", default="STRATA_API_KEY", help="bien moi truong chua API key")
    ap.add_argument("--model", default="qwen4-35b-a3b")
    ap.add_argument("--concurrency", default="1,2,4,8")
    ap.add_argument("--prompt-tokens", default="2000,8000")
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--rounds", type=int, default=2, help="so luot moi phien o moi muc")
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--think", action="store_true", help="bat thinking (mac dinh tat de do on dinh)")
    ap.add_argument("--out", default="bench-results", help="thu muc luu ket qua")
    ap.add_argument("--label", default="", help="ghi chu cau hinh, vi du 'strata-balanced-64k'")
    args = ap.parse_args()

    key = os.environ.get(args.key_env)
    if not key:
        print(f"[bench] Chua co bien {args.key_env}; gui request khong co key.", file=sys.stderr)
    levels = [int(x) for x in args.concurrency.split(",") if x.strip()]
    sizes = [int(x) for x in args.prompt_tokens.split(",") if x.strip()]
    os.makedirs(args.out, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(args.out, f"{stamp}-{args.label or 'bench'}")

    print("[bench] Khoi dong (1 request ngan)...")
    warm = one_request(args.url, key, args.model, "Xin chao", 16, args.timeout, not args.think)
    if not warm["ok"]:
        print(f"[bench] Khong goi duoc API: {warm['error']}", file=sys.stderr)
        return 2

    rows, summary = [], []
    for size in sizes:
        for conc in levels:
            n = conc * args.rounds
            print(f"[bench] prompt ~{size} token, {conc} dong thoi, {n} request...", flush=True)
            t0 = time.perf_counter()
            with cf.ThreadPoolExecutor(max_workers=conc) as ex:
                futs = [ex.submit(one_request, args.url, key, args.model, make_prompt(size, i),
                                  args.max_tokens, args.timeout, not args.think) for i in range(n)]
                results = [f.result() for f in futs]
            wall = time.perf_counter() - t0
            for r in results:
                rows.append({"prompt_tokens_target": size, "concurrency": conc, **r})
            ok = [r for r in results if r["ok"]]
            total_out = sum(r["completion_tokens"] or 0 for r in ok)
            s = {
                "prompt_tokens_target": size, "concurrency": conc, "requests": n,
                "errors": n - len(ok),
                "ttft_p50_s": pct([r["ttft_s"] for r in ok], 0.5),
                "ttft_p95_s": pct([r["ttft_s"] for r in ok], 0.95),
                "decode_tok_s_mean": statistics.fmean([r["decode_tok_s"] for r in ok if r["decode_tok_s"]])
                if any(r["decode_tok_s"] for r in ok) else None,
                "throughput_tok_s": total_out / wall if wall else None,
            }
            summary.append(s)
            fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
            print(f"         TTFT p50 {fmt(s['ttft_p50_s'])} s | p95 {fmt(s['ttft_p95_s'])} s | "
                  f"decode/req {fmt(s['decode_tok_s_mean'])} tok/s | tong {fmt(s['throughput_tok_s'])} tok/s"
                  f" | loi {s['errors']}")

    with open(base + "-requests.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(base + "-summary.json", "w", encoding="utf-8") as fh:
        json.dump({"url": args.url, "model": args.model, "label": args.label,
                   "max_tokens": args.max_tokens, "think": args.think, "summary": summary},
                  fh, ensure_ascii=False, indent=2)
    print(f"[bench] Da luu: {base}-summary.json va -requests.csv")
    target = [s for s in summary if s["concurrency"] == 1 and s["decode_tok_s_mean"]]
    if target:
        best = target[0]
        print(f"[bench] 1 nguoi dung: {best['decode_tok_s_mean']:.1f} tok/s (muc tieu >= 60), "
              f"TTFT p50 {best['ttft_p50_s']:.2f} s voi prompt ~{best['prompt_tokens_target']} token")
    return 0


if __name__ == "__main__":
    sys.exit(main())
