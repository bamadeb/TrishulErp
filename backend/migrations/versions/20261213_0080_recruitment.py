"""Recruitment management tables and permission codes.

Applied by scripts/apply_recruitment.py. Do not run alembic upgrade head.
The live database has more than one head, and this revision is not stamped.

Permissions are granted only to roles that already hold core.employee.manage,
the same holder pattern as hr.management.view. They are not granted by role name.
Hiring managers and interviewers receive codes from Role Management.

Revision ID: 0080_recruitment
Revises: 0079_hr_management_view
Created: 2026-12-13
"""

from alembic import op

revision = "0080_recruitment"
down_revision = "0079_hr_management_view"
branch_labels = None
depends_on = None

SQL = r"""
IF OBJECT_ID(N'hr.recruitment_stage', N'U') IS NULL
CREATE TABLE hr.recruitment_stage (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_stage PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    sequence_no INT NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_stage_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_stage_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_stage_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_source', N'U') IS NULL
CREATE TABLE hr.recruitment_source (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_source PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_source_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_source_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_source_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_round', N'U') IS NULL
CREATE TABLE hr.recruitment_round (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_round PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    sequence_no INT NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_round_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_round_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_round_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_criterion', N'U') IS NULL
CREATE TABLE hr.recruitment_criterion (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_criterion PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_criterion_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_criterion_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_criterion_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_document_type', N'U') IS NULL
CREATE TABLE hr.recruitment_document_type (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_document_type PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_document_type_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_document_type_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_document_type_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_offer_template', N'U') IS NULL
CREATE TABLE hr.recruitment_offer_template (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_offer_template PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    body NVARCHAR(MAX) NOT NULL,
    validity_days INT NOT NULL CONSTRAINT DF_recruitment_offer_template_validity DEFAULT 7,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_offer_template_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_offer_template_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_offer_template_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_task_template', N'U') IS NULL
CREATE TABLE hr.recruitment_task_template (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_task_template PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NOT NULL,
    due_days INT NOT NULL CONSTRAINT DF_recruitment_task_template_due DEFAULT 7,
    priority NVARCHAR(20) NOT NULL CONSTRAINT DF_recruitment_task_template_priority DEFAULT N'Medium',
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_task_template_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_task_template_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_task_template_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.recruitment_notify_rule', N'U') IS NULL
CREATE TABLE hr.recruitment_notify_rule (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_notify_rule PRIMARY KEY,
    event_code NVARCHAR(60) NOT NULL,
    in_app BIT NOT NULL CONSTRAINT DF_recruitment_notify_in_app DEFAULT 1,
    email BIT NOT NULL CONSTRAINT DF_recruitment_notify_email DEFAULT 1,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_notify_active DEFAULT 1,
    CONSTRAINT UQ_recruitment_notify_event UNIQUE (event_code)
);
IF OBJECT_ID(N'hr.recruitment_approval_rule', N'U') IS NULL
CREATE TABLE hr.recruitment_approval_rule (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_approval_rule PRIMARY KEY,
    kind NVARCHAR(20) NOT NULL,
    level_no INT NOT NULL,
    department_id BIGINT NULL CONSTRAINT FK_recruitment_approval_department REFERENCES hr.department (id),
    approver_employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_approval_employee REFERENCES core.employee (id),
    salary_min DECIMAL(18, 2) NULL,
    salary_max DECIMAL(18, 2) NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_approval_rule_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_approval_rule_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_plan', N'U') IS NULL
CREATE TABLE hr.recruitment_plan (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_plan PRIMARY KEY,
    financial_year NVARCHAR(20) NOT NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_recruitment_plan_department REFERENCES hr.department (id),
    designation_id BIGINT NULL CONSTRAINT FK_recruitment_plan_designation REFERENCES hr.designation (id),
    branch_id BIGINT NULL CONSTRAINT FK_recruitment_plan_branch REFERENCES core.branch (id),
    planned_headcount INT NOT NULL,
    existing_headcount INT NOT NULL,
    required_headcount INT NOT NULL,
    salary_budget DECIMAL(18, 2) NULL,
    hiring_budget DECIMAL(18, 2) NULL,
    priority NVARCHAR(20) NOT NULL,
    timeline NVARCHAR(200) NULL,
    justification NVARCHAR(1000) NULL,
    remarks NVARCHAR(1000) NULL,
    status NVARCHAR(30) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_plan_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_plan_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_request', N'U') IS NULL
CREATE TABLE hr.recruitment_request (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_request PRIMARY KEY,
    request_no NVARCHAR(30) NOT NULL,
    request_date DATE NOT NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_recruitment_request_department REFERENCES hr.department (id),
    manager_employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_request_manager REFERENCES core.employee (id),
    branch_id BIGINT NOT NULL CONSTRAINT FK_recruitment_request_branch REFERENCES core.branch (id),
    designation_id BIGINT NULL CONSTRAINT FK_recruitment_request_designation REFERENCES hr.designation (id),
    positions INT NOT NULL,
    employment_type NVARCHAR(30) NOT NULL,
    request_type NVARCHAR(30) NOT NULL,
    replacement_employee_id BIGINT NULL CONSTRAINT FK_recruitment_request_replacement REFERENCES core.employee (id),
    experience NVARCHAR(120) NULL,
    skills NVARCHAR(500) NULL,
    qualification NVARCHAR(200) NULL,
    job_description NVARCHAR(MAX) NULL,
    salary_min DECIMAL(18, 2) NULL,
    salary_max DECIMAL(18, 2) NULL,
    budget_available BIT NOT NULL CONSTRAINT DF_recruitment_request_budget DEFAULT 0,
    joining_date DATE NULL,
    justification NVARCHAR(1000) NULL,
    priority NVARCHAR(20) NOT NULL,
    remarks NVARCHAR(1000) NULL,
    status NVARCHAR(30) NOT NULL,
    approval_level INT NOT NULL CONSTRAINT DF_recruitment_request_level DEFAULT 0,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_request_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_request_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_request_no UNIQUE (request_no)
);
IF OBJECT_ID(N'hr.recruitment_decision', N'U') IS NULL
CREATE TABLE hr.recruitment_decision (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_decision PRIMARY KEY,
    entity_type NVARCHAR(30) NOT NULL,
    entity_id BIGINT NOT NULL,
    level_no INT NOT NULL,
    approver_employee_id BIGINT NOT NULL,
    action NVARCHAR(20) NOT NULL,
    comments NVARCHAR(1000) NULL,
    decided_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_decision_at DEFAULT SYSUTCDATETIME(),
    decided_by_user_id BIGINT NULL
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_recruitment_decision_entity' AND object_id = OBJECT_ID(N'hr.recruitment_decision'))
    CREATE INDEX IX_recruitment_decision_entity ON hr.recruitment_decision (entity_type, entity_id);
IF OBJECT_ID(N'hr.recruitment_requisition', N'U') IS NULL
CREATE TABLE hr.recruitment_requisition (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_requisition PRIMARY KEY,
    requisition_no NVARCHAR(30) NOT NULL,
    request_id BIGINT NOT NULL CONSTRAINT FK_recruitment_requisition_request REFERENCES hr.recruitment_request (id),
    job_title NVARCHAR(120) NOT NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_recruitment_requisition_department REFERENCES hr.department (id),
    designation_id BIGINT NULL CONSTRAINT FK_recruitment_requisition_designation REFERENCES hr.designation (id),
    branch_id BIGINT NOT NULL CONSTRAINT FK_recruitment_requisition_branch REFERENCES core.branch (id),
    hiring_manager_employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_requisition_manager REFERENCES core.employee (id),
    recruiter_employee_id BIGINT NULL CONSTRAINT FK_recruitment_requisition_recruiter REFERENCES core.employee (id),
    vacancies INT NOT NULL,
    filled_count INT NOT NULL CONSTRAINT DF_recruitment_requisition_filled DEFAULT 0,
    employment_type NVARCHAR(30) NOT NULL,
    experience NVARCHAR(120) NULL,
    qualification NVARCHAR(200) NULL,
    skills NVARCHAR(500) NULL,
    job_description NVARCHAR(MAX) NULL,
    salary_min DECIMAL(18, 2) NULL,
    salary_max DECIMAL(18, 2) NULL,
    budget DECIMAL(18, 2) NULL,
    hiring_cost DECIMAL(18, 2) NULL,
    priority NVARCHAR(20) NOT NULL,
    joining_date DATE NULL,
    open_date DATE NOT NULL,
    target_close_date DATE NULL,
    hiring_reason NVARCHAR(500) NULL,
    status NVARCHAR(30) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_requisition_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_requisition_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_requisition_no UNIQUE (requisition_no)
);
IF OBJECT_ID(N'hr.recruitment_posting', N'U') IS NULL
CREATE TABLE hr.recruitment_posting (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_posting PRIMARY KEY,
    posting_no NVARCHAR(30) NOT NULL,
    requisition_id BIGINT NOT NULL CONSTRAINT FK_recruitment_posting_requisition REFERENCES hr.recruitment_requisition (id),
    source_id BIGINT NULL CONSTRAINT FK_recruitment_posting_source REFERENCES hr.recruitment_source (id),
    audience NVARCHAR(20) NOT NULL,
    title NVARCHAR(120) NOT NULL,
    description NVARCHAR(MAX) NULL,
    eligibility NVARCHAR(1000) NULL,
    start_date DATE NOT NULL,
    close_date DATE NULL,
    status NVARCHAR(30) NOT NULL,
    integration_note NVARCHAR(300) NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_posting_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_posting_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_posting_no UNIQUE (posting_no)
);
IF OBJECT_ID(N'hr.recruitment_candidate', N'U') IS NULL
CREATE TABLE hr.recruitment_candidate (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_candidate PRIMARY KEY,
    candidate_no NVARCHAR(30) NOT NULL,
    full_name NVARCHAR(120) NOT NULL,
    email NVARCHAR(120) NULL,
    mobile NVARCHAR(20) NULL,
    alternate_contact NVARCHAR(20) NULL,
    date_of_birth DATE NULL,
    current_location NVARCHAR(120) NULL,
    preferred_location NVARCHAR(120) NULL,
    qualification NVARCHAR(200) NULL,
    institution NVARCHAR(200) NULL,
    total_experience NVARCHAR(40) NULL,
    relevant_experience NVARCHAR(40) NULL,
    current_employer NVARCHAR(120) NULL,
    current_designation NVARCHAR(120) NULL,
    current_ctc DECIMAL(18, 2) NULL,
    expected_ctc DECIMAL(18, 2) NULL,
    notice_period NVARCHAR(40) NULL,
    availability_date DATE NULL,
    skills NVARCHAR(500) NULL,
    source_id BIGINT NULL CONSTRAINT FK_recruitment_candidate_source REFERENCES hr.recruitment_source (id),
    referral_employee_id BIGINT NULL CONSTRAINT FK_recruitment_candidate_referral REFERENCES core.employee (id),
    recruiter_employee_id BIGINT NULL CONSTRAINT FK_recruitment_candidate_recruiter REFERENCES core.employee (id),
    employee_id BIGINT NULL CONSTRAINT FK_recruitment_candidate_employee REFERENCES core.employee (id),
    status NVARCHAR(30) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_candidate_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_candidate_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_candidate_no UNIQUE (candidate_no)
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_recruitment_candidate_email' AND object_id = OBJECT_ID(N'hr.recruitment_candidate'))
    CREATE INDEX IX_recruitment_candidate_email ON hr.recruitment_candidate (email);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_recruitment_candidate_mobile' AND object_id = OBJECT_ID(N'hr.recruitment_candidate'))
    CREATE INDEX IX_recruitment_candidate_mobile ON hr.recruitment_candidate (mobile);
IF OBJECT_ID(N'hr.recruitment_application', N'U') IS NULL
CREATE TABLE hr.recruitment_application (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_application PRIMARY KEY,
    candidate_id BIGINT NOT NULL CONSTRAINT FK_recruitment_application_candidate REFERENCES hr.recruitment_candidate (id),
    requisition_id BIGINT NOT NULL CONSTRAINT FK_recruitment_application_requisition REFERENCES hr.recruitment_requisition (id),
    posting_id BIGINT NULL CONSTRAINT FK_recruitment_application_posting REFERENCES hr.recruitment_posting (id),
    source_id BIGINT NULL CONSTRAINT FK_recruitment_application_source REFERENCES hr.recruitment_source (id),
    applied_on DATE NOT NULL,
    status NVARCHAR(40) NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_application_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_application_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_recruitment_application_open' AND object_id = OBJECT_ID(N'hr.recruitment_application'))
    CREATE UNIQUE INDEX UX_recruitment_application_open ON hr.recruitment_application (candidate_id, requisition_id) WHERE status <> N'Withdrawn';
IF OBJECT_ID(N'hr.recruitment_document', N'U') IS NULL
CREATE TABLE hr.recruitment_document (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_document PRIMARY KEY,
    candidate_id BIGINT NOT NULL CONSTRAINT FK_recruitment_document_candidate REFERENCES hr.recruitment_candidate (id),
    document_type_id BIGINT NULL CONSTRAINT FK_recruitment_document_type REFERENCES hr.recruitment_document_type (id),
    file_name NVARCHAR(200) NOT NULL,
    content_type NVARCHAR(80) NOT NULL,
    storage_key NVARCHAR(300) NOT NULL,
    verification_status NVARCHAR(20) NOT NULL,
    remarks NVARCHAR(500) NULL,
    verified_by_user_id BIGINT NULL,
    verified_at DATETIME2(0) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_document_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_screening', N'U') IS NULL
CREATE TABLE hr.recruitment_screening (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_screening PRIMARY KEY,
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_screening_application REFERENCES hr.recruitment_application (id),
    owner_employee_id BIGINT NULL CONSTRAINT FK_recruitment_screening_owner REFERENCES core.employee (id),
    notes NVARCHAR(1000) NULL,
    qualification_match BIT NOT NULL CONSTRAINT DF_recruitment_screening_qual DEFAULT 0,
    experience_match BIT NOT NULL CONSTRAINT DF_recruitment_screening_exp DEFAULT 0,
    technical_match BIT NOT NULL CONSTRAINT DF_recruitment_screening_tech DEFAULT 0,
    industry_match BIT NOT NULL CONSTRAINT DF_recruitment_screening_ind DEFAULT 0,
    salary_fit BIT NOT NULL CONSTRAINT DF_recruitment_screening_salary DEFAULT 0,
    notice_fit BIT NOT NULL CONSTRAINT DF_recruitment_screening_notice DEFAULT 0,
    location_fit BIT NOT NULL CONSTRAINT DF_recruitment_screening_loc DEFAULT 0,
    other_notes NVARCHAR(500) NULL,
    decision NVARCHAR(30) NOT NULL,
    rejection_reason NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_screening_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_interview', N'U') IS NULL
CREATE TABLE hr.recruitment_interview (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_interview PRIMARY KEY,
    interview_no NVARCHAR(30) NOT NULL,
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_interview_application REFERENCES hr.recruitment_application (id),
    round_id BIGINT NULL CONSTRAINT FK_recruitment_interview_round REFERENCES hr.recruitment_round (id),
    interview_date DATE NOT NULL,
    start_time NVARCHAR(8) NOT NULL,
    end_time NVARCHAR(8) NOT NULL,
    mode NVARCHAR(20) NOT NULL,
    place_or_link NVARCHAR(300) NULL,
    coordinator_employee_id BIGINT NULL CONSTRAINT FK_recruitment_interview_coordinator REFERENCES core.employee (id),
    instructions NVARCHAR(1000) NULL,
    status NVARCHAR(30) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_interview_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_interview_no UNIQUE (interview_no)
);
IF OBJECT_ID(N'hr.recruitment_panel', N'U') IS NULL
CREATE TABLE hr.recruitment_panel (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_panel PRIMARY KEY,
    interview_id BIGINT NOT NULL CONSTRAINT FK_recruitment_panel_interview REFERENCES hr.recruitment_interview (id),
    employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_panel_employee REFERENCES core.employee (id),
    CONSTRAINT UQ_recruitment_panel UNIQUE (interview_id, employee_id)
);
IF OBJECT_ID(N'hr.recruitment_feedback', N'U') IS NULL
CREATE TABLE hr.recruitment_feedback (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_feedback PRIMARY KEY,
    interview_id BIGINT NOT NULL CONSTRAINT FK_recruitment_feedback_interview REFERENCES hr.recruitment_interview (id),
    interviewer_employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_feedback_employee REFERENCES core.employee (id),
    scores NVARCHAR(1000) NULL,
    recommendation NVARCHAR(20) NOT NULL,
    strengths NVARCHAR(1000) NULL,
    improvements NVARCHAR(1000) NULL,
    comments NVARCHAR(1000) NULL,
    submitted BIT NOT NULL CONSTRAINT DF_recruitment_feedback_submitted DEFAULT 0,
    submitted_at DATETIME2(0) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_feedback_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_feedback UNIQUE (interview_id, interviewer_employee_id)
);
IF OBJECT_ID(N'hr.recruitment_selection', N'U') IS NULL
CREATE TABLE hr.recruitment_selection (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_selection PRIMARY KEY,
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_selection_application REFERENCES hr.recruitment_application (id),
    decision NVARCHAR(20) NOT NULL,
    designation_id BIGINT NULL CONSTRAINT FK_recruitment_selection_designation REFERENCES hr.designation (id),
    proposed_salary DECIMAL(18, 2) NULL,
    proposed_joining DATE NULL,
    remarks NVARCHAR(1000) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_selection_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_offer', N'U') IS NULL
CREATE TABLE hr.recruitment_offer (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_offer PRIMARY KEY,
    offer_no NVARCHAR(30) NOT NULL,
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_offer_application REFERENCES hr.recruitment_application (id),
    selection_id BIGINT NULL CONSTRAINT FK_recruitment_offer_selection REFERENCES hr.recruitment_selection (id),
    template_id BIGINT NULL CONSTRAINT FK_recruitment_offer_template REFERENCES hr.recruitment_offer_template (id),
    job_title NVARCHAR(120) NOT NULL,
    department_id BIGINT NOT NULL CONSTRAINT FK_recruitment_offer_department REFERENCES hr.department (id),
    designation_id BIGINT NULL CONSTRAINT FK_recruitment_offer_designation REFERENCES hr.designation (id),
    branch_id BIGINT NOT NULL CONSTRAINT FK_recruitment_offer_branch REFERENCES core.branch (id),
    employment_type NVARCHAR(30) NOT NULL,
    annual_ctc DECIMAL(18, 2) NULL,
    basic_salary DECIMAL(18, 2) NULL,
    allowances DECIMAL(18, 2) NULL,
    variable_pay DECIMAL(18, 2) NULL,
    benefits NVARCHAR(500) NULL,
    joining_bonus DECIMAL(18, 2) NULL,
    probation_days INT NULL,
    notice_days INT NULL,
    reporting_manager_employee_id BIGINT NULL CONSTRAINT FK_recruitment_offer_manager REFERENCES core.employee (id),
    joining_date DATE NULL,
    valid_until DATE NULL,
    terms NVARCHAR(MAX) NULL,
    status NVARCHAR(30) NOT NULL,
    version_no INT NOT NULL CONSTRAINT DF_recruitment_offer_version DEFAULT 1,
    approval_level INT NOT NULL CONSTRAINT DF_recruitment_offer_level DEFAULT 0,
    is_active BIT NOT NULL CONSTRAINT DF_recruitment_offer_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_offer_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_offer_no UNIQUE (offer_no)
);
IF OBJECT_ID(N'hr.recruitment_offer_version', N'U') IS NULL
CREATE TABLE hr.recruitment_offer_version (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_offer_version PRIMARY KEY,
    offer_id BIGINT NOT NULL CONSTRAINT FK_recruitment_offer_version_offer REFERENCES hr.recruitment_offer (id),
    version_no INT NOT NULL,
    annual_ctc DECIMAL(18, 2) NULL,
    basic_salary DECIMAL(18, 2) NULL,
    allowances DECIMAL(18, 2) NULL,
    variable_pay DECIMAL(18, 2) NULL,
    joining_bonus DECIMAL(18, 2) NULL,
    joining_date DATE NULL,
    valid_until DATE NULL,
    terms NVARCHAR(MAX) NULL,
    status NVARCHAR(30) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_offer_version_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_prejoining', N'U') IS NULL
CREATE TABLE hr.recruitment_prejoining (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_prejoining PRIMARY KEY,
    offer_id BIGINT NOT NULL CONSTRAINT FK_recruitment_prejoining_offer REFERENCES hr.recruitment_offer (id),
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_prejoining_application REFERENCES hr.recruitment_application (id),
    expected_joining DATE NULL,
    confirmed_on DATE NULL,
    status NVARCHAR(30) NOT NULL,
    remarks NVARCHAR(1000) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_prejoining_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_onboarding', N'U') IS NULL
CREATE TABLE hr.recruitment_onboarding (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_onboarding PRIMARY KEY,
    onboarding_no NVARCHAR(30) NOT NULL,
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_onboarding_application REFERENCES hr.recruitment_application (id),
    offer_id BIGINT NOT NULL CONSTRAINT FK_recruitment_onboarding_offer REFERENCES hr.recruitment_offer (id),
    employee_id BIGINT NULL CONSTRAINT FK_recruitment_onboarding_employee REFERENCES core.employee (id),
    joining_date DATE NULL,
    status NVARCHAR(30) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_onboarding_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_onboarding_no UNIQUE (onboarding_no)
);
IF OBJECT_ID(N'hr.recruitment_task', N'U') IS NULL
CREATE TABLE hr.recruitment_task (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_task PRIMARY KEY,
    onboarding_id BIGINT NOT NULL CONSTRAINT FK_recruitment_task_onboarding REFERENCES hr.recruitment_onboarding (id),
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NULL,
    assigned_employee_id BIGINT NULL CONSTRAINT FK_recruitment_task_employee REFERENCES core.employee (id),
    due_on DATE NULL,
    priority NVARCHAR(20) NOT NULL,
    status NVARCHAR(30) NOT NULL,
    completed_on DATE NULL,
    remarks NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_task_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.recruitment_activity', N'U') IS NULL
CREATE TABLE hr.recruitment_activity (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_activity PRIMARY KEY,
    entity_type NVARCHAR(40) NOT NULL,
    entity_id BIGINT NOT NULL,
    message NVARCHAR(500) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_activity_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_recruitment_activity_created' AND object_id = OBJECT_ID(N'hr.recruitment_activity'))
    CREATE INDEX IX_recruitment_activity_created ON hr.recruitment_activity (created_at DESC);
IF OBJECT_ID(N'hr.recruitment_conversion', N'U') IS NULL
CREATE TABLE hr.recruitment_conversion (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_conversion PRIMARY KEY,
    candidate_id BIGINT NOT NULL CONSTRAINT FK_recruitment_conversion_candidate REFERENCES hr.recruitment_candidate (id),
    application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_conversion_application REFERENCES hr.recruitment_application (id),
    requisition_id BIGINT NOT NULL CONSTRAINT FK_recruitment_conversion_requisition REFERENCES hr.recruitment_requisition (id),
    offer_id BIGINT NOT NULL CONSTRAINT FK_recruitment_conversion_offer REFERENCES hr.recruitment_offer (id),
    employee_id BIGINT NOT NULL CONSTRAINT FK_recruitment_conversion_employee REFERENCES core.employee (id),
    reporting_manager_employee_id BIGINT NULL,
    team_id BIGINT NULL CONSTRAINT FK_recruitment_conversion_team REFERENCES core.team (id),
    hr_employee_id BIGINT NULL,
    joining_date DATE NOT NULL,
    account_note NVARCHAR(300) NOT NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_conversion_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    CONSTRAINT UQ_recruitment_conversion_candidate UNIQUE (candidate_id),
    CONSTRAINT UQ_recruitment_conversion_employee UNIQUE (employee_id)
);
"""

