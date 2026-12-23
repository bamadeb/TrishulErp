-- Repair approved rehire requests that did not finish employee activation.
-- Reuses the existing employee master. Does not create duplicate employees or Joined periods.
-- Safe to run more than once. TrishulDev apply scripts refuse every other database.

EXEC(N'
UPDATE e
SET e.status = N''Active'',
    e.is_active = 1,
    e.date_of_exit = NULL,
    e.date_of_joining = r.proposed_joining_date,
    e.department_id = r.department_id,
    e.designation_id = r.designation_id,
    e.reporting_manager_id = r.reporting_manager_id,
    e.updated_at = SYSUTCDATETIME()
FROM core.employee e
INNER JOIN hr.rehire_request r ON r.employee_id = e.id
WHERE r.is_active = 1
  AND r.status = N''Approved''
  AND r.stage = N''Completed''
  AND (
        e.status <> N''Active''
        OR e.is_active = 0
        OR e.date_of_exit IS NOT NULL
        OR e.date_of_joining <> r.proposed_joining_date
        OR e.department_id <> r.department_id
        OR e.designation_id <> r.designation_id
      );
');

EXEC(N'
INSERT INTO hr.employment_history (
    employee_id, event_type, effective_date, to_designation_id, remarks, created_by_user_id, is_active
)
SELECT
    r.employee_id,
    N''Joined'',
    r.proposed_joining_date,
    r.designation_id,
    N''Rehired after previous exit. Request '' + CAST(r.id AS NVARCHAR(20)) + N''.'',
    r.decided_by_user_id,
    1
FROM hr.rehire_request r
WHERE r.is_active = 1
  AND r.status = N''Approved''
  AND NOT EXISTS (
      SELECT 1
      FROM hr.employment_history h
      WHERE h.employee_id = r.employee_id
        AND h.event_type = N''Joined''
        AND h.is_active = 1
        AND h.remarks = N''Rehired after previous exit. Request '' + CAST(r.id AS NVARCHAR(20)) + N''.''
  );
');

EXEC(N'
INSERT INTO hr.employment_history (
    employee_id, event_type, effective_date, remarks, created_by_user_id, is_active
)
SELECT
    r.employee_id,
    N''Confirmed'',
    r.proposed_joining_date,
    N''Confirmation restored after rehire. Request '' + CAST(r.id AS NVARCHAR(20)) + N''.'',
    r.decided_by_user_id,
    1
FROM hr.rehire_request r
WHERE r.is_active = 1
  AND r.status = N''Approved''
  AND EXISTS (
      SELECT 1
      FROM hr.employment_history prior
      WHERE prior.employee_id = r.employee_id
        AND prior.event_type = N''Confirmed''
        AND prior.is_active = 1
        AND prior.effective_date < r.proposed_joining_date
  )
  AND NOT EXISTS (
      SELECT 1
      FROM hr.employment_history current_period
      WHERE current_period.employee_id = r.employee_id
        AND current_period.event_type = N''Confirmed''
        AND current_period.is_active = 1
        AND current_period.effective_date >= r.proposed_joining_date
  );
');
