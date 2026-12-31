-- Goal Template Builder extensions. Idempotent.
-- Proposed only. Do not run until HR approves.
-- Reuses existing KRA, KPA, KPI, and competency masters.
-- Does not insert sample templates or delete master or appraisal history.

IF OBJECT_ID(N'hr.performance_goal_template', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template', N'appraisal_type') IS NULL
ALTER TABLE hr.performance_goal_template ADD appraisal_type NVARCHAR(20) NOT NULL
    CONSTRAINT DF_performance_goal_template_appraisal DEFAULT N'Quarterly';

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'template_kra_id') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD template_kra_id BIGINT NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COLUMNPROPERTY(OBJECT_ID(N'hr.performance_goal_template_kpi'), N'template_kpa_id', 'AllowsNull') = 0
ALTER TABLE hr.performance_goal_template_kpi ALTER COLUMN template_kpa_id BIGINT NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'scoring_method') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD scoring_method NVARCHAR(40) NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'scoring_slabs') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD scoring_slabs NVARCHAR(MAX) NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'max_score') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD max_score DECIMAL(6, 2) NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'quarter_targets') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD quarter_targets NVARCHAR(200) NULL;

IF OBJECT_ID(N'hr.performance_goal_template_kpi', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_goal_template_kpi', N'remarks') IS NULL
ALTER TABLE hr.performance_goal_template_kpi ADD remarks NVARCHAR(400) NULL;

IF OBJECT_ID(N'hr.performance_goal_template_behaviour', N'U') IS NULL
CREATE TABLE hr.performance_goal_template_behaviour (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_performance_goal_template_behaviour PRIMARY KEY,
    template_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_behaviour_template REFERENCES hr.performance_goal_template (id),
    competency_id BIGINT NOT NULL CONSTRAINT FK_performance_goal_template_behaviour_competency REFERENCES hr.performance_rating_config (id),
    weight DECIMAL(5, 2) NOT NULL,
    sort_order INT NOT NULL CONSTRAINT DF_performance_goal_template_behaviour_sort DEFAULT 0,
    CONSTRAINT UQ_performance_goal_template_behaviour UNIQUE (template_id, competency_id)
);
