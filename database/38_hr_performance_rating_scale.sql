-- Restore the official appraisal rating bands when they are missing.
-- Does not change employee assessments, goals, or manager ratings.

IF DB_NAME() <> N'TrishulDev'
    THROW 50001, 'Refusing to restore the rating scale because this is not TrishulDev.', 1;

INSERT INTO hr.performance_rating_config (kind, code, name, weight, min_score, max_score, sort_order)
SELECT v.kind, v.code, v.name, v.weight, v.min_score, v.max_score, v.sort_order
FROM (VALUES
    (N'band', N'OUTSTANDING', N'Outstanding', NULL, 4.50, 5.00, 1),
    (N'band', N'EXCEEDS', N'Exceeds Expectations', NULL, 3.50, 4.49, 2),
    (N'band', N'MEETS', N'Meets Expectations', NULL, 2.50, 3.49, 3),
    (N'band', N'NEEDS', N'Needs Improvement', NULL, 1.50, 2.49, 4),
    (N'band', N'UNSATISFACTORY', N'Unsatisfactory', NULL, 1.00, 1.49, 5)
) v(kind, code, name, weight, min_score, max_score, sort_order)
WHERE NOT EXISTS (
    SELECT 1 FROM hr.performance_rating_config c WHERE c.kind = v.kind AND c.code = v.code
);
