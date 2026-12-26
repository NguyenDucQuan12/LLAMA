/* =============================================================================
   02_chat_db.sql – Tạo CSDL lưu HỘI THOẠI của chatbot + login ghi hội thoại
   =============================================================================
   VÌ SAO CẦN
     Để hôm nay hỏi dở, mai mở lại vẫn hỏi tiếp được (chatbot nhớ ngữ cảnh).
     Mỗi cuộc trò chuyện, mỗi câu hỏi/câu trả lời được lưu vào CSDL riêng này.

   CHẠY Ở ĐÂU
     SQL Server mà chatbot dùng (SQL_SERVER trong .env, hiện là .\SQLEXPRESS).

   CÁCH CHẠY (SSMS, chế độ bình thường – KHÔNG cần SQLCMD Mode)
     1. Mở SSMS, đăng nhập bằng tài khoản có quyền sysadmin.
     2. File > Open > chọn tệp này.
     3. Sửa khối "ĐIỀN GIÁ TRỊ" ngay bên dưới.
     4. Bấm Execute (F5) – chạy CẢ tệp.
     5. Đọc bảng kết quả cuối: SELECT/INSERT/UPDATE = 1, DELETE = 0.
   Chạy lại bao nhiêu lần cũng được: cái gì có rồi thì bỏ qua, KHÔNG xoá dữ liệu
   (login có rồi thì đặt lại mật khẩu).

   KẾT QUẢ
     CSDL @ChatDb, schema chat:
       chat.Conversations : mỗi dòng một cuộc trò chuyện của một người dùng
       chat.Messages      : mọi câu hỏi / câu trả lời, theo thứ tự lượt (TurnNo)
     Login @AppLogin      : CHỈ được SELECT / INSERT / UPDATE trong schema chat,
                            bị DENY DELETE -> hội thoại hết hạn chỉ bị VÔ HIỆU HOÁ
                            (IsActive = 0), chatbot không thể xoá. Không có quyền
                            gì ở các CSDL nghiệp vụ.

   SAU KHI CHẠY: điền .env của chatbot
     CHAT_STORE_ENABLED=true
     CHAT_DB_NAME=<@ChatDb>
     CHAT_DB_USER=<@AppLogin>
     CHAT_DB_PASSWORD=<@AppPassword>     (dùng khi SQL_AUTH=sql)
   rồi chạy:  chatbot check   -> dòng "Lưu hội thoại" phải [ OK ], "xoá được: không".
   ============================================================================= */

-- ============================ ĐIỀN GIÁ TRỊ ====================================
DECLARE @ChatDb      sysname       = N'Chatbot';        -- = CHAT_DB_NAME trong .env
DECLARE @AppLogin    sysname       = N'chatbot_app';    -- = CHAT_DB_USER trong .env
DECLARE @AppPassword nvarchar(128) = N'<mật khẩu>';     -- = CHAT_DB_PASSWORD trong .env
-- ==============================================================================

SET NOCOUNT ON;
SET XACT_ABORT ON;
USE master;

-- Toàn bộ script nằm trong MỘT lô (không có GO) để các biến ở trên dùng được
-- đến cuối. Lệnh cần chạy BÊN TRONG CSDL hội thoại được gửi qua @inDb.

-- 0. Kiểm tra giá trị đã điền. THROW dừng ngay, chưa tạo gì --------------------
SET @ChatDb = LTRIM(RTRIM(@ChatDb));
IF @ChatDb IS NULL OR @ChatDb = N''
    THROW 50001, N'@ChatDb đang để trống. Điền tên CSDL (ví dụ Chatbot) rồi chạy lại.', 1;
IF @AppLogin IS NULL OR @AppLogin NOT LIKE N'[A-Za-z]%' OR @AppLogin LIKE N'%[^A-Za-z0-9_]%'
    THROW 50002, N'@AppLogin chỉ được gồm chữ, số, dấu _ và phải bắt đầu bằng chữ.', 1;
IF @AppPassword IS NULL OR @AppPassword = N'' OR @AppPassword LIKE N'<%>'
    THROW 50003, N'@AppPassword chưa được điền (vẫn là <mật khẩu>). Điền mật khẩu giống CHAT_DB_PASSWORD trong .env rồi chạy lại.', 1;

