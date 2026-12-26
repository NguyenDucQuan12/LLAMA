"""
=============================================================================
 setup.py – TẢI mọi thứ cần để chạy server embedding + rerank
=============================================================================
 Chạy MỘT LẦN trên mỗi máy sẽ chạy server embedding và/hoặc rerank. Chỉ tải
 model của server có "CHAY": True trong config.py, đúng SIZE đã chọn cho server đó.

 CÁCH CHẠY
   1. Mở scripts\\model_servers\\config.py, chọn máy ở BƯỚC 1 (MAY_NAY), kiểm tra
      khối EMBED / RERANK của máy đó (CHAY, SIZE) ở BƯỚC 2.
   2. Mở PowerShell tại thư mục dự án, chạy bằng Python của môi trường ảo
      (cần thư viện huggingface_hub, torch, transformers đã cài từ requirements.txt):
          .venv\\Scripts\\python scripts\\model_servers\\setup.py
   3. Chạy xong thì sang start.py.
   Tệp nào đã có thì bỏ qua -> chạy lại nhiều lần cũng không tải lại.

 SCRIPT LÀM 3 VIỆC
   1. Tải llama.cpp bản Windows dựng sẵn (llama-server.exe + .dll) từ GitHub
        -> tools\\llama.cpp\\
   2. Tải model embedding Qwen3-Embedding-<SIZE> dạng GGUF Q8_0 do Qwen phát hành
        -> models\\Qwen3-Embedding-<SIZE>-Q8_0.gguf
   3. Tải model rerank Qwen3-Reranker-<SIZE> bản gốc rồi TỰ CHUYỂN sang GGUF Q8_0
      (Qwen không phát hành GGUF cho reranker; bản GGUF cộng đồng hay thiếu phần
       chấm điểm "yes/no" – xem llama.cpp issue #16407)
        -> models\\Qwen3-Reranker-<SIZE>-Q8_0.gguf
      Chỉ ở bước này mới cần mã nguồn llama.cpp (công cụ convert_hf_to_gguf.py) và
      bản gốc của reranker; cả hai được tải vào thư mục tạm và TỰ XOÁ khi chuyển xong:
        tools\\llama.cpp-src\\   models\\hf\\

 Dung lượng tải ước tính: 0.6B ≈ 2,5 GB ; 4B ≈ 13 GB (vì phải tải bản gốc reranker).

 Giải thích từ ngữ:
   GGUF : định dạng tệp model mà llama.cpp đọc được.
   Q8_0 : nén trọng số xuống 8 bit – nhỏ còn ~1/2, độ chính xác gần như nguyên vẹn.
============================================================================="""

import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

import common as m   # cấu hình + đường dẫn + hàm dùng chung (common.py cùng thư mục)

GITHUB_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20"
USER_AGENT = "chatbot-setup"         # GitHub từ chối yêu cầu không có User-Agent


