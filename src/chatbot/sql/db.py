"""
sql/db.py – Kết nối SQL Server ở chế độ CHỈ ĐỌC, mô tả cấu trúc bảng cho model,
và chạy câu SELECT do model viết.

Hai cách đăng nhập (SQL_AUTH trong .env):
    windows : dùng tài khoản Windows đang chạy chương trình, rồi NGAY LẬP TỨC
              chạy "EXECUTE AS USER = 'chatbot_reader' WITH NO REVERT".
              -> mọi câu lệnh sau đó chạy với quyền của chatbot_reader (chỉ đọc,
              không thấy bảng nhạy cảm), và KHÔNG thể quay lại quyền gốc trên
              kết nối đó. Dùng khi SQL Server chưa bật đăng nhập bằng mật khẩu
              (Mixed Mode).
    sql     : đăng nhập thẳng bằng login chatbot_reader + mật khẩu (SQL_USER,
              SQL_PASSWORD). Cách chuẩn khi chạy trên máy chủ, cần bật Mixed Mode.

Login chatbot_reader được tạo bởi scripts/sql/01_readonly_user.sql
(db_datareader + DENY trên các bảng nhạy cảm).

Giới hạn khi chạy truy vấn:
    - Tối đa SQL_MAX_ROWS dòng được lấy về (đủ để model đọc, không làm tràn prompt).
    - Quá SQL_TIMEOUT giây -> huỷ truy vấn.
    - Luôn ROLLBACK và đóng kết nối sau mỗi truy vấn.
"""

from __future__ import annotations

import datetime as dt
import decimal
import logging
import time
from dataclasses import dataclass, field
from functools import cached_property

import pyodbc
import yaml

from chatbot.config import PROJECT_ROOT, settings
from chatbot.sql.guard import SqlRejected, check_select

log = logging.getLogger(__name__)

# QUAN TRỌNG khi dùng EXECUTE AS ... WITH NO REVERT: kết nối đã "đổi vai" không
# được trả về bể (pool) để dùng lại. Tắt pooling -> mỗi lần mở là kết nối mới,
# đóng là đóng hẳn. Phải đặt TRƯỚC lần kết nối đầu tiên.
pyodbc.pooling = False

# Các hằng số giới hạn (tránh prompt/kết quả quá dài):
MAX_CELL_CHARS = 200        # mỗi ô trong kết quả cắt còn bấy nhiêu ký tự (tránh cột văn bản dài)
DISTINCT_LIMIT = 12         # cột có <= 12 giá trị khác nhau -> liệt kê giá trị cho model biết
DISTINCT_MAX_ROWS = 300_000 # bảng lớn hơn thì không quét giá trị (tốn thời gian)
# Kiểu cột bỏ qua khi mô tả cho model (nhị phân/không đọc được bằng chữ)
_SKIP_TYPES = {"binary", "varbinary", "image", "timestamp", "rowversion", "geography", "geometry", "xml", "hierarchyid"}
# Kiểu chữ: chỉ các cột này mới được quét danh sách giá trị riêng biệt
_TEXT_TYPES = {"char", "varchar", "nchar", "nvarchar"}


