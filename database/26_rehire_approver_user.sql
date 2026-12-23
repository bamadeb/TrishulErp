-- Store the assigned approver login on each rehire approval row.
-- Safe to run more than once. Does not activate employees.

IF COL_LENGTH(N'hr.rehire_approval', N'approver_user_id') IS NULL
    ALTER TABLE hr.rehire_approval ADD approver_user_id BIGINT NULL;

IF NOT EXISTS (
    SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_hr_rehire_approval_approver_user_id'
)
    EXEC(N'ALTER TABLE hr.rehire_approval ADD CONSTRAINT FK_hr_rehire_approval_approver_user_id
        FOREIGN KEY (approver_user_id) REFERENCES core.app_user (id)');

EXEC(N'
UPDATE a
SET a.approver_user_id = u.id
FROM hr.rehire_approval a
INNER JOIN core.app_user u ON u.employee_id = a.approver_employee_id AND u.is_active = 1
WHERE a.approver_user_id IS NULL
  AND a.approver_employee_id IS NOT NULL;
');
