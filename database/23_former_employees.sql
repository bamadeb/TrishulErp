-- Former employees dashboard: exit-reason master, rehire eligibility, and rehire requests.
-- Reuses core.employee and hr.employment_history. Safe to run more than once.

IF OBJECT_ID(N'hr.exit_reason', N'U') IS NULL
BEGIN
    CREATE TABLE hr.exit_reason (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_hr_exit_reason PRIMARY KEY,
        code NVARCHAR(30) NOT NULL,
        name NVARCHAR(60) NOT NULL,
        default_rehire_eligible BIT NOT NULL,
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_exit_reason_created_at DEFAULT (SYSUTCDATETIME()),
        created_by_user_id BIGINT NULL,
        updated_at DATETIME2(0) NULL,
        updated_by_user_id BIGINT NULL,
        is_active BIT NOT NULL CONSTRAINT DF_hr_exit_reason_is_active DEFAULT (1),
        row_version ROWVERSION NOT NULL,
        CONSTRAINT UQ_hr_exit_reason_code UNIQUE (code),
        CONSTRAINT CK_hr_exit_reason_code CHECK (code IN (N'Resigned', N'Terminated', N'Retired'))
    );
END;

IF NOT EXISTS (SELECT 1 FROM hr.exit_reason WHERE code = N'Resigned')
    INSERT INTO hr.exit_reason (code, name, default_rehire_eligible) VALUES (N'Resigned', N'Resigned', 1);
IF NOT EXISTS (SELECT 1 FROM hr.exit_reason WHERE code = N'Terminated')
    INSERT INTO hr.exit_reason (code, name, default_rehire_eligible) VALUES (N'Terminated', N'Terminated', 0);
IF NOT EXISTS (SELECT 1 FROM hr.exit_reason WHERE code = N'Retired')
    INSERT INTO hr.exit_reason (code, name, default_rehire_eligible) VALUES (N'Retired', N'Retired', 0);

IF COL_LENGTH(N'hr.employment_history', N'exit_reason_id') IS NULL
    ALTER TABLE hr.employment_history ADD exit_reason_id BIGINT NULL;
IF COL_LENGTH(N'hr.employment_history', N'rehire_eligible') IS NULL
    ALTER TABLE hr.employment_history ADD rehire_eligible BIT NULL;

IF NOT EXISTS (
    SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_hr_employment_history_exit_reason_id'
)
    ALTER TABLE hr.employment_history ADD CONSTRAINT FK_hr_employment_history_exit_reason_id
        FOREIGN KEY (exit_reason_id) REFERENCES hr.exit_reason (id);

UPDATE h
SET h.exit_reason_id = r.id,
    h.rehire_eligible = COALESCE(h.rehire_eligible, r.default_rehire_eligible)
FROM hr.employment_history h
JOIN hr.exit_reason r ON r.code = h.event_type
WHERE h.event_type IN (N'Resigned', N'Terminated', N'Retired')
  AND h.is_active = 1
  AND (h.exit_reason_id IS NULL OR h.rehire_eligible IS NULL);

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes WHERE name = N'UX_hr_employment_history_exit' AND object_id = OBJECT_ID(N'hr.employment_history')
)
    CREATE UNIQUE NONCLUSTERED INDEX UX_hr_employment_history_exit
        ON hr.employment_history (employee_id, event_type, effective_date)
        WHERE is_active = 1 AND event_type IN (N'Resigned', N'Terminated', N'Retired');

IF OBJECT_ID(N'hr.rehire_request', N'U') IS NULL
BEGIN
    CREATE TABLE hr.rehire_request (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_hr_rehire_request PRIMARY KEY,
        employee_id BIGINT NOT NULL,
        exit_history_id BIGINT NOT NULL,
        proposed_joining_date DATE NOT NULL,
        department_id BIGINT NOT NULL,
        designation_id BIGINT NOT NULL,
        reporting_manager_id BIGINT NULL,
        annual_ctc DECIMAL(18,2) NOT NULL,
        monthly_gross DECIMAL(18,2) NOT NULL,
        status NVARCHAR(20) NOT NULL CONSTRAINT DF_hr_rehire_request_status DEFAULT (N'Pending'),
        initiated_by_user_id BIGINT NOT NULL,
        requested_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_rehire_request_requested_at DEFAULT (SYSUTCDATETIME()),
        decided_by_user_id BIGINT NULL,
        decided_at DATETIME2(0) NULL,
        decision_remarks NVARCHAR(500) NULL,
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_rehire_request_created_at DEFAULT (SYSUTCDATETIME()),
        created_by_user_id BIGINT NULL,
        updated_at DATETIME2(0) NULL,
        updated_by_user_id BIGINT NULL,
        is_active BIT NOT NULL CONSTRAINT DF_hr_rehire_request_is_active DEFAULT (1),
        row_version ROWVERSION NOT NULL,
        CONSTRAINT CK_hr_rehire_request_status CHECK (status IN (N'Pending', N'Approved', N'Rejected')),
        CONSTRAINT CK_hr_rehire_request_salary CHECK (annual_ctc > 0 AND monthly_gross > 0),
        CONSTRAINT FK_hr_rehire_request_employee_id FOREIGN KEY (employee_id) REFERENCES core.employee (id),
        CONSTRAINT FK_hr_rehire_request_exit_history_id FOREIGN KEY (exit_history_id) REFERENCES hr.employment_history (id),
        CONSTRAINT FK_hr_rehire_request_department_id FOREIGN KEY (department_id) REFERENCES hr.department (id),
        CONSTRAINT FK_hr_rehire_request_designation_id FOREIGN KEY (designation_id) REFERENCES hr.designation (id),
        CONSTRAINT FK_hr_rehire_request_reporting_manager_id FOREIGN KEY (reporting_manager_id) REFERENCES core.employee (id),
        CONSTRAINT FK_hr_rehire_request_initiated_by_user_id FOREIGN KEY (initiated_by_user_id) REFERENCES core.app_user (id)
    );
END;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes WHERE name = N'UX_hr_rehire_request_pending' AND object_id = OBJECT_ID(N'hr.rehire_request')
)
    CREATE UNIQUE NONCLUSTERED INDEX UX_hr_rehire_request_pending
        ON hr.rehire_request (employee_id)
        WHERE status = N'Pending' AND is_active = 1;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_rehire_request_status' AND object_id = OBJECT_ID(N'hr.rehire_request')
)
    CREATE NONCLUSTERED INDEX IX_hr_rehire_request_status ON hr.rehire_request (status, requested_at);
