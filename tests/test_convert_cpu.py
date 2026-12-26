"""
Test: PDF_DEVICE=cpu thì torch không được đụng GPU (lỗi thật 18/12/2026 trên máy nạp).

torch bản GPU + transformers 5.x: model bố cục gọi torch.cuda.is_current_stream_capturing()
-> sập trong c10_cuda.dll (0xC0000005). _keep_torch_off_gpu() phải ẩn GPU và thay hàm đó.
"""

from __future__ import annotations

import os

import torch

from chatbot.ingest import convert


def test_keep_torch_off_gpu(monkeypatch):
    # monkeypatch tự trả lại biến môi trường và hàm gốc của torch sau test
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(torch.cuda, "is_current_stream_capturing", torch.cuda.is_current_stream_capturing)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)   # giả như máy không có GPU dùng được
    convert._keep_torch_off_gpu()
    assert os.environ["CUDA_VISIBLE_DEVICES"] == ""
    assert torch.cuda.is_current_stream_capturing() is False         # không gọi vào c10_cuda.dll nữa


class _FakeCuda:
    """torch.cuda giả: ghi lại các lệnh gọi để kiểm tra (laptop không có GPU)."""
    def __init__(self):
        self.fraction, self.emptied = None, False

    def set_per_process_memory_fraction(self, f, device):
        self.fraction = f


def test_limit_gpu_memory(monkeypatch):
    from chatbot.config import settings
    fake = type("T", (), {"cuda": _FakeCuda()})()
    monkeypatch.setattr(settings, "pdf_gpu_max_gb", 6)
    convert._limit_gpu_memory(fake, 12.0)
    assert fake.cuda.fraction == 0.5                                  # 6/12 GB
    fake2 = type("T", (), {"cuda": _FakeCuda()})()
    monkeypatch.setattr(settings, "pdf_gpu_max_gb", 0)                # 0 = không giới hạn
    convert._limit_gpu_memory(fake2, 12.0)
    assert fake2.cuda.fraction is None


def test_release_gpu_memory_is_noop_on_cpu():
    convert.release_gpu_memory("a.pdf")                               # torch bản CPU: không lỗi, không làm gì