SEEDS = r"""
INSERT INTO hr.recruitment_stage (code, name, sequence_no)
SELECT v.code, v.name, v.sequence_no
FROM (VALUES
    (N'APPLIED', N'Applied', 10),
    (N'SCREENING', N'Under Screening', 20),
    (N'SHORTLISTED', N'Shortlisted', 30),
    (N'REJECTED', N'Rejected', 40),
    (N'HOLD', N'On Hold', 50),
    (N'WITHDRAWN', N'Withdrawn', 60),
    (N'INTERVIEW', N'Moved to Interview', 70),
    (N'SELECTED', N'Selected', 80),
    (N'OFFER', N'Offer', 90),
    (N'PREJOIN', N'Pre-Joining', 100),
    (N'ONBOARD', N'Onboarding', 110),
    (N'JOINED', N'Joined', 120)
) v(code, name, sequence_no)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_stage s WHERE s.code = v.code);

INSERT INTO hr.recruitment_source (code, name)
SELECT v.code, v.name FROM (VALUES
    (N'WEBSITE', N'Company Website'),
    (N'REFERRAL', N'Employee Referral'),
    (N'LINKEDIN', N'LinkedIn'),
    (N'PORTAL', N'Job Portals'),
    (N'AGENCY', N'Recruitment Agency'),
    (N'WALKIN', N'Walk-in'),
    (N'CAMPUS', N'Campus Recruitment'),
    (N'SOCIAL', N'Social Media'),
    (N'OTHER', N'Other')
) v(code, name)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_source s WHERE s.code = v.code);

INSERT INTO hr.recruitment_round (code, name, sequence_no)
SELECT v.code, v.name, v.sequence_no FROM (VALUES
    (N'TECH', N'Technical Interview', 1),
    (N'HR', N'HR Interview', 2),
    (N'FUNC', N'Functional Interview', 3),
    (N'MGR', N'Managerial Interview', 4),
    (N'FINAL', N'Final Interview', 5)
) v(code, name, sequence_no)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_round s WHERE s.code = v.code);

INSERT INTO hr.recruitment_criterion (code, name)
SELECT v.code, v.name FROM (VALUES
    (N'TECH', N'Technical Knowledge'),
    (N'COMM', N'Communication'),
    (N'PROBLEM', N'Problem Solving'),
    (N'DOMAIN', N'Domain Knowledge'),
    (N'EXP', N'Experience'),
    (N'BEHAVE', N'Behavioural Skills'),
    (N'LEAD', N'Leadership Skills')
) v(code, name)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_criterion s WHERE s.code = v.code);

INSERT INTO hr.recruitment_document_type (code, name)
SELECT v.code, v.name FROM (VALUES
    (N'ID', N'Identity Proof'),
    (N'ADDRESS', N'Address Proof'),
    (N'EDU', N'Educational Certificates'),
    (N'EXP', N'Experience Certificates'),
    (N'PREV', N'Previous Employment Documents'),
    (N'PHOTO', N'Photograph'),
    (N'BANK', N'Bank Details'),
    (N'TAX', N'Tax/Statutory Documents'),
    (N'RESUME', N'Resume'),
    (N'OTHER', N'Other')
) v(code, name)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_document_type s WHERE s.code = v.code);

INSERT INTO hr.recruitment_task_template (code, name, description, due_days, priority)
SELECT v.code, v.name, v.description, v.due_days, v.priority FROM (VALUES
    (N'PERSONAL', N'Personal information verification', N'Confirm the personal details captured from the candidate.', 3, N'High'),
    (N'DOCS', N'Employee documentation', N'Collect the documents on the active checklist.', 5, N'High'),
    (N'EDU', N'Educational verification', N'Review education certificates. Upload does not complete this task.', 7, N'Medium'),
    (N'EMP', N'Employment verification', N'Review previous employment documents.', 7, N'Medium'),
    (N'BANK', N'Bank details', N'Collect bank details for payroll.', 5, N'High'),
    (N'STAT', N'Statutory information', N'Collect statutory details where they apply.', 5, N'Medium'),
    (N'POLICY', N'Policy acknowledgement', N'Record acknowledgement of company policies.', 3, N'Medium'),
    (N'COC', N'Code of Conduct acknowledgement', N'Record acknowledgement of the code of conduct.', 3, N'Medium'),
    (N'ASSET', N'IT asset allocation', N'Allocate the assets the joiner needs.', 2, N'High'),
    (N'ACCESS', N'System access request', N'Request system access. A sign-in account is still created in Administration.', 2, N'High'),
    (N'DEPT', N'Department induction', N'Complete the department induction.', 7, N'Medium'),
    (N'HRIND', N'HR induction', N'Complete the HR induction.', 7, N'Medium'),
    (N'MGRIND', N'Manager induction', N'Complete the manager induction.', 7, N'Medium'),
    (N'TRAIN', N'Training assignment', N'Assign the joining training.', 10, N'Low')
) v(code, name, description, due_days, priority)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_task_template s WHERE s.code = v.code);

INSERT INTO hr.recruitment_offer_template (code, name, body, validity_days)
SELECT N'STANDARD', N'Standard offer',
    N'This offer is for {{jobTitle}} in {{department}} at {{branch}}. Annual CTC {{annualCtc}}. Joining date {{joiningDate}}. Valid until {{validUntil}}. {{terms}}',
    7
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_offer_template WHERE code = N'STANDARD');

INSERT INTO hr.recruitment_notify_rule (event_code, in_app, email)
SELECT v.event_code, 1, 1 FROM (VALUES
    (N'request_submitted'), (N'approval_pending'), (N'request_decided'),
    (N'requisition_opened'), (N'application_received'), (N'candidate_shortlisted'),
    (N'interview_scheduled'), (N'interview_rescheduled'), (N'feedback_pending'),
    (N'candidate_selected'), (N'offer_pending'), (N'offer_released'),
    (N'offer_decided'), (N'joining_confirmed'), (N'documents_pending'),
    (N'task_assigned'), (N'task_overdue')
) v(event_code)
WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_notify_rule r WHERE r.event_code = v.event_code);

INSERT INTO core.permission (code, module, description)
SELECT v.code, N'HR', v.description
FROM (VALUES
    (N'hr.recruitment.view', N'View recruitment records in the signed-in scope.'),
    (N'hr.recruitment.create', N'Create recruitment records.'),
    (N'hr.recruitment.edit', N'Edit recruitment records.'),
    (N'hr.recruitment.cancel', N'Cancel or withdraw recruitment records.'),
    (N'hr.recruitment.submit', N'Submit recruitment records for approval.'),
    (N'hr.recruitment.approve', N'Approve a recruitment step assigned to you.'),
    (N'hr.recruitment.reject', N'Reject or send back a recruitment step assigned to you.'),
    (N'hr.recruitment.assign', N'Assign recruiters, owners and interviewers, and see all records.'),
    (N'hr.recruitment.export', N'Export recruitment reports.'),
    (N'hr.recruitment.configure', N'Configure recruitment stages, approvals and templates.'),
    (N'hr.recruitment.salary', N'View and edit candidate and offer salary figures.')
) v(code, description)
WHERE NOT EXISTS (SELECT 1 FROM core.permission p WHERE p.code = v.code);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission managed ON managed.id = holder.permission_id AND managed.code = N'core.employee.manage'
JOIN core.permission perm ON perm.code LIKE N'hr.recruitment.%'
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp
    WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);
"""


