/* =============================================================================
   01_readonly_user.sql – Tạo login CHỈ ĐỌC cho chatbot tra cứu dữ liệu nghiệp vụ
   =============================================================================
   VÌ SAO CẦN
     Chatbot tự viết câu SELECT để trả lời câu hỏi về số liệu. Code đã chặn mọi
     câu lệnh không phải SELECT, nhưng ta vẫn cho chatbot chạy dưới một login
     KHÔNG có quyền ghi: nếu code có lỗi thì SQL Server vẫn tự từ chối.

   CHẠY Ở ĐÂU
     SQL Server chứa dữ liệu nghiệp vụ mà chatbot cần đọc (SQL_SERVER trong .env,
     ví dụ .\SQLEXPRESS = bản SQL Express cài ngay trên máy chạy chatbot).

   CÁCH CHẠY (SSMS, chế độ bình thường – KHÔNG cần SQLCMD Mode)
     1. Mở SSMS, đăng nhập bằng tài khoản có quyền sysadmin.
     2. File > Open > chọn tệp này.
     3. Sửa khối "ĐIỀN GIÁ TRỊ" ngay bên dưới.
     4. Bấm Execute (F5) – chạy CẢ tệp, không bôi đen một phần.
     5. Đọc bảng kết quả cuối cùng: mọi dòng cột "đọc được" = 1, "ghi được" = 0.
   Chạy lại bao nhiêu lần cũng được: cái gì có rồi thì giữ, chỉ đặt lại mật khẩu
   và cấp lại quyền. Khi một CSDL bị tạo lại / khôi phục từ bản sao lưu (user và
   các lệnh DENY bị mất theo) -> chạy lại tệp này.

   KẾT QUẢ
     1. Login SQL @Login (đăng nhập bằng tên + mật khẩu).
     2. Trong mỗi CSDL ở @Databases: user @Login thuộc role db_datareader
        -> chỉ SELECT; không INSERT/UPDATE/DELETE/EXEC/ALTER.
     3. DENY SELECT trên các bảng nhạy cảm ở @DenyTables (CSDL nào có bảng đó thì
        áp dụng ở CSDL đó). DENY thắng mọi GRANT nên kể cả thuộc db_datareader
        cũng không đọc được; chatbot cũng không thấy các bảng này trong danh sách.
     4. (Tuỳ chọn) bật chế độ đăng nhập Mixed Mode (Windows + SQL) – cần để chatbot
        đăng nhập bằng @Login. CHỈ CÓ HIỆU LỰC SAU KHI KHỞI ĐỘNG LẠI dịch vụ SQL
        Server (PowerShell "Run as administrator"):
            Restart-Service 'MSSQL$SQLEXPRESS'
        Trước khi khởi động lại, đặt SQL_AUTH=windows trong .env: chatbot đăng nhập
        bằng tài khoản Windows rồi "EXECUTE AS USER = '<@Login>'" (quyền y hệt).

   SAU KHI CHẠY: điền .env của chatbot
     SQL_ENABLED=true
     SQL_SERVER=.\SQLEXPRESS
     SQL_DATABASES=<các CSDL ở @Databases, cách nhau dấu phẩy>
     SQL_USER=<@Login>
     SQL_PASSWORD=<@Password>
     SQL_AUTH=sql            (hoặc windows khi chưa bật/khởi động lại Mixed Mode)
   rồi chạy:  chatbot check   -> dòng "SQL Server" phải [ OK ], "ghi được=không".
   ============================================================================= */

-- ============================ ĐIỀN GIÁ TRỊ ====================================
DECLARE @Login           sysname       = N'chatbot_reader';   -- = SQL_USER trong .env
DECLARE @Password        nvarchar(128) = N'<mật khẩu>';       -- = SQL_PASSWORD trong .env
DECLARE @EnableMixedMode bit           = 1;                   -- 1 = bật Mixed Mode, 0 = không đụng tới

-- Các CSDL chatbot được đọc (= SQL_DATABASES trong .env). Thêm/bớt dòng tuỳ ý.
DECLARE @Databases TABLE (Name sysname PRIMARY KEY);
INSERT  @Databases (Name) VALUES
        (N'LabelHistTest'),
        (N'WaveLoggerDB_Test');