# --------------------------------------------------------------------------- #
# Kết nối
# --------------------------------------------------------------------------- #
def open_connection(server: str, database: str, user: str, password: str,
                    autocommit: bool = False, app: str = "chatbot") -> pyodbc.Connection:
    """
    Mở kết nối dưới quyền của `user` (dùng chung cho CSDL nghiệp vụ và CSDL lưu hội thoại):
        SQL_AUTH=sql     : đăng nhập thẳng bằng user + password
        SQL_AUTH=windows : đăng nhập Windows rồi "EXECUTE AS USER = user WITH NO REVERT"
    """
    if not user.replace("_", "").isalnum():
        # Tên user được ghép vào câu lệnh EXECUTE AS -> chỉ cho chữ/số/_ để không thể chèn lệnh
        raise ValueError("Tên user SQL chỉ được chứa chữ, số và dấu _")
    parts = [
        f"DRIVER={{{settings.sql_driver}}}",
        f"SERVER={server}",
        f"DATABASE={database}",
        "Encrypt=yes",
        "TrustServerCertificate=yes",     # SQL Express nội bộ dùng chứng chỉ tự ký
        f"APP={app}",                     # tên ứng dụng hiện trong SQL Server (dễ theo dõi)
    ]
    if settings.sql_auth == "sql":
        parts += [f"UID={user}", f"PWD={password}"]
    else:
        parts.append("Trusted_Connection=yes")
    conn = pyodbc.connect(";".join(parts), timeout=10, autocommit=autocommit)
    conn.timeout = settings.sql_timeout          # giới hạn thời gian MỖI câu lệnh (giây)
    cur = conn.cursor()
    if settings.sql_auth == "windows":
        # Đổi sang quyền của user, không cho quay lại quyền gốc trên kết nối này
        cur.execute(f"EXECUTE AS USER = '{user}' WITH NO REVERT;")
    cur.execute("SET LOCK_TIMEOUT 5000;")        # chờ khoá tối đa 5 giây, không làm kẹt hệ thống khác
    return conn


def connect(database: str) -> pyodbc.Connection:
    """Mở kết nối tới một CSDL nghiệp vụ với quyền chỉ-đọc của chatbot_reader."""
    if database not in settings.sql_database_list:
        raise SqlRejected(f"CSDL '{database}' không nằm trong SQL_DATABASES ({', '.join(settings.sql_database_list)}).")
    return open_connection(settings.sql_server, database, settings.sql_user, settings.sql_password)


# --------------------------------------------------------------------------- #
# Kết quả truy vấn
# --------------------------------------------------------------------------- #
@dataclass
class QueryResult:
    """Kết quả (hoặc lỗi) của một câu SELECT: tên cột, các dòng, cờ cắt bớt, thời gian chạy."""
    database: str
    sql: str
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False          # còn dòng nhưng đã bị cắt ở SQL_MAX_ROWS
    error: str = ""                  # rỗng = thành công
    seconds: float = 0.0
    unavailable: bool = False        # lỗi KẾT NỐI / QUYỀN vào CSDL (không phải lỗi câu SQL) -> sửa SQL vô ích

    @property
    def ok(self) -> bool:
        """True nếu truy vấn chạy thành công (không có lỗi)."""
        return not self.error

    def as_text(self, max_rows: int | None = None) -> str:
        """Kết quả dạng bảng chữ "cột | cột" để đưa cho model đọc / in ra màn hình."""
        if self.error:
            return f"LỖI: {self.error}"
        if not self.columns:
            return "(câu lệnh không trả về bảng)"
        rows = self.rows if max_rows is None else self.rows[:max_rows]
        lines = [" | ".join(self.columns)]
        lines += [" | ".join(_cell(v) for v in r) for r in rows]
        if not self.rows:
            lines.append("(không có dòng nào)")
        if self.truncated:
            lines.append(f"(CHỈ HIỂN THỊ {len(self.rows)} DÒNG ĐẦU – còn nữa. Hãy dùng GROUP BY / TOP / điều kiện lọc để thu gọn.)")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        """Dạng dict gọn (tối đa 20 dòng) để ghi trace / hiện ở tab Dev."""
        return {"database": self.database, "sql": self.sql, "columns": self.columns,
                "rows": [[_cell(v) for v in r] for r in self.rows[:20]], "row_count": len(self.rows),
                "truncated": self.truncated, "error": self.error, "seconds": round(self.seconds, 3)}


def _cell(v) -> str:
    """Đổi giá trị một ô thành chuỗi gọn."""
    if v is None:
        return "NULL"
    if isinstance(v, (bytes, bytearray)):
        return f"<nhị phân {len(v)} byte>"
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S") if v.microsecond == 0 else v.isoformat(sep=" ", timespec="milliseconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, decimal.Decimal):
        return format(v.normalize(), "f") if v == v.to_integral() else str(v)
    s = str(v).replace("\n", " ").replace("|", "/")
    return s if len(s) <= MAX_CELL_CHARS else s[: MAX_CELL_CHARS - 1] + "…"


