-- Department-wise Performance Settings masters. Idempotent.
-- Reuses hr.department and hr.designation IDs. Does not insert sample categories,
-- KPIs, competencies, employees, or department names.

IF COL_LENGTH(N'hr.performance_rating_config', N'designation_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD designation_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'appraisal_type') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD appraisal_type NVARCHAR(40) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'competency_type') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD competency_type NVARCHAR(20) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'default_target') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD default_target NVARCHAR(80) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'measure_type') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD measure_type NVARCHAR(40) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'direction') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD direction NVARCHAR(40) NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'designation_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_designation')
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD CONSTRAINT FK_performance_rating_config_designation FOREIGN KEY (designation_id) REFERENCES hr.designation (id)');

IF OBJECT_ID(N'hr.performance_config_designation', N'U') IS NULL
CREATE TABLE hr.performance_config_designation (
    config_id BIGINT NOT NULL CONSTRAINT FK_performance_config_designation_config REFERENCES hr.performance_rating_config (id),
    designation_id BIGINT NOT NULL CONSTRAINT FK_performance_config_designation_designation REFERENCES hr.designation (id),
    CONSTRAINT PK_performance_config_designation PRIMARY KEY (config_id, designation_id)
);

IF OBJECT_ID(N'hr.performance_weight_profile', N'U') IS NULL
CREATE TABLE hr.performance_weight_profile (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_weight_profile PRIMARY KEY,
    appraisal_type NVARCHAR(40) NULL,
    department_id BIGINT NULL CONSTRAINT FK_performance_weight_profile_department REFERENCES hr.department (id),
    designation_id BIGINT NULL CONSTRAINT FK_performance_weight_profile_designation REFERENCES hr.designation (id),
    is_active BIT NOT NULL CONSTRAINT DF_performance_weight_profile_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_weight_profile_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_performance_weight_profile_scope')
    EXEC(N'CREATE UNIQUE INDEX UX_performance_weight_profile_scope ON hr.performance_weight_profile (appraisal_type, department_id, designation_id)');

IF OBJECT_ID(N'hr.performance_weight_profile_item', N'U') IS NULL
CREATE TABLE hr.performance_weight_profile_item (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_weight_profile_item PRIMARY KEY,
    profile_id BIGINT NOT NULL CONSTRAINT FK_performance_weight_profile_item_profile REFERENCES hr.performance_weight_profile (id),
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    weight DECIMAL(5, 2) NOT NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_weight_profile_item_sort DEFAULT 0,
    CONSTRAINT UQ_performance_weight_profile_item UNIQUE (profile_id, code)
);

IF OBJECT_ID(N'hr.performance_cycle_weight', N'U') IS NULL
CREATE TABLE hr.performance_cycle_weight (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle_weight PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_weight_cycle REFERENCES hr.performance_cycle (id),
    cycle_employee_id BIGINT NULL CONSTRAINT FK_performance_cycle_weight_member REFERENCES hr.performance_cycle_employee (id),
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    weight DECIMAL(5, 2) NOT NULL,
    source_profile_id BIGINT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_cycle_weight_created DEFAULT SYSUTCDATETIME()
);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_performance_cycle_weight_member_code')
    EXEC(N'CREATE UNIQUE INDEX UX_performance_cycle_weight_member_code ON hr.performance_cycle_weight (cycle_id, cycle_employee_id, code)');

IF OBJECT_ID(N'hr.performance_department_approver', N'U') IS NULL
CREATE TABLE hr.performance_department_approver (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_department_approver PRIMARY KEY,
    department_id BIGINT NOT NULL CONSTRAINT FK_performance_department_approver_department REFERENCES hr.department (id),
    stage_code NVARCHAR(30) NOT NULL,
    employee_id BIGINT NOT NULL CONSTRAINT FK_performance_department_approver_employee REFERENCES core.employee (id),
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_department_approver_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_department_approver UNIQUE (department_id, stage_code)
);

IF COL_LENGTH(N'hr.performance_goal_kpi', N'library_kpi_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD library_kpi_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_goal_kpi', N'library_kpi_id') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_goal_kpi_library')
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD CONSTRAINT FK_performance_goal_kpi_library FOREIGN KEY (library_kpi_id) REFERENCES hr.performance_rating_config (id)');

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_performance_category_department_name')
    EXEC(N'CREATE UNIQUE INDEX UX_performance_category_department_name ON hr.performance_rating_config (department_id, name) WHERE kind = N''category'' AND department_id IS NOT NULL');

-- Existing library KPIs inherit the department of their goal category.
UPDATE kpi
SET department_id = category.department_id
FROM hr.performance_rating_config kpi
JOIN hr.performance_rating_config category ON category.id = kpi.category_id
WHERE kpi.kind = N'kpi'
  AND kpi.department_id IS NULL
  AND category.department_id IS NOT NULL;

-- Restore the organisation-level weightage default when the Weightage tab is empty.
INSERT INTO hr.performance_rating_config (kind, code, name, weight, sort_order, is_active, created_at)
SELECT v.kind, v.code, v.name, v.weight, v.sort_order, 1, SYSUTCDATETIME()
FROM (VALUES
    (N'weight', N'GOAL', N'Goal Achievement', 50, 1),
    (N'weight', N'QUALITY', N'Quality', 20, 2),
    (N'weight', N'PRODUCTIVITY', N'Productivity', 15, 3),
    (N'weight', N'BEHAVIOUR', N'Behaviour & Competency', 10, 4),
    (N'weight', N'ATTENDANCE', N'Attendance & Discipline', 5, 5)
) v(kind, code, name, weight, sort_order)
WHERE NOT EXISTS (
    SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = N'weight' AND c.code = v.code
);