-- Bảng CẤM đọc (schema.bảng). Bảng không có trong một CSDL thì bỏ qua ở CSDL đó.
DECLARE @DenyTables TABLE (Name nvarchar(300) PRIMARY KEY);
INSERT  @DenyTables (Name) VALUES
        (N'dbo.Users'),               -- mật khẩu (hash), email
        (N'dbo.UserProfiles'),        -- số điện thoại, ngày sinh, địa chỉ
        (N'dbo.UserOTP'),             -- mã OTP
        (N'dbo.UserExternalLogin'),   -- tài khoản liên kết bên ngoài
        (N'dbo.AuthSessions'),        -- phiên đăng nhập (token)
        (N'dbo.Waveform');            -- dữ liệu sóng nhị phân: nặng, vô ích cho hỏi đáp
-- ==============================================================================

SET NOCOUNT ON;
SET XACT_ABORT ON;
USE master;

-- Toàn bộ script nằm trong MỘT lô (không có GO) để các biến ở trên dùng được
-- đến cuối. Lệnh cần chạy trong từng CSDL được gửi qua <CSDL>.sys.sp_executesql.

-- 0. Kiểm tra giá trị đã điền. THROW dừng ngay, chưa tạo gì --------------------
IF @Login IS NULL OR @Login NOT LIKE N'[A-Za-z]%' OR @Login LIKE N'%[^A-Za-z0-9_]%'
    THROW 50001, N'@Login chỉ được gồm chữ, số, dấu _ và phải bắt đầu bằng chữ.', 1;
IF @Password IS NULL OR @Password = N'' OR @Password LIKE N'<%>'
    THROW 50002, N'@Password chưa được điền (vẫn là <mật khẩu>). Điền mật khẩu giống SQL_PASSWORD trong .env rồi chạy lại.', 1;
IF NOT EXISTS (SELECT 1 FROM @Databases)
    THROW 50003, N'@Databases đang trống. Thêm ít nhất một CSDL.', 1;

DECLARE @missing nvarchar(max) =
    (SELECT STRING_AGG(Name, N', ') FROM @Databases WHERE DB_ID(Name) IS NULL);
IF @missing IS NOT NULL
BEGIN
    -- Máy thử nghiệm chưa có CSDL nghiệp vụ: tạo CSDL mẫu trước (docs/HUONG_DAN.md, mục 2, Bước 5)
    DECLARE @msgMissing nvarchar(2048) = N'Không có CSDL: ' + @missing + N'. Kiểm tra lại @Databases. '
        + N'Máy thử nghiệm chưa có CSDL nghiệp vụ: chạy scripts\demo\create_demo_databases.sql trước.';
    THROW 50004, @msgMissing, 1;
END;

DECLARE @qLogin nvarchar(300) = QUOTENAME(@Login);                  -- [chatbot_reader]
DECLARE @nLogin nvarchar(300) = N'N' + QUOTENAME(@Login, '''');     -- N'chatbot_reader'
DECLARE @qPwd   nvarchar(300) = N'N' + QUOTENAME(@Password, '''');  -- N'mật khẩu' (tự nhân đôi dấu ')
DECLARE @sql    nvarchar(max), @inDb nvarchar(400), @db sysname, @tbl nvarchar(300), @firstDb sysname;
DECLARE @denied int, @r int, @w int;

-- Kết quả kiểm tra quyền cuối script
DECLARE @Report TABLE ([CSDL] sysname, [đọc được] int, [ghi được] int, [bảng bị cấm] int);

