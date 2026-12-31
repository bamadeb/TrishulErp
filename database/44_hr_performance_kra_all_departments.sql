-- Allow KRA and KPA records to apply to all departments. Idempotent.
-- Applied on TrishulDev after HR requested All departments on KRA Master.
-- Existing department-specific records keep their department_id.
-- Does not insert sample KRAs or KPAs, and does not change employee appraisals.

IF OBJECT_ID(N'hr.performance_kra', N'U') IS NOT NULL
AND COLUMNPROPERTY(OBJECT_ID(N'hr.performance_kra'), N'department_id', 'AllowsNull') = 0
ALTER TABLE hr.performance_kra ALTER COLUMN department_id BIGINT NULL;

IF OBJECT_ID(N'hr.performance_kpa', N'U') IS NOT NULL
AND COLUMNPROPERTY(OBJECT_ID(N'hr.performance_kpa'), N'department_id', 'AllowsNull') = 0
ALTER TABLE hr.performance_kpa ALTER COLUMN department_id BIGINT NULL;
