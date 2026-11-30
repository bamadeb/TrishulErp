"""Inventory completion: serial numbers, reservations, stock issues, defective returns, delivery challans,
movement classes and reorder alerts, on the existing (unused) inv tables.

  * inv.serial_batch        + stock_lot_id: the GRN batch a serial number arrived in.
  * inv.stock_reservation   + qty_consumed, remarks, released_at / released_by_user_id / release_reason.
  * inv.stock_issue         + remarks, received_by_name, cancelled_at / cancelled_by_user_id / cancel_reason.
  * inv.stock_issue_line    + bin_id, stock_lot_id (where to take from), remarks.
  * inv.defective_return    + stock_issue_id, returned_by_employee_id, fault_description, remarks,
                              disposition_reference, disposition_note, disposition_at / disposition_by_user_id.
  * inv.stock_transfer      + vehicle_no, transporter_name; delivery_challan_no unique when set.
  * inv.movement_class      seeded F (Fast), S (Slow), N (Non-moving).
  * number series           STOCK_ISSUE (/SI/), DEFECTIVE_RETURN (/DR/), DELIVERY_CHALLAN (/DC/) for every branch
                            that has a STOCK_TRANSFER series (a branch added later gets its own on first use).
  * alerts                  INV_REORDER on core.item.
  * permissions             inv.reservation.manage  reserve and release stock: roles with inv.transfer.manage or
                                                    sal.order.manage;
                            inv.stock.issue         (exists) granted to roles with inv.transfer.manage;
                            inv.defective.manage    receive defective parts and decide their disposition: roles
                                                    with inv.transfer.manage.

Revision ID: 0056_inventory_completion
Revises: 0055_batch_scan
Created: 2026-11-30
"""

from alembic import op

revision = "0056_inventory_completion"
down_revision = "0055_batch_scan"
branch_labels = None
depends_on = None

_ALERT_TYPES_BEFORE = (
    "N'SVC_CALL_UNASSIGNED', N'SVC_SLA_DUE', N'SVC_STATUS_STALE', N'SVC_AWAITING_PARTS', N'SVC_CALL_REOPENED', "
    "N'MACHINE_COVERAGE_EXPIRY', N'SVC_PART_REQUEST', N'CMP_COMPLAINT_RAISED', N'CMP_COMPLAINT_UPDATED'"
)
_ALERT_TYPES_AFTER = _ALERT_TYPES_BEFORE + ", N'INV_REORDER'"
_ENTITY_TYPES_BEFORE = "N'svc.service_call', N'core.machine_unit', N'svc.service_contract', N'core.complaint'"
_ENTITY_TYPES_AFTER = _ENTITY_TYPES_BEFORE + ", N'core.item'"

_PERMISSIONS = (
    ("inv.reservation.manage", "Reserve stock for a sales order or service call, and release it"),
    ("inv.defective.manage", "Receive defective parts from the field and decide what happens to them"),
)
_SERIES = (("STOCK_ISSUE", "/SI/"), ("DEFECTIVE_RETURN", "/DR/"), ("DELIVERY_CHALLAN", "/DC/"))