BEGIN TRY
    -- 1. Login cấp server ----------------------------------------------------------
    --    CREATE/ALTER LOGIN không nhận biến -> ghép thành câu lệnh động.
    SELECT TOP (1) @firstDb = Name FROM @Databases ORDER BY Name;
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = @Login)
        SET @sql = N'CREATE LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd
                 + N', DEFAULT_DATABASE = ' + QUOTENAME(@firstDb)
                 + N', CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;';
    ELSE
        SET @sql = N'ALTER LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd + N';';
    EXEC sys.sp_executesql @sql;
    PRINT N'1. Login ' + @Login + N': OK';

    -- 2 + 3. Từng CSDL: tạo user, cho chỉ đọc, cấm bảng nhạy cảm ------------------
    DECLARE db_cur CURSOR LOCAL FAST_FORWARD FOR SELECT Name FROM @Databases ORDER BY Name;
    OPEN db_cur;
    FETCH NEXT FROM db_cur INTO @db;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @inDb = QUOTENAME(@db) + N'.sys.sp_executesql';      -- "chạy câu lệnh trong CSDL @db"

        SET @sql = N'IF DATABASE_PRINCIPAL_ID(' + @nLogin + N') IS NULL
                         CREATE USER ' + @qLogin + N' FOR LOGIN ' + @qLogin + N';
                     ALTER ROLE db_datareader ADD MEMBER ' + @qLogin + N';';
        EXEC @inDb @sql;

        SET @denied = 0;
        DECLARE tbl_cur CURSOR LOCAL FAST_FORWARD FOR SELECT Name FROM @DenyTables;
        OPEN tbl_cur;
        FETCH NEXT FROM tbl_cur INTO @tbl;
        WHILE @@FETCH_STATUS = 0
        BEGIN
            -- "dbo.Users" -> [dbo].[Users]; chỉ DENY khi bảng có trong CSDL này
            SET @sql = N'IF OBJECT_ID(@t, N''U'') IS NOT NULL
                         BEGIN
                             DENY SELECT ON ' + QUOTENAME(PARSENAME(@tbl, 2)) + N'.' + QUOTENAME(PARSENAME(@tbl, 1))
                     + N' TO ' + @qLogin + N';
                             SET @n = @n + 1;
                         END';
            EXEC @inDb @sql, N'@t nvarchar(300), @n int OUTPUT', @t = @tbl, @n = @denied OUTPUT;
            FETCH NEXT FROM tbl_cur INTO @tbl;
        END;
        CLOSE tbl_cur; DEALLOCATE tbl_cur;

        -- Kiểm tra quyền THỰC TẾ: giả làm user đó rồi hỏi SQL Server có quyền gì
        SET @sql = N'EXECUTE AS USER = ' + @nLogin + N';
                     SELECT @r = HAS_PERMS_BY_NAME(DB_NAME(), N''DATABASE'', N''SELECT''),
                            @w = HAS_PERMS_BY_NAME(DB_NAME(), N''DATABASE'', N''INSERT'')
                               | HAS_PERMS_BY_NAME(DB_NAME(), N''DATABASE'', N''UPDATE'')
                               | HAS_PERMS_BY_NAME(DB_NAME(), N''DATABASE'', N''DELETE'');
                     REVERT;';
        EXEC @inDb @sql, N'@r int OUTPUT, @w int OUTPUT', @r = @r OUTPUT, @w = @w OUTPUT;
        INSERT @Report VALUES (@db, @r, @w, @denied);
        PRINT N'2. ' + @db + N': ' + @Login + N' chỉ đọc, cấm ' + CAST(@denied AS nvarchar(10)) + N' bảng nhạy cảm';

        FETCH NEXT FROM db_cur INTO @db;
    END;
    CLOSE db_cur; DEALLOCATE db_cur;

    -- 4. Mixed Mode (LoginMode = 2 trong registry) ---------------------------------
    IF @EnableMixedMode = 1
    BEGIN
        IF CAST(SERVERPROPERTY('IsIntegratedSecurityOnly') AS int) = 0
            PRINT N'4. Mixed Mode đang bật sẵn.';
        ELSE
        BEGIN
            EXEC xp_instance_regwrite N'HKEY_LOCAL_MACHINE',
                 N'Software\Microsoft\MSSQLServer\MSSQLServer', N'LoginMode', REG_DWORD, 2;
            PRINT N'4. Đã ghi Mixed Mode. PHẢI khởi động lại dịch vụ SQL Server mới có hiệu lực '
                + N'(trước đó dùng SQL_AUTH=windows).';
        END;
    END;
END TRY
BEGIN CATCH
    IF CURSOR_STATUS('local', 'tbl_cur') >= -1 BEGIN CLOSE tbl_cur; DEALLOCATE tbl_cur; END;
    IF CURSOR_STATUS('local', 'db_cur')  >= -1 BEGIN CLOSE db_cur;  DEALLOCATE db_cur;  END;
    PRINT N'LỖI – script dừng ở bước đang chạy. Sửa lỗi rồi chạy lại (phần đã làm sẽ được giữ).';
    THROW;   -- hiện nguyên thông báo lỗi gốc của SQL Server
END CATCH;

-- 5. Bảng kiểm tra: "đọc được" phải 1, "ghi được" phải 0 --------------------------
SELECT * FROM @Report ORDER BY [CSDL];
