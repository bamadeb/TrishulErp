-- Employee transfer requests, approvals, and permissions.
-- Reuses core.employee. Does not create a second employee master.
-- Safe to run more than once. Apply scripts refuse every database except TrishulDev.

IF OBJECT_ID(N'hr.employee_transfer', N'U') IS NULL
CREATE TABLE hr.employee_transfer (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_hr_employee_transfer PRIMARY KEY,
    transfer_no NVARCHAR(30) NOT NULL,
    employee_id BIGINT NOT NULL CONSTRAINT FK_hr_employee_transfer_employee REFERENCES core.employee (id),
    transfer_type NVARCHAR(30) NOT NULL,
    from_company_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_from_company REFERENCES core.company (id),
    to_company_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_to_company REFERENCES core.company (id),
    from_branch_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_from_branch REFERENCES core.branch (id),
    to_branch_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_to_branch REFERENCES core.branch (id),
    from_department_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_from_department REFERENCES hr.department (id),
    to_department_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_to_department REFERENCES hr.department (id),
    from_designation_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_from_designation REFERENCES hr.designation (id),
    to_designation_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_to_designation REFERENCES hr.designation (id),
    from_manager_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_from_manager REFERENCES core.employee (id),
    to_manager_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_to_manager REFERENCES core.employee (id),
    effective_date DATE NOT NULL,
    reason NVARCHAR(200) NULL,
    remarks NVARCHAR(500) NULL,
    status NVARCHAR(20) NOT NULL CONSTRAINT DF_hr_employee_transfer_status DEFAULT N'Draft',
    stage NVARCHAR(30) NOT NULL CONSTRAINT DF_hr_employee_transfer_stage DEFAULT N'Draft',
    hod_employee_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_hod REFERENCES core.employee (id),
    initiated_by_user_id BIGINT NOT NULL CONSTRAINT FK_hr_employee_transfer_initiator REFERENCES core.app_user (id),
    requested_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_employee_transfer_requested DEFAULT SYSUTCDATETIME(),
    decided_by_user_id BIGINT NULL,
    decided_at DATETIME2(0) NULL,
    decision_remarks NVARCHAR(500) NULL,
    completed_at DATETIME2(0) NULL,
    order_no NVARCHAR(30) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_employee_transfer_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_hr_employee_transfer_active DEFAULT 1,
    CONSTRAINT CK_hr_employee_transfer_type CHECK (transfer_type IN (N'Inter-Department', N'Inter-Location', N'Inter-Plant', N'Inter-Company')),
    CONSTRAINT CK_hr_employee_transfer_status CHECK (status IN (N'Draft', N'Pending', N'Approved', N'Rejected', N'Completed')),
    CONSTRAINT CK_hr_employee_transfer_stage CHECK (stage IN (N'Draft', N'HodApproval', N'HrApproval', N'Scheduled', N'Completed'))
);

IF OBJECT_ID(N'hr.employee_transfer', N'U') IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_hr_employee_transfer_no' AND object_id = OBJECT_ID(N'hr.employee_transfer'))
    EXEC(N'CREATE UNIQUE INDEX UX_hr_employee_transfer_no ON hr.employee_transfer (transfer_no)');

IF OBJECT_ID(N'hr.employee_transfer_approval', N'U') IS NULL
CREATE TABLE hr.employee_transfer_approval (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_hr_employee_transfer_approval PRIMARY KEY,
    transfer_id BIGINT NOT NULL CONSTRAINT FK_hr_employee_transfer_approval_transfer REFERENCES hr.employee_transfer (id),
    stage NVARCHAR(30) NOT NULL,
    approver_employee_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_approval_employee REFERENCES core.employee (id),
    approver_user_id BIGINT NULL CONSTRAINT FK_hr_employee_transfer_approval_user REFERENCES core.app_user (id),
    approver_role NVARCHAR(20) NOT NULL,
    status NVARCHAR(20) NOT NULL,
    decided_by_user_id BIGINT NULL,
    decided_at DATETIME2(0) NULL,
    remarks NVARCHAR(500) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_hr_employee_transfer_approval_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_hr_employee_transfer_approval_active DEFAULT 1,
    CONSTRAINT CK_hr_employee_transfer_approval_stage CHECK (stage IN (N'HodApproval', N'HrApproval')),
    CONSTRAINT CK_hr_employee_transfer_approval_status CHECK (status IN (N'Waiting', N'Pending', N'Approved', N'Rejected', N'Sent Back', N'Cancelled'))
);

INSERT INTO core.permission (code, module, description)
SELECT v.code, N'HR', v.description
FROM (VALUES
    (N'hr.transfer.view', N'View employee transfer requests and history.'),
    (N'hr.transfer.manage', N'Initiate and submit employee transfer requests.'),
    (N'hr.transfer.approve', N'Approve, reject, or send back employee transfer requests.')
) v(code, description)
WHERE NOT EXISTS (SELECT 1 FROM core.permission p WHERE p.code = v.code);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission managed ON managed.id = holder.permission_id AND managed.code = N'core.employee.manage'
JOIN core.permission perm ON perm.code IN (N'hr.transfer.view', N'hr.transfer.manage', N'hr.transfer.approve')
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission seen ON seen.id = holder.permission_id AND seen.code IN (N'core.employee.view', N'hr.management.view')
JOIN core.permission perm ON perm.code = N'hr.transfer.view'
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);

INSERT INTO core.role_permission (role_id, permission_id)
SELECT DISTINCT holder.role_id, perm.id
FROM core.role_permission holder
JOIN core.permission team ON team.id = holder.permission_id AND team.code = N'hr.attendance.view.team'
JOIN core.permission perm ON perm.code IN (N'hr.transfer.view', N'hr.transfer.approve')
WHERE NOT EXISTS (
    SELECT 1 FROM core.role_permission rp WHERE rp.role_id = holder.role_id AND rp.permission_id = perm.id
);
