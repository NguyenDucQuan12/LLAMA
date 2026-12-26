/* =============================================================================
   create_demo_databases.sql – Tạo HAI CSDL MẪU để thử chatbot hỏi đáp SQL
   =============================================================================
   Dùng cho máy THỬ NGHIỆM chưa có CSDL nghiệp vụ thật (ví dụ máy hỏi đáp mới cài).
   Tạo:
     LabelHistTest     : lịch sử kiểm tra nhãn bằng camera (2 schema, 5 bảng)
     WaveLoggerDB_Test : dữ liệu đo rung máy (10 bảng, 3 view)
   Cấu trúc bảng giống hệt hai CSDL gốc, nhưng CHỈ gồm các bảng chatbot và dữ liệu
   demo dùng tới (không có procedure, bảng tài khoản... của phần mềm gốc).

   THỨ TỰ CÀI ĐẶT (docs/HUONG_DAN.md, mục 2, Bước 5–6):
     1. Tệp này (SSMS, F5)                    -> tạo CSDL + bảng RỖNG
     2. scripts\demo\seed_demo_data.py         -> thêm dữ liệu demo
     3. scripts\sql\01_readonly_user.sql       -> login chỉ đọc chatbot_reader

   CÁCH CHẠY
     - Mở tệp trong SSMS, đăng nhập bằng tài khoản có quyền tạo CSDL (sysadmin
       hoặc dbcreator), bấm Execute (F5). Chế độ thường, KHÔNG cần SQLCMD Mode.
     - KHÔNG cần sửa gì: tên CSDL cố định vì dữ liệu demo (seed_demo_data.py),
       mô tả CSDL (config/db_descriptions.yaml) và .env (SQL_DATABASES) dùng đúng tên này.

   AN TOÀN
     - Chạy lại bao nhiêu lần cũng được: CSDL / schema / bảng / view nào ĐÃ CÓ thì
       giữ nguyên, chỉ tạo phần còn thiếu. Script KHÔNG xoá, KHÔNG sửa đối tượng đã có,
       KHÔNG đụng dữ liệu.
     - Chạy trên máy đã có CSDL thật cùng tên thì script không làm gì cả (mọi bảng đã có).

   KẾT QUẢ: bảng cuối cùng liệt kê từng bảng/view và số dòng (mới tạo thì 0 dòng).
   ============================================================================= */

SET NOCOUNT ON;
-- Bắt buộc cho chỉ mục có điều kiện (WHERE) và cột tính sẵn có chỉ mục.
-- SSMS mặc định đã bật; đặt lại cho chắc. Có hiệu lực cho mọi lô (GO) phía sau.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* =============================================================================
   PHẦN 1 – TẠO HAI CSDL (nếu chưa có)
   ============================================================================= */
USE master;
GO

IF DB_ID(N'LabelHistTest') IS NULL
BEGIN
    CREATE DATABASE [LabelHistTest];
    -- SQL Express mặc định AUTO_CLOSE = ON: hết kết nối là đóng CSDL, kết nối sau
    -- phải mở lại (chậm). Chatbot mở/đóng kết nối liên tục -> tắt.
    EXEC (N'ALTER DATABASE [LabelHistTest] SET AUTO_CLOSE OFF;');
    PRINT N'+ Đã tạo CSDL LabelHistTest';
END
ELSE
    PRINT N'= CSDL LabelHistTest đã có – giữ nguyên, chỉ tạo phần còn thiếu';

IF DB_ID(N'WaveLoggerDB_Test') IS NULL
BEGIN
    CREATE DATABASE [WaveLoggerDB_Test];
    EXEC (N'ALTER DATABASE [WaveLoggerDB_Test] SET AUTO_CLOSE OFF;');
    PRINT N'+ Đã tạo CSDL WaveLoggerDB_Test';
END
ELSE
    PRINT N'= CSDL WaveLoggerDB_Test đã có – giữ nguyên, chỉ tạo phần còn thiếu';
GO

/* =============================================================================
   PHẦN 2 – LabelHistTest: KIỂM TRA NHÃN SẢN PHẨM BẰNG CAMERA
   -----------------------------------------------------------------------------
   Inspection.Records   mỗi dòng = một lần chụp + kiểm tra một nhãn (OK/NG/REVIEW/ERROR)
   Inspection.Issues    lỗi chi tiết theo vùng (ROI) của từng lần kiểm tra
   Queue_job.Jobs       hàng đợi việc xử lý ảnh phía server
   Inspection.Settings, Queue_job.QueueSettings : bảng cấu hình một dòng
   ============================================================================= */
USE [LabelHistTest];
GO

-- CREATE SCHEMA phải đứng một mình trong lô -> chạy qua EXEC
IF SCHEMA_ID(N'Inspection') IS NULL EXEC (N'CREATE SCHEMA Inspection');
IF SCHEMA_ID(N'Queue_job')  IS NULL EXEC (N'CREATE SCHEMA Queue_job');
GO

