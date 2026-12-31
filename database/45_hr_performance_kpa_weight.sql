-- Add KPA weightage on the existing KPA Master. Idempotent.
-- Applied on TrishulDev after HR requested weightage on KPA Master.
-- Existing KPA names, departments, designations, and KPI mappings stay unchanged.
-- Existing KPA rows receive weight 0 until HR enters a weightage.
-- Does not change KRA weights, KPI weights, or organisation appraisal weights.

IF OBJECT_ID(N'hr.performance_kpa', N'U') IS NOT NULL
AND COL_LENGTH(N'hr.performance_kpa', N'weight') IS NULL
ALTER TABLE hr.performance_kpa ADD weight DECIMAL(5, 2) NOT NULL
    CONSTRAINT DF_performance_kpa_weight DEFAULT 0;
