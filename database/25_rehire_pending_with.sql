-- Rehire Pending With: store the designated HR approver and keep one approval row per stage.
-- Safe to run more than once. Does not activate employees.
-- Dynamic SQL is used after ALTER TABLE because SQL Server compiles a batch before new columns exist.

IF COL_LENGTH(N'hr.rehire_request', N'hr_approver_employee_id') IS NULL
    ALTER TABLE hr.rehire_request ADD hr_approver_employee_id BIGINT NULL;

IF NOT EXISTS (
    SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_hr_rehire_request_hr_approver_employee_id'
)
    EXEC(N'ALTER TABLE hr.rehire_request ADD CONSTRAINT FK_hr_rehire_request_hr_approver_employee_id
        FOREIGN KEY (hr_approver_employee_id) REFERENCES core.employee (id)');

IF OBJECT_ID(N'hr.rehire_approval', N'U') IS NULL
BEGIN
    CREATE TABLE hr.rehire_approval (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_hr_rehire_approval PRIMARY KEY,
        rehire_request_id BIGINT NOT NULL,
        stage NVARCHAR(30) NOT NULL,
        approver_employee_id BIGINT NULL,
        approver_role NVARCHAR(20) NOT NULL,
        status NVARCHAR(20) NOT NULL,
        decided_by_user_id BIGINT NULL,
        decided_at DATETIME2(0) NULL,
        remarks NVARCHAR(500) NULL,
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_rehire_approval_created_at DEFAULT (SYSUTCDATETIME()),
        created_by_user_id BIGINT NULL,
        updated_at DATETIME2(0) NULL,
        updated_by_user_id BIGINT NULL,
        is_active BIT NOT NULL CONSTRAINT DF_hr_rehire_approval_is_active DEFAULT (1),
        row_version ROWVERSION NOT NULL,
        CONSTRAINT CK_hr_rehire_approval_stage CHECK (stage IN (N'HodApproval', N'HrApproval')),
        CONSTRAINT CK_hr_rehire_approval_role CHECK (approver_role IN (N'HOD', N'HR')),
        CONSTRAINT CK_hr_rehire_approval_status CHECK (status IN (N'Waiting', N'Pending', N'Approved', N'Rejected', N'Cancelled')),
        CONSTRAINT FK_hr_rehire_approval_request_id FOREIGN KEY (rehire_request_id) REFERENCES hr.rehire_request (id),
        CONSTRAINT FK_hr_rehire_approval_approver_employee_id FOREIGN KEY (approver_employee_id) REFERENCES core.employee (id)
    );
END;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes WHERE name = N'UX_hr_rehire_approval_stage' AND object_id = OBJECT_ID(N'hr.rehire_approval')
)
    CREATE UNIQUE NONCLUSTERED INDEX UX_hr_rehire_approval_stage
        ON hr.rehire_approval (rehire_request_id, stage)
        WHERE is_active = 1;

EXEC(N'
UPDATE r
SET r.hr_approver_employee_id = COALESCE(initiator.employee_id, hr_dept.head_employee_id)
FROM hr.rehire_request r
LEFT JOIN core.app_user initiator ON initiator.id = r.initiated_by_user_id
LEFT JOIN hr.department hr_dept ON hr_dept.name = N''HR''
WHERE r.hr_approver_employee_id IS NULL;
');

EXEC(N'
INSERT INTO hr.rehire_approval (
    rehire_request_id, stage, approver_employee_id, approver_role, status,
    decided_by_user_id, decided_at, remarks, created_by_user_id
)
SELECT
    r.id,
    N''HodApproval'',
    r.hod_employee_id,
    N''HOD'',
    CASE
        WHEN r.status = N''Rejected'' AND r.hod_decided_at IS NOT NULL AND r.stage = N''Completed'' AND r.decided_at = r.hod_decided_at THEN N''Rejected''
        WHEN r.hod_decided_at IS NOT NULL THEN N''Approved''
        WHEN r.status = N''Pending'' AND r.stage = N''HodApproval'' THEN N''Pending''
        WHEN r.status = N''Rejected'' AND r.hod_decided_at IS NULL THEN N''Rejected''
        ELSE N''Approved''
    END,
    r.hod_decided_by_user_id,
    r.hod_decided_at,
    r.hod_remarks,
    r.created_by_user_id
FROM hr.rehire_request r
WHERE r.is_active = 1
  AND NOT EXISTS (
      SELECT 1 FROM hr.rehire_approval a
      WHERE a.rehire_request_id = r.id AND a.stage = N''HodApproval'' AND a.is_active = 1
  );
');

EXEC(N'
INSERT INTO hr.rehire_approval (
    rehire_request_id, stage, approver_employee_id, approver_role, status,
    decided_by_user_id, decided_at, remarks, created_by_user_id
)
SELECT
    r.id,
    N''HrApproval'',
    r.hr_approver_employee_id,
    N''HR'',
    CASE
        WHEN r.status = N''Approved'' THEN N''Approved''
        WHEN r.status = N''Rejected'' AND r.hod_decided_at IS NOT NULL AND (r.decided_at IS NULL OR r.decided_at <> r.hod_decided_at) THEN N''Rejected''
        WHEN r.status = N''Rejected'' THEN N''Cancelled''
        WHEN r.status = N''Pending'' AND r.stage = N''HrApproval'' THEN N''Pending''
        ELSE N''Waiting''
    END,
    CASE WHEN r.status IN (N''Approved'', N''Rejected'') AND r.stage = N''Completed'' AND r.hod_decided_at IS NOT NULL AND (r.decided_at IS NULL OR r.decided_at <> r.hod_decided_at) THEN r.decided_by_user_id ELSE NULL END,
    CASE WHEN r.status IN (N''Approved'', N''Rejected'') AND r.hod_decided_at IS NOT NULL AND (r.decided_at IS NULL OR r.decided_at <> r.hod_decided_at) THEN r.decided_at ELSE NULL END,
    CASE WHEN r.status IN (N''Approved'', N''Rejected'') AND r.hod_decided_at IS NOT NULL THEN r.decision_remarks ELSE NULL END,
    r.created_by_user_id
FROM hr.rehire_request r
WHERE r.is_active = 1
  AND NOT EXISTS (
      SELECT 1 FROM hr.rehire_approval a
      WHERE a.rehire_request_id = r.id AND a.stage = N''HrApproval'' AND a.is_active = 1
  );
');