-- -----------------------------------------------------------------------------
-- Inspection.Records – mỗi lần kiểm tra một nhãn
-- -----------------------------------------------------------------------------
IF OBJECT_ID(N'Inspection.Records', N'U') IS NULL
BEGIN
    CREATE TABLE Inspection.Records (
        id                 bigint         IDENTITY(1,1) NOT NULL,
        uid                char(32)       NOT NULL,                 -- mã duy nhất của lần kiểm tra
        job_id             char(32)       NULL,                     -- = Queue_job.Jobs.id nếu xử lý ở server
        origin             varchar(8)     NOT NULL,                 -- 'client' (tại trạm) / 'server'
        inspected_at       datetime2(3)   NOT NULL,                 -- thời điểm kiểm tra (giờ địa phương)
        inspected_day      AS (CONVERT(date, inspected_at)) PERSISTED,  -- ngày kiểm tra (tính sẵn, để lọc nhanh)
        saved_utc          datetime2(3)   NOT NULL CONSTRAINT DF_Inspection_Records_SavedUtc    DEFAULT (sysutcdatetime()),
        master_id          nvarchar(128)  NOT NULL,                 -- mã mẫu nhãn chuẩn (model sản phẩm)
        master_fingerprint varchar(64)    NULL,
        decision           varchar(8)     NOT NULL,                 -- OK / NG / REVIEW / ERROR
        checks_complete    bit            NULL,
        reason             nvarchar(4000) NOT NULL CONSTRAINT DF_Inspection_Records_Reason      DEFAULT (N''),
        ng_rois            nvarchar(2000) NOT NULL CONSTRAINT DF_Inspection_Records_NgRois      DEFAULT (N''),  -- JSON
        review_rois        nvarchar(2000) NOT NULL CONSTRAINT DF_Inspection_Records_ReviewRois  DEFAULT (N''),  -- JSON
        defect_count       int            NOT NULL CONSTRAINT DF_Inspection_Records_Defects     DEFAULT (0),
        original_name      nvarchar(255)  NOT NULL,                 -- tên tệp ảnh
        source_path        nvarchar(1024) NULL,
        source_mode        varchar(16)    NULL,                     -- 'demo' = dữ liệu thử
        station            nvarchar(128)  NULL,                     -- trạm: ST-01..ST-04
        expected           nvarchar(4000) NULL,
        worker_id          nvarchar(128)  NULL,
        process_ms         int            NULL,                     -- thời gian xử lý (ms)
        archive_dir        nvarchar(512)  NULL,
        sample_file        nvarchar(255)  NULL,
        error              nvarchar(2048) NULL,                     -- lỗi khi decision = ERROR
        verdict            varchar(16)    NOT NULL CONSTRAINT DF_Inspection_Records_Verdict     DEFAULT (''),   -- kết luận QA
        verdict_note       nvarchar(1000) NOT NULL CONSTRAINT DF_Inspection_Records_VerdictNote DEFAULT (N''),
        verdict_by         nvarchar(128)  NULL,
        verdict_utc        datetime2(3)   NULL,
        operator           nvarchar(128)  NULL,                     -- công nhân vận hành trạm
        CONSTRAINT PK_Inspection_Records PRIMARY KEY CLUSTERED (id),
        CONSTRAINT UQ_Inspection_Records_Uid UNIQUE NONCLUSTERED (uid),
        CONSTRAINT CK_Inspection_Records_Origin       CHECK (origin IN ('client', 'server')),
        CONSTRAINT CK_Inspection_Records_Decision     CHECK (decision IN ('OK', 'NG', 'REVIEW', 'ERROR')),
        CONSTRAINT CK_Inspection_Records_VerdictValue CHECK (verdict IN ('', 'NG_CONFIRMED', 'FALSE_ALARM'))
    );
    CREATE INDEX IX_Inspection_Records_Day_Master      ON Inspection.Records (inspected_day, master_id) INCLUDE (decision, defect_count, verdict);
    CREATE INDEX IX_Inspection_Records_Master_Day      ON Inspection.Records (master_id, inspected_day);
    CREATE INDEX IX_Inspection_Records_Decision_Day    ON Inspection.Records (decision, inspected_day);
    CREATE INDEX IX_Inspection_Records_Station_Day     ON Inspection.Records (station, inspected_day);
    CREATE INDEX IX_Inspection_Records_Operator_Day    ON Inspection.Records (operator, inspected_day);
    CREATE UNIQUE INDEX UX_Inspection_Records_Job      ON Inspection.Records (job_id) WHERE job_id IS NOT NULL;
    PRINT N'  + Inspection.Records';
END
GO

