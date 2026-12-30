"""HR performance appraisal tables and permissions.

Applied by scripts/apply_hr_performance.py. alembic_version is not updated.
Permissions follow existing holders: HR management gets the full set,
employees who can see their own record get self-service, and team viewers
get manager review.

Revision ID: 0089_hr_performance
Revises: 0080_recruitment
Created: 2026-12-15
"""

from alembic import op

revision = "0089_hr_performance"
down_revision = "0080_recruitment"
branch_labels = None
depends_on = None

SQL = r"""
IF OBJECT_ID(N'hr.performance_cycle', N'U') IS NULL
CREATE TABLE hr.performance_cycle (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle PRIMARY KEY,
    name NVARCHAR(120) NOT NULL,
    cycle_type NVARCHAR(20) NOT NULL,
    financial_year NVARCHAR(12) NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_cycle_status DEFAULT N'Draft',
    eligibility_note NVARCHAR(500) NULL,
    department_id BIGINT NULL CONSTRAINT FK_performance_cycle_department REFERENCES hr.department (id),
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_cycle_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_cycle_stage', N'U') IS NULL
CREATE TABLE hr.performance_cycle_stage (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle_stage PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_stage_cycle REFERENCES hr.performance_cycle (id),
    stage_code NVARCHAR(30) NOT NULL,
    due_on DATE NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_cycle_stage_status DEFAULT N'Open',
    CONSTRAINT UQ_performance_cycle_stage UNIQUE (cycle_id, stage_code)
);

IF OBJECT_ID(N'hr.performance_cycle_employee', N'U') IS NULL
CREATE TABLE hr.performance_cycle_employee (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle_employee PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_employee_cycle REFERENCES hr.performance_cycle (id),
    employee_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_employee_employee REFERENCES core.employee (id),
    stage NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_cycle_employee_stage DEFAULT N'GOAL',
    status NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_cycle_employee_status DEFAULT N'Open',
    due_on DATE NULL,
    final_score DECIMAL(6, 2) NULL,
    final_rating NVARCHAR(40) NULL,
    increment_percent DECIMAL(6, 2) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_cycle_employee_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_cycle_employee UNIQUE (cycle_id, employee_id)
);

IF OBJECT_ID(N'hr.performance_goal', N'U') IS NULL
CREATE TABLE hr.performance_goal (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal PRIMARY KEY,
    name NVARCHAR(160) NOT NULL,
    category NVARCHAR(20) NOT NULL,
    department_id BIGINT NULL CONSTRAINT FK_performance_goal_department REFERENCES hr.department (id),
    description NVARCHAR(500) NULL,
    default_weight DECIMAL(5, 2) NOT NULL CONSTRAINT DF_performance_goal_weight DEFAULT 0,
    is_library BIT NOT NULL CONSTRAINT DF_performance_goal_library DEFAULT 1,
    is_active BIT NOT NULL CONSTRAINT DF_performance_goal_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_goal_assignment', N'U') IS NULL
CREATE TABLE hr.performance_goal_assignment (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_assignment PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_assignment_member REFERENCES hr.performance_cycle_employee (id),
    goal_id BIGINT NULL CONSTRAINT FK_performance_goal_assignment_goal REFERENCES hr.performance_goal (id),
    name NVARCHAR(160) NOT NULL,
    target_value DECIMAL(12, 2) NULL,
    actual_value DECIMAL(12, 2) NULL,
    weightage DECIMAL(5, 2) NOT NULL,
    due_on DATE NULL,
    status NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_goal_assignment_status DEFAULT N'Assigned',
    self_rating DECIMAL(4, 2) NULL,
    manager_rating DECIMAL(4, 2) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_assignment_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_goal_history', N'U') IS NULL
CREATE TABLE hr.performance_goal_history (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_history PRIMARY KEY,
    assignment_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_history_assignment REFERENCES hr.performance_goal_assignment (id),
    message NVARCHAR(500) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_history_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_goal_confirmation', N'U') IS NULL
CREATE TABLE hr.performance_goal_confirmation (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_confirmation PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_confirmation_member REFERENCES hr.performance_cycle_employee (id),
    decision NVARCHAR(30) NOT NULL,
    comments NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_confirmation_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_self_review', N'U') IS NULL
CREATE TABLE hr.performance_self_review (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_self_review PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_self_review_member REFERENCES hr.performance_cycle_employee (id),
    goals_comment NVARCHAR(1000) NULL,
    competencies NVARCHAR(1000) NULL,
    achievements NVARCHAR(1000) NULL,
    challenges NVARCHAR(1000) NULL,
    overall_comments NVARCHAR(1000) NULL,
    quality_score DECIMAL(4, 2) NULL,
    productivity_score DECIMAL(4, 2) NULL,
    behaviour_score DECIMAL(4, 2) NULL,
    attendance_score DECIMAL(4, 2) NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_self_review_status DEFAULT N'Draft',
    submitted_at DATETIME2(0) NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_self_review UNIQUE (cycle_employee_id)
);

IF OBJECT_ID(N'hr.performance_manager_review', N'U') IS NULL
CREATE TABLE hr.performance_manager_review (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_manager_review PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_manager_review_member REFERENCES hr.performance_cycle_employee (id),
    reviewer_employee_id BIGINT NULL CONSTRAINT FK_performance_manager_review_reviewer REFERENCES core.employee (id),
    rating DECIMAL(4, 2) NULL,
    strengths NVARCHAR(1000) NULL,
    improvements NVARCHAR(1000) NULL,
    comments NVARCHAR(1000) NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_manager_review_status DEFAULT N'Draft',
    submitted_at DATETIME2(0) NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_manager_review UNIQUE (cycle_employee_id)
);

IF OBJECT_ID(N'hr.performance_hod_review', N'U') IS NULL
CREATE TABLE hr.performance_hod_review (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_hod_review PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_hod_review_member REFERENCES hr.performance_cycle_employee (id),
    reviewer_employee_id BIGINT NULL CONSTRAINT FK_performance_hod_review_reviewer REFERENCES core.employee (id),
    rating DECIMAL(4, 2) NULL,
    recommendation NVARCHAR(500) NULL,
    comments NVARCHAR(1000) NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_hod_review_status DEFAULT N'Draft',
    submitted_at DATETIME2(0) NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_hod_review UNIQUE (cycle_employee_id)
);

IF OBJECT_ID(N'hr.performance_rating_config', N'U') IS NULL
CREATE TABLE hr.performance_rating_config (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_rating_config PRIMARY KEY,
    kind NVARCHAR(20) NOT NULL,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    description NVARCHAR(300) NULL,
    frequency NVARCHAR(40) NULL,
    is_active BIT NOT NULL CONSTRAINT DF_performance_rating_config_active DEFAULT 1,
    category_id BIGINT NULL,
    weight DECIMAL(5, 2) NULL,
    min_score DECIMAL(4, 2) NULL,
    max_score DECIMAL(4, 2) NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_rating_config_sort DEFAULT 0,
    created_at DATETIME2(0) NULL,
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_performance_rating_config UNIQUE (kind, code)
);

IF OBJECT_ID(N'hr.performance_calibration', N'U') IS NULL
CREATE TABLE hr.performance_calibration (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_calibration PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_calibration_member REFERENCES hr.performance_cycle_employee (id),
    original_rating DECIMAL(4, 2) NOT NULL,
    adjusted_rating DECIMAL(4, 2) NOT NULL,
    reason NVARCHAR(500) NULL,
    potential NVARCHAR(20) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_calibration_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_approval', N'U') IS NULL
CREATE TABLE hr.performance_approval (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_approval PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_approval_member REFERENCES hr.performance_cycle_employee (id),
    decision NVARCHAR(20) NOT NULL,
    comments NVARCHAR(500) NULL,
    increment_percent DECIMAL(6, 2) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_approval_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_increment_recommendation', N'U') IS NULL
CREATE TABLE hr.performance_increment_recommendation (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_increment PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_increment_member REFERENCES hr.performance_cycle_employee (id),
    increment_percent DECIMAL(6, 2) NOT NULL,
    status NVARCHAR(30) NOT NULL,
    payroll_note NVARCHAR(300) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_increment_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    CONSTRAINT UQ_performance_increment UNIQUE (cycle_employee_id)
);

IF OBJECT_ID(N'hr.performance_appraisal_letter', N'U') IS NULL
CREATE TABLE hr.performance_appraisal_letter (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_letter PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_letter_member REFERENCES hr.performance_cycle_employee (id),
    status NVARCHAR(20) NOT NULL,
    body NVARCHAR(MAX) NOT NULL,
    published_at DATETIME2(0) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_letter_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_development_plan', N'U') IS NULL
CREATE TABLE hr.performance_development_plan (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_development PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_development_member REFERENCES hr.performance_cycle_employee (id),
    skill_gap NVARCHAR(300) NULL,
    training NVARCHAR(300) NULL,
    trainer_employee_id BIGINT NULL CONSTRAINT FK_performance_development_trainer REFERENCES core.employee (id),
    due_on DATE NULL,
    progress INT NOT NULL CONSTRAINT DF_performance_development_progress DEFAULT 0,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_development_status DEFAULT N'Open',
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_development_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_workflow_history', N'U') IS NULL
CREATE TABLE hr.performance_workflow_history (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_workflow_history PRIMARY KEY,
    cycle_employee_id BIGINT NOT NULL CONSTRAINT FK_performance_workflow_history_member REFERENCES hr.performance_cycle_employee (id),
    stage NVARCHAR(30) NOT NULL,
    action NVARCHAR(40) NOT NULL,
    comments NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_workflow_history_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

INSERT INTO hr.performance_rating_config (kind, code, name, weight, min_score, max_score, sort_order)
SELECT v.kind, v.code, v.name, v.weight, v.min_score, v.max_score, v.sort_order
FROM (VALUES
    (N'weight', N'GOAL', N'Goal Achievement', 50, NULL, NULL, 1),
    (N'weight', N'QUALITY', N'Quality', 20, NULL, NULL, 2),
    (N'weight', N'PRODUCTIVITY', N'Productivity', 15, NULL, NULL, 3),
    (N'weight', N'BEHAVIOUR', N'Behaviour & Competency', 10, NULL, NULL, 4),
    (N'weight', N'ATTENDANCE', N'Attendance & Discipline', 5, NULL, NULL, 5),
    (N'band', N'OUTSTANDING', N'Outstanding', NULL, 4.50, 5.00, 1),
    (N'band', N'EXCEEDS', N'Exceeds Expectations', NULL, 3.50, 4.49, 2),
    (N'band', N'MEETS', N'Meets Expectations', NULL, 2.50, 3.49, 3),
    (N'band', N'NEEDS', N'Needs Improvement', NULL, 1.50, 2.49, 4),
    (N'band', N'UNSATISFACTORY', N'Unsatisfactory', NULL, 1.00, 1.49, 5)
) v(kind, code, name, weight, min_score, max_score, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);

IF COL_LENGTH(N'hr.performance_rating_config', N'description') IS NULL
ALTER TABLE hr.performance_rating_config ADD
    description NVARCHAR(300) NULL,
    frequency NVARCHAR(40) NULL,
    is_active BIT NOT NULL CONSTRAINT DF_performance_rating_config_active DEFAULT 1;

EXEC(N'
INSERT INTO hr.performance_rating_config (kind, code, name, description, frequency, sort_order)
SELECT v.kind, v.code, v.name, v.description, v.frequency, v.sort_order
FROM (VALUES
    (N''type'', N''ANNUAL'', N''Annual'', N''Yearly performance appraisal'', N''Yearly'', 1),
    (N''type'', N''HALF'', N''Half-Yearly'', N''Performance review every six months'', N''Semi-Annual'', 2),
    (N''type'', N''QUARTER'', N''Quarterly'', N''Performance review every quarter'', N''Quarterly'', 3),
    (N''workflow'', N''GOAL'', N''Goal setting'', N''HR assigns goals for the cycle.'', NULL, 1),
    (N''workflow'', N''CONFIRM'', N''Goal confirmation'', N''The employee confirms the assigned goals.'', NULL, 2),
    (N''workflow'', N''SELF'', N''Self assessment'', N''The employee submits the self assessment.'', NULL, 3),
    (N''workflow'', N''MANAGER'', N''Manager review'', N''The reporting manager reviews the employee.'', NULL, 4),
    (N''workflow'', N''HOD'', N''HOD review'', N''The department head reviews the employee.'', NULL, 5),
    (N''workflow'', N''CALIBRATION'', N''HR calibration'', N''HR records a calibration reason when the rating changes.'', NULL, 6),
    (N''workflow'', N''APPROVAL'', N''Final approval'', N''Management approves, holds or rejects the appraisal.'', NULL, 7),
    (N''workflow'', N''LETTER'', N''Appraisal letter'', N''The letter is published after approval.'', NULL, 8),
    (N''workflow'', N''DEVELOPMENT'', N''Development plan'', N''The development plan is recorded.'', NULL, 9),
    (N''workflow'', N''CLOSED'', N''Cycle closure'', N''The employee appraisal is closed.'', NULL, 10)
) v(kind, code, name, description, frequency, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);
');

INSERT INTO core.permission (code, module, description)
SELECT v.code, N'HR', v.description
FROM (VALUES
    (N'hr.performance.view', N'View appraisal cycles and organization performance.'),
    (N'hr.performance.manage', N'Create cycles, assign goals, calibrate and publish letters.'),
    (N'hr.performance.self', N'Confirm own goals and submit a self assessment.'),
    (N'hr.performance.review', N'Review employees in the reporting line or headed department.'),
    (N'hr.performance.approve', N'Give final appraisal approval and increment recommendation.'),
    (N'hr.performance.configure', N'Configure appraisal weightage and rating bands.')
) v(code, description)
WHERE NOT EXISTS (SELECT 1 FROM core.permission p WHERE p.code = v.code);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission managed ON managed.id = holder.permission_id AND managed.code = N'core.employee.manage'
JOIN core.permission perm ON perm.code IN (
    N'hr.performance.view', N'hr.performance.manage', N'hr.performance.self',
    N'hr.performance.review', N'hr.performance.approve', N'hr.performance.configure'
)
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission seen ON seen.id = holder.permission_id AND seen.code = N'core.employee.view'
JOIN core.permission perm ON perm.code = N'hr.performance.self'
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission team ON team.id = holder.permission_id AND team.code = N'hr.attendance.view.team'
JOIN core.permission perm ON perm.code = N'hr.performance.review'
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);
"""