DECLARE @qDb    nvarchar(300) = QUOTENAME(@ChatDb);                   -- [Chatbot]
DECLARE @qLogin nvarchar(300) = QUOTENAME(@AppLogin);                 -- [chatbot_app]
DECLARE @nLogin nvarchar(300) = N'N' + QUOTENAME(@AppLogin, '''');    -- N'chatbot_app'
DECLARE @qPwd   nvarchar(300) = N'N' + QUOTENAME(@AppPassword, '''');  -- N'mật khẩu' (tự nhân đôi dấu ')
DECLARE @inDb   nvarchar(400) = @qDb + N'.sys.sp_executesql';          -- "chạy câu lệnh trong CSDL hội thoại"
DECLARE @sql    nvarchar(max);

BEGIN TRY
    -- 1. CSDL ---------------------------------------------------------------------
    IF DB_ID(@ChatDb) IS NULL
    BEGIN
        SET @sql = N'CREATE DATABASE ' + @qDb + N';';
        EXEC sys.sp_executesql @sql;
        PRINT N'1. Đã tạo CSDL ' + @ChatDb;
    END
    ELSE PRINT N'1. CSDL ' + @ChatDb + N' đã có';
    -- SQL Express mặc định AUTO_CLOSE = ON: hết kết nối là đóng CSDL, kết nối sau phải
    -- mở lại (chậm, error log đầy dòng "Starting up database"). Chatbot mở/đóng kết nối
    -- liên tục -> tắt AUTO_CLOSE.
    SET @sql = N'ALTER DATABASE ' + @qDb + N' SET AUTO_CLOSE OFF;';
    EXEC sys.sp_executesql @sql;

    -- 2. Login cấp server ---------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = @AppLogin)
        SET @sql = N'CREATE LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd
                 + N', DEFAULT_DATABASE = ' + @qDb + N', CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;';
    ELSE
        SET @sql = N'ALTER LOGIN ' + @qLogin + N' WITH PASSWORD = ' + @qPwd
                 + N', DEFAULT_DATABASE = ' + @qDb + N';';
    EXEC sys.sp_executesql @sql;
    PRINT N'2. Login ' + @AppLogin + N': OK';

    -- 3. Schema chat + 2 bảng + chỉ mục -------------------------------------------
    --    CREATE SCHEMA phải đứng một mình trong lô -> bọc thêm một lớp EXEC.
    EXEC @inDb N'IF SCHEMA_ID(N''chat'') IS NULL EXEC(N''CREATE SCHEMA chat'');';

    EXEC @inDb N'
IF OBJECT_ID(N''chat.Conversations'', N''U'') IS NULL
CREATE TABLE chat.Conversations (
    Id              UNIQUEIDENTIFIER NOT NULL CONSTRAINT PK_Conversations PRIMARY KEY,
    UserId          NVARCHAR(128)    NOT NULL,       -- chủ cuộc trò chuyện (app desktop: "app:<UserId>")
    Channel         NVARCHAR(30)     NOT NULL CONSTRAINT DF_Conv_Channel DEFAULT N''api'',  -- ui | api | cli | desktop
    Title           NVARCHAR(200)    NULL,           -- mặc định = câu hỏi đầu tiên
    Summary         NVARCHAR(MAX)    NULL,           -- tóm tắt các lượt cũ (ngoài cửa sổ N lượt gần nhất)
    SummarizedTurns INT              NOT NULL CONSTRAINT DF_Conv_SumTurns DEFAULT 0,   -- Summary đã gồm lượt 1..N
    TurnCount       INT              NOT NULL CONSTRAINT DF_Conv_Turns DEFAULT 0,      -- số lượt hỏi–đáp
    CreatedAt       DATETIME2(0)     NOT NULL CONSTRAINT DF_Conv_Created DEFAULT SYSDATETIME(),
    LastActivityAt  DATETIME2(0)     NOT NULL CONSTRAINT DF_Conv_Last DEFAULT SYSDATETIME(),
    IsActive        BIT              NOT NULL CONSTRAINT DF_Conv_Active DEFAULT 1,     -- 0 = đã vô hiệu hoá
    DisabledAt      DATETIME2(0)     NULL,
    DisabledReason  NVARCHAR(200)    NULL            -- "Hết hạn lưu trữ...", "Người dùng lưu trữ"...
);';

    EXEC @inDb N'
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N''IX_Conversations_User'')
    CREATE INDEX IX_Conversations_User ON chat.Conversations (UserId, IsActive, LastActivityAt DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N''IX_Conversations_Active_Created'')
    CREATE INDEX IX_Conversations_Active_Created ON chat.Conversations (IsActive, CreatedAt) INCLUDE (LastActivityAt);';

    EXEC @inDb N'
