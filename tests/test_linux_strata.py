"""Kiểm thử phần thuần Python của deploy/linux_strata (chạy được trên Windows).

Chỉ kiểm phần không cần Linux/root: đọc strata.conf kiểu shell và dựng lệnh
"strata launch". Phần gọi systemctl/useradd phải thử trên máy Ubuntu thật.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "deploy" / "linux_strata"
sys.path.insert(0, str(ROOT / "bin"))

import start_strata  # noqa: E402
import strata_lib as sl  # noqa: E402


def test_read_template_conf():
    conf = sl.read_conf(ROOT / "config" / "strata.conf")
    assert conf["STRATA_PRESET"] == "Balanced 64K"        # dấu cách giữ nguyên
    assert conf["STRATA_KV"] == "int8"                    # bỏ chú thích sau dấu #
    assert conf["STRATA_FAMILY"] == ""
    assert sl.port_of(conf) == 8068
    assert sl.base_url(conf) == "http://127.0.0.1:8068"


def test_read_kv_variants(tmp_path):
    f = tmp_path / "x.conf"
    f.write_text('# chú thích\nA=1\nexport B="hai ba"\nC=\'bốn\'   # cmt\nD=""\nkhong co bang\n'
                 'STRATA_EXTRA_SET="vram-reserve-mib=1536 ram-keep-gib=8"\n', encoding="utf-8")
    kv = sl.read_kv_file(f)
    assert kv == {"A": "1", "B": "hai ba", "C": "bốn", "D": "",
                  "STRATA_EXTRA_SET": "vram-reserve-mib=1536 ram-keep-gib=8"}
    assert sl.read_kv_file(tmp_path / "khong-co.conf") == {}
    assert sl.port_of({}) == 8080 and sl.port_of({"STRATA_PORT": ""}) == 8080


def test_build_args_preset():
    conf = sl.read_conf(ROOT / "config" / "strata.conf")
    args = start_strata.build_args(conf)
    assert args[:3] == ["launch", "--preset", "Balanced 64K"]
    joined = " ".join(args)
    assert "--context 64k --kv int8 --parallel 1" in joined
    assert "--port 8068 --api-key-env STRATA_API_KEY" in joined
    assert "--access local" in joined
    assert "--effort" not in args and "--restart" not in args and "--listen" not in args
    assert args[-2:] == ["--yes", "--no-tui"]


def test_build_args_priority_and_extras():
    base = {"STRATA_PRESET": "P", "STRATA_FAMILY": "qwen", "STRATA_MODEL": "q2_0",
            "STRATA_EXTRA_SET": "a=1 b=2", "STRATA_EFFORT": "off",
            "STRATA_RESTART_IF_DIFFERENT": "1", "STRATA_ACCESS": "lan"}
    args = start_strata.build_args(base)
    assert args[1:5] == ["--family", "qwen", "--model", "q2_0"]       # family+model > preset
    assert args.count("--set") == 2 and "a=1" in args and "b=2" in args
    assert "--restart" in args and ["--effort", "off"] == args[args.index("--effort"):][:2]
    gguf = start_strata.build_args({**base, "STRATA_MODEL_PATH": "/opt/ai/models/x-00001.gguf"})
    assert gguf[1:3] == ["--model-path", "/opt/ai/models/x-00001.gguf"]  # GGUF ưu tiên nhất
    with pytest.raises(ValueError):
        start_strata.build_args({"STRATA_PORT": "8068"})
