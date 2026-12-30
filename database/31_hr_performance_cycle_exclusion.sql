IF COL_LENGTH(N'hr.performance_cycle_scope', N'is_excluded') IS NULL
    EXEC(N'ALTER TABLE hr.performance_cycle_scope ADD is_excluded BIT NOT NULL CONSTRAINT DF_performance_cycle_scope_excluded DEFAULT 0');
