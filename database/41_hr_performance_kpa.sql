-- KPA Master under existing KRA Master. Idempotent.
-- Reuses hr.performance_kra, hr.department, hr.designation, and existing KPI library rows.
-- Does not insert sample KPAs, KPIs, scores, or formulas.
-- Does not change existing KRA or KPI names, targets, or weightages.

IF OBJECT_ID(N'hr.performance_kpa', N'U') IS NULL
CREATE TABLE hr.performance_kpa (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_kpa PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    kra_id BIGINT NOT NULL CONSTRAINT FK_performance_kpa_kra REFERENCES hr.performance_kra (id),
    department_id BIGINT NOT NULL CONSTRAINT FK_performance_kpa_department REFERENCES hr.department (id),
    weight DECIMAL(5, 2) NOT NULL CONSTRAINT DF_performance_kpa_weight DEFAULT 0,
    effective_from DATE NOT NULL,
    effective_to DATE NULL,
    is_active BIT NOT NULL CONSTRAINT DF_performance_kpa_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_kpa_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_kpa_code UNIQUE (code)
);

IF OBJECT_ID(N'hr.performance_kpa', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_kpa', N'weight') IS NULL
ALTER TABLE hr.performance_kpa ADD weight DECIMAL(5, 2) NOT NULL
    CONSTRAINT DF_performance_kpa_weight DEFAULT 0;

IF OBJECT_ID(N'hr.performance_kpa_designation', N'U') IS NULL
CREATE TABLE hr.performance_kpa_designation (
    kpa_id BIGINT NOT NULL CONSTRAINT FK_performance_kpa_designation_kpa REFERENCES hr.performance_kpa (id),
    designation_id BIGINT NOT NULL CONSTRAINT FK_performance_kpa_designation_designation REFERENCES hr.designation (id),
    CONSTRAINT PK_performance_kpa_designation PRIMARY KEY (kpa_id, designation_id)
);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_performance_kpa_kra' AND object_id = OBJECT_ID(N'hr.performance_kpa'))
    EXEC(N'CREATE INDEX IX_performance_kpa_kra ON hr.performance_kpa (kra_id, is_active)');

IF COL_LENGTH(N'hr.performance_rating_config', N'kpa_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD kpa_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'tracking_mechanism') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD tracking_mechanism NVARCHAR(200) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'kpa_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_kpa')
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD CONSTRAINT FK_performance_rating_config_kpa FOREIGN KEY (kpa_id) REFERENCES hr.performance_kpa (id)');

IF COL_LENGTH(N'hr.performance_rating_config', N'kpa_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_performance_rating_config_kpa' AND object_id = OBJECT_ID(N'hr.performance_rating_config'))
    EXEC(N'CREATE INDEX IX_performance_rating_config_kpa ON hr.performance_rating_config (kpa_id) WHERE kind = N''kpi''');
