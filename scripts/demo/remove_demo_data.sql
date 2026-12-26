/* =============================================================================
   remove_demo_data.sql – Xoá TOÀN BỘ dữ liệu mẫu do scripts\demo\seed_demo_data.py tạo
   =============================================================================
   Dữ liệu mẫu được đánh dấu để xoá được an toàn, không đụng dữ liệu thật:
     LabelHistTest     : Records.source_mode = 'demo', Jobs.source LIKE 'demo://%'
     WaveLoggerDB_Test : mã bắt đầu bằng 'DEMO-' (Machine, Logger, Sensor, Position),
                         ThresholdAudit/ThresholdSetting có UpdatedByCode/EmployeeCode 'DEMO%'
   Chạy:  mở tệp này trong SSMS (tài khoản có quyền ghi 2 CSDL trên) rồi bấm Execute (F5).
   (seed_demo_data.py cũng tự gọi phần xoá này trước khi thêm dữ liệu mới.)
   ============================================================================= */
SET NOCOUNT ON;

USE LabelHistTest;
DELETE i FROM Inspection.Issues i JOIN Inspection.Records r ON r.id = i.record_id WHERE r.source_mode = 'demo';
DELETE FROM Inspection.Records WHERE source_mode = 'demo';
DELETE FROM Queue_job.Jobs WHERE source LIKE N'demo://%';
PRINT N'LabelHistTest: đã xoá dữ liệu mẫu';
GO

USE WaveLoggerDB_Test;
DELETE FROM dbo.WaveImportLogs WHERE LoggerCode LIKE N'DEMO-%';
DELETE cf FROM dbo.ChannelFeature cf JOIN dbo.ImportFile f ON f.FileId = cf.FileId
       JOIN dbo.Logger l ON l.LoggerId = f.LoggerId WHERE l.LoggerCode LIKE N'DEMO-%';
DELETE f FROM dbo.ImportFile f JOIN dbo.Logger l ON l.LoggerId = f.LoggerId WHERE l.LoggerCode LIKE N'DEMO-%';
DELETE cm FROM dbo.ChannelMap cm JOIN dbo.Logger l ON l.LoggerId = cm.LoggerId WHERE l.LoggerCode LIKE N'DEMO-%';
DELETE FROM dbo.ThresholdAudit WHERE EmployeeCode LIKE N'DEMO%';
DELETE FROM dbo.ThresholdSetting WHERE UpdatedByCode LIKE N'DEMO%';
DELETE s FROM dbo.Sensor s JOIN dbo.Machine m ON m.MachineId = s.MachineId WHERE m.MachineCode LIKE N'DEMO-%';
DELETE FROM dbo.Position WHERE PositionCode LIKE N'DEMO-%';
DELETE FROM dbo.Machine WHERE MachineCode LIKE N'DEMO-%';
DELETE FROM dbo.Logger WHERE LoggerCode LIKE N'DEMO-%';
PRINT N'WaveLoggerDB_Test: đã xoá dữ liệu mẫu';
GO
