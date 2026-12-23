-- Rehire workflow: HR initiation, department HOD approval, HR final approval, then activation.
-- Safe to run more than once. Does not activate employees.
-- Dynamic SQL is used after ALTER TABLE because SQL Server compiles a batch before new columns exist.

IF COL_LENGTH(N'hr.rehire_request', N'stage') IS NULL
    ALTER TABLE hr.rehire_request ADD stage NVARCHAR(30) NOT NULL
        CONSTRAINT DF_hr_rehire_request_stage DEFAULT (N'HodApproval');

IF COL_LENGTH(N'hr.rehire_request', N'hod_employee_id') IS NULL
    ALTER TABLE hr.rehire_request ADD hod_employee_id BIGINT NULL;

IF COL_LENGTH(N'hr.rehire_request', N'hod_decided_by_user_id') IS NULL
    ALTER TABLE hr.rehire_request ADD hod_decided_by_user_id BIGINT NULL;

IF COL_LENGTH(N'hr.rehire_request', N'hod_decided_at') IS NULL
    ALTER TABLE hr.rehire_request ADD hod_decided_at DATETIME2(0) NULL;

IF COL_LENGTH(N'hr.rehire_request', N'hod_remarks') IS NULL
    ALTER TABLE hr.rehire_request ADD hod_remarks NVARCHAR(500) NULL;

IF NOT EXISTS (
    SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_hr_rehire_request_hod_employee_id'
)
    EXEC(N'ALTER TABLE hr.rehire_request ADD CONSTRAINT FK_hr_rehire_request_hod_employee_id
        FOREIGN KEY (hod_employee_id) REFERENCES core.employee (id)');

IF NOT EXISTS (
    SELECT 1 FROM sys.check_constraints WHERE name = N'CK_hr_rehire_request_stage'
)
    EXEC(N'ALTER TABLE hr.rehire_request ADD CONSTRAINT CK_hr_rehire_request_stage
        CHECK (stage IN (N''HodApproval'', N''HrApproval'', N''Completed''))');

EXEC(N'
UPDATE r
SET r.hod_employee_id = d.head_employee_id
FROM hr.rehire_request r
JOIN hr.department d ON d.id = r.department_id
WHERE r.hod_employee_id IS NULL
  AND d.head_employee_id IS NOT NULL;
');

EXEC(N'
UPDATE hr.rehire_request
SET stage = N''Completed''
WHERE status IN (N''Approved'', N''Rejected'')
  AND stage <> N''Completed'';
');

EXEC(N'
UPDATE hr.rehire_request
SET stage = N''HodApproval''
WHERE status = N''Pending''
  AND stage NOT IN (N''HodApproval'', N''HrApproval'');
');
