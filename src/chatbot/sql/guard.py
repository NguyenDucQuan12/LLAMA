"""
sql/guard.py – "Người gác cổng" cho câu SQL do model viết.

Vì sao cần, khi đã có login chỉ-đọc chatbot_reader?
    Bảo vệ nhiều lớp. Login chỉ-đọc là lớp chính (SQL Server tự chặn mọi lệnh
    ghi). Lớp này chặn SỚM, ngay trong Python, và trả thông báo lỗi dễ hiểu cho
    model tự sửa câu SQL. Nếu sau này ai đó lỡ cấu hình login có quyền ghi,
    lớp này vẫn chặn.

Quy tắc (câu SQL bị từ chối nếu vi phạm bất kỳ điều nào):
    1. Phân tích được bằng sqlglot theo cú pháp T-SQL.
    2. Đúng MỘT câu lệnh, và là SELECT (có thể kèm WITH ... / UNION).
    3. Trong cây cú pháp không có INSERT/UPDATE/DELETE/MERGE/CREATE/DROP/ALTER,
       EXEC, SELECT ... INTO, GRANT, USE, SET...
    4. Không chứa từ khoá nguy hiểm: OPENROWSET, OPENQUERY, OPENDATASOURCE,
       xp_..., sp_..., WAITFOR, DBCC, SHUTDOWN, KILL.
    5. Không đọc bảng bị ẩn (SQL_EXCLUDE_TABLES), không đọc schema sys, không
       đọc sang CSDL khác.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

# Tên lớp (class) trong sqlglot của các câu lệnh KHÔNG được phép.
# Dùng tên dạng chuỗi để chạy được với nhiều phiên bản sqlglot (tên lớp đổi qua các bản).
_FORBIDDEN_NODES = {
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable",
    "TruncateTable", "Command", "Into", "Grant", "Revoke", "Use", "Set", "Transaction",
    "Commit", "Rollback", "Execute", "ExecuteSql", "LoadData", "Copy", "Pragma",
}
_FORBIDDEN_WORDS = re.compile(
    r"\b(openrowset|openquery|opendatasource|openxml|xp_\w+|sp_\w+|waitfor|dbcc|shutdown|kill|"
    r"bulk|reconfigure|backup|restore)\b",
    re.IGNORECASE,
)
_ROOT_OK = ("Select", "Union", "Intersect", "Except", "SetOperation", "Subquery")


# Mỗi lần từ chối ném SqlRejected -> db.run_query bắt lại và đưa nội dung cho model tự sửa.
class SqlRejected(ValueError):
    """Câu SQL bị từ chối. Nội dung lỗi được gửi lại cho model để nó sửa."""


@dataclass
class CheckedSql:
    """Kết quả kiểm tra thành công: câu SQL đã làm sạch + danh sách bảng sẽ đọc."""
    sql: str                 # câu SQL gốc (đã bỏ dấu ; cuối), sẽ được chạy nguyên văn
    tables: list[str]        # các bảng/view được đọc, dạng "schema.bảng"


def check_select(sql: str, database: str, excluded: set[str]) -> CheckedSql:
    """
    Kiểm tra câu SQL. Hợp lệ -> trả CheckedSql; không hợp lệ -> ném SqlRejected.

    database : CSDL sẽ chạy câu này (để chặn đọc sang CSDL khác).
    excluded : các bảng cấm, chữ thường dạng "schema.bảng" (ví dụ "dbo.users").
    """
    sql = (sql or "").strip().rstrip(";").strip()
    if not sql:
        raise SqlRejected("Câu SQL rỗng.")

    # Lớp 1: quét từ khoá nguy hiểm trên chuỗi thô (bắt cả khi sqlglot không hiểu cú pháp)
    m = _FORBIDDEN_WORDS.search(sql)
    if m:
        raise SqlRejected(f"Không được dùng '{m.group(0)}'. Chỉ được viết một câu SELECT đọc dữ liệu.")

    # Lớp 2: phân tích cú pháp T-SQL; nhiều câu (ngăn bởi ;) hoặc không phải SELECT thì từ chối
    try:
        statements = [s for s in sqlglot.parse(sql, read="tsql") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise SqlRejected(f"Câu SQL sai cú pháp T-SQL: {str(e).splitlines()[0]}") from e
    if len(statements) != 1:
        raise SqlRejected(f"Chỉ được chạy MỘT câu lệnh, nhận được {len(statements)} câu.")
    root = statements[0]

    if type(root).__name__ not in _ROOT_OK:
        raise SqlRejected(f"Chỉ cho phép câu SELECT, nhận được câu {type(root).__name__.upper()}.")

    # Duyệt toàn bộ cây cú pháp: tìm lệnh cấm lồng bên trong (ví dụ SELECT ... INTO)
    for node in root.walk():
        name = type(node).__name__
        if name in _FORBIDDEN_NODES:
            raise SqlRejected(f"Câu SQL chứa thao tác không được phép ({name.upper()}). Chỉ được đọc dữ liệu.")

    # Tên các CTE (WITH x AS (...)) không phải bảng thật -> bỏ qua khi kiểm tra bảng
    cte_names = {c.alias_or_name.lower() for c in root.find_all(exp.CTE)}
    tables: list[str] = []
    for t in root.find_all(exp.Table):
        name = (t.name or "").lower()
        if not name or name in cte_names:
            continue
        # sqlglot (T-SQL): t.catalog = CSDL, t.db = schema; không ghi schema thì mặc định dbo
        schema = (t.db or "dbo").lower()
        catalog = (t.catalog or "").lower()
        if catalog and catalog != database.lower():
            raise SqlRejected(f"Không được đọc sang CSDL khác ({t.catalog}). Hãy gọi run_sql với database='{t.catalog}'.")
        if schema == "sys":
            raise SqlRejected("Không được đọc các bảng hệ thống sys.*. Dùng danh sách bảng đã được mô tả.")
        full = f"{schema}.{name}"
        if full in excluded:
            raise SqlRejected(f"Bảng {full} bị ẩn với chatbot (dữ liệu nhạy cảm).")
        tables.append(full)
    return CheckedSql(sql=sql, tables=sorted(set(tables)))