-- -----------------------------------------------------------------------------
-- Inspection.Issues – lỗi chi tiết (nhiều dòng cho một Records.id)
-- -----------------------------------------------------------------------------
IF OBJECT_ID(N'Inspection.Issues', N'U') IS NULL
BEGIN
    CREATE TABLE Inspection.Issues (
        id            bigint         IDENTITY(1,1) NOT NULL,
        record_id     bigint         NOT NULL,                      -- = Inspection.Records.id
        seq           smallint       NOT NULL,                      -- thứ tự lỗi trong lần kiểm tra
        roi_name      nvarchar(128)  NOT NULL,                      -- vùng: LOT_NO, EXP_DATE, REF_CODE, BARCODE, LOGO
        roi_type      nvarchar(32)   NOT NULL CONSTRAINT DF_Inspection_Issues_Type    DEFAULT (N''),
        severity      varchar(8)     NOT NULL,                      -- NG / REVIEW
        kind          nvarchar(64)   NOT NULL CONSTRAINT DF_Inspection_Issues_Kind    DEFAULT (N''),   -- blur, text_mismatch...
        message       nvarchar(1000) NOT NULL CONSTRAINT DF_Inspection_Issues_Message DEFAULT (N''),
        read_text     nvarchar(1000) NULL,                          -- chữ máy đọc được
        expected_text nvarchar(1000) NULL,                          -- chữ mong đợi
        x1 int NULL, y1 int NULL, x2 int NULL, y2 int NULL,         -- khung vùng lỗi trên ảnh
        CONSTRAINT PK_Inspection_Issues PRIMARY KEY CLUSTERED (id),
        -- Xoá một lần kiểm tra thì xoá luôn các lỗi của nó
        CONSTRAINT FK_Inspection_Issues_Record FOREIGN KEY (record_id) REFERENCES Inspection.Records (id) ON DELETE CASCADE,
        CONSTRAINT CK_Inspection_Issues_Severity CHECK (severity IN ('NG', 'REVIEW'))
    );
    CREATE INDEX IX_Inspection_Issues_Record ON Inspection.Issues (record_id);
    CREATE INDEX IX_Inspection_Issues_Roi    ON Inspection.Issues (roi_name, severity);
    PRINT N'  + Inspection.Issues';
END
GO

-- -----------------------------------------------------------------------------
-- Inspection.Settings – cấu hình một dòng (phiên bản cấu trúc)
-- -----------------------------------------------------------------------------
IF OBJECT_ID(N'Inspection.Settings', N'U') IS NULL
BEGIN
    CREATE TABLE Inspection.Settings (
        id             tinyint NOT NULL,
        schema_version int     NOT NULL,
        CONSTRAINT PK_Inspection_Settings PRIMARY KEY CLUSTERED (id),
        CONSTRAINT CK_Inspection_Settings_SingleRow CHECK (id = 1)
    );
    INSERT INTO Inspection.Settings (id, schema_version) VALUES (1, 1);
    PRINT N'  + Inspection.Settings';
END
GO

-- -----------------------------------------------------------------------------
-- Queue_job.Jobs – hàng đợi việc xử lý ảnh phía server
-- -----------------------------------------------------------------------------
IF OBJECT_ID(N'Queue_job.Jobs', N'U') IS NULL
BEGIN
    CREATE TABLE Queue_job.Jobs (
        seq           bigint         IDENTITY(1,1) NOT NULL,
        id            varchar(32)    NOT NULL,                      -- mã job
        status        varchar(12)    NOT NULL,                      -- queued / running / succeeded / failed
        target        nvarchar(128)  NULL,                          -- trạm gửi job
        owner         nvarchar(128)  NULL,                          -- tiến trình đang chạy job
        claim_token   uniqueidentifier NULL,
        task          varchar(16)    NOT NULL,                      -- compare / ocr / detect / analyze
        source        nvarchar(1024) NOT NULL,                      -- đường dẫn ảnh ('demo://...' = dữ liệu thử)
        original_name nvarchar(255)  NOT NULL,
        master_id     nvarchar(128)  NULL,
        params        nvarchar(4000) NULL,                          -- JSON
        created       datetime2(7)   NOT NULL CONSTRAINT DF_Queue_job_Jobs_Created   DEFAULT (sysutcdatetime()),
        started       datetime2(7)   NULL,
        finished      datetime2(7)   NULL,
        attempt       int            NOT NULL CONSTRAINT DF_Queue_job_Jobs_Attempt   DEFAULT (0),
        error         nvarchar(2048) NULL,
        artifacts     nvarchar(max)  NOT NULL CONSTRAINT DF_Queue_job_Jobs_Artifacts DEFAULT (N'[]'),  -- JSON
        CONSTRAINT PK_Queue_job_Jobs PRIMARY KEY CLUSTERED (seq),
        CONSTRAINT UQ_Queue_job_Jobs_Id UNIQUE NONCLUSTERED (id),
        CONSTRAINT CK_Queue_job_Jobs_Status        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
        CONSTRAINT CK_Queue_job_Jobs_Task          CHECK (task IN ('detect', 'ocr', 'analyze', 'compare')),
        CONSTRAINT CK_Queue_job_Jobs_Attempt       CHECK (attempt >= 0),
        CONSTRAINT CK_Queue_job_Jobs_ParamsJson    CHECK (params IS NULL OR ISJSON(params) = 1),
        CONSTRAINT CK_Queue_job_Jobs_ArtifactsJson CHECK (ISJSON(artifacts) = 1),
        -- Job so mẫu (compare) phải có mã mẫu
        CONSTRAINT CK_Queue_job_Jobs_CompareMaster CHECK (task <> 'compare' OR (master_id IS NOT NULL AND LEN(master_id) > 0)),
        -- Các cột phải khớp trạng thái: chờ thì chưa ai nhận; đang chạy thì có người nhận + giờ bắt đầu; xong thì có giờ kết thúc
        CONSTRAINT CK_Queue_job_Jobs_State CHECK (
               (status = 'queued'  AND owner IS NULL     AND claim_token IS NULL     AND started IS NULL     AND finished IS NULL)
            OR (status = 'running' AND owner IS NOT NULL AND claim_token IS NOT NULL AND started IS NOT NULL AND finished IS NULL)
            OR (status IN ('succeeded', 'failed') AND finished IS NOT NULL))
    );
    CREATE INDEX IX_Queue_job_Jobs_Status_Seq        ON Queue_job.Jobs (status, seq) INCLUDE (target, owner);
    CREATE INDEX IX_Queue_job_Jobs_Finished          ON Queue_job.Jobs (finished) INCLUDE (id, status);
    CREATE INDEX IX_Queue_job_Jobs_Master            ON Queue_job.Jobs (master_id, created) INCLUDE (status) WHERE master_id IS NOT NULL;
    CREATE UNIQUE INDEX UX_Queue_job_Jobs_RunningOwner ON Queue_job.Jobs (owner) WHERE status = 'running';
    PRINT N'  + Queue_job.Jobs';
