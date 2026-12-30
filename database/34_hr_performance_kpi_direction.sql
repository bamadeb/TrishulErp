-- KPI direction for goal assignments. Idempotent.
-- Higher is Better is the default. Lower is Better is used for rates such as repeat visits.
-- Does not insert sample KPIs or goals.

IF COL_LENGTH(N'hr.performance_goal_kpi', N'direction') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD direction NVARCHAR(40) NULL');
GO

IF COL_LENGTH(N'hr.performance_goal_kpi', N'direction') IS NOT NULL
    EXEC(N'UPDATE hr.performance_goal_kpi SET direction = N''Higher is Better'' WHERE direction IS NULL');
GO