IF OBJECT_ID(N''chat.Messages'', N''U'') IS NULL
CREATE TABLE chat.Messages (
    Id             BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_Messages PRIMARY KEY,
    ConversationId UNIQUEIDENTIFIER NOT NULL
                   CONSTRAINT FK_Messages_Conversations REFERENCES chat.Conversations (Id),
    TurnNo         INT           NOT NULL,           -- lượt thứ mấy (1, 2, 3...)
    Role           NVARCHAR(20)  NOT NULL CONSTRAINT CK_Messages_Role CHECK (Role IN (N''user'', N''assistant'')),
    Content        NVARCHAR(MAX) NOT NULL,
    Meta           NVARCHAR(MAX) NULL                -- JSON: nguồn, câu SQL đã chạy, cảnh báo, số trace
                   CONSTRAINT CK_Messages_Meta CHECK (Meta IS NULL OR ISJSON(Meta) = 1),
    CreatedAt      DATETIME2(0)  NOT NULL CONSTRAINT DF_Messages_Created DEFAULT SYSDATETIME()
);';

    EXEC @inDb N'
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N''IX_Messages_Conversation'')
    CREATE INDEX IX_Messages_Conversation ON chat.Messages (ConversationId, TurnNo);';
    PRINT N'3. Schema chat + 2 bảng: OK';

    -- 4. Quyền: đọc/thêm/sửa trong schema chat, CẤM XOÁ ------------------------------
    SET @sql = N'IF DATABASE_PRINCIPAL_ID(' + @nLogin + N') IS NULL
                     CREATE USER ' + @qLogin + N' FOR LOGIN ' + @qLogin + N' WITH DEFAULT_SCHEMA = chat;
                 GRANT SELECT, INSERT, UPDATE ON SCHEMA::chat TO ' + @qLogin + N';
                 DENY  DELETE ON SCHEMA::chat TO ' + @qLogin + N';      -- DENY thắng mọi GRANT';
    EXEC @inDb @sql;
    PRINT N'4. ' + @AppLogin + N' được SELECT/INSERT/UPDATE schema chat, KHÔNG được DELETE';

    -- 5. Kiểm tra quyền THỰC TẾ (giả làm login đó) -----------------------------------
    SET @sql = N'EXECUTE AS LOGIN = ' + @nLogin + N';
                 SELECT SUSER_SNAME() AS [login],
                        HAS_PERMS_BY_NAME(N''chat.Messages'', N''OBJECT'', N''SELECT'') AS [SELECT (phải 1)],
                        HAS_PERMS_BY_NAME(N''chat.Messages'', N''OBJECT'', N''INSERT'') AS [INSERT (phải 1)],
                        HAS_PERMS_BY_NAME(N''chat.Messages'', N''OBJECT'', N''UPDATE'') AS [UPDATE (phải 1)],
                        HAS_PERMS_BY_NAME(N''chat.Messages'', N''OBJECT'', N''DELETE'') AS [DELETE (phải 0)];
                 REVERT;';
    EXEC @inDb @sql;
END TRY
BEGIN CATCH
    PRINT N'LỖI – script dừng ở bước đang chạy. Sửa lỗi rồi chạy lại (phần đã tạo sẽ được bỏ qua).';
    THROW;   -- hiện nguyên thông báo lỗi gốc của SQL Server
END CATCH;