# -----------------------------------------------------------------------------
# Hàm phụ
# -----------------------------------------------------------------------------
def http_get(url: str):
    """Mở một URL (có User-Agent). Trả về đối tượng đọc được như tệp."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=60)


def download(url: str, dest, size_hint: int = 0) -> None:
    """Tải tệp về `dest`, in % tiến độ. Tải vào tệp .part trước, xong mới đổi tên
    -> nếu bị ngắt giữa chừng sẽ không để lại tệp hỏng mang tên thật."""
    part = dest.with_name(dest.name + ".part")
    with http_get(url) as resp, open(part, "wb") as f:
        total = int(resp.headers.get("Content-Length") or size_hint or 0)
        done = 0
        while chunk := resp.read(1024 * 1024):        # đọc từng 1 MB
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r   {done / 2**20:,.0f} / {total / 2**20:,.0f} MB "
                      f"({done * 100 // total}%)", end="", flush=True)
    print()
    part.replace(dest)


def asset_pattern(backend: str):
    """Hàm kiểm tra tên tệp zip llama.cpp cần tải cho từng BACKEND.

    Tên tệp trên GitHub có dạng:
      llama-b7400-bin-win-cuda-12.4-x64.zip   (bản CUDA 12 – chạy với driver mới lẫn cũ)
      cudart-llama-bin-win-cuda-12.4-x64.zip  (thư viện CUDA đi kèm, tải riêng)
      llama-b7400-bin-win-vulkan-x64.zip / llama-b7400-bin-win-cpu-x64.zip
    """
    regex = {
        "cuda": r"^llama-.*-bin-win-cuda-12[\d.]*-x64\.zip$",
        "vulkan": r"^llama-.*-bin-win-vulkan-x64\.zip$",
        "cpu": r"^llama-.*-bin-win-cpu-x64\.zip$",
    }[backend]
    return lambda name: re.match(regex, name) is not None


def find_release(backend: str) -> dict:
    """Lấy 20 bản phát hành gần nhất, chọn bản MỚI NHẤT có tệp zip khớp BACKEND.
    (Không dùng ".../releases/latest": có lúc "latest" trỏ tới bản không kèm tệp chạy.)"""
    with http_get(GITHUB_API) as resp:
        releases = json.load(resp)
    match = asset_pattern(backend)
    for rel in releases:
        if any(match(a["name"]) for a in rel["assets"]):
            return rel
    m.fail(f"Không tìm thấy bản llama.cpp nào có tệp cho BACKEND = {backend}.")
    return {}


def extract(zip_path, dest) -> None:
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest)


# -----------------------------------------------------------------------------
# 1. llama.cpp
# -----------------------------------------------------------------------------
def setup_llama() -> None:
    """Tải llama-server.exe (+ thư viện CUDA nếu BACKEND = cuda) vào tools\\llama.cpp\\."""
    backend = m.C["BACKEND"]
    m.step(f"1/3 llama.cpp (BACKEND = {backend})")
    m.TOOLS.mkdir(parents=True, exist_ok=True)

    if m.SERVER_EXE.exists():
        print(f"Đã có {m.SERVER_EXE} -> bỏ qua (xoá thư mục tools\\llama.cpp nếu muốn tải bản mới).",
              flush=True)   # in ra ngay, trước khi llama-server.exe in phiên bản
        subprocess.run([str(m.SERVER_EXE), "--version"])
        return

    release = find_release(backend)
    tag = release["tag_name"]
    print(f"Dùng bản: {tag}")
    match = asset_pattern(backend)
    assets = [a for a in release["assets"] if match(a["name"])][:1]
    if backend == "cuda":
        # Thêm gói thư viện CUDA đúng phiên bản (vd cuda-12.4) của tệp chính
        cuda_ver = re.search(r"cuda-([\d.]+)", assets[0]["name"]).group(1)
        assets += [a for a in release["assets"]
                   if a["name"] == f"cudart-llama-bin-win-cuda-{cuda_ver}-x64.zip"]

    m.LLAMA_DIR.mkdir(parents=True, exist_ok=True)
    for a in assets:
        zip_path = m.TOOLS / a["name"]
        print(f"Tải {a['name']} ({a['size'] / 2**20:,.0f} MB)...")
        download(a["browser_download_url"], zip_path, a["size"])
        extract(zip_path, m.LLAMA_DIR)
        zip_path.unlink()

    # Một số bản giải nén vào thư mục con -> đưa mọi tệp ra tools\llama.cpp\ cho gọn
    found = next(m.LLAMA_DIR.rglob("llama-server.exe"), None)
    if found is None:
        m.fail("Giải nén xong nhưng không thấy llama-server.exe.")
    if found.parent != m.LLAMA_DIR:
        for item in found.parent.iterdir():
            shutil.move(str(item), str(m.LLAMA_DIR / item.name))
    m.VERSION_FILE.write_text(tag)       # nhớ phiên bản để tải mã nguồn CÙNG bản khi cần
    subprocess.run([str(m.SERVER_EXE), "--version"])


def download_llama_source() -> None:
    """Tải mã nguồn llama.cpp (chỉ để lấy convert_hf_to_gguf.py + gguf-py) vào tools\\llama.cpp-src\\.

    Dùng đúng phiên bản của llama-server.exe (ghi trong tools\\llama.cpp\\VERSION.txt) để tệp
    GGUF tạo ra chắc chắn đọc được. Không có VERSION.txt thì dùng bản mới nhất
    (công cụ chuyển đổi tương thích ngược).
    """
    if (m.LLAMA_SRC / "convert_hf_to_gguf.py").exists():
        return
    if m.VERSION_FILE.exists():
        tag = m.VERSION_FILE.read_text().strip()
    else:
        tag = find_release(m.C["BACKEND"])["tag_name"]
    print(f"Tải mã nguồn llama.cpp {tag} (để lấy công cụ chuyển đổi GGUF)...")
    src_zip = m.TOOLS / "llama.cpp-src.zip"
    tmp = m.TOOLS / "_src_tmp"
    download(f"https://github.com/ggml-org/llama.cpp/archive/refs/tags/{tag}.zip", src_zip)
    shutil.rmtree(tmp, ignore_errors=True)
    extract(src_zip, tmp)
    top = next(tmp.iterdir())               # zip chứa 1 thư mục: llama.cpp-<tag>
    shutil.move(str(top), str(m.LLAMA_SRC))
    shutil.rmtree(tmp)
    src_zip.unlink()


# -----------------------------------------------------------------------------
# 2 + 3. Model từ Hugging Face
# -----------------------------------------------------------------------------
def setup_embedding(srv: dict) -> None:
    """Tải tệp GGUF Q8_0 của Qwen3-Embedding-<SIZE> (Qwen phát hành sẵn) vào models\\."""
    size, model = srv["size"], srv["model"]
    m.step(f"2/3 Qwen3-Embedding-{size} (GGUF Q8_0)")
    if model.exists():
        print(f"Đã có models\\{model.name}")
        return
    from huggingface_hub import hf_hub_download
    # Qwen phát hành sẵn bản GGUF: chỉ tải đúng 1 tệp Q8_0 trong kho
    hf_hub_download(f"Qwen/Qwen3-Embedding-{size}-GGUF", model.name,
                    local_dir=str(m.MODELS))
    # hf_hub_download để lại thư mục ghi chú tải models\.cache\ -> không cần nữa
    shutil.rmtree(m.MODELS / ".cache", ignore_errors=True)


def setup_reranker(srv: dict) -> None:
    """Tải Qwen3-Reranker-<SIZE> bản gốc (Hugging Face) rồi chuyển sang GGUF Q8_0 bằng llama.cpp."""
    size, model = srv["size"], srv["model"]
    m.step(f"3/3 Qwen3-Reranker-{size} (tải bản gốc rồi chuyển sang GGUF Q8_0)")
    if model.exists():
        print(f"Đã có models\\{model.name}")
        return
    from huggingface_hub import snapshot_download

    # Tên thư mục PHẢI chứa "Qwen3-Reranker": công cụ chuyển đổi dựa vào đó để
    # biết đây là reranker và tạo phần chấm điểm yes/no.
    hf_dir = m.MODELS / "hf" / f"Qwen3-Reranker-{size}"
    snapshot_download(f"Qwen/Qwen3-Reranker-{size}", local_dir=str(hf_dir))

    # Công cụ chuyển đổi nằm trong mã nguồn llama.cpp -> tải khi cần
    download_llama_source()

    # Công cụ chuyển đổi cần thêm 2 thư viện nhỏ (chatbot không dùng nên chưa có)
    print("Cài sentencepiece, protobuf (cho công cụ chuyển đổi)...")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "sentencepiece", "protobuf"])
    if r.returncode != 0:
        m.fail("Cài sentencepiece/protobuf thất bại.")

    # Ghi ra tệp tạm, chuyển xong mới đổi tên -> lỗi giữa chừng không để lại tệp hỏng.
    # convert_hf_to_gguf.py tự dùng thư mục gguf-py đi kèm mã nguồn (đúng phiên bản).
    tmp_out = model.with_name(model.stem + ".part.gguf")
    r = subprocess.run([sys.executable, str(m.LLAMA_SRC / "convert_hf_to_gguf.py"),
                        str(hf_dir), "--outfile", str(tmp_out), "--outtype", "q8_0"])
    if r.returncode != 0:
        tmp_out.unlink(missing_ok=True)
        m.fail("Chuyển đổi reranker sang GGUF thất bại (xem thông báo phía trên).")
    tmp_out.replace(model)

    # Chuyển xong: bản gốc reranker và mã nguồn llama.cpp không còn cần -> xoá cho nhẹ ổ đĩa
    # (lần sau cần chuyển cỡ model khác thì script tự tải lại).
    shutil.rmtree(m.MODELS / "hf", ignore_errors=True)
    shutil.rmtree(m.LLAMA_SRC, ignore_errors=True)
    print("Đã xoá thư mục tạm models\\hf\\ và tools\\llama.cpp-src\\.")


# -----------------------------------------------------------------------------
def main() -> None:
    m.print_config()
    try:
        import huggingface_hub  # noqa: F401  (chỉ kiểm tra đã cài chưa)
    except ImportError:
        m.fail("Python này chưa có thư viện huggingface_hub. Hãy chạy bằng python của "
               "môi trường ảo:  .venv\\Scripts\\python scripts\\model_servers\\setup.py")
    m.MODELS.mkdir(parents=True, exist_ok=True)

    setup_llama()
    # Chỉ tải model của server có "CHAY": True (mỗi server đúng SIZE của nó)
    embed, rerank = m.ALL_SERVERS
    if embed["run"]:
        setup_embedding(embed)
    else:
        m.step('2/3 Bỏ qua model embedding ("CHAY": False trong khối EMBED)')
    if rerank["run"]:
        setup_reranker(rerank)
    else:
        m.step('3/3 Bỏ qua model rerank ("CHAY": False trong khối RERANK)')

    m.step("Xong. Các tệp model:")
    for f in sorted(m.MODELS.glob("*.gguf")):
        print(f"   {f.name:<40} {f.stat().st_size / 2**20:>8,.0f} MB")
    print("\nTiếp theo:  .venv\\Scripts\\python scripts\\model_servers\\start.py")


if __name__ == "__main__":
    main()