def run_query(database: str, sql: str) -> QueryResult:
    """
    Kiểm tra (guard) rồi chạy một câu SELECT. KHÔNG ném lỗi: lỗi được ghi vào
    QueryResult.error để model đọc và tự sửa câu SQL.
    """
    res = QueryResult(database=database, sql=(sql or "").strip())
    t0 = time.time()
    try:
        checked = check_select(sql, database, settings.sql_excluded)
        res.sql = checked.sql
        try:
            conn = connect(database)
        except pyodbc.Error:
            # Không vào được CSDL (server tắt, user chatbot_reader bị mất do CSDL bị tạo lại...)
            res.unavailable = True
            raise
        try:
            cur = conn.cursor()
            cur.execute(checked.sql)
            if cur.description:
                res.columns = [d[0] for d in cur.description]
                fetched = cur.fetchmany(settings.sql_max_rows + 1)
                res.truncated = len(fetched) > settings.sql_max_rows
                res.rows = [list(r) for r in fetched[: settings.sql_max_rows]]
        finally:
            try:
                conn.rollback()      # chỉ đọc, nhưng vẫn rollback cho chắc
            finally:
                conn.close()
    except SqlRejected as e:
        res.error = str(e)
    except pyodbc.Error as e:
        # Lấy phần thông báo dễ đọc của SQL Server, bỏ tiền tố [Microsoft][ODBC...]
        msg = str(e.args[1] if len(e.args) > 1 else e)
        res.error = msg.split("]")[-1].split("(SQLExecDirectW)")[0].strip() or msg
    except Exception as e:  # noqa: BLE001
        res.error = f"{e.__class__.__name__}: {e}"
    res.seconds = time.time() - t0
    # Câu SQL chỉ ghi ra log khi DEV_MODE=true (bình thường người dùng không thấy câu lệnh)
    log.info("SQL %s (%s, %.2fs)%s", database, "lỗi" if res.error else f"{len(res.rows)} dòng", res.seconds,
             (": " + res.sql.replace("\n", " ")[:200]) if settings.dev_mode else "")
    return res


# --------------------------------------------------------------------------- #
# Mô tả cấu trúc CSDL cho model
# --------------------------------------------------------------------------- #
@dataclass
class Column:
    """Một cột của bảng: tên, kiểu, các giá trị có thể có (nếu ít) và mô tả viết tay."""
    name: str
    type: str
    values: list[str] | None = None    # các giá trị có thể có (cột ít giá trị)
    desc: str = ""


@dataclass
class Table:
    """Một bảng/view mà model được phép thấy, kèm số dòng ước lượng, các cột và mô tả."""
    schema: str
    name: str
    kind: str                          # "bảng" | "view"
    rows: int | None = None
    columns: list[Column] = field(default_factory=list)
    desc: str = ""

    @property
    def full(self) -> str:
        """Tên đầy đủ "schema.bảng"."""
        return f"{self.schema}.{self.name}"


