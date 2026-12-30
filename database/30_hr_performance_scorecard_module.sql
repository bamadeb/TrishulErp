-- Balanced Scorecard module tables. Reuses existing goals, KPIs, cycles and employees.
-- Idempotent. Does not change payroll or employee masters.

IF OBJECT_ID(N'hr.performance_scorecard', N'U') IS NULL
CREATE TABLE hr.performance_scorecard (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_scorecard PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_scorecard_cycle REFERENCES hr.performance_cycle (id),
    name NVARCHAR(160) NOT NULL,
    status NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_scorecard_status DEFAULT N'Draft',
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_scorecard_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_scorecard_cycle UNIQUE (cycle_id)
);

IF OBJECT_ID(N'hr.performance_scorecard_perspective', N'U') IS NULL
CREATE TABLE hr.performance_scorecard_perspective (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_scorecard_perspective PRIMARY KEY,
    scorecard_id BIGINT NOT NULL CONSTRAINT FK_performance_scorecard_perspective_card REFERENCES hr.performance_scorecard (id),
    perspective_code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    weight DECIMAL(5, 2) NOT NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_scorecard_perspective_sort DEFAULT 0,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_scorecard_perspective_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_scorecard_perspective UNIQUE (scorecard_id, perspective_code)
);

IF OBJECT_ID(N'hr.performance_scorecard_result', N'U') IS NULL
CREATE TABLE hr.performance_scorecard_result (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_scorecard_result PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_scorecard_result_member REFERENCES hr.performance_cycle_employee (id),
    financial_score DECIMAL(6, 2) NULL,
    customer_score DECIMAL(6, 2) NULL,
    internal_score DECIMAL(6, 2) NULL,
    learning_score DECIMAL(6, 2) NULL,
    overall_score DECIMAL(6, 2) NULL,
    kpi_achievement DECIMAL(6, 2) NULL,
    objective_achievement DECIMAL(6, 2) NULL,
    rating NVARCHAR(40) NULL,
    status NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_scorecard_result_status DEFAULT N'Not Started',
    calculated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_scorecard_result UNIQUE (cycle_employee_id)
);

IF OBJECT_ID(N'hr.performance_scorecard_history', N'U') IS NULL
CREATE TABLE hr.performance_scorecard_history (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_scorecard_history PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_scorecard_history_member REFERENCES hr.performance_cycle_employee (id),
    action NVARCHAR(40) NOT NULL,
    comments NVARCHAR(500) NULL,
    overall_score DECIMAL(6, 2) NULL,
    rating NVARCHAR(40) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_scorecard_history_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF COL_LENGTH(N'hr.performance_goal_kpi', N'self_comment') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD self_comment NVARCHAR(500) NULL');
IF COL_LENGTH(N'hr.performance_goal_kpi', N'manager_comment') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD manager_comment NVARCHAR(500) NULL');
IF COL_LENGTH(N'hr.performance_goal_kpi', N'evidence') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD evidence NVARCHAR(500) NULL');
IF COL_LENGTH(N'hr.performance_goal_kpi', N'manager_rating') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD manager_rating DECIMAL(4, 2) NULL');
