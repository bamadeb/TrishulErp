-- Applicable department on goal categories. Idempotent.
-- A null department_id means the category applies to All Departments.
-- Does not insert sample categories.

IF COL_LENGTH(N'hr.performance_rating_config', N'department_id') IS NULL
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD department_id BIGINT NULL');

IF COL_LENGTH(N'hr.performance_rating_config', N'department_id') IS NOT NULL
   AND NOT EXISTS (
        SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_department'
   )
    EXEC(N'ALTER TABLE hr.performance_rating_config ADD CONSTRAINT FK_performance_rating_config_department FOREIGN KEY (department_id) REFERENCES hr.department (id)');