def _check(table: str, name: str, column: str, values: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[{name}]', N'C') IS NOT NULL
            ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];
    """)
    op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ([{column}] IN ({values}));")


def _grant(code: str, holders: tuple[str, ...]) -> None:
    held = ", ".join(f"N'{h}'" for h in holders)
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT DISTINCT rp2.[role_id], p.[id]
        FROM [core].[role_permission] rp2
        JOIN [core].[permission] p2 ON p2.[id] = rp2.[permission_id] AND p2.[code] IN ({held})
        JOIN [core].[permission] p ON p.[code] = N'{code}'
        WHERE NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = rp2.[role_id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def upgrade() -> None:
    # ---------------------------------------------------------------- serial numbers
    op.execute("ALTER TABLE [inv].[serial_batch] ADD [stock_lot_id] BIGINT NULL;")
    op.execute("""
        ALTER TABLE [inv].[serial_batch] ADD CONSTRAINT [FK_inv_serial_batch_stock_lot_id]
            FOREIGN KEY ([stock_lot_id]) REFERENCES [inv].[stock_lot] ([id]);
    """)
    op.execute("""
        CREATE NONCLUSTERED INDEX [IX_inv_serial_batch_stock] ON [inv].[serial_batch]
            ([item_id], [current_location_id], [status]) INCLUDE ([stock_lot_id]);
    """)
    op.execute("CREATE NONCLUSTERED INDEX [IX_inv_stock_move_serial] ON [inv].[stock_move] ([serial_batch_id]);")

    # ---------------------------------------------------------------- reservations
    op.execute("""
        ALTER TABLE [inv].[stock_reservation] ADD
            [qty_consumed] DECIMAL(18,3) NOT NULL CONSTRAINT [DF_inv_stock_reservation_qty_consumed] DEFAULT (0),
            [remarks] NVARCHAR(300) NULL,
            [released_at] DATETIME2(0) NULL,
            [released_by_user_id] BIGINT NULL,
            [release_reason] NVARCHAR(200) NULL;
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_reservation] ADD
            CONSTRAINT [FK_inv_stock_reservation_released_by_user_id]
                FOREIGN KEY ([released_by_user_id]) REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [CK_inv_stock_reservation_qty]
                CHECK ([quantity] > 0 AND [qty_consumed] >= 0 AND [qty_consumed] <= [quantity]);
    """)
    op.execute("""
        CREATE NONCLUSTERED INDEX [IX_inv_stock_reservation_open] ON [inv].[stock_reservation]
            ([item_id], [location_id], [status]) INCLUDE ([quantity], [qty_consumed], [reserved_until]);
    """)

    # ---------------------------------------------------------------- stock issues
    op.execute("""
        ALTER TABLE [inv].[stock_issue] ADD
            [remarks] NVARCHAR(300) NULL,
            [received_by_name] NVARCHAR(100) NULL,
            [cancelled_at] DATETIME2(0) NULL,
            [cancelled_by_user_id] BIGINT NULL,
            [cancel_reason] NVARCHAR(200) NULL;
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_issue] ADD CONSTRAINT [FK_inv_stock_issue_cancelled_by_user_id]
            FOREIGN KEY ([cancelled_by_user_id]) REFERENCES [core].[app_user] ([id]);
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_issue_line] ADD
            [bin_id] BIGINT NULL,
            [stock_lot_id] BIGINT NULL,
            [remarks] NVARCHAR(200) NULL;
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_issue_line] ADD
            CONSTRAINT [FK_inv_stock_issue_line_bin_id] FOREIGN KEY ([bin_id]) REFERENCES [inv].[bin] ([id]),
            CONSTRAINT [FK_inv_stock_issue_line_stock_lot_id]
                FOREIGN KEY ([stock_lot_id]) REFERENCES [inv].[stock_lot] ([id]);
    """)

    # ---------------------------------------------------------------- defective returns
    op.execute("""
        ALTER TABLE [inv].[defective_return] ADD
            [stock_issue_id] BIGINT NULL,
            [returned_by_employee_id] BIGINT NULL,
            [fault_description] NVARCHAR(300) NULL,
            [remarks] NVARCHAR(300) NULL,
            [disposition_reference] NVARCHAR(60) NULL,
            [disposition_note] NVARCHAR(300) NULL,
            [disposition_at] DATETIME2(0) NULL,
            [disposition_by_user_id] BIGINT NULL;
    """)
    op.execute("""
        ALTER TABLE [inv].[defective_return] ADD
            CONSTRAINT [FK_inv_defective_return_stock_issue_id]
                FOREIGN KEY ([stock_issue_id]) REFERENCES [inv].[stock_issue] ([id]),
            CONSTRAINT [FK_inv_defective_return_returned_by_employee_id]
                FOREIGN KEY ([returned_by_employee_id]) REFERENCES [core].[employee] ([id]),
            CONSTRAINT [FK_inv_defective_return_disposition_by_user_id]
                FOREIGN KEY ([disposition_by_user_id]) REFERENCES [core].[app_user] ([id]);
    """)

    # ---------------------------------------------------------------- delivery challans
    op.execute("""
        ALTER TABLE [inv].[stock_transfer] ADD
            [vehicle_no] NVARCHAR(20) NULL,
            [transporter_name] NVARCHAR(100) NULL;
    """)
    op.execute("""
        CREATE UNIQUE NONCLUSTERED INDEX [UX_inv_stock_transfer_delivery_challan_no]
            ON [inv].[stock_transfer] ([delivery_challan_no]) WHERE [delivery_challan_no] IS NOT NULL;
    """)

    # ---------------------------------------------------------------- movement classes
    for code, name, criteria, minimum in (
        ("F", "Fast moving", "Issued or sold on at least 12 occasions in the last 12 months", 12),
        ("S", "Slow moving", "Issued or sold at least once, but fewer times than fast moving", 1),
        ("N", "Non-moving", "Not issued or sold in the last 12 months", 0),
    ):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [inv].[movement_class] WHERE [code] = N'{code}')
                INSERT INTO [inv].[movement_class] ([code], [name], [criteria], [min_issues_per_year])
                VALUES (N'{code}', N'{name}', N'{criteria}', {minimum});
        """)  # noqa: S608 - fixed text

    # A cancelled stock issue puts the same batches back where they were taken from.
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM [inv].[movement_type] WHERE [code] = N'ISSUE_RETURN')
            INSERT INTO [inv].[movement_type] ([code], [name], [direction])
            VALUES (N'ISSUE_RETURN', N'Stock issue cancelled', N'In');
    """)

    # ---------------------------------------------------------------- number series
    for document_type, part in _SERIES:
        op.execute(f"""
            INSERT INTO [core].[number_series]
                ([company_id], [branch_id], [document_type], [prefix], [next_number], [padding])
            SELECT s.[company_id], s.[branch_id], N'{document_type}',
                   LEFT(REPLACE(s.[prefix], N'/ST/', N'{part}'), 20), 1, s.[padding]
            FROM [core].[number_series] s
            WHERE s.[document_type] = N'STOCK_TRANSFER' AND s.[principal_id] IS NULL AND s.[fiscal_year_id] IS NULL
              AND NOT EXISTS (SELECT 1 FROM [core].[number_series] x
                              WHERE x.[company_id] = s.[company_id] AND x.[document_type] = N'{document_type}'
                                AND ISNULL(x.[branch_id], 0) = ISNULL(s.[branch_id], 0));
        """)  # noqa: S608 - fixed text

    # ---------------------------------------------------------------- alerts
    _check("alert_rule", "CK_core_alert_rule_alert_type", "alert_type", _ALERT_TYPES_AFTER)
    _check("alert", "CK_core_alert_alert_type", "alert_type", _ALERT_TYPES_AFTER)
    _check("alert", "CK_core_alert_entity_type", "entity_type", _ENTITY_TYPES_AFTER)

    # ---------------------------------------------------------------- permissions
    for code, description in _PERMISSIONS:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Inventory', N'{description}');
        """)  # noqa: S608 - fixed text
    _grant("inv.reservation.manage", ("inv.transfer.manage", "sal.order.manage"))
    _grant("inv.stock.issue", ("inv.transfer.manage",))
    _grant("inv.defective.manage", ("inv.transfer.manage",))


