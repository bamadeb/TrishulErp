-- Extra Balanced Scorecard perspective fields. Idempotent.
-- Keeps the four default perspectives. Does not insert sample perspectives.

IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'description') IS NULL
    EXEC(N'ALTER TABLE hr.performance_scorecard_perspective ADD description NVARCHAR(500) NULL');

IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'department_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_scorecard_perspective ADD department_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'status') IS NULL
    EXEC(N'ALTER TABLE hr.performance_scorecard_perspective ADD status NVARCHAR(30) NOT NULL CONSTRAINT DF_performance_scorecard_perspective_status DEFAULT N''Active''');

IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'department_id') IS NOT NULL
   AND NOT EXISTS (
        SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_scorecard_perspective_department'
   )
    EXEC(N'ALTER TABLE hr.performance_scorecard_perspective ADD CONSTRAINT FK_performance_scorecard_perspective_department FOREIGN KEY (department_id) REFERENCES hr.department (id)');

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_performance_scorecard_perspective_name'
      AND object_id = OBJECT_ID(N'hr.performance_scorecard_perspective')
)
    EXEC(N'CREATE UNIQUE INDEX UQ_performance_scorecard_perspective_name ON hr.performance_scorecard_perspective (scorecard_id, name)');

IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'description') IS NOT NULL
    EXEC(N'
        UPDATE hr.performance_scorecard_perspective
        SET description = CASE perspective_code
            WHEN N''FINANCIAL'' THEN N''Financial objectives and KPIs.''
            WHEN N''CUSTOMER'' THEN N''Customer objectives and KPIs.''
            WHEN N''INTERNAL'' THEN N''Internal process objectives and KPIs.''
            WHEN N''LEARNING'' THEN N''Learning and growth objectives and KPIs.''
            ELSE description
        END
        WHERE description IS NULL
    ');
