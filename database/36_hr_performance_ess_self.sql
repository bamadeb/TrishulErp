-- ESS employees confirm their own published goals.
-- Grants hr.performance.self to roles that already have ESS dashboard access.
-- Does not insert employees, goals, or publish existing records.

IF DB_NAME() <> N'TrishulDev'
    THROW 50001, 'Refusing to grant ESS performance access because this is not TrishulDev.', 1;
GO

UPDATE rp
SET is_active = 1
FROM core.role_permission rp
JOIN core.permission p ON p.id = rp.permission_id AND p.code = N'hr.performance.self'
JOIN core.role r ON r.id = rp.role_id AND r.is_active = 1
WHERE rp.is_active = 0
  AND EXISTS (
      SELECT 1
      FROM core.role_permission ess
      JOIN core.permission ep ON ep.id = ess.permission_id AND ep.code = N'ess.dashboard.view'
      WHERE ess.role_id = r.id AND ess.is_active = 1
  );
GO

INSERT INTO core.role_permission (role_id, permission_id, is_active)
SELECT r.id, p.id, 1
FROM core.role r
JOIN core.permission p ON p.code = N'hr.performance.self' AND p.is_active = 1
WHERE r.is_active = 1
  AND EXISTS (
      SELECT 1
      FROM core.role_permission ess
      JOIN core.permission ep ON ep.id = ess.permission_id AND ep.code = N'ess.dashboard.view'
      WHERE ess.role_id = r.id AND ess.is_active = 1
  )
  AND NOT EXISTS (
      SELECT 1
      FROM core.role_permission rp
      WHERE rp.role_id = r.id AND rp.permission_id = p.id
  );
GO