def upgrade() -> None:
    op.execute(SQL)
    op.execute(SEEDS)
    op.execute(
        """
        IF COL_LENGTH(N'hr.recruitment_plan', N'remarks') IS NULL
            ALTER TABLE hr.recruitment_plan ADD remarks NVARCHAR(1000) NULL;
        IF COL_LENGTH(N'hr.recruitment_plan', N'expected_hiring_date') IS NULL
            ALTER TABLE hr.recruitment_plan ADD expected_hiring_date DATE NULL;
        IF COL_LENGTH(N'hr.recruitment_plan', N'approval_level') IS NULL
            ALTER TABLE hr.recruitment_plan ADD approval_level INT NOT NULL CONSTRAINT DF_recruitment_plan_level DEFAULT 0;
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_recruitment_onboarding_offer' AND object_id = OBJECT_ID(N'hr.recruitment_onboarding'))
            CREATE UNIQUE INDEX UX_recruitment_onboarding_offer ON hr.recruitment_onboarding (offer_id);
        IF COL_LENGTH(N'hr.recruitment_candidate', N'gender') IS NULL
            ALTER TABLE hr.recruitment_candidate ADD gender NVARCHAR(20) NULL;
        IF COL_LENGTH(N'hr.recruitment_candidate', N'marital_status') IS NULL
            ALTER TABLE hr.recruitment_candidate ADD marital_status NVARCHAR(20) NULL;
        IF COL_LENGTH(N'hr.recruitment_candidate', N'remarks') IS NULL
            ALTER TABLE hr.recruitment_candidate ADD remarks NVARCHAR(500) NULL;
        IF OBJECT_ID(N'hr.recruitment_institution', N'U') IS NULL
        CREATE TABLE hr.recruitment_institution (
            id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_institution PRIMARY KEY,
            code NVARCHAR(40) NOT NULL,
            name NVARCHAR(120) NOT NULL,
            is_active BIT NOT NULL CONSTRAINT DF_recruitment_institution_active DEFAULT 1,
            created_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_institution_created DEFAULT SYSUTCDATETIME(),
            created_by_user_id BIGINT NULL,
            updated_at DATETIME2(0) NULL,
            updated_by_user_id BIGINT NULL,
            CONSTRAINT UQ_recruitment_institution_code UNIQUE (code)
        );
        INSERT INTO hr.recruitment_institution (code, name)
        SELECT v.code, v.name FROM (VALUES
            (N'UTKAL', N'Utkal University'),
            (N'RAVENSHAW', N'Ravenshaw University'),
            (N'KIIT', N'KIIT University'),
            (N'SOA', N'Siksha O Anusandhan'),
            (N'BPUT', N'Biju Patnaik University of Technology'),
            (N'NITR', N'NIT Rourkela'),
            (N'IITBBS', N'IIT Bhubaneswar'),
            (N'IGNOU', N'IGNOU'),
            (N'BU', N'Berhampur University'),
            (N'SU', N'Sambalpur University'),
            (N'VSSUT', N'Veer Surendra Sai University of Technology'),
            (N'XUB', N'Xavier University Bhubaneswar')
        ) v(code, name)
        WHERE NOT EXISTS (SELECT 1 FROM hr.recruitment_institution i WHERE i.code = v.code);
        IF OBJECT_ID(N'hr.recruitment_hold', N'U') IS NULL
        CREATE TABLE hr.recruitment_hold (
            id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_recruitment_hold PRIMARY KEY,
            candidate_id BIGINT NOT NULL CONSTRAINT FK_recruitment_hold_candidate REFERENCES hr.recruitment_candidate (id),
            application_id BIGINT NOT NULL CONSTRAINT FK_recruitment_hold_application REFERENCES hr.recruitment_application (id),
            previous_status NVARCHAR(40) NOT NULL,
            hold_reason NVARCHAR(120) NOT NULL,
            hold_remarks NVARCHAR(500) NOT NULL,
            held_at DATETIME2(0) NOT NULL CONSTRAINT DF_recruitment_hold_held DEFAULT SYSUTCDATETIME(),
            held_by_user_id BIGINT NULL,
            resume_remarks NVARCHAR(500) NULL,
            resumed_at DATETIME2(0) NULL,
            resumed_by_user_id BIGINT NULL
        );
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_recruitment_hold_open' AND object_id = OBJECT_ID(N'hr.recruitment_hold'))
            CREATE UNIQUE INDEX UX_recruitment_hold_open ON hr.recruitment_hold (application_id) WHERE resumed_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS hr.recruitment_hold;
        DELETE rp FROM core.role_permission rp
        JOIN core.permission p ON p.id = rp.permission_id
        WHERE p.code LIKE N'hr.recruitment.%';
        DELETE FROM core.permission WHERE code LIKE N'hr.recruitment.%';
        DROP TABLE IF EXISTS hr.recruitment_conversion;
        DROP TABLE IF EXISTS hr.recruitment_activity;
        DROP TABLE IF EXISTS hr.recruitment_task;
        DROP TABLE IF EXISTS hr.recruitment_onboarding;
        DROP TABLE IF EXISTS hr.recruitment_prejoining;
        DROP TABLE IF EXISTS hr.recruitment_offer_version;
        DROP TABLE IF EXISTS hr.recruitment_offer;
        DROP TABLE IF EXISTS hr.recruitment_selection;
        DROP TABLE IF EXISTS hr.recruitment_feedback;
        DROP TABLE IF EXISTS hr.recruitment_panel;
        DROP TABLE IF EXISTS hr.recruitment_interview;
        DROP TABLE IF EXISTS hr.recruitment_screening;
        DROP TABLE IF EXISTS hr.recruitment_document;
        DROP TABLE IF EXISTS hr.recruitment_application;
        DROP TABLE IF EXISTS hr.recruitment_candidate;
        DROP TABLE IF EXISTS hr.recruitment_posting;
        DROP TABLE IF EXISTS hr.recruitment_requisition;
        DROP TABLE IF EXISTS hr.recruitment_decision;
        DROP TABLE IF EXISTS hr.recruitment_request;
        DROP TABLE IF EXISTS hr.recruitment_plan;
        DROP TABLE IF EXISTS hr.recruitment_approval_rule;
        DROP TABLE IF EXISTS hr.recruitment_notify_rule;
        DROP TABLE IF EXISTS hr.recruitment_task_template;
        DROP TABLE IF EXISTS hr.recruitment_offer_template;
        DROP TABLE IF EXISTS hr.recruitment_document_type;
        DROP TABLE IF EXISTS hr.recruitment_criterion;
        DROP TABLE IF EXISTS hr.recruitment_round;
        DROP TABLE IF EXISTS hr.recruitment_institution;
        DROP TABLE IF EXISTS hr.recruitment_source;
        DROP TABLE IF EXISTS hr.recruitment_stage;
        """
    )