def downgrade() -> None:
    op.execute("""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] IN (N'inv.reservation.manage', N'inv.defective.manage');
        DELETE FROM [core].[permission] WHERE [code] IN (N'inv.reservation.manage', N'inv.defective.manage');
    """)
    op.execute("DELETE FROM [core].[alert_rule_recipient] WHERE [alert_rule_id] IN "
               "(SELECT [id] FROM [core].[alert_rule] WHERE [alert_type] = N'INV_REORDER');")
    op.execute("DELETE FROM [core].[alert] WHERE [alert_type] = N'INV_REORDER';")
    op.execute("DELETE FROM [core].[alert_rule] WHERE [alert_type] = N'INV_REORDER';")
    _check("alert", "CK_core_alert_entity_type", "entity_type", _ENTITY_TYPES_BEFORE)
    _check("alert", "CK_core_alert_alert_type", "alert_type", _ALERT_TYPES_BEFORE)
    _check("alert_rule", "CK_core_alert_rule_alert_type", "alert_type", _ALERT_TYPES_BEFORE)
    op.execute("""
        DELETE FROM [core].[number_series]
        WHERE [document_type] IN (N'STOCK_ISSUE', N'DEFECTIVE_RETURN', N'DELIVERY_CHALLAN') AND [next_number] = 1;
    """)
    op.execute("""
        DELETE FROM [inv].[movement_type] WHERE [code] = N'ISSUE_RETURN'
            AND NOT EXISTS (SELECT 1 FROM [inv].[stock_move] m WHERE m.[movement_type_id] = [inv].[movement_type].[id]);
    """)
    op.execute("UPDATE [core].[item] SET [movement_class_id] = NULL;")
    op.execute("DELETE FROM [inv].[movement_class] WHERE [code] IN (N'F', N'S', N'N');")
    op.execute("DROP INDEX [UX_inv_stock_transfer_delivery_challan_no] ON [inv].[stock_transfer];")
    op.execute("ALTER TABLE [inv].[stock_transfer] DROP COLUMN [vehicle_no], [transporter_name];")
    op.execute("""
        ALTER TABLE [inv].[defective_return] DROP CONSTRAINT
            [FK_inv_defective_return_stock_issue_id], [FK_inv_defective_return_returned_by_employee_id],
            [FK_inv_defective_return_disposition_by_user_id];
    """)
    op.execute("""
        ALTER TABLE [inv].[defective_return] DROP COLUMN
            [stock_issue_id], [returned_by_employee_id], [fault_description], [remarks], [disposition_reference],
            [disposition_note], [disposition_at], [disposition_by_user_id];
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_issue_line] DROP CONSTRAINT
            [FK_inv_stock_issue_line_bin_id], [FK_inv_stock_issue_line_stock_lot_id];
    """)
    op.execute("ALTER TABLE [inv].[stock_issue_line] DROP COLUMN [bin_id], [stock_lot_id], [remarks];")
    op.execute("ALTER TABLE [inv].[stock_issue] DROP CONSTRAINT [FK_inv_stock_issue_cancelled_by_user_id];")
    op.execute("""
        ALTER TABLE [inv].[stock_issue] DROP COLUMN
            [remarks], [received_by_name], [cancelled_at], [cancelled_by_user_id], [cancel_reason];
    """)
    op.execute("DROP INDEX [IX_inv_stock_reservation_open] ON [inv].[stock_reservation];")
    op.execute("""
        ALTER TABLE [inv].[stock_reservation] DROP CONSTRAINT
            [FK_inv_stock_reservation_released_by_user_id], [CK_inv_stock_reservation_qty],
            [DF_inv_stock_reservation_qty_consumed];
    """)
    op.execute("""
        ALTER TABLE [inv].[stock_reservation] DROP COLUMN
            [qty_consumed], [remarks], [released_at], [released_by_user_id], [release_reason];
    """)
    op.execute("DROP INDEX [IX_inv_stock_move_serial] ON [inv].[stock_move];")
    op.execute("DROP INDEX [IX_inv_serial_batch_stock] ON [inv].[serial_batch];")
    op.execute("ALTER TABLE [inv].[serial_batch] DROP CONSTRAINT [FK_inv_serial_batch_stock_lot_id];")
    op.execute("ALTER TABLE [inv].[serial_batch] DROP COLUMN [stock_lot_id];")