class SchemaCatalog:
    """
    Đọc cấu trúc các CSDL trong SQL_DATABASES (dưới quyền chatbot_reader nên tự
    động KHÔNG thấy bảng bị DENY) + mô tả viết tay trong SQL_DESCRIPTIONS_FILE,
    rồi dựng thành đoạn văn bản đưa vào prompt.

    Đọc một lần, giữ trong bộ nhớ (cached_property). Đổi cấu trúc bảng thì khởi
    động lại chương trình.
    """

    @cached_property
    def descriptions(self) -> dict:
        """Nội dung YAML mô tả viết tay (SQL_DESCRIPTIONS_FILE); không có tệp thì trả {}."""
        p = settings.sql_descriptions_file
        p = p if p.is_absolute() else PROJECT_ROOT / p
        if not p.exists():
            return {}
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}

    @cached_property
    def tables(self) -> dict[str, list[Table]]:
        """{tên CSDL: [Table, ...]}"""
        out = {}
        self.relations: dict[str, list[str]] = {}
        for db in settings.sql_database_list:
            try:
                out[db] = self._load(db)
            except Exception as e:  # noqa: BLE001 – một CSDL lỗi không làm hỏng CSDL khác
                log.error("Không đọc được cấu trúc CSDL %s: %s", db, e)
                out[db] = []
        return out

    def _load_relations(self, cur, visible: set[str]) -> list[str]:
        """
        Quan hệ khoá ngoại (FK) giữa các bảng mà model được thấy, dạng
            "Inspection.Issues.record_id = Inspection.Records.id"
        -> model biết JOIN bảng nào với bảng nào bằng cột nào, thay vì đoán.
        Bảng bị ẩn / bị DENY ở một trong hai đầu thì bỏ (không để lộ tên bảng nhạy cảm).
        """
        cur.execute("""
            SELECT OBJECT_SCHEMA_NAME(k.parent_object_id), OBJECT_NAME(k.parent_object_id), pc.name,
                   OBJECT_SCHEMA_NAME(k.referenced_object_id), OBJECT_NAME(k.referenced_object_id), rc.name
            FROM sys.foreign_key_columns k
            JOIN sys.columns pc ON pc.object_id = k.parent_object_id AND pc.column_id = k.parent_column_id
            JOIN sys.columns rc ON rc.object_id = k.referenced_object_id AND rc.column_id = k.referenced_column_id
            ORDER BY 1, 2""")
        out = []
        for ps, pt, pcol, rs, rt, rcol in cur.fetchall():
            a, b = f"{ps}.{pt}", f"{rs}.{rt}"
            if a in visible and b in visible:
                out.append(f"{a}.{pcol} = {b}.{rcol}")
        return out

    def _load(self, db: str) -> list[Table]:
        """Đọc cấu trúc một CSDL: bảng/cột (bỏ bảng cấm, bảng `hide`, cột nhị phân), số dòng, giá trị cột ít giá trị, khoá ngoại."""
        desc_db = (self.descriptions.get(db) or {}).get("tables") or {}
        conn = connect(db)
        try:
            cur = conn.cursor()
            # INFORMATION_SCHEMA chỉ liệt kê đối tượng mà chatbot_reader được phép thấy
            cur.execute("""
                SELECT c.TABLE_SCHEMA, c.TABLE_NAME, t.TABLE_TYPE, c.COLUMN_NAME, c.DATA_TYPE,
                       c.CHARACTER_MAXIMUM_LENGTH
                FROM INFORMATION_SCHEMA.COLUMNS c
                JOIN INFORMATION_SCHEMA.TABLES t ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
                ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION""")
            tables: dict[str, Table] = {}
            maxlen: dict[tuple[str, str], int] = {}
            for schema, name, ttype, col, dtype, clen in cur.fetchall():
                full = f"{schema}.{name}"
                if full.lower() in settings.sql_excluded:
                    continue
                if dtype.lower() in _SKIP_TYPES:
                    continue  # cột nhị phân: model không đọc được, bỏ cho gọn prompt
                td = desc_db.get(full) or {}
                if td.get("hide"):
                    continue
                t = tables.setdefault(full, Table(schema, name, "view" if ttype == "VIEW" else "bảng",
                                                  desc=td.get("desc", "")))
                t.columns.append(Column(col, dtype, desc=(td.get("columns") or {}).get(col, "")))
                maxlen[(full, col)] = clen or 0

            # Số dòng của từng bảng (view thì không có). Đọc từ sys.partitions: ước lượng nhanh, không COUNT(*) cả bảng
            cur.execute("""
                SELECT s.name, o.name, SUM(p.rows)
                FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
                JOIN sys.partitions p ON p.object_id = o.object_id AND p.index_id IN (0, 1)
                WHERE o.type = 'U' GROUP BY s.name, o.name""")
            for schema, name, n in cur.fetchall():
                if f"{schema}.{name}" in tables:
                    tables[f"{schema}.{name}"].rows = int(n or 0)

            # Cột chữ ngắn có ít giá trị (trạng thái, mã trạm...) -> liệt kê giá trị
            for t in tables.values():
                if t.kind == "view" or not t.rows or t.rows > DISTINCT_MAX_ROWS:
                    continue
                for c in t.columns:
                    ln = maxlen.get((t.full, c.name), 0)
                    if c.type.lower() not in _TEXT_TYPES or not (0 < ln <= 60):
                        continue
                    # Tên bảng/cột lấy từ chính CSDL (không phải do người dùng nhập) và đặt trong [ ] nên ghép chuỗi an toàn
                    cur.execute(f"SELECT DISTINCT TOP {DISTINCT_LIMIT + 1} [{c.name}] FROM [{t.schema}].[{t.name}] "
                                f"WHERE [{c.name}] IS NOT NULL")
                    vals = [str(r[0]) for r in cur.fetchall()]
                    # Lấy TOP LIMIT+1: nếu vượt LIMIT nghĩa là cột nhiều giá trị -> không liệt kê
                    if 0 < len(vals) <= DISTINCT_LIMIT:
                        c.values = sorted(vals)

            # Quan hệ FK + quan hệ viết tay trong YAML (cho view / bảng không khai báo FK)
            try:
                rel = self._load_relations(cur, set(tables))
            except pyodbc.Error as e:
                log.warning("Không đọc được khoá ngoại của %s: %s", db, e)
                rel = []
            extra = (self.descriptions.get(db) or {}).get("relations") or []
            # (self.relations được tạo ở thuộc tính `tables`; dùng getattr khi dựng prompt)
            self.relations[db] = rel + [str(x) for x in extra if str(x) not in rel]
            return list(tables.values())
        finally:
            conn.rollback()
            conn.close()

    def prompt_text(self) -> str:
        """Đoạn mô tả CSDL đưa vào system prompt của agent."""
        out = []
        for db, tables in self.tables.items():
            ddesc = (self.descriptions.get(db) or {}).get("desc", "")
            out.append(f"### CSDL `{db}`" + (f" – {ddesc}" if ddesc else ""))
            if not tables:
                out.append("(không đọc được cấu trúc)")
            for t in tables:
                head = f"- {t.full} ({t.kind}" + (f", ~{t.rows} dòng" if t.rows is not None else "") + ")"
                if t.desc:
                    head += f": {t.desc}"
                cols = []
                for c in t.columns:
                    s = f"{c.name} {c.type}"
                    if c.values:
                        s += " {" + "|".join(c.values) + "}"
                    if c.desc:
                        s += f" ({c.desc})"
                    cols.append(s)
                out.append(head + "\n    " + ", ".join(cols))
            # relations chỉ có sau khi `tables` đã được đọc (cached_property ở trên)
            rels = getattr(self, "relations", {}).get(db) or []
            if rels:
                out.append("Quan hệ để JOIN (cột = cột):\n    " + "\n    ".join(rels))
            notes = (self.descriptions.get(db) or {}).get("notes")
            if notes:
                out.append("Lưu ý: " + notes.strip())
            out.append("")
        return "\n".join(out).strip()


_catalog: SchemaCatalog | None = None


def catalog() -> SchemaCatalog:
    """SchemaCatalog dùng chung cho cả chương trình (chỉ đọc cấu trúc một lần)."""
    global _catalog
    if _catalog is None:
        _catalog = SchemaCatalog()
    return _catalog


def health() -> dict:
    """Kiểm tra kết nối từng CSDL + xác nhận đang chạy dưới quyền chỉ-đọc."""
    out = {}
    for db in settings.sql_database_list:
        conn = connect(db)
        try:
            cur = conn.cursor()
            cur.execute("SELECT USER_NAME(), HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'INSERT')")
            user, can_insert = cur.fetchone()
            out[db] = f"user={user}, ghi được={'CÓ (!)' if can_insert else 'không'}"
        finally:
            conn.close()
    return out
