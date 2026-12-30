-- Balanced scorecard fields for HR performance. Idempotent. Does not change payroll or employee masters.

IF COL_LENGTH(N'hr.performance_goal_assignment', N'perspective') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_assignment ADD perspective NVARCHAR(80) NULL');

IF COL_LENGTH(N'hr.performance_goal_kpi', N'actual_value') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD actual_value DECIMAL(12, 2) NULL');

IF COL_LENGTH(N'hr.performance_goal_kpi', N'achievement_percent') IS NULL
    EXEC(N'ALTER TABLE hr.performance_goal_kpi ADD achievement_percent DECIMAL(6, 2) NULL');

INSERT INTO hr.performance_rating_config (kind, code, name, description, weight, is_active, sort_order, created_at)
SELECT v.kind, v.code, v.name, v.description, v.weight, 1, v.sort_order, SYSUTCDATETIME()
FROM (VALUES
    (N'perspective', N'FINANCIAL', N'Financial Perspective', N'Financial objectives and KPIs.', 30.00, 1),
    (N'perspective', N'CUSTOMER', N'Customer Perspective', N'Customer objectives and KPIs.', 25.00, 2),
    (N'perspective', N'INTERNAL', N'Internal Business Process Perspective', N'Internal process objectives and KPIs.', 25.00, 3),
    (N'perspective', N'LEARNING', N'Learning & Growth Perspective', N'Learning and growth objectives and KPIs.', 20.00, 4)
) v(kind, code, name, description, weight, sort_order)
WHERE NOT EXISTS (
    SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code
);