SEED_SQL = r"""
IF COL_LENGTH(N'hr.performance_cycle', N'description') IS NULL
ALTER TABLE hr.performance_cycle ADD description NVARCHAR(500) NULL;
IF COL_LENGTH(N'hr.performance_cycle', N'selection_mode') IS NULL
ALTER TABLE hr.performance_cycle ADD selection_mode NVARCHAR(20) NOT NULL CONSTRAINT DF_performance_cycle_selection DEFAULT N'All';
IF COL_LENGTH(N'hr.performance_cycle', N'employment_status') IS NULL
ALTER TABLE hr.performance_cycle ADD employment_status NVARCHAR(30) NULL;
IF COL_LENGTH(N'hr.performance_cycle', N'min_service_months') IS NULL
ALTER TABLE hr.performance_cycle ADD min_service_months INT NULL;
IF COL_LENGTH(N'hr.performance_cycle', N'exclude_probation') IS NULL
ALTER TABLE hr.performance_cycle ADD exclude_probation BIT NOT NULL CONSTRAINT DF_performance_cycle_probation DEFAULT 1;
IF COL_LENGTH(N'hr.performance_cycle', N'joining_before') IS NULL
ALTER TABLE hr.performance_cycle ADD joining_before DATE NULL;
IF COL_LENGTH(N'hr.performance_cycle', N'cycle_type') IS NOT NULL
ALTER TABLE hr.performance_cycle ALTER COLUMN cycle_type NVARCHAR(40) NOT NULL;

IF OBJECT_ID(N'hr.performance_cycle_scope', N'U') IS NULL
CREATE TABLE hr.performance_cycle_scope (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle_scope PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_scope_cycle REFERENCES hr.performance_cycle (id),
    department_id BIGINT NULL CONSTRAINT FK_performance_cycle_scope_department REFERENCES hr.department (id),
    designation_id BIGINT NULL CONSTRAINT FK_performance_cycle_scope_designation REFERENCES hr.designation (id),
    employee_id BIGINT NULL CONSTRAINT FK_performance_cycle_scope_employee REFERENCES core.employee (id)
);
IF COL_LENGTH(N'hr.performance_cycle_scope', N'designation_id') IS NULL
ALTER TABLE hr.performance_cycle_scope ADD designation_id BIGINT NULL;
IF COL_LENGTH(N'hr.performance_cycle_scope', N'employee_id') IS NULL
ALTER TABLE hr.performance_cycle_scope ADD employee_id BIGINT NULL;

IF COL_LENGTH(N'hr.performance_goal_assignment', N'description') IS NULL
ALTER TABLE hr.performance_goal_assignment ADD description NVARCHAR(500) NULL;
IF COL_LENGTH(N'hr.performance_goal_assignment', N'category_name') IS NULL
ALTER TABLE hr.performance_goal_assignment ADD category_name NVARCHAR(80) NULL;
IF COL_LENGTH(N'hr.performance_goal_assignment', N'period_start') IS NULL
ALTER TABLE hr.performance_goal_assignment ADD period_start DATE NULL;

IF OBJECT_ID(N'hr.performance_goal_kpi', N'U') IS NULL
CREATE TABLE hr.performance_goal_kpi (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_kpi PRIMARY KEY,
    assignment_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_kpi_assignment REFERENCES hr.performance_goal_assignment (id),
    name NVARCHAR(160) NOT NULL,
    description NVARCHAR(500) NULL,
    measure_type NVARCHAR(40) NULL,
    target_text NVARCHAR(80) NULL,
    unit NVARCHAR(40) NULL,
    weightage DECIMAL(5, 2) NOT NULL,
    frequency NVARCHAR(40) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_goal_kpi_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF OBJECT_ID(N'hr.performance_cycle_audit', N'U') IS NULL
CREATE TABLE hr.performance_cycle_audit (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_cycle_audit PRIMARY KEY,
    cycle_id BIGINT NOT NULL CONSTRAINT FK_performance_cycle_audit_cycle REFERENCES hr.performance_cycle (id),
    action NVARCHAR(40) NOT NULL,
    comments NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_performance_cycle_audit_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);

IF COL_LENGTH(N'hr.performance_development_plan', N'category') IS NULL
ALTER TABLE hr.performance_development_plan ADD
    category NVARCHAR(80) NULL,
    start_on DATE NULL,
    end_on DATE NULL,
    hours DECIMAL(6, 1) NULL,
    cost DECIMAL(12, 2) NULL,
    attendance NVARCHAR(20) NULL,
    feedback_score DECIMAL(4, 2) NULL;

IF COL_LENGTH(N'hr.performance_rating_config', N'category_id') IS NULL
ALTER TABLE hr.performance_rating_config ADD
    category_id BIGINT NULL,
    created_at DATETIME2(0) NULL,
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL;
"""

