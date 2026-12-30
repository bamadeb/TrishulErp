-- Separate manager evaluation fields from employee self-assessment data.
-- Does not change submitted employee values, goals, or existing ratings.

IF DB_NAME() <> N'TrishulDev'
    THROW 50001, 'Refusing to change performance review ownership because this is not TrishulDev.', 1;

IF COL_LENGTH(N'hr.performance_manager_review', N'achievements') IS NULL
    ALTER TABLE hr.performance_manager_review ADD achievements NVARCHAR(MAX) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'challenges') IS NULL
    ALTER TABLE hr.performance_manager_review ADD challenges NVARCHAR(MAX) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'competencies') IS NULL
    ALTER TABLE hr.performance_manager_review ADD competencies NVARCHAR(MAX) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'quality_score') IS NULL
    ALTER TABLE hr.performance_manager_review ADD quality_score DECIMAL(4, 2) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'productivity_score') IS NULL
    ALTER TABLE hr.performance_manager_review ADD productivity_score DECIMAL(4, 2) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'behaviour_score') IS NULL
    ALTER TABLE hr.performance_manager_review ADD behaviour_score DECIMAL(4, 2) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'attendance_score') IS NULL
    ALTER TABLE hr.performance_manager_review ADD attendance_score DECIMAL(4, 2) NULL;
IF COL_LENGTH(N'hr.performance_manager_review', N'recommendation') IS NULL
    ALTER TABLE hr.performance_manager_review ADD recommendation NVARCHAR(MAX) NULL;
