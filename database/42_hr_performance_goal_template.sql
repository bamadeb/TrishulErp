-- Designation Goal Template. Idempotent.
-- Reuses hr.department, hr.designation, hr.performance_kra, hr.performance_kpa,
-- and existing KPI library rows. Does not insert sample templates or change
-- existing KRA, KPA, KPI, employee, or published goal records.

IF OBJECT_ID(N'hr.performance_goal_template', N'U') IS NULL
CREATE TABLE hr.performance_goal_template (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(160) NOT NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_department REFERENCES hr.department (id),
    designation_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_designation REFERENCES hr.designation (id),
    financial_year NVARCHAR(20) NOT NULL,
    version_no INT NOT NULL CONSTRAINT DF_performance_goal_template_version DEFAULT 1,
    effective_from DATE NOT NULL,
    effective_to DATE NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_goal_template_status DEFAULT N'Draft',
    description NVARCHAR(500) NULL,
    performance_weight DECIMAL(5, 2) NOT NULL,
    behaviour_weight DECIMAL(5, 2) NOT NULL,
    source_template_id BIGINT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_template_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_goal_template_code_version UNIQUE (code, version_no),
    CONSTRAINT CK_performance_goal_template_status CHECK (status IN (N'Draft', N'Active', N'Inactive'))
);

IF OBJECT_ID(N'hr.performance_goal_template_kra', N'U') IS NULL
CREATE TABLE hr.performance_goal_template_kra (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template_kra PRIMARY KEY,
    template_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kra_template REFERENCES hr.performance_goal_template (id),
    kra_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kra_kra REFERENCES hr.performance_kra (id),
    weight DECIMAL(5, 2) NOT NULL,
    perspective_code NVARCHAR(40) NULL,
    perspective_name NVARCHAR(160) NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_goal_template_kra_sort DEFAULT 0,
    CONSTRAINT UQ_performance_goal_template_kra UNIQUE (template_id, kra_id)
);

IF OBJECT_ID(N'hr.performance_goal_template_kpa', N'U') IS NULL
CREATE TABLE hr.performance_goal_template_kpa (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template_kpa PRIMARY KEY,
    template_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpa_template REFERENCES hr.performance_goal_template (id),
    template_kra_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpa_kra REFERENCES hr.performance_goal_template_kra (id),
    kpa_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpa_kpa REFERENCES hr.performance_kpa (id),
    weight DECIMAL(5, 2) NOT NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_goal_template_kpa_sort DEFAULT 0,
    CONSTRAINT UQ_performance_goal_template_kpa UNIQUE (template_id, kpa_id)
);

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NULL
CREATE TABLE hr.performance_goal_template_kpi (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template_kpi PRIMARY KEY,
    template_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpi_template REFERENCES hr.performance_goal_template (id),
    template_kpa_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpi_kpa REFERENCES hr.performance_goal_template_kpa (id),
    library_kpi_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_kpi_library REFERENCES hr.performance_rating_config (id),
    weight DECIMAL(5, 2) NOT NULL,
    measure_type NVARCHAR(40) NULL,
    direction NVARCHAR(40) NULL,
    tracking_mechanism NVARCHAR(200) NULL,
    target_definition NVARCHAR(80) NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_goal_template_kpi_sort DEFAULT 0,
    CONSTRAINT UQ_performance_goal_template_kpi UNIQUE (template_id, library_kpi_id)
);

IF OBJECT_ID(N'hr.performance_goal_template_snapshot', N'U') IS NULL
CREATE TABLE hr.performance_goal_template_snapshot (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template_snapshot PRIMARY KEY,
    assignment_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_snapshot_assignment REFERENCES hr.performance_goal_assignment (id),
    template_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_snapshot_template REFERENCES hr.performance_goal_template (id),
    template_code NVARCHAR(40) NOT NULL,
    template_version INT NOT NULL,
    kra_id BIGINT NULL,
    kpa_id BIGINT NULL,
    library_kpi_id BIGINT NULL,
    kpi_code NVARCHAR(40) NULL,
    kpi_name NVARCHAR(160) NULL,
    weight DECIMAL(5, 2) NULL,
    measure_type NVARCHAR(40) NULL,
    direction NVARCHAR(40) NULL,
    tracking_mechanism NVARCHAR(200) NULL,
    target_definition NVARCHAR(80) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_template_snapshot_created DEFAULT SYSUTCDATETIME()
);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_performance_goal_template_scope' AND object_id = OBJECT_ID(N'hr.performance_goal_template'))
    EXEC(N'CREATE INDEX IX_performance_goal_template_scope ON hr.performance_goal_template (department_id, designation_id, financial_year, status)');

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_performance_goal_template_active' AND object_id = OBJECT_ID(N'hr.performance_goal_template'))
    EXEC(N'CREATE UNIQUE INDEX UX_performance_goal_template_active ON hr.performance_goal_template (department_id, designation_id, financial_year) WHERE status = N''Active''');