SEED_DATA = r"""
DELETE c
FROM hr.performance_rating_config c
WHERE c.kind = N'category' AND c.code = N'PRODUCTIVITY___EFFICIENCY'
  AND NOT EXISTS (SELECT 1 FROM hr.performance_rating_config child WHERE child.category_id = c.id);

IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_category')
ALTER TABLE hr.performance_rating_config ADD CONSTRAINT FK_performance_rating_config_category
    FOREIGN KEY (category_id) REFERENCES hr.performance_rating_config (id);

INSERT INTO hr.performance_rating_config (kind, code, name, description, frequency, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, v.frequency, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'type', N'PROBATION', N'Probation Review', N'Review completed during the probation period.', N'Probation', 4),
    (N'type', N'PROJECT', N'Project-Based', N'Review tied to a project delivery.', N'Project', 5)
) v(kind, code, name, description, frequency, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);

UPDATE hr.performance_rating_config
SET sort_order = CASE code
        WHEN N'UNSATISFACTORY' THEN 1
        WHEN N'NEEDS' THEN 2
        WHEN N'MEETS' THEN 3
        WHEN N'EXCEEDS' THEN 4
        WHEN N'OUTSTANDING' THEN 5
        ELSE sort_order
    END
WHERE kind = N'band'
  AND (
        (code = N'OUTSTANDING' AND sort_order = 1)
     OR (code = N'EXCEEDS' AND sort_order = 2)
     OR (code = N'MEETS' AND sort_order = 3)
     OR (code = N'NEEDS' AND sort_order = 4)
     OR (code = N'UNSATISFACTORY' AND sort_order = 5)
  );

UPDATE hr.performance_rating_config SET name = N'Goal Assignment', description = N'Goals are assigned for the cycle.', sort_order = 2
WHERE kind = N'workflow' AND code = N'GOAL' AND name = N'Goal setting';
UPDATE hr.performance_rating_config SET name = N'Employee Goal Confirmation', description = N'The employee confirms the assigned goals.', sort_order = 3
WHERE kind = N'workflow' AND code = N'CONFIRM' AND name = N'Goal confirmation';
UPDATE hr.performance_rating_config SET name = N'Self Assessment', description = N'The employee submits the self assessment.', sort_order = 4
WHERE kind = N'workflow' AND code = N'SELF' AND name = N'Self assessment';
UPDATE hr.performance_rating_config SET name = N'Manager Review', description = N'The reporting manager reviews the employee.', sort_order = 5
WHERE kind = N'workflow' AND code = N'MANAGER' AND name = N'Manager review';
UPDATE hr.performance_rating_config SET name = N'HOD Review', description = N'The department head reviews the employee.', sort_order = 6
WHERE kind = N'workflow' AND code = N'HOD' AND name = N'HOD review';
UPDATE hr.performance_rating_config SET name = N'HR Calibration', description = N'HR records a calibration reason when the rating changes.', sort_order = 7
WHERE kind = N'workflow' AND code = N'CALIBRATION' AND name = N'HR calibration';
UPDATE hr.performance_rating_config SET name = N'Management Approval', description = N'Management approves, holds or rejects the appraisal.', sort_order = 8
WHERE kind = N'workflow' AND code = N'APPROVAL' AND name = N'Final approval';
UPDATE hr.performance_rating_config SET name = N'Appraisal Publication', description = N'The appraisal letter is published after approval.', sort_order = 9
WHERE kind = N'workflow' AND code = N'LETTER' AND name = N'Appraisal letter';
UPDATE hr.performance_rating_config SET is_active = 0, sort_order = 10
WHERE kind = N'workflow' AND code = N'DEVELOPMENT' AND name = N'Development plan';
UPDATE hr.performance_rating_config SET is_active = 0, sort_order = 11
WHERE kind = N'workflow' AND code = N'CLOSED' AND name = N'Cycle closure';

INSERT INTO hr.performance_rating_config (kind, code, name, description, is_active, sort_order, created_at)
SELECT N'workflow', N'CYCLE', N'HR Cycle Creation', N'HR creates the appraisal cycle.', 1, 1, SYSUTCDATETIME()
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = N'workflow' AND c.code = N'CYCLE');

INSERT INTO hr.performance_rating_config (kind, code, name, description, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'category', N'BUSINESS', N'Business Goals', N'Goals tied to business delivery.', 1),
    (N'category', N'PRODUCTIVITY', N'Productivity & Efficiency', N'Output and efficient use of time.', 2),
    (N'category', N'QUALITY', N'Quality of Work', N'Accuracy and standard of work delivered.', 3),
    (N'category', N'CUSTOMER', N'Customer Satisfaction', N'Service experience for customers.', 4),
    (N'category', N'TEAMWORK', N'Teamwork & Collaboration', N'Working with the team.', 5),
    (N'category', N'LEADERSHIP', N'Leadership & Management', N'Leading people and work.', 6),
    (N'category', N'INNOVATION', N'Innovation & Improvement', N'Improvements to process and outcome.', 7),
    (N'category', N'LEARNING', N'Learning & Development', N'Skill growth and training.', 8),
    (N'category', N'COMPLIANCE', N'Compliance & Discipline', N'Policy, attendance and conduct.', 9)
) v(kind, code, name, description, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);

INSERT INTO hr.performance_rating_config (kind, code, name, description, category_id, is_active, sort_order, created_at)
SELECT N'kpi', v.code, v.name, v.description, category.id, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'TASK_COMPLETION', N'Task Completion Rate', N'Share of assigned tasks completed on time.', N'PRODUCTIVITY', 1),
    (N'PROJECT_COMPLETION', N'Project Completion', N'Projects delivered against the plan.', N'BUSINESS', 2),
    (N'ERROR_RATE', N'Error Rate', N'Defects or rework against work delivered.', N'QUALITY', 3),
    (N'CUSTOMER_SATISFACTION', N'Customer Satisfaction', N'Customer feedback on service delivered.', N'CUSTOMER', 4),
    (N'TEAM_PRODUCTIVITY', N'Team Productivity', N'Output of the team the employee works with.', N'TEAMWORK', 5),
    (N'PROCESS_IMPROVEMENTS', N'Process Improvements', N'Improvements adopted in the work process.', N'INNOVATION', 6),
    (N'TRAINING_COMPLETION', N'Training Completion', N'Training assigned during the period that was completed.', N'LEARNING', 7),
    (N'POLICY_COMPLIANCE', N'Policy Compliance', N'Adherence to company policy and discipline.', N'COMPLIANCE', 8)
) v(code, name, description, category_code, sort_order)
JOIN hr.performance_rating_config category ON category.kind = N'category' AND category.code = v.category_code
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = N'kpi' AND c.code = v.code);

INSERT INTO hr.performance_rating_config (kind, code, name, description, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'competency', N'COMMUNICATION', N'Communication', N'Clarity in spoken and written communication.', 1),
    (N'competency', N'TEAMWORK', N'Teamwork', N'Works with others to complete the work.', 2),
    (N'competency', N'PROBLEM_SOLVING', N'Problem Solving', N'Resolves issues that affect the work.', 3),
    (N'competency', N'OWNERSHIP', N'Ownership', N'Takes responsibility for the outcome.', 4),
    (N'competency', N'TIME', N'Time Management', N'Plans and meets committed dates.', 5),
    (N'competency', N'LEADERSHIP', N'Leadership', N'Guides people and work when required.', 6),
    (N'competency', N'DECISION', N'Decision Making', N'Makes timely decisions with the available facts.', 7),
    (N'competency', N'STRATEGY', N'Strategic Thinking', N'Connects daily work to the longer plan.', 8),
    (N'competency', N'ADAPTABILITY', N'Adaptability', N'Adjusts when the work or priority changes.', 9),
    (N'competency', N'BEHAVIOUR', N'Professional Behaviour', N'Conduct expected at work.', 10)
) v(kind, code, name, description, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);

INSERT INTO hr.performance_rating_config (kind, code, name, description, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'eligibility', N'ACTIVE', N'Active employees', N'Only employees with status Active are included.', 1),
    (N'eligibility', N'PROBATION', N'Default probation exclusion', N'Employees still in probation are excluded unless HR includes them.', 2),
    (N'eligibility', N'MIN_SERVICE', N'Configurable minimum service period', N'HR can set the minimum service period before an employee is eligible.', 3),
    (N'eligibility', N'RESIGNED', N'Resigned employees excluded', N'Employees who have resigned or exited are excluded.', 4),
    (N'eligibility', N'MANAGER', N'Employees without reporting managers flagged', N'An employee with no reporting manager is flagged for HR.', 5),
    (N'eligibility', N'DUPLICATE', N'Duplicate cycle assignments prevented', N'An employee is enrolled once in a cycle.', 6)
) v(kind, code, name, description, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);

INSERT INTO hr.performance_rating_config (kind, code, name, description, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'notification', N'CYCLE', N'Cycle publication', N'Notify when an appraisal cycle is published.', 1),
    (N'notification', N'GOAL', N'Goal assignment', N'Notify when goals are assigned.', 2),
    (N'notification', N'SELF', N'Self assessment', N'Notify when a self assessment is due or submitted.', 3),
    (N'notification', N'MANAGER', N'Manager review', N'Notify the reporting manager when a review is due.', 4),
    (N'notification', N'HOD', N'HOD review', N'Notify the department head when a review is due.', 5),
    (N'notification', N'CALIBRATION', N'HR calibration', N'Notify HR when calibration is due.', 6),
    (N'notification', N'APPROVAL', N'Final approval', N'Notify management when final approval is due.', 7),
    (N'notification', N'LETTER', N'Appraisal publication', N'Notify the employee when the appraisal letter is published.', 8)
) v(kind, code, name, description, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code);
"""