END
GO

-- -----------------------------------------------------------------------------
-- Queue_job.QueueSettings – cấu hình hàng đợi (một dòng)
-- -----------------------------------------------------------------------------
IF OBJECT_ID(N'Queue_job.QueueSettings', N'U') IS NULL
BEGIN
    CREATE TABLE Queue_job.QueueSettings (
        id             tinyint NOT NULL,
        max_pending    int     NOT NULL,                            -- số job chờ tối đa
        max_attempts   int     NOT NULL,                            -- số lần thử tối đa mỗi job
        schema_version int     NOT NULL,
        CONSTRAINT PK_Queue_job_QueueSettings PRIMARY KEY CLUSTERED (id),
        CONSTRAINT CK_Queue_job_QueueSettings_SingleRow     CHECK (id = 1),
        CONSTRAINT CK_Queue_job_QueueSettings_MaxPending    CHECK (max_pending > 0),
        CONSTRAINT CK_Queue_job_QueueSettings_MaxAttempts   CHECK (max_attempts > 0),
        CONSTRAINT CK_Queue_job_QueueSettings_SchemaVersion CHECK (schema_version = 2)
    );
    INSERT INTO Queue_job.QueueSettings (id, max_pending, max_attempts, schema_version) VALUES (1, 200, 2, 2);
    PRINT N'  + Queue_job.QueueSettings';
END
GO

/* =============================================================================
   PHẦN 3 – WaveLoggerDB_Test: ĐO RUNG MÁY SẢN XUẤT
   -----------------------------------------------------------------------------
   Danh mục : Machine (máy), Position (vị trí đo), Sensor (cảm biến), Logger (bộ ghi)
   Ánh xạ   : ChannelMap (kênh nào của bộ ghi nối với cảm biến nào)
   Số liệu  : ImportFile (mỗi tệp = một lần đo), ChannelFeature (RMS, Peak... của từng
              cảm biến trong từng tệp)
   Ngưỡng   : ThresholdSetting (đang áp dụng), ThresholdAudit (lịch sử thay đổi)
   Nhật ký  : WaveImportLogs (nhập tệp đo)
   View     : vSensor, vChannelMap, vFeature (đã nối sẵn tên máy/vị trí – chatbot dùng)
   Tạo theo thứ tự bảng được tham chiếu trước (khoá ngoại).
   ============================================================================= */
USE [WaveLoggerDB_Test];
GO

