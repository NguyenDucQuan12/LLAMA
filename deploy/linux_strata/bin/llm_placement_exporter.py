#!/usr/bin/env python3
"""llm_placement_exporter: dua so lieu cua may chu LLM sang Prometheus.

Chay duoc tren Linux va Windows. Moi nguon la tuy chon:

  * GPU (luon bat, tat bang --no-gpu): doc `nvidia-smi --query-gpu`, xuat
    llm_gpu_* (tai, VRAM, nhiet do, cong suat, PCIe, xung nhip, loi ECC).
    Dashboard dung cac metric nay nen chay giong nhau tren ca hai he dieu hanh;
    DCGM Exporter (chi Linux) la phan bo sung.
  * Tien trinh (--process-regex): VRAM va RAM (RSS) cua tien trinh LLM.
  * Log llama.cpp (--journal-unit tren Linux hoac --log-file tren ca hai):
    so lop tren GPU, kich thuoc buffer model/KV/compute theo thiet bi.
  * Strata (--strata-url): GET /health (khong can key) va GET /metrics
    (can key). /metrics cua Strata chua duoc tai lieu hoa: neu la JSON thi
    moi truong so duoc xuat thanh strata_<duong_dan>; neu la dinh dang
    Prometheus thi xuat lai voi tien to strata_.

Phu thuoc: prometheus_client, psutil (xem requirements.txt).
Mac dinh chi nghe 127.0.0.1.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import psutil
from prometheus_client import Gauge, start_http_server
from prometheus_client.core import REGISTRY, GaugeMetricFamily
from prometheus_client.parser import text_string_to_metric_families

# ---------------------------------------------------------------- log llama.cpp
BUF = Gauge("llm_buffer_mib", "Kich thuoc buffer do llama.cpp bao khi nap mo hinh",
            ["device", "kind"])
LAYERS = Gauge("llm_layers_on_gpu", "So lop duoc dua len GPU (log llama.cpp)")
LAYERS_TOTAL = Gauge("llm_layers_total", "Tong so lop (log llama.cpp)")
LAST_LOAD = Gauge("llm_model_last_load_timestamp_seconds",
                  "Thoi diem gan nhat thay log nap mo hinh")
N_CPU_MOE = Gauge("llm_config_n_cpu_moe",
                  "So lop co expert dat o RAM (cau hinh, -1 = tu dong/khong ro)")
EXPERTS_GPU = Gauge("llm_experts_on_gpu_estimate",
                    "Uoc tinh so expert tren GPU = (so lop MoE - N) x expert moi lop")

RE_OFF = re.compile(r"offloaded (\d+)/(\d+) layers to GPU")
RE_BUF = re.compile(r"(\S+) (model|KV|compute|RS|output) buffer size\s*=\s*([\d.]+) MiB")
RE_RESET = re.compile(r"llama_model_loader: loaded meta data|main: loading model|load_model: loading model")
RE_NCMOE = re.compile(r"n_cpu_moe\s*[=:]\s*(\d+)")

# ---------------------------------------------------------------- tien trinh
PROC_VRAM = Gauge("llm_process_vram_mib", "VRAM tien trinh LLM dang dung (nvidia-smi)")
PROC_RSS = Gauge("llm_process_ram_mib", "RAM (RSS) tien trinh LLM dang dung")
PROC_COUNT = Gauge("llm_process_count", "So tien trinh LLM dang chay")

SMI = shutil.which("nvidia-smi") or (
    r"C:\Windows\System32\nvidia-smi.exe" if os.name == "nt" else "nvidia-smi")

GPU_FIELDS = [
    ("index", None, None),
    ("name", None, None),
    ("utilization.gpu", "llm_gpu_utilization_percent", "Tai GPU (%)"),
    ("utilization.memory", "llm_gpu_memory_utilization_percent", "Tai bo nho GPU (%)"),
    ("memory.used", "llm_gpu_memory_used_mib", "VRAM da dung (MiB)"),
    ("memory.total", "llm_gpu_memory_total_mib", "Tong VRAM (MiB)"),
    ("memory.free", "llm_gpu_memory_free_mib", "VRAM con trong (MiB)"),
    ("temperature.gpu", "llm_gpu_temperature_celsius", "Nhiet do GPU"),
    ("power.draw", "llm_gpu_power_watts", "Cong suat hien tai (W)"),
    ("power.limit", "llm_gpu_power_limit_watts", "Gioi han cong suat (W)"),
    ("clocks.sm", "llm_gpu_sm_clock_mhz", "Xung SM (MHz)"),
    ("clocks.mem", "llm_gpu_mem_clock_mhz", "Xung bo nho (MHz)"),
    ("pcie.link.gen.current", "llm_gpu_pcie_gen", "The he PCIe dang chay"),
    ("pcie.link.width.current", "llm_gpu_pcie_width", "So lane PCIe dang chay"),
    ("fan.speed", "llm_gpu_fan_percent", "Toc do quat (%)"),
    ("ecc.errors.uncorrected.volatile.total", "llm_gpu_ecc_uncorrected_volatile",
     "Loi ECC khong sua duoc tu lan khoi dong driver"),
    ("clocks_throttle_reasons.active", "llm_gpu_throttle_reasons_bitmask",
     "Ly do giam xung (bitmask)"),
]


def _num(value: str):
    value = value.strip()
    if not value or value.startswith("[") or value in ("N/A", "Not Supported"):
        return None
    try:
        return float(int(value, 16)) if value.lower().startswith("0x") else float(value)
    except ValueError:
        return None


def run_smi(args: list[str]) -> str:
    try:
        return subprocess.run([SMI, *args], capture_output=True, text=True,
                              timeout=10, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class GpuCollector:
    """Doc nvidia-smi moi lan Prometheus thu thap."""

    def collect(self):
        fields = [f for f, _, _ in GPU_FIELDS]
        out = run_smi([f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"])
        up = GaugeMetricFamily("llm_gpu_smi_up", "nvidia-smi tra loi duoc (1) hay khong (0)")
        up.add_metric([], 1.0 if out.strip() else 0.0)
        yield up
        families = {m: GaugeMetricFamily(m, h, labels=["gpu", "name"])
                    for _, m, h in GPU_FIELDS if m}
        for line in out.splitlines():
            cols = [c.strip() for c in line.split(",")]
            if len(cols) != len(GPU_FIELDS):
                continue
            idx, name = cols[0], cols[1]
            for (_, metric, _), raw in zip(GPU_FIELDS, cols):
                if metric:
                    val = _num(raw)
                    if val is not None:
                        families[metric].add_metric([idx, name], val)
        yield from families.values()


class StrataCollector:
    """Doc /health va /metrics cua Strata moi lan Prometheus thu thap."""

    def __init__(self, url: str, key: str | None, timeout: float = 5.0):
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout

    def _get(self, path: str, auth: bool):
        req = urllib.request.Request(self.url + path)
        if auth and self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (127.0.0.1)
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def collect(self):
        up = GaugeMetricFamily("strata_up", "GET /health cua Strata tra 200 (1) hay khong (0)")
        lat = GaugeMetricFamily("strata_health_latency_seconds", "Thoi gian tra loi /health")
        t0 = time.monotonic()
        try:
            status, _, _ = self._get("/health", auth=False)
            up.add_metric([], 1.0 if status == 200 else 0.0)
        except (urllib.error.URLError, OSError, ValueError):
            up.add_metric([], 0.0)
        lat.add_metric([], time.monotonic() - t0)
        yield up
        yield lat

        scrape_ok = GaugeMetricFamily("strata_metrics_scrape_ok",
                                      "Doc duoc /metrics cua Strata (1) hay khong (0)")
        try:
            _, ctype, body = self._get("/metrics", auth=True)
        except (urllib.error.URLError, OSError, ValueError):
            scrape_ok.add_metric([], 0.0)
            yield scrape_ok
            return
        text = body.decode("utf-8", errors="replace")
        families: list = []
        if "json" in ctype or text.lstrip().startswith(("{", "[")):
            try:
                families = list(self._from_json(json.loads(text)))
            except ValueError:
                families = []
        else:
            families = list(self._from_prom(text))
        scrape_ok.add_metric([], 1.0 if families else 0.0)
        yield scrape_ok
        yield from families

    @staticmethod
    def _clean(name: str) -> str:
        name = re.sub(r"[^a-zA-Z0-9_]", "_", name).strip("_").lower()
        return re.sub(r"_+", "_", name)

    def _from_json(self, data):
        out: dict[str, float] = {}

        def walk(node, path):
            if isinstance(node, bool):
                out[path] = 1.0 if node else 0.0
            elif isinstance(node, (int, float)):
                out[path] = float(node)
            elif isinstance(node, dict):
                for k, v in node.items():
                    walk(v, f"{path}_{k}" if path else str(k))
            elif isinstance(node, list) and len(node) <= 64:
                for i, v in enumerate(node):
                    walk(v, f"{path}_{i}")

        walk(data, "")
        for path, value in sorted(out.items())[:2000]:
            name = "strata_" + self._clean(path)
            fam = GaugeMetricFamily(name, f"Strata /metrics JSON: {path}")
            fam.add_metric([], value)
            yield fam

    def _from_prom(self, text: str):
        for fam in text_string_to_metric_families(text):
            name = "strata_" + self._clean(fam.name.replace(":", "_"))
            labels = sorted({k for s in fam.samples for k in s.labels})
            g = GaugeMetricFamily(name, fam.documentation or fam.name, labels=labels)
            for s in fam.samples:
                if s.name.endswith(("_created",)):
                    continue
                g.add_metric([s.labels.get(k, "") for k in labels], float(s.value))
            yield g


# ---------------------------------------------------------------- doc log
def handle_log_line(line: str, layers_moe: int, experts_per_layer: int) -> None:
    if RE_RESET.search(line):
        BUF.clear()
        LAST_LOAD.set(time.time())
    if m := RE_OFF.search(line):
        LAYERS.set(int(m[1]))
        LAYERS_TOTAL.set(int(m[2]))
    if m := RE_BUF.search(line):
        BUF.labels(m[1], m[2]).set(float(m[3]))
    if m := RE_NCMOE.search(line):
        n = int(m[1])
        N_CPU_MOE.set(n)
        EXPERTS_GPU.set(max(layers_moe - n, 0) * experts_per_layer)


def follow_journal(unit: str, cb) -> None:
    while True:
        try:
            proc = subprocess.Popen(["journalctl", "-u", unit, "-f", "-o", "cat", "-n", "2000"],
                                    stdout=subprocess.PIPE, text=True, errors="replace")
            assert proc.stdout is not None
            for line in proc.stdout:
                cb(line)
        except OSError as exc:
            print(f"[exporter] journalctl loi: {exc}", file=sys.stderr)
        time.sleep(5)


def follow_file(path: str, cb) -> None:
    """Giong `tail -F`: doc lai tu dau khi file bi xoay vong hoac cat ngan."""
    pos = 0
    inode = None
    first = True
    while True:
        try:
            st = os.stat(path)
            ident = (st.st_ino, st.st_dev) if os.name != "nt" else st.st_ctime
            if ident != inode or st.st_size < pos:
                inode = ident
                # Lan dau: doc toi da 2 MB cuoi de lay lai trang thai nap mo hinh
                pos = max(0, st.st_size - 2 * 2**20) if first else 0
                first = False
            if st.st_size > pos:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    for line in fh:
                        cb(line)
                    pos = fh.tell()
        except FileNotFoundError:
            pass
        except OSError as exc:
            print(f"[exporter] doc log loi: {exc}", file=sys.stderr)
        time.sleep(1)


def poll_processes(regex: re.Pattern, interval: float) -> None:
    while True:
        procs = {}
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                name = p.info["name"] or ""
                if regex.search(name):
                    procs[p.pid] = p
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        rss = 0
        for p in procs.values():
            try:
                rss += p.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        PROC_COUNT.set(len(procs))
        PROC_RSS.set(rss / 2**20)
        out = run_smi(["--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"])
        vram = 0.0
        for line in out.splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) in procs:
                v = _num(parts[1])  # Windows WDDM thuong tra [N/A]
                vram += v or 0.0
        PROC_VRAM.set(vram)
        time.sleep(interval)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listen", default="127.0.0.1", help="dia chi nghe (mac dinh 127.0.0.1)")
    ap.add_argument("--port", type=int, default=9500)
    ap.add_argument("--no-gpu", action="store_true", help="khong doc nvidia-smi --query-gpu")
    ap.add_argument("--process-regex", default=r"^(llama-server|llama)(\.exe)?$",
                    help="regex ten tien trinh LLM de do VRAM/RAM; rong = tat")
    ap.add_argument("--journal-unit", help="(Linux) doc log llama.cpp tu journald cua unit nay")
    ap.add_argument("--log-file", help="doc log llama.cpp tu file nay (Linux va Windows)")
    ap.add_argument("--n-cpu-moe", type=int, default=-1,
                    help="gia tri --n-cpu-moe dang dung, de uoc tinh expert tren GPU")
    ap.add_argument("--moe-layers", type=int, default=40, help="so lop MoE (Qwen4-35B-A3B: 40)")
    ap.add_argument("--experts-per-layer", type=int, default=256)
    ap.add_argument("--strata-url", help="vi du http://127.0.0.1:8080")
    ap.add_argument("--strata-key-env", default="STRATA_API_KEY",
                    help="ten bien moi truong chua API key cua Strata")
    ap.add_argument("--interval", type=float, default=5.0)
    args = ap.parse_args()

    if args.listen not in ("127.0.0.1", "localhost", "::1"):
        print("[exporter] CANH BAO: exporter dang nghe ngoai 127.0.0.1", file=sys.stderr)

    N_CPU_MOE.set(args.n_cpu_moe)
    if args.n_cpu_moe >= 0:
        EXPERTS_GPU.set(max(args.moe_layers - args.n_cpu_moe, 0) * args.experts_per_layer)

    if not args.no_gpu:
        REGISTRY.register(GpuCollector())
    if args.strata_url:
        REGISTRY.register(StrataCollector(args.strata_url, os.environ.get(args.strata_key_env)))

    def cb(line: str) -> None:
        handle_log_line(line, args.moe_layers, args.experts_per_layer)

    if args.journal_unit:
        threading.Thread(target=follow_journal, args=(args.journal_unit, cb), daemon=True).start()
    if args.log_file:
        threading.Thread(target=follow_file, args=(args.log_file, cb), daemon=True).start()
    if args.process_regex:
        threading.Thread(target=poll_processes,
                         args=(re.compile(args.process_regex, re.I), args.interval),
                         daemon=True).start()

    start_http_server(args.port, addr=args.listen)
    print(f"[exporter] nghe tai http://{args.listen}:{args.port}/metrics", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
