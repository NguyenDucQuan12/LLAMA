r"""
seed_demo_data.py – Thêm DỮ LIỆU MẪU vào hai database test để thử chatbot hỏi đáp SQL.

Trước đó (máy chưa có hai CSDL): chạy scripts\demo\create_demo_databases.sql trong SSMS
để tạo hai CSDL mẫu với bảng rỗng (docs/HUONG_DAN.md, mục 2, Bước 5).

Chạy (cần tài khoản Windows có quyền ghi vào database, ví dụ tài khoản dùng SSMS;
máy chủ SQL lấy từ SQL_SERVER trong .env):
    .\.venv\Scripts\python scripts\demo\seed_demo_data.py

Script chạy lại được nhiều lần: mỗi lần chạy sẽ XOÁ dữ liệu mẫu cũ (theo dấu
đánh dấu, xem scripts\demo\remove_demo_data.sql) rồi thêm lại bộ mới giống hệt
(random.seed cố định -> cùng dữ liệu, để kết quả đánh giá so sánh được).

Dữ liệu được thiết kế có "câu chuyện" để câu hỏi thử có đáp án rõ ràng:

  LabelHistTest (kiểm tra nhãn sản phẩm bằng camera)
    - 45 ngày (2026-11-02 .. 2026-12-16), 4 trạm ST-01..ST-04, 4 mẫu nhãn (master).
    - Bình thường ~4% NG. TRẠM ST-03 từ 2026-12-07 tăng lên ~25% NG, lỗi chủ yếu
      LOT_NO "blur" (ảnh mờ – giả định camera bẩn).
    - Mỗi bản ghi NG/REVIEW có 1–3 lỗi (Issues); QA xác nhận NG_CONFIRMED / FALSE_ALARM.
    - Queue_job.Jobs: việc xử lý ảnh phía server, có job lỗi "Camera timeout".

  WaveLoggerDB_Test (đo rung máy bằng logger)
    - 6 máy DEMO-*, mỗi máy 3 cảm biến; 2 logger DEMO-LG01, DEMO-LG02.
    - Mỗi logger 2 tệp đo/ngày; mỗi tệp có đặc trưng rung (RMS, Peak, Kurtosis...)
      cho từng cảm biến.
    - DEMO-GRIND-02 (máy mài core 2), cảm biến trục chính trục Z: RMS tăng dần từ
      2026-12-01, vượt ngưỡng cảnh báo 2.5 g khoảng 2026-12-09 và vượt ngưỡng báo
      động 4.0 g từ khoảng 2026-12-14.
    - Ngưỡng: RMS_WARN_G = 2.5, RMS_ALARM_G = 4.0 (chung); DEMO-COAT-01 có ngưỡng
      riêng RMS_WARN_G = 2.0. Có lịch sử thay đổi ngưỡng (ThresholdAudit).

Tên người trong dữ liệu mẫu là tên GIẢ, không phải nhân viên thật.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import uuid
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import pyodbc

ROOT = Path(__file__).resolve().parents[2]   # scripts\demo\ -> lên 2 cấp là thư mục dự án
sys.path.insert(0, str(ROOT / "src"))
from chatbot.config import settings  # noqa: E402

random.seed(20261216)
START = date(2026, 11, 2)
END = date(2026, 12, 16)
DAYS = [START + timedelta(days=i) for i in range((END - START).days + 1)]


def connect(database: str) -> pyodbc.Connection:
    """Kết nối bằng tài khoản Windows hiện tại (cần quyền ghi để thêm dữ liệu mẫu)."""
    cs = (f"DRIVER={{{settings.sql_driver}}};SERVER={settings.sql_server};DATABASE={database};"
          "Trusted_Connection=yes;TrustServerCertificate=yes;")
    return pyodbc.connect(cs, autocommit=False)


def run_cleanup() -> None:
    """Chạy remove_demo_data.sql (tách theo dòng GO như sqlcmd)."""
    sql = (Path(__file__).with_name("remove_demo_data.sql")).read_text(encoding="utf-8")
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)            # bỏ khối chú thích /* ... */
    con = connect("master")
    con.autocommit = True
    cur = con.cursor()
    for batch in re.split(r"^\s*GO\s*$", sql, flags=re.M):     # "GO" là dấu tách lô của sqlcmd
        body = "\n".join(ln for ln in batch.splitlines() if not ln.strip().startswith("PRINT")).strip()
        if body:
            cur.execute(body)
            while cur.nextset():
                pass
    con.close()
    print("Đã xoá dữ liệu mẫu cũ (nếu có).")


# =============================================================================
# 1. LabelHistTest
# =============================================================================
MASTERS = ["FIELDER25-LBL-V3", "FIELDER25FLEX-LBL-V2", "SION-BLUE-LBL-V5", "GAIA-NEXT-LBL-V1"]
STATIONS = ["ST-01", "ST-02", "ST-03", "ST-04"]
OPERATORS = {  # tên giả
    "ST-01": ("W1021", "Phạm Văn Hải"), "ST-02": ("W1034", "Lê Thị Mai"),
    "ST-03": ("W1047", "Hoàng Minh Tuấn"), "ST-04": ("W1052", "Đỗ Thu Trang"),
}
QA_PEOPLE = ["QA - Ngô Thanh Hà", "QA - Vũ Quốc Bảo"]
ROIS = [("LOT_NO", "ocr"), ("EXP_DATE", "ocr"), ("REF_CODE", "ocr"), ("BARCODE", "barcode"), ("LOGO", "pattern")]
KINDS = {
    "ocr": [("text_mismatch", "Chữ đọc được khác giá trị mong đợi"), ("blur", "Ảnh vùng chữ bị mờ, độ nét thấp"),
            ("missing", "Không tìm thấy vùng chữ")],
    "barcode": [("barcode_unreadable", "Không đọc được mã vạch"), ("text_mismatch", "Mã vạch khác giá trị mong đợi")],
    "pattern": [("position_shift", "Logo lệch vị trí quá dung sai"), ("missing", "Không tìm thấy logo")],
}


def seed_label_hist() -> None:
    con = connect("LabelHistTest")
    cur = con.cursor()
    cur.fast_executemany = True
    n_rec = n_iss = n_job = 0

    for d in DAYS:
        for st in STATIONS:
            for _ in range(random.randint(5, 9)):  # số lần kiểm tra mỗi trạm mỗi ngày
                ts = datetime(d.year, d.month, d.day, random.randint(7, 19), random.randint(0, 59), random.randint(0, 59))
                master = random.choice(MASTERS)
                # Tỷ lệ NG: bình thường 4%; ST-03 từ 07/12 tăng lên 25% (camera bẩn)
                bad = st == "ST-03" and d >= date(2026, 12, 7)
                r = random.random()
                p_ng, p_rev, p_err = (0.25, 0.08, 0.02) if bad else (0.04, 0.04, 0.01)
                decision = "NG" if r < p_ng else "REVIEW" if r < p_ng + p_rev else "ERROR" if r < p_ng + p_rev + p_err else "OK"

                origin = "server" if random.random() < 0.3 else "client"
                job_id = uuid.uuid4().hex if origin == "server" else None
                worker, op = OPERATORS[st]
                lot = f"{d:%y%m}{random.choice('ABCDE')}{random.randint(10, 99)}"
                expected = {"LOT_NO": lot, "EXP_DATE": f"{d.year + 3}-{d.month:02d}", "REF_CODE": master.split("-")[0]}

                # --- Lỗi chi tiết ---
                issues = []
                if decision in ("NG", "REVIEW"):
                    k = 1 if random.random() < 0.6 else random.randint(2, 3)
                    pool = ROIS[:]
                    if bad:  # trạm có vấn đề: gần như luôn có LOT_NO bị mờ
                        issues.append(("LOT_NO", "ocr", "blur", KINDS["ocr"][1][1]))
                        pool = [x for x in pool if x[0] != "LOT_NO"]
                    for roi, typ in random.sample(pool, k - len(issues)) if k > len(issues) else []:
                        kind, msg = random.choice(KINDS[typ])
                        issues.append((roi, typ, kind, msg))
                ng_rois = ",".join(i[0] for i in issues) if decision == "NG" else ""
                review_rois = ",".join(i[0] for i in issues) if decision == "REVIEW" else ""
                reason = "; ".join(f"{i[0]}: {i[3]}" for i in issues)
                error = None
                if decision == "ERROR":
                    error = random.choice(["Camera timeout sau 3000 ms", "Không đọc được tệp ảnh (file bị khoá)",
                                           "Không tìm thấy master " + master])
                    reason = "Lỗi xử lý: " + error

                # --- Kết luận của QA cho NG/REVIEW ---
                verdict, note, vby, vutc = "", "", None, None
                if decision in ("NG", "REVIEW") and d < END:
                    if decision == "NG":
                        verdict = random.choices(["NG_CONFIRMED", "FALSE_ALARM"], [0.7, 0.3])[0]
                    else:
                        verdict = random.choice(["NG_CONFIRMED", "FALSE_ALARM"])
                    note = {"NG_CONFIRMED": "Xác nhận lỗi, đã loại sản phẩm", "FALSE_ALARM": "Kiểm tra lại bằng mắt: đạt"}[verdict]
                    if bad and verdict == "FALSE_ALARM":
                        note = "Ảnh mờ do ống kính camera bẩn, sản phẩm thực tế đạt"
                    vby = random.choice(QA_PEOPLE)
                    vutc = ts - timedelta(hours=7) + timedelta(hours=random.randint(1, 20))

                rec = (
                    uuid.uuid4().hex, job_id, origin, ts, ts - timedelta(hours=7), master,
                    hashlib.sha256(master.encode()).hexdigest(), decision, 0 if decision == "ERROR" else 1,
                    reason, ng_rois, review_rois, len(issues),
                    f"IMG_{ts:%Y%m%d_%H%M%S}_{st.replace('-', '')}.png",
                    f"\\\\label-share\\{st}\\{d:%Y-%m-%d}\\IMG_{ts:%H%M%S}.png", "demo", st,
                    json.dumps(expected, ensure_ascii=False), worker, random.randint(280, 1400),
                    f"archive\\{d:%Y\\%m\\%d}", None, error, verdict, note, vby, vutc, op,
                )
                cur.execute(
                    """INSERT INTO Inspection.Records
                       (uid, job_id, origin, inspected_at, saved_utc, master_id, master_fingerprint, decision,
                        checks_complete, reason, ng_rois, review_rois, defect_count, original_name, source_path,
                        source_mode, station, expected, worker_id, process_ms, archive_dir, sample_file, error,
                        verdict, verdict_note, verdict_by, verdict_utc, operator)
                       OUTPUT INSERTED.id
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rec)
                rec_id = cur.fetchone()[0]
                n_rec += 1

                for seq, (roi, typ, kind, msg) in enumerate(issues, 1):
                    exp_txt = expected.get(roi)
                    read_txt = None
                    if kind == "text_mismatch" and exp_txt:
                        read_txt = exp_txt[:-1] + random.choice("0123456789")
                    elif kind == "blur" and exp_txt:
                        read_txt = exp_txt[: len(exp_txt) // 2] + "??"
                    x, y = random.randint(40, 600), random.randint(30, 400)
                    cur.execute(
                        """INSERT INTO Inspection.Issues (record_id, seq, roi_name, roi_type, severity, kind, message,
                           read_text, expected_text, x1, y1, x2, y2) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (rec_id, seq, roi, typ, "NG" if decision == "NG" else "REVIEW", kind, msg,
                         read_txt, exp_txt, x, y, x + random.randint(80, 220), y + random.randint(20, 60)))
                    n_iss += 1

                # Job phía server tương ứng (đã xong)
                if job_id:
                    started = ts - timedelta(hours=7, seconds=random.randint(1, 5))
                    cur.execute(
                        """INSERT INTO Queue_job.Jobs (id, status, target, owner, claim_token, task, source,
                           original_name, master_id, params, created, started, finished, attempt, error, artifacts)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (job_id, "succeeded", st, f"worker-{random.randint(1, 3)}", str(uuid.uuid4()), "compare",
                         f"demo://{st}/{d:%Y%m%d}/{job_id[:8]}.png", f"IMG_{ts:%H%M%S}.png", master,
                         json.dumps({"threshold": 0.85}), started - timedelta(seconds=2), started,
                         started + timedelta(milliseconds=random.randint(300, 1500)), 1, None, "[]"))
                    n_job += 1

    # Thêm vài job lỗi (không có bản ghi kiểm tra), job đang chờ và 1 job đang chạy
    for i in range(18):
        d = random.choice(DAYS)
        created = datetime(d.year, d.month, d.day, random.randint(0, 12), random.randint(0, 59))
        cur.execute(
            """INSERT INTO Queue_job.Jobs (id, status, target, owner, claim_token, task, source, original_name,
               master_id, params, created, started, finished, attempt, error, artifacts)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uuid.uuid4().hex, "failed", random.choice(STATIONS), f"worker-{random.randint(1, 3)}", str(uuid.uuid4()),
             random.choice(["compare", "ocr"]), f"demo://failed/{i}.png", f"IMG_FAIL_{i}.png", random.choice(MASTERS),
             None, created, created + timedelta(seconds=1), created + timedelta(seconds=31), 2,
             random.choice(["Camera timeout sau 3000 ms", "Master không tồn tại", "Ảnh rỗng (0 byte)"]), "[]"))
        n_job += 1
    now = datetime(2026, 12, 16, 9, 30)
    for i in range(4):
        cur.execute(
            """INSERT INTO Queue_job.Jobs (id, status, target, task, source, original_name, master_id, created, attempt, artifacts)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (uuid.uuid4().hex, "queued", random.choice(STATIONS), "compare", f"demo://queued/{i}.png",
             f"IMG_Q_{i}.png", random.choice(MASTERS), now + timedelta(minutes=i), 0, "[]"))
        n_job += 1
    cur.execute(
        """INSERT INTO Queue_job.Jobs (id, status, target, owner, claim_token, task, source, original_name, master_id,
           created, started, attempt, artifacts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (uuid.uuid4().hex, "running", "ST-02", "worker-9", str(uuid.uuid4()), "compare", "demo://running/0.png",
         "IMG_R_0.png", MASTERS[0], now, now + timedelta(seconds=1), 1, "[]"))
    n_job += 1

    con.commit()
    con.close()
    print(f"LabelHistTest: {n_rec} bản ghi kiểm tra, {n_iss} lỗi chi tiết, {n_job} job.")


# =============================================================================
# 2. WaveLoggerDB_Test
# =============================================================================
MACHINES = [
    ("DEMO-COIL-01", "Máy cuốn coil 1", "Coiling"), ("DEMO-COIL-02", "Máy cuốn coil 2", "Coiling"),
    ("DEMO-GRIND-01", "Máy mài core 1", "Grinding"), ("DEMO-GRIND-02", "Máy mài core 2", "Grinding"),
    ("DEMO-COAT-01", "Máy phủ polymer 1", "Coating"), ("DEMO-LASER-01", "Máy laser marker 1", "Marking"),
]
POSITIONS = [("DEMO-MOTOR", "Động cơ"), ("DEMO-SPINDLE", "Trục chính"), ("DEMO-GEAR", "Hộp số")]
SENSOR_LAYOUT = [("DEMO-MOTOR", "X"), ("DEMO-MOTOR", "Y"), ("DEMO-SPINDLE", "Z")]
FAULTY = ("DEMO-GRIND-02", "DEMO-SPINDLE", "Z")   # cảm biến có rung tăng dần


def _rms(machine: str, pos: str, axis: str, ts: datetime) -> float:
    """RMS (g) giả lập: nền 0.6–1.2 g + nhiễu; cảm biến hỏng tăng tuyến tính từ 01/12."""
    # zlib.crc32 cho cùng kết quả mọi lần chạy (hash() của Python thì không)
    base = 0.6 + (zlib.crc32(f"{machine}|{pos}|{axis}".encode()) % 60) / 100
    val = base * random.uniform(0.9, 1.1)
    if (machine, pos, axis) == FAULTY and ts.date() >= date(2026, 12, 1):
        days = (ts - datetime(2026, 12, 1)).total_seconds() / 86400
        val += 0.22 * days + 0.012 * days ** 2      # ~2.5 g quanh 09/12, ~4 g quanh 14/12
    return round(val, 3)


def seed_wave_logger() -> None:
    con = connect("WaveLoggerDB_Test")
    cur = con.cursor()

    def ins(sql: str, params: tuple) -> int:
        """INSERT một dòng và trả về khoá tự tăng (IDENTITY) vừa sinh."""
        # SET NOCOUNT ON: INSERT không trả "số dòng" -> kết quả đầu tiên chính là SELECT
        cur.execute("SET NOCOUNT ON; " + sql + "; SELECT CAST(SCOPE_IDENTITY() AS bigint)", params)
        return int(cur.fetchone()[0])

    loggers = {code: ins("INSERT INTO dbo.Logger (LoggerCode, Description, IsActive) VALUES (?,?,1)", (code, desc))
               for code, desc in [("DEMO-LG01", "Logger demo khu Coiling/Grinding (8 kênh)"),
                                  ("DEMO-LG02", "Logger demo khu Grinding/Coating/Marking (8 kênh)")]}
    machines = {code: ins("INSERT INTO dbo.Machine (MachineCode, MachineName, Area, SortOrder, IsActive) VALUES (?,?,?,?,1)",
                          (code, name, area, i)) for i, (code, name, area) in enumerate(MACHINES, 1)}
    positions = {code: ins("INSERT INTO dbo.Position (PositionCode, PositionName, SortOrder) VALUES (?,?,?)", (code, name, i))
                 for i, (code, name) in enumerate(POSITIONS, 1)}

    sensors = {}  # (machine, pos, axis) -> SensorId
    for m in machines:
        for pos, axis in SENSOR_LAYOUT:
            code = f"{m}-{pos.replace('DEMO-', '')}-{axis}"
            sensors[(m, pos, axis)] = ins(
                """INSERT INTO dbo.Sensor (SensorCode, MachineId, PositionId, Axis, Unit, Sensitivity, IsActive, Note, CreatedAtUtc)
                   VALUES (?,?,?,?,?,?,1,?,?)""",
                (code, machines[m], positions[pos], axis, "g", 100.0, "Cảm biến gia tốc 100 mV/g (demo)", datetime(2026, 10, 1)))

    # 3 máy đầu -> logger 1, 3 máy sau -> logger 2; mỗi cảm biến một kênh
    lg_machines = {"DEMO-LG01": [m for m, *_ in MACHINES[:3]], "DEMO-LG02": [m for m, *_ in MACHINES[3:]]}
    for lg, ms in lg_machines.items():
        ch = 1
        for m in ms:
            for pos, axis in SENSOR_LAYOUT:
                cur.execute("INSERT INTO dbo.ChannelMap (LoggerId, ChannelName, SensorId, ValidFrom, Note) VALUES (?,?,?,?,?)",
                            (loggers[lg], f"CH{ch}", sensors[(m, pos, axis)], datetime(2026, 10, 1), "demo"))
                ch += 1

    # Ngưỡng và lịch sử thay đổi
    for key, val, mid in [("RMS_WARN_G", "2.5", None), ("RMS_ALARM_G", "4.0", None),
                          ("RMS_WARN_G", "2.0", machines["DEMO-COAT-01"])]:
        cur.execute("""INSERT INTO dbo.ThresholdSetting (MachineId, SettingKey, SettingValue, UpdatedAtUtc, UpdatedByName, UpdatedByCode)
                       VALUES (?,?,?,?,?,?)""", (mid, key, val, datetime(2026, 11, 20, 2, 15), "Trịnh Văn Long", "DEMO01"))
    for when, key, old, new, mc, note in [
        (datetime(2026, 10, 15, 3, 0), "RMS_WARN_G", None, "3.0", None, "Thiết lập ban đầu"),
        (datetime(2026, 10, 15, 3, 1), "RMS_ALARM_G", None, "4.5", None, "Thiết lập ban đầu"),
        (datetime(2026, 11, 20, 2, 15), "RMS_WARN_G", "3.0", "2.5", None, "Hạ ngưỡng sau sự cố vòng bi máy cuốn"),
        (datetime(2026, 11, 20, 2, 16), "RMS_ALARM_G", "4.5", "4.0", None, "Hạ ngưỡng theo khuyến nghị bảo dưỡng"),
        (datetime(2026, 11, 25, 8, 40), "RMS_WARN_G", None, "2.0", "DEMO-COAT-01", "Máy phủ nhạy rung, đặt ngưỡng riêng"),
    ]:
        cur.execute("""INSERT INTO dbo.ThresholdAudit (ChangeSetId, ChangedAtUtc, EmployeeName, EmployeeCode, MachineId,
                       MachineCode, SettingKey, OldValue, NewValue, Source, ClientInfo, Note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), when, "Trịnh Văn Long", "DEMO01", machines.get(mc), mc, key, old, new, "web",
                     "demo", note))

    # Tệp đo + đặc trưng rung: mỗi logger 2 tệp/ngày (08:00 và 20:00)
    n_files = n_feat = n_logs = 0
    for d in DAYS:
        for lg, ms in lg_machines.items():
            for hour in (8, 20):
                ts = datetime(d.year, d.month, d.day, hour, random.randint(0, 5))
                path = f"\\\\DEMO\\{lg}\\{d:%Y-%m-%d}\\W{ts:%H%M}.csv"
                fid = ins(
                    """INSERT INTO dbo.ImportFile (LoggerId, StartTime, SampleRateHz, SampleCount, ChannelCount, ContentHash,
                       SourcePath, PathHash, ByteSize, ModifiedNs, ImportedAtUtc) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (loggers[lg], ts, 10240.0, 102400, 9, os.urandom(32), path,
                     hashlib.sha256(path.encode()).digest(), random.randint(9_000_000, 9_400_000),
                     int(ts.timestamp() * 1e9), ts - timedelta(hours=7) + timedelta(minutes=3)))
                n_files += 1
                for m in ms:
                    for pos, axis in SENSOR_LAYOUT:
                        rms = _rms(m, pos, axis, ts)
                        faulty = (m, pos, axis) == FAULTY and d >= date(2026, 12, 1)
                        crest = random.uniform(4.5, 6.5) if faulty else random.uniform(3.0, 3.8)
                        peak = round(rms * crest, 3)
                        kurt = random.uniform(4.5, 8.0) if faulty else random.uniform(2.8, 3.3)
                        cur.execute(
                            """INSERT INTO dbo.ChannelFeature (FileId, SensorId, SampleCount, MeanV, Rms, Peak, PeakToPeak,
                               CrestFactor, Kurtosis, Skewness, MinV, MaxV) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (fid, sensors[(m, pos, axis)], 102400, round(random.uniform(-0.02, 0.02), 4), rms, peak,
                             round(peak * 2 * random.uniform(0.95, 1.0), 3), round(crest, 2), round(kurt, 2),
                             round(random.uniform(-0.2, 0.2), 3), -peak, peak))
                        n_feat += 1
                status, msg = "Imported", "Đã nạp 9 kênh"
                r = random.random()
                if r < 0.04:
                    status, msg = "Warning", "Thiếu 2% mẫu (gap 0.4 s) – vẫn nạp"
                elif r < 0.06:
                    status, msg = "Duplicate", "Tệp trùng nội dung với tệp đã nạp"
                cur.execute("""INSERT INTO dbo.WaveImportLogs (LoggedAt, Status, LoggerCode, SourcePath, FileId, ByteSize,
                               Message, DurationMs, MachineName) VALUES (?,?,?,?,?,?,?,?,?)""",
                            (ts - timedelta(hours=7) + timedelta(minutes=3), status, lg, path, fid,
                             random.randint(9_000_000, 9_400_000), msg, random.randint(800, 4000), "DEMO-PC"))
                n_logs += 1
    # Vài lần nạp lỗi (không tạo tệp)
    for i in range(6):
        d = random.choice(DAYS[-20:])
        cur.execute("""INSERT INTO dbo.WaveImportLogs (LoggedAt, Status, LoggerCode, SourcePath, Message, DurationMs, MachineName)
                       VALUES (?,?,?,?,?,?,?)""",
                    (datetime(d.year, d.month, d.day, 1, 3), "Error", "DEMO-LG02", f"\\\\DEMO\\DEMO-LG02\\{d}\\BAD{i}.csv",
                     "Sai định dạng header: không thấy #BeginHeader", 120, "DEMO-PC"))
        n_logs += 1

    con.commit()
    con.close()
    print(f"WaveLoggerDB_Test: {len(machines)} máy, {len(sensors)} cảm biến, {n_files} tệp đo, "
          f"{n_feat} dòng đặc trưng rung, {n_logs} dòng log.")


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    run_cleanup()
    seed_label_hist()
    seed_wave_logger()