def upgrade() -> None:
    op.execute(SQL)
    op.execute(SEED_SQL)
    op.execute(SEED_DATA)


def downgrade() -> None:
    op.execute(
        """
        DELETE rp FROM core.role_permission rp
        JOIN core.permission p ON p.id = rp.permission_id
        WHERE p.code LIKE N'hr.performance.%';
        DELETE FROM core.permission WHERE code LIKE N'hr.performance.%';
        DROP TABLE IF EXISTS hr.performance_workflow_history;
        DROP TABLE IF EXISTS hr.performance_development_plan;
        DROP TABLE IF EXISTS hr.performance_appraisal_letter;
        DROP TABLE IF EXISTS hr.performance_increment_recommendation;
        DROP TABLE IF EXISTS hr.performance_approval;
        DROP TABLE IF EXISTS hr.performance_calibration;
        DROP TABLE IF EXISTS hr.performance_rating_config;
        DROP TABLE IF EXISTS hr.performance_hod_review;
        DROP TABLE IF EXISTS hr.performance_manager_review;
        DROP TABLE IF EXISTS hr.performance_self_review;
        DROP TABLE IF EXISTS hr.performance_goal_confirmation;
        DROP TABLE IF EXISTS hr.performance_goal_kpi;
        DROP TABLE IF EXISTS hr.performance_goal_history;
        DROP TABLE IF EXISTS hr.performance_goal_assignment;
        DROP TABLE IF EXISTS hr.performance_goal;
        DROP TABLE IF EXISTS hr.performance_cycle_audit;
        DROP TABLE IF EXISTS hr.performance_cycle_scope;
        DROP TABLE IF EXISTS hr.performance_cycle_employee;
        DROP TABLE IF EXISTS hr.performance_cycle_stage;
        DROP TABLE IF EXISTS hr.performance_cycle;
        """
    )