-- dbo.Logger – bộ ghi dữ liệu rung
IF OBJECT_ID(N'dbo.Logger', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Logger (
        LoggerId    int           IDENTITY(1,1) NOT NULL,
        LoggerCode  nvarchar(50)  NOT NULL,                         -- mã bộ ghi ('DEMO-...' = dữ liệu thử)
        Description nvarchar(200) NULL,
        IsActive    bit           NOT NULL CONSTRAINT DF_Logger_Active DEFAULT (1),
        CONSTRAINT PK_Logger PRIMARY KEY CLUSTERED (LoggerId),
        CONSTRAINT UQ_Logger_Code UNIQUE NONCLUSTERED (LoggerCode)
    );
    PRINT N'  + dbo.Logger';
END
GO

-- dbo.Machine – máy sản xuất
IF OBJECT_ID(N'dbo.Machine', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Machine (
        MachineId   int           IDENTITY(1,1) NOT NULL,
        MachineCode nvarchar(30)  NOT NULL,                         -- mã máy ('DEMO-...' = dữ liệu thử)
        MachineName nvarchar(100) NULL,
        Area        nvarchar(50)  NULL,                             -- khu vực: Coiling, Grinding, Coating, Marking
        SortOrder   int           NOT NULL CONSTRAINT DF_Machine_Sort   DEFAULT (0),
        IsActive    bit           NOT NULL CONSTRAINT DF_Machine_Active DEFAULT (1),
        CONSTRAINT PK_Machine PRIMARY KEY CLUSTERED (MachineId),
        CONSTRAINT UQ_Machine_Code UNIQUE NONCLUSTERED (MachineCode)
    );
    PRINT N'  + dbo.Machine';
END
GO

-- dbo.Position – vị trí đo trên máy (động cơ, trục chính, hộp số...)
IF OBJECT_ID(N'dbo.Position', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Position (
        PositionId   int           IDENTITY(1,1) NOT NULL,
        PositionCode nvarchar(50)  NOT NULL,
        PositionName nvarchar(100) NOT NULL,
        SortOrder    int           NOT NULL CONSTRAINT DF_Position_Sort DEFAULT (0),
        CONSTRAINT PK_Position PRIMARY KEY CLUSTERED (PositionId),
        CONSTRAINT UQ_Position_Code UNIQUE NONCLUSTERED (PositionCode)
    );
    PRINT N'  + dbo.Position';
END
GO

-- dbo.Sensor – cảm biến gia tốc: gắn ở một vị trí của một máy, đo theo một trục
IF OBJECT_ID(N'dbo.Sensor', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Sensor (
        SensorId     int           IDENTITY(1,1) NOT NULL,
        SensorCode   nvarchar(60)  NOT NULL,
        MachineId    int           NOT NULL,                        -- = dbo.Machine.MachineId
        PositionId   int           NOT NULL,                        -- = dbo.Position.PositionId
        Axis         nvarchar(10)  NOT NULL CONSTRAINT DF_Sensor_Axis    DEFAULT (N''),   -- X / Y / Z
        Unit         nvarchar(10)  NOT NULL CONSTRAINT DF_Sensor_Unit    DEFAULT (N'V'),
        Sensitivity  float         NULL,                            -- độ nhạy (mV/g)
        IsActive     bit           NOT NULL CONSTRAINT DF_Sensor_Active  DEFAULT (1),
        Note         nvarchar(200) NULL,
        CreatedAtUtc datetime2(3)  NOT NULL CONSTRAINT DF_Sensor_Created DEFAULT (sysutcdatetime()),
        CONSTRAINT PK_Sensor PRIMARY KEY CLUSTERED (SensorId),
        CONSTRAINT UQ_Sensor_Code UNIQUE NONCLUSTERED (SensorCode),
        CONSTRAINT FK_Sensor_Machine  FOREIGN KEY (MachineId)  REFERENCES dbo.Machine (MachineId),
        CONSTRAINT FK_Sensor_Position FOREIGN KEY (PositionId) REFERENCES dbo.Position (PositionId),
        CONSTRAINT CK_Sensor_Sensitivity CHECK (Sensitivity IS NULL OR Sensitivity > 0)
    );
    -- Một điểm đo (máy + vị trí + trục) chỉ có một cảm biến đang dùng
    CREATE UNIQUE INDEX UX_Sensor_Point ON dbo.Sensor (MachineId, PositionId, Axis) WHERE IsActive = 1;
    PRINT N'  + dbo.Sensor';
END
GO

-- dbo.ChannelMap – kênh của bộ ghi nối với cảm biến nào, trong khoảng thời gian nào
-- (Phần mềm gốc có thêm trigger chống chồng thời gian; bản mẫu không cần.)
IF OBJECT_ID(N'dbo.ChannelMap', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ChannelMap (
        ChannelMapId int           IDENTITY(1,1) NOT NULL,
        LoggerId     int           NOT NULL,                        -- = dbo.Logger.LoggerId
        ChannelName  nvarchar(60)  NOT NULL,                        -- tên kênh trong tệp đo
        SensorId     int           NULL,                            -- NULL = kênh bỏ qua
        ValidFrom    datetime2(0)  NOT NULL CONSTRAINT DF_ChannelMap_From DEFAULT ('2000-01-01'),
        ValidTo      datetime2(0)  NULL,                            -- NULL = đang dùng
        Note         nvarchar(200) NULL,
        CONSTRAINT PK_ChannelMap PRIMARY KEY CLUSTERED (ChannelMapId),
        CONSTRAINT UQ_ChannelMap UNIQUE NONCLUSTERED (LoggerId, ChannelName, ValidFrom),
        CONSTRAINT FK_ChannelMap_Logger FOREIGN KEY (LoggerId) REFERENCES dbo.Logger (LoggerId),
        CONSTRAINT FK_ChannelMap_Sensor FOREIGN KEY (SensorId) REFERENCES dbo.Sensor (SensorId),
        CONSTRAINT CK_ChannelMap_Range CHECK (ValidTo IS NULL OR ValidTo > ValidFrom)
    );
    CREATE INDEX IX_ChannelMap_Sensor ON dbo.ChannelMap (SensorId, ValidFrom) INCLUDE (ValidTo) WHERE SensorId IS NOT NULL;
    PRINT N'  + dbo.ChannelMap';
END
GO

-- dbo.ImportFile – mỗi tệp đo đã nhập (một lần đo của một bộ ghi)
IF OBJECT_ID(N'dbo.ImportFile', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ImportFile (
        FileId         bigint         IDENTITY(1,1) NOT NULL,
        LoggerId       int            NOT NULL,                     -- = dbo.Logger.LoggerId
        StartTime      datetime2(6)   NOT NULL,                     -- thời điểm bắt đầu đo
        SampleRateHz   float          NOT NULL,
        SampleCount    int            NOT NULL,
        ChannelCount   smallint       NOT NULL,
        ContentHash    binary(32)     NOT NULL,                     -- SHA-256 nội dung tệp
        SourcePath     nvarchar(2048) NOT NULL,
        PathHash       binary(32)     NOT NULL,                     -- SHA-256 đường dẫn tệp
        ByteSize       bigint         NOT NULL,
        ModifiedNs     bigint         NOT NULL,
        ImportedAtUtc  datetime2(3)   NOT NULL CONSTRAINT DF_ImportFile_Imported DEFAULT (sysutcdatetime()),
        RawPurgedAtUtc datetime2(3)   NULL,
        CONSTRAINT PK_ImportFile PRIMARY KEY CLUSTERED (FileId),
        CONSTRAINT UQ_ImportFile_PathHash    UNIQUE NONCLUSTERED (PathHash),
        CONSTRAINT UQ_ImportFile_ContentHash UNIQUE NONCLUSTERED (ContentHash),
        CONSTRAINT FK_ImportFile_Logger FOREIGN KEY (LoggerId) REFERENCES dbo.Logger (LoggerId),
        CONSTRAINT CK_ImportFile_Rate     CHECK (SampleRateHz > 0),
        CONSTRAINT CK_ImportFile_Samples  CHECK (SampleCount > 0),
        CONSTRAINT CK_ImportFile_Channels CHECK (ChannelCount >= 0)
    );
    CREATE INDEX IX_ImportFile_StartTime ON dbo.ImportFile (StartTime) INCLUDE (LoggerId, SampleCount, SampleRateHz, RawPurgedAtUtc);
    CREATE INDEX IX_ImportFile_Logger    ON dbo.ImportFile (LoggerId, StartTime);
    PRINT N'  + dbo.ImportFile';
END
GO

-- dbo.ChannelFeature – đặc trưng rung của một cảm biến trong một tệp đo (đơn vị g)
IF OBJECT_ID(N'dbo.ChannelFeature', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ChannelFeature (
        FileId      bigint NOT NULL,                                -- = dbo.ImportFile.FileId
        SensorId    int    NOT NULL,                                -- = dbo.Sensor.SensorId
        SampleCount int    NOT NULL,
        MeanV       float  NOT NULL,
        Rms         float  NOT NULL,                                -- giá trị hiệu dụng – chỉ số rung chính
        Peak        float  NOT NULL,                                -- biên độ đỉnh
        PeakToPeak  float  NOT NULL,
        CrestFactor float  NOT NULL,                                -- Peak / Rms
        Kurtosis    float  NOT NULL,                                -- độ nhọn (> 3 gợi ý va đập)
        Skewness    float  NOT NULL,
        MinV        float  NOT NULL,
        MaxV        float  NOT NULL,
        CONSTRAINT PK_ChannelFeature PRIMARY KEY CLUSTERED (FileId, SensorId),
        CONSTRAINT FK_ChannelFeature_File   FOREIGN KEY (FileId)   REFERENCES dbo.ImportFile (FileId),
        CONSTRAINT FK_ChannelFeature_Sensor FOREIGN KEY (SensorId) REFERENCES dbo.Sensor (SensorId),
        CONSTRAINT CK_ChannelFeature_Samples CHECK (SampleCount > 0)
    );
    CREATE INDEX IX_ChannelFeature_Sensor ON dbo.ChannelFeature (SensorId, FileId);
    PRINT N'  + dbo.ChannelFeature';
END
GO

-- dbo.ThresholdSetting – ngưỡng cảnh báo rung đang áp dụng
--   MachineId NULL = ngưỡng chung; có MachineId = ngưỡng riêng của máy đó (ưu tiên)
--   SettingKey: RMS_WARN_G (cảnh báo), RMS_ALARM_G (báo động); SettingValue là chuỗi số
IF OBJECT_ID(N'dbo.ThresholdSetting', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ThresholdSetting (
        ThresholdId   int           IDENTITY(1,1) NOT NULL,
        MachineId     int           NULL,
        SettingKey    varchar(50)   NOT NULL,
        SettingValue  nvarchar(50)  NOT NULL,
        UpdatedAtUtc  datetime2(0)  NOT NULL CONSTRAINT DF_ThresholdSetting_At DEFAULT (sysutcdatetime()),
        UpdatedByName nvarchar(100) NOT NULL,
        UpdatedByCode nvarchar(50)  NOT NULL,
        CONSTRAINT PK_ThresholdSetting PRIMARY KEY CLUSTERED (ThresholdId),
        CONSTRAINT FK_ThresholdSetting_Machine FOREIGN KEY (MachineId) REFERENCES dbo.Machine (MachineId)
    );
    -- Mỗi khoá chỉ có một ngưỡng chung, và một ngưỡng riêng cho mỗi máy
    CREATE UNIQUE INDEX UX_ThresholdSetting_Global  ON dbo.ThresholdSetting (SettingKey)            WHERE MachineId IS NULL;
    CREATE UNIQUE INDEX UX_ThresholdSetting_Machine ON dbo.ThresholdSetting (MachineId, SettingKey) WHERE MachineId IS NOT NULL;
    PRINT N'  + dbo.ThresholdSetting';
END
GO

-- dbo.ThresholdAudit – lịch sử thay đổi ngưỡng (ai đổi, khi nào, cũ/mới, lý do ở Note)
IF OBJECT_ID(N'dbo.ThresholdAudit', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ThresholdAudit (
        AuditId      bigint           IDENTITY(1,1) NOT NULL,
        ChangeSetId  uniqueidentifier NOT NULL,                     -- các dòng đổi cùng lúc có cùng mã
        ChangedAtUtc datetime2(0)     NOT NULL CONSTRAINT DF_ThresholdAudit_At DEFAULT (sysutcdatetime()),
        EmployeeName nvarchar(100)    NOT NULL,
        EmployeeCode nvarchar(50)     NOT NULL,
        MachineId    int              NULL,
        MachineCode  nvarchar(30)     NULL,
        SettingKey   varchar(50)      NOT NULL,
        OldValue     nvarchar(50)     NULL,
        NewValue     nvarchar(50)     NULL,
        Source       nvarchar(20)     NOT NULL,
        ClientInfo   nvarchar(200)    NULL,
        Note         nvarchar(500)    NULL,
        CONSTRAINT PK_ThresholdAudit PRIMARY KEY CLUSTERED (AuditId)
    );
    CREATE INDEX IX_ThresholdAudit_Time      ON dbo.ThresholdAudit (ChangedAtUtc DESC) INCLUDE (MachineId);
    CREATE INDEX IX_ThresholdAudit_ChangeSet ON dbo.ThresholdAudit (ChangeSetId);
    PRINT N'  + dbo.ThresholdAudit';
END
GO

-- dbo.WaveImportLogs – nhật ký nhập tệp đo
IF OBJECT_ID(N'dbo.WaveImportLogs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.WaveImportLogs (
        LogId       bigint         IDENTITY(1,1) NOT NULL,
        LoggedAt    datetime2(7)   NOT NULL CONSTRAINT DF_WaveImportLogs_LoggedAt DEFAULT (sysutcdatetime()),
        Status      varchar(20)    NOT NULL,                        -- Imported, Warning, Error, Duplicate...
        LoggerCode  nvarchar(50)   NULL,
        SourcePath  nvarchar(2048) NOT NULL,
        FileId      bigint         NULL,
        ByteSize    bigint         NULL,
        Message     nvarchar(1000) NULL,
        DurationMs  int            NULL,
        MachineName nvarchar(128)  NULL,                            -- máy tính chạy việc nhập
        CONSTRAINT PK_WaveImportLogs PRIMARY KEY CLUSTERED (LogId),
        CONSTRAINT CK_WaveImportLogs_Status CHECK (Status IN ('Imported', 'Duplicate', 'Warning', 'Error', 'Incomplete',
                                                              'Unmapped', 'Conflict', 'Quarantined', 'Rejected'))
    );
    CREATE INDEX IX_WaveImportLogs_LoggedAt ON dbo.WaveImportLogs (LoggedAt DESC) INCLUDE (Status, LoggerCode);
    CREATE INDEX IX_WaveImportLogs_Status   ON dbo.WaveImportLogs (Status, LogId);
    PRINT N'  + dbo.WaveImportLogs';
END
GO

-- -----------------------------------------------------------------------------
-- VIEW: CREATE VIEW phải đứng một mình trong lô, nên chạy qua sp_executesql để đặt
-- được trong IF (view đã có thì giữ nguyên, không ghi đè). Dấu ' trong chuỗi viết ''.
-- -----------------------------------------------------------------------------

-- dbo.vSensor – cảm biến kèm máy, vị trí; SensorLabel là tên hiển thị gọn, ví dụ 'Trục chính (Z)'
IF OBJECT_ID(N'dbo.vSensor', N'V') IS NULL
BEGIN
    EXEC sys.sp_executesql N'
CREATE VIEW dbo.vSensor AS
SELECT s.SensorId, s.SensorCode, s.Axis, s.Unit, s.Sensitivity, s.IsActive, s.Note,
       m.MachineId, m.MachineCode, m.MachineName, m.Area, m.SortOrder AS MachineSort,
       p.PositionId, p.PositionCode, p.PositionName, p.SortOrder AS PositionSort,
       CASE WHEN s.Axis = N'''' THEN p.PositionName ELSE p.PositionName + N'' ('' + s.Axis + N'')'' END AS SensorLabel
FROM dbo.Sensor s
JOIN dbo.Machine  m ON m.MachineId  = s.MachineId
JOIN dbo.Position p ON p.PositionId = s.PositionId;';
    PRINT N'  + dbo.vSensor (view)';
END
GO

-- dbo.vChannelMap – ánh xạ kênh dễ đọc (IsCurrent = 1: đang dùng; IsIgnored = 1: kênh bỏ qua)
IF OBJECT_ID(N'dbo.vChannelMap', N'V') IS NULL
BEGIN
    EXEC sys.sp_executesql N'
CREATE VIEW dbo.vChannelMap AS
SELECT l.LoggerCode, c.ChannelName, v.MachineCode, v.SensorLabel, v.SensorCode,
       c.ValidFrom, c.ValidTo, CASE WHEN c.ValidTo IS NULL THEN 1 ELSE 0 END AS IsCurrent,
       CASE WHEN c.SensorId IS NULL THEN 1 ELSE 0 END AS IsIgnored,
       c.Note, c.ChannelMapId, c.LoggerId, c.SensorId
FROM dbo.ChannelMap c
JOIN dbo.Logger l ON l.LoggerId = c.LoggerId
LEFT JOIN dbo.vSensor v ON v.SensorId = c.SensorId;';
    PRINT N'  + dbo.vChannelMap (view)';
END
GO

-- dbo.vFeature – đặc trưng rung từng lần đo kèm máy/vị trí/cảm biến (chatbot nên dùng view này)
IF OBJECT_ID(N'dbo.vFeature', N'V') IS NULL
BEGIN
    EXEC sys.sp_executesql N'
CREATE VIEW dbo.vFeature AS
SELECT f.FileId, f.StartTime, f.SampleRateHz, l.LoggerCode,
       v.SensorId, v.SensorCode, v.MachineCode, v.MachineName, v.PositionCode, v.PositionName, v.Axis, v.SensorLabel,
       c.SampleCount, c.MeanV, c.Rms, c.Peak, c.PeakToPeak, c.CrestFactor, c.Kurtosis, c.Skewness, c.MinV, c.MaxV
FROM dbo.ChannelFeature c
JOIN dbo.ImportFile f ON f.FileId   = c.FileId
JOIN dbo.Logger     l ON l.LoggerId = f.LoggerId
JOIN dbo.vSensor    v ON v.SensorId = c.SensorId;';
    PRINT N'  + dbo.vFeature (view)';
END
GO

/* =============================================================================
   PHẦN 4 – KẾT QUẢ: các bảng/view của bộ mẫu và số dòng hiện có
   ============================================================================= */
USE master;
GO
SELECT N'LabelHistTest' AS [CSDL], s.name + N'.' + o.name AS [Đối tượng], o.type_desc AS [Loại],
       (SELECT SUM(p.rows) FROM LabelHistTest.sys.partitions p WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) AS [Số dòng]
FROM LabelHistTest.sys.objects o JOIN LabelHistTest.sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name + N'.' + o.name IN (N'Inspection.Records', N'Inspection.Issues', N'Inspection.Settings',
                                 N'Queue_job.Jobs', N'Queue_job.QueueSettings')
UNION ALL
SELECT N'WaveLoggerDB_Test', s.name + N'.' + o.name, o.type_desc,
       (SELECT SUM(p.rows) FROM WaveLoggerDB_Test.sys.partitions p WHERE p.object_id = o.object_id AND p.index_id IN (0, 1))
FROM WaveLoggerDB_Test.sys.objects o JOIN WaveLoggerDB_Test.sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name + N'.' + o.name IN (N'dbo.Logger', N'dbo.Machine', N'dbo.Position', N'dbo.Sensor', N'dbo.ChannelMap',
                                 N'dbo.ImportFile', N'dbo.ChannelFeature', N'dbo.ThresholdSetting', N'dbo.ThresholdAudit',
                                 N'dbo.WaveImportLogs', N'dbo.vSensor', N'dbo.vChannelMap', N'dbo.vFeature')
ORDER BY 1, 2;

PRINT N'';
PRINT N'Xong. Tiếp theo: .venv\Scripts\python scripts\demo\seed_demo_data.py (thêm dữ liệu demo),';
PRINT N'rồi scripts\sql\01_readonly_user.sql (login chỉ đọc chatbot_reader).';
GO
