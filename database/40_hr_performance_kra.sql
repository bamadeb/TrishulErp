-- KRA Master and KPI mapping. Idempotent.
-- Reuses hr.department, hr.designation, and existing KPI library rows.
-- Does not insert sample KRAs, KPIs, employees, or scorecard perspectives.
-- Does not change existing KPI names, targets, or weightage values.

IF OBJECT_ID(N'hr.performance_kra', N'U') IS NULL
CREATE TABLE hr.performance_kra (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_kra PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_performance_kra_department REFERENCES hr.department (id),
    weight DECIMAL(5, 2) NOT NULL,
    perspective_code NVARCHAR(40) NULL,
    perspective_name NVARCHAR(160) NULL,
    effective_from DATE NOT NULL,
    effective_to DATE NULL,
    is_active BIT NOT NULL CONSTRAINT DF_performance_kra_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_kra_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_kra_code UNIQUE (code)
);

IF OBJECT_ID(N'hr.performance_kra_designation', N'U') IS NULL
CREATE TABLE hr.performance_kra_designation (
    kra_id BIGINT NOT NULL CONSTRAINT FK_performance_kra_designation_kra REFERENCES hr.performance_kra (id),
    designation_id BIGINT NOT NULL CONSTRAINT FK_performance_kra_designation_designation REFERENCES hr.designation (id),
    CONSTRAINT PK_performance_kra_designation PRIMARY KEY (kra_id, designation_id)
);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_performance_kra_department' AND object_id = OBJECT_ID(N'hr.performance_kra'))
    EXEC(N'CREATE INDEX IX_performance_kra_department ON hr.performance_kra (department_id, is_active)');

IF COL_LENGTH(N'hr.performance_rating_config', N'kra_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD kra_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'measure_unit') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD measure_unit NVARCHAR(40) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'formula') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD formula NVARCHAR(500) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'data_source') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD data_source NVARCHAR(20) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'kra_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_kra')
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD CONSTRAINT FK_performance_rating_config_kra FOREIGN KEY (kra_id) REFERENCES hr.performance_kra (id)');

IF COL_LENGTH(N'hr.performance_rating_config', N'kra_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_performance_rating_config_kra' AND object_id = OBJECT_ID(N'hr.performance_rating_config'))
    EXEC(N'CREATE INDEX IX_performance_rating_config_kra ON hr.performance_rating_config (kra_id) WHERE kind = N''kpi''');
