/* =============================================================================
   03_app_auth_login.sql – Login RIÊNG cho chatbot tra token đăng nhập của app
                           desktop (quyền tối thiểu: chỉ EXECUTE một procedure)
   =============================================================================
   CHỈ CẦN khi dùng app desktop (API_AUTH_MODE=app_session) và muốn chatbot tra
   token bằng procedure (APP_AUTH_METHOD=procedure – khuyên dùng) thay vì SELECT
   thẳng 2 bảng AuthSessions + Users bằng login của app.

   CHẠY Ở ĐÂU
     SQL Server của APP DESKTOP (172.16.33.123, CSDL LabelInspection), KHÔNG phải
     SQL Server của chatbot.

   Điều kiện trước:
     Đã chạy 2 script của app desktop trên CSDL của app, theo thứ tự (trong mỗi tệp
     sửa @DatabaseName thành tên CSDL của app, ví dụ LabelInspection):
       Template-Windows-App-Python\docs\database\40_table_app_schema_migrations.sql
       Template-Windows-App-Python\docs\database\41_proc_chatbot_resolve_session.sql
     (tạo procedure dbo.usp_Chatbot_ResolveSession + role role_chatbot_auth)

   Cách chạy (SSMS, chế độ bình thường – KHÔNG cần SQLCMD Mode):
     1. Đăng nhập SSMS vào server của app bằng tài khoản DBA (sysadmin hoặc
        securityadmin + db_owner của CSDL app).
     2. File > Open > tệp này.
     3. Sửa 3 dòng "ĐIỀN GIÁ TRỊ" ngay dưới khối chú thích:
          @AppDb    : CSDL của app desktop             -> giống APP_AUTH_DB trong .env chatbot
          @Login    : tên login cho chatbot            -> giống APP_AUTH_USER
          @Password : mật khẩu mạnh (≥ 12 ký tự)       -> giống APP_AUTH_PASSWORD
     4. Bấm Execute (F5) – chạy CẢ tệp. Chạy lại nhiều lần vẫn an toàn
        (login có rồi thì đặt lại mật khẩu).
     5. Sửa .env của chatbot:
          APP_AUTH_USER=chatbot_auth
          APP_AUTH_PASSWORD=<mật khẩu vừa đặt>
          APP_AUTH_METHOD=procedure
        rồi chạy:  chatbot check   -> dòng "Xác thực app desktop" phải OK.

   Kết quả:
     Login chatbot_auth  : chỉ có quyền EXECUTE dbo.usp_Chatbot_ResolveSession
                           (qua role role_chatbot_auth). KHÔNG đọc được bảng
                           Users / AuthSessions, KHÔNG ghi được gì.
     Cuối script in bảng kiểm tra quyền – cột "đọc Users" và "ghi AuthSessions"
     phải là 0.
   ============================================================================= */

-- ===================== ĐIỀN GIÁ TRỊ =====================
DECLARE @AppDb    sysname       = N'LabelInspection';
DECLARE @Login    sysname       = N'chatbot_auth';
DECLARE @Password nvarchar(128) = N'<mật khẩu>';
-- =========================================================

SET NOCOUNT ON;
SET NOEXEC OFF;
USE master;

-- 0. Kiểm tra giá trị đã điền (THROW dừng cả script, không tạo gì) --------------------
IF DB_ID(@AppDb) IS NULL
    THROW 50001, N'Không có CSDL @AppDb trên server này. Kiểm tra lại tên CSDL của app.', 1;
IF @Login IS NULL OR @Login NOT LIKE N'[A-Za-z]%' OR @Login LIKE N'%[^A-Za-z0-9_]%'
    THROW 50002, N'@Login chỉ được chứa chữ, số, dấu _ và bắt đầu bằng chữ.', 1;
IF @Password IS NULL OR @Password LIKE N'<%>' OR LEN(@Password) < 12
    THROW 50003, N'@Password chưa điền hoặc ngắn hơn 12 ký tự.', 1;

