-- Goal assignment publish status. Idempotent.
-- Does not insert, edit, or publish existing goal records.

IF COL_LENGTH(N'hr.performance_cycle_employee', N'goal_status') IS NULL
    EXEC(N'ALTER TABLE hr.performance_cycle_employee ADD goal_status NVARCHAR(40) NOT NULL CONSTRAINT DF_performance_cycle_employee_goal_status DEFAULT N''Draft''');
GO

UPDATE m
SET goal_status = CASE
    WHEN m.stage = N'CONFIRM' THEN N'Pending Confirmation'
    WHEN m.stage <> N'GOAL' THEN N'Confirmed'
    WHEN EXISTS (
        SELECT 1
        FROM hr.performance_goal_confirmation c
        WHERE c.cycle_employee_id = m.id
          AND c.id = (SELECT MAX(x.id) FROM hr.performance_goal_confirmation x WHERE x.cycle_employee_id = m.id)
          AND c.decision = N'Change Requested'
    ) THEN N'Revision Requested'
    ELSE N'Draft'
END
FROM hr.performance_cycle_employee m
WHERE m.goal_status = N'Draft';
GO

IF COL_LENGTH(N'hr.performance_goal_confirmation', N'employee_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_confirmation ADD employee_id BIGINT NULL');
GO

UPDATE c
SET employee_id = m.employee_id
FROM hr.performance_goal_confirmation c
JOIN hr.performance_cycle_employee m ON m.id = c.cycle_employee_id
WHERE c.employee_id IS NULL;
GO
