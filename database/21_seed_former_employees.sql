-- Sample former employees for Former Employees and rehire testing.
-- TrishulDev only. Idempotent: skips an employee code or exit event that already exists.
-- Exit reason is hr.employment_history.event_type. Employment status stays Exited and is_active = 0.
-- Exit reason is hr.employment_history.event_type and hr.exit_reason. Rehire eligibility is hr.employment_history.rehire_eligible.

SET NOCOUNT ON;
SET XACT_ABORT ON;

IF DB_NAME() <> N'TrishulDev'
BEGIN
    RAISERROR(N'Refusing to insert sample former employees because this is not TrishulDev.', 16, 1);
    RETURN;
END;

BEGIN TRANSACTION;

DECLARE @company_id BIGINT = (SELECT id FROM core.company WHERE code = N'TRISHUL' AND is_active = 1);
DECLARE @branch_id BIGINT = (SELECT id FROM core.branch WHERE company_id = @company_id AND code = N'BHADRAK' AND is_active = 1);

IF @company_id IS NULL OR @branch_id IS NULL
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR(N'TRISHUL company or Bhadrak branch was not found.', 16, 1);
    RETURN;
END;

DECLARE @rows TABLE (
    employee_code NVARCHAR(20) NOT NULL,
    first_name NVARCHAR(60) NOT NULL,
    last_name NVARCHAR(60) NOT NULL,
    department_code NVARCHAR(30) NOT NULL,
    designation_code NVARCHAR(30) NOT NULL,
    date_of_joining DATE NOT NULL,
    exit_date DATE NOT NULL,
    last_working_date DATE NOT NULL,
    event_type NVARCHAR(30) NOT NULL,
    remarks NVARCHAR(500) NOT NULL
);

INSERT INTO @rows (
    employee_code, first_name, last_name, department_code, designation_code,
    date_of_joining, exit_date, last_working_date, event_type, remarks
)
VALUES
    (N'TT0101', N'Amit', N'Sharma', N'SERVICE', N'SERVICE_ENG', '2019-04-15', '2024-06-12', '2024-07-11', N'Resigned',
     N'Eligible for rehire. Resigned to relocate with family. Notice served in full.'),
    (N'TT0102', N'Priya', N'Das', N'SALES', N'SALESPERSON', '2020-08-03', '2025-01-20', '2025-02-19', N'Resigned',
     N'Eligible for rehire. Resigned for a higher studies programme. Handover completed.'),
    (N'TT0103', N'Rahul', N'Verma', N'PARTS', N'POFF', '2018-11-01', '2023-09-08', '2023-09-08', N'Terminated',
     N'Not eligible for rehire. Terminated after repeated inventory-control breaches.'),
    (N'TT0104', N'Sneha', N'Patel', N'ACCOUNTS', N'ACCOUNTS', '2021-02-22', '2024-11-29', '2024-11-29', N'Terminated',
     N'Not eligible for rehire. Terminated for unauthorised absence beyond policy.'),
    (N'TT0105', N'Rajesh', N'Kumar', N'HR', N'HR', '2004-07-01', '2025-03-31', '2025-03-31', N'Retired',
     N'Not eligible for rehire. Retired on attaining the retirement age.'),
    (N'TT0106', N'Anjali', N'Singh', N'ADMIN', N'ADMIN', '2006-01-16', '2024-12-31', '2024-12-31', N'Retired',
     N'Not eligible for rehire. Retired after completing the approved retirement date.');

INSERT INTO core.employee (
    company_id, employee_code, first_name, last_name, mobile, email,
    branch_id, department_id, designation_id, employee_type,
    date_of_joining, date_of_exit, status, is_active
)
SELECT
    @company_id,
    r.employee_code,
    r.first_name,
    r.last_name,
    NULL,
    NULL,
    @branch_id,
    d.id,
    g.id,
    N'Permanent',
    r.date_of_joining,
    r.last_working_date,
    N'Exited',
    0
FROM @rows r
JOIN hr.department d ON d.code = r.department_code AND d.is_active = 1
JOIN hr.designation g ON g.code = r.designation_code AND g.is_active = 1
WHERE NOT EXISTS (
    SELECT 1 FROM core.employee e WHERE e.employee_code = r.employee_code
);

IF (
    SELECT COUNT(*)
    FROM @rows r
    JOIN hr.department d ON d.code = r.department_code AND d.is_active = 1
    JOIN hr.designation g ON g.code = r.designation_code AND g.is_active = 1
) <> 6
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR(N'One or more sample department or designation codes were not found.', 16, 1);
    RETURN;
END;

INSERT INTO hr.employment_history (employee_id, event_type, effective_date, remarks, is_active)
SELECT e.id, N'Joined', r.date_of_joining, N'Sample former employee joining record.', 1
FROM @rows r
JOIN core.employee e ON e.employee_code = r.employee_code
WHERE NOT EXISTS (
    SELECT 1
    FROM hr.employment_history h
    WHERE h.employee_id = e.id AND h.event_type = N'Joined' AND h.is_active = 1
);

INSERT INTO hr.employment_history (employee_id, event_type, effective_date, remarks, created_at, is_active)
SELECT e.id, r.event_type, r.last_working_date, r.remarks, CAST(r.exit_date AS DATETIME2(0)), 1
FROM @rows r
JOIN core.employee e ON e.employee_code = r.employee_code
WHERE NOT EXISTS (
    SELECT 1
    FROM hr.employment_history h
    WHERE h.employee_id = e.id
      AND h.event_type = r.event_type
      AND h.is_active = 1
);

UPDATE h
SET h.exit_reason_id = r.id,
    h.rehire_eligible = CASE WHEN r.code = N'Resigned' THEN 1 ELSE 0 END
FROM hr.employment_history h
JOIN core.employee e ON e.id = h.employee_id
JOIN @rows s ON s.employee_code = e.employee_code
JOIN hr.exit_reason r ON r.code = h.event_type
WHERE h.event_type IN (N'Resigned', N'Terminated', N'Retired')
  AND h.is_active = 1
  AND COL_LENGTH(N'hr.employment_history', N'rehire_eligible') IS NOT NULL;

UPDATE e
SET e.status = N'Exited',
    e.is_active = 0,
    e.date_of_joining = r.date_of_joining,
    e.date_of_exit = r.last_working_date,
    e.department_id = d.id,
    e.designation_id = g.id,
    e.updated_at = SYSUTCDATETIME()
FROM core.employee e
JOIN @rows r ON r.employee_code = e.employee_code
JOIN hr.department d ON d.code = r.department_code
JOIN hr.designation g ON g.code = r.designation_code;

COMMIT TRANSACTION;