DECLARE @qDb    nvarchar(300) = QUOTENAME(@AppDb);
DECLARE @qLogin nvarchar(300) = QUOTENAME(@Login);
DECLARE @qPwd   nvarchar(300) = N'N' + QUOTENAME(@Password, '''');
DECLARE @inDb   nvarchar(400) = @qDb + N'.sys.sp_executesql';   -- "chạy câu lệnh trong CSDL app"
DECLARE @sql    nvarchar(max);
DECLARE @ok     bit;

BEGIN TRY
    -- 1. Migration của app đã chạy chưa? ---------------------------------------------
    SET @sql = N'SELECT @ok = CASE WHEN OBJECT_ID(N''dbo.usp_Chatbot_ResolveSession'', N''P'') IS NOT NULL
                                   AND DATABASE_PRINCIPAL_ID(N''role_chatbot_auth'') IS NOT NULL THEN 1 ELSE 0 END;';
    EXEC @inDb @sql, N'@ok bit OUTPUT', @ok = @ok OUTPUT;
    IF @ok = 0
        THROW 50004, N'CSDL app chưa có dbo.usp_Chatbot_ResolveSession / role_chatbot_auth. Chạy 40_table_app_schema_migrations.sql và 41_proc_chatbot_resolve_session.sql (docs/database của app desktop) trước.', 1;

    -- 2. Login (cấp server) ----------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = @Login)
        SET @sql = N'CREATE LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd
                 + N', DEFAULT_DATABASE = ' + @qDb + N', CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;';
    ELSE
        SET @sql = N'ALTER LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd
                 + N', DEFAULT_DATABASE = ' + @qDb + N', CHECK_POLICY = ON;';
    EXEC sys.sp_executesql @sql;
    PRINT N'Login ' + @Login + N' sẵn sàng';

    -- 3. User trong CSDL app + thêm vào role (role chỉ có EXECUTE procedure) ----------
    SET @sql = N'IF DATABASE_PRINCIPAL_ID(N' + QUOTENAME(@Login, '''') + N') IS NULL
                     CREATE USER ' + @qLogin + N' FOR LOGIN ' + @qLogin + N' WITH DEFAULT_SCHEMA = dbo;
                 IF IS_ROLEMEMBER(N''role_chatbot_auth'', N' + QUOTENAME(@Login, '''') + N') = 0
                     ALTER ROLE role_chatbot_auth ADD MEMBER ' + @qLogin + N';';
    EXEC @inDb @sql;
    PRINT N'User ' + @Login + N' trong ' + @AppDb + N' đã thuộc role_chatbot_auth';

    -- 4. Kiểm tra quyền thực tế của login (giả lập đăng nhập bằng login đó) ----------
    SET @sql = N'EXECUTE AS LOGIN = N' + QUOTENAME(@Login, '''') + N';
                 SELECT SUSER_SNAME() AS [login],
                        HAS_PERMS_BY_NAME(N''dbo.usp_Chatbot_ResolveSession'', N''OBJECT'', N''EXECUTE'') AS [chạy procedure (phải 1)],
                        HAS_PERMS_BY_NAME(N''dbo.Users'', N''OBJECT'', N''SELECT'')        AS [đọc Users (phải 0)],
                        HAS_PERMS_BY_NAME(N''dbo.AuthSessions'', N''OBJECT'', N''SELECT'') AS [đọc AuthSessions (phải 0)],
                        HAS_PERMS_BY_NAME(N''dbo.AuthSessions'', N''OBJECT'', N''INSERT'') AS [ghi AuthSessions (phải 0)];
                 REVERT;';
    EXEC @inDb @sql;
END TRY
BEGIN CATCH
    DECLARE @msg nvarchar(2048) = ERROR_MESSAGE();
    RAISERROR(N'LỖI: %s', 16, 1, @msg);
END CATCH;
