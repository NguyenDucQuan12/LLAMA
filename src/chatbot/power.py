"""
power.py – Giữ cho máy Windows KHÔNG tự ngủ trong lúc chatbot đang làm việc.

Vì sao cần? (lỗi "server embedding/rerank treo ~20 phút" ngày 16/12/2026)
    Log Windows cho thấy lúc 11:59:46 máy vào "Modern Standby" (lý do: gập nắp
    laptop) và 12:19:33 mới thức dậy. Laptop dùng Modern Standby (S0 Low Power
    Idle): khi ngủ, Windows ĐÓNG BĂNG mọi chương trình desktop – cả llama-server
    lẫn chính chatbot – và tắt GPU. Vì vậy:
        - llama-server đang chấm rerank thì đứng yên giữa chừng,
        - timeout 60/120 giây của chatbot cũng không chạy (chatbot cũng bị đóng băng),
        - khi máy thức dậy, đồng hồ nhảy 20 phút -> request báo ReadTimeout.
    Không phải lỗi của llama-server hay của code tìm kiếm.

Module này làm gì?
    Gửi cho Windows một "power request" (giống trình phát video khi đang chiếu
    phim): "hệ thống đang bận, đừng tự ngủ". Có hiệu lực với việc ngủ do HẾT
    THỜI GIAN CHỜ (để máy không dùng một lúc, tắt màn hình khi chạy pin...).

    KHÔNG chặn được việc ngủ khi GẬP NẮP hoặc BẤM NÚT NGUỒN – đó là thao tác
    của người dùng, Windows luôn ưu tiên. Nếu laptop dùng làm server, hãy đặt
    "When I close the lid: Do nothing" khi cắm sạc (xem docs/HUONG_DAN.md, mục Xử lý lỗi).

Chế độ (KEEP_AWAKE trong .env):
    off    : không làm gì
    busy   : (mặc định) giữ máy thức chỉ TRONG LÚC đang trả lời một câu hỏi
    always : giữ máy thức suốt thời gian chạy "chatbot ui" / "chatbot api"

Trên Linux/macOS các hàm ở đây không làm gì (an toàn khi chạy ở máy khác).
"""

from __future__ import annotations

import logging
import sys
import threading
from contextlib import contextmanager

log = logging.getLogger(__name__)

# Hằng số của Windows API (winnt.h / winbase.h)
_POWER_REQUEST_CONTEXT_VERSION = 0
_POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0x1
_PowerRequestSystemRequired = 1      # "hệ thống đang bận, đừng tự ngủ"
_PowerRequestExecutionRequired = 3   # "tiến trình cần tiếp tục chạy" (Windows 8+)

_lock = threading.Lock()
_count = 0                # số "người" đang cần máy thức (đếm tham chiếu)
_handle = None            # handle của power request (một cái cho cả tiến trình)


def _create_request(reason: str):
    """Tạo power request bằng kernel32 (chỉ Windows). Trả về handle hoặc None nếu lỗi."""
    import ctypes
    from ctypes import wintypes

    class REASON_CONTEXT(ctypes.Structure):  # noqa: N801 – tên giữ giống Windows API
        _fields_ = [("Version", wintypes.ULONG), ("Flags", wintypes.DWORD),
                    ("SimpleReasonString", wintypes.LPWSTR)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.PowerCreateRequest.restype = wintypes.HANDLE
    k32.PowerCreateRequest.argtypes = [ctypes.POINTER(REASON_CONTEXT)]
    k32.PowerSetRequest.argtypes = [wintypes.HANDLE, ctypes.c_int]
    k32.PowerSetRequest.restype = wintypes.BOOL

    ctx = REASON_CONTEXT(_POWER_REQUEST_CONTEXT_VERSION, _POWER_REQUEST_CONTEXT_SIMPLE_STRING, reason)
    h = k32.PowerCreateRequest(ctypes.byref(ctx))
    if not h or h == wintypes.HANDLE(-1).value:
        log.warning("PowerCreateRequest lỗi %s", ctypes.get_last_error())
        return None
    # Bắt buộc phải thành công: đây là request chính chặn ngủ do hết thời gian chờ
    ok = k32.PowerSetRequest(h, _PowerRequestSystemRequired)
    # ExecutionRequired có thể không có trên Windows cũ -> lỗi cũng bỏ qua
    k32.PowerSetRequest(h, _PowerRequestExecutionRequired)
    if not ok:
        log.warning("PowerSetRequest lỗi %s", ctypes.get_last_error())
    return h


def _clear_request(h) -> None:
    """Gỡ cả hai power request rồi đóng handle (ngược lại với _create_request)."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.PowerClearRequest.argtypes = [wintypes.HANDLE, ctypes.c_int]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    for kind in (_PowerRequestSystemRequired, _PowerRequestExecutionRequired):
        k32.PowerClearRequest(h, kind)
    k32.CloseHandle(h)


def acquire(reason: str = "chatbot đang trả lời câu hỏi") -> None:
    """Báo Windows "đang bận". Gọi lồng nhau / nhiều luồng cùng lúc đều an toàn (đếm tham chiếu)."""
    global _count, _handle
    if sys.platform != "win32":
        return
    with _lock:
        _count += 1   # chỉ lần đầu (0 -> 1) mới tạo request thật; các lần sau chỉ tăng bộ đếm
        if _count == 1 and _handle is None:
            try:
                _handle = _create_request(reason)
            except Exception as e:  # noqa: BLE001 – không giữ được máy thức cũng không được làm hỏng hỏi đáp
                log.warning("Không tạo được power request: %s", e)


def release() -> None:
    """Hết bận: khi không còn ai cần, xoá power request để máy ngủ bình thường."""
    global _count, _handle
    if sys.platform != "win32":
        return
    with _lock:
        _count = max(0, _count - 1)   # max(0, ...) phòng release() thừa không làm đếm âm
        if _count == 0 and _handle is not None:
            try:
                _clear_request(_handle)
            except Exception as e:  # noqa: BLE001
                log.warning("Không xoá được power request: %s", e)
            _handle = None


@contextmanager
def keep_awake(reason: str = "chatbot đang trả lời câu hỏi"):
    """
    Dùng:  with keep_awake(): ...   -> máy không tự ngủ trong khối lệnh.
    Chỉ có tác dụng khi KEEP_AWAKE=busy (hoặc always – khi đó máy đã được giữ thức sẵn).
    """
    from chatbot.config import settings

    if settings.keep_awake != "busy":
        yield
        return
    acquire(reason)
    try:
        yield
    finally:
        release()


def hold_if_always(what: str) -> None:
    """Gọi khi khởi động ui/api: KEEP_AWAKE=always -> giữ máy thức tới khi tắt chương trình."""
    from chatbot.config import settings

    if settings.keep_awake == "always":
        acquire(f"chatbot {what} đang phục vụ")
        log.info("KEEP_AWAKE=always: Windows sẽ không tự ngủ khi %s đang chạy (gập nắp vẫn ngủ).", what)


def active() -> bool:
    """Có đang giữ máy thức không (để kiểm tra / hiển thị)."""
    return _handle is not None
