import {
  ALERT_RULE_VIEW_PERMISSIONS,
  COMPLAINT_MANAGE_PERMISSIONS,
  CUSTOMER_VIEW_PERMISSIONS,
  DOCUMENT_VIEW_PERMISSIONS,
  ROLE_VIEW_PERMISSIONS,
  TEAM_VIEW_PERMISSIONS,
  USER_VIEW_PERMISSIONS,
  BRAND_MANAGE_PERMISSION,
  PRICE_APPROVE_PERMISSION,
  SERVICE_CONFIG_PERMISSION,
  TRACKING_CONFIG_PERMISSION,
  WAREHOUSE_VIEW_PERMISSIONS,
} from '@trishul/admin-data-access';
import { NavItem } from '@trishul/core-layout';
import {
  EMPLOYEE_MANAGE_PERMISSION,
  EMPLOYEE_VIEW_PERMISSIONS,
  FACE_APPROVE_PERMISSION,
  FACE_ATTENDANCE_VIEW_PERMISSIONS,
  FACE_PUNCH_VIEW_PERMISSIONS,
  FACE_REGISTER_PERMISSION,
  LEAVE_REQUEST_PERMISSIONS,
  LEAVE_VIEW_PERMISSIONS,
} from '@trishul/hr-data-access';
import {
  INV_ADJUSTMENT_VIEW_PERMISSIONS,
  INV_ANY_PERMISSIONS,
  INV_BARCODE_MANAGE,
  INV_BINMOVE_MANAGE,
  INV_COUNT_APPROVE,
  INV_COUNT_MANAGE,
  INV_GRN_VIEW_PERMISSIONS,
  INV_ITEM_VIEW_PERMISSIONS,
  INV_LOCATION_MANAGE,
  INV_STOCK_USER_PERMISSIONS,
  INV_STOCK_VIEW,
  INV_TRANSFER_VIEW_PERMISSIONS,
} from '@trishul/inventory-data-access';
import {
  PUR_ACCOUNT_PERMISSIONS,
  PUR_GRN_PERMISSIONS,
  PUR_PO_PERMISSIONS,
  PUR_SUPPLIER_PERMISSIONS,
} from '@trishul/purchases-data-access';
import {
  SAL_ACCOUNT_PERMISSIONS,
  SAL_DELIVERY_PERMISSIONS,
  SAL_ORDER_PERMISSIONS,
  SAL_QUOTATION_PERMISSIONS,
  SAL_USER_PERMISSIONS,
  SVC_PART_REQUEST_REVIEW,
} from '@trishul/sales-data-access';
import {
  ASC_VIEW_PERMISSIONS,
  MACHINE_VIEW_PERMISSIONS,
  MY_TRIPS_PERMISSION,
  SERVICE_CALL_ASSIGN_PERMISSION,
  SERVICE_CALL_IMPORT_LOG_PERMISSIONS,
  CHECKLIST_VIEW_PERMISSIONS,
  SERVICE_CALL_OPEN_PERMISSIONS,
  SERVICE_CALL_IMPORT_PERMISSION,
  SERVICE_CALL_VIEW_PERMISSIONS,
} from '@trishul/service-data-access';

/** Side menu. Add each module's entries as its routes are built. Icons are Material Symbols names. */
export const navItems: NavItem[] = [
  { label: 'Dashboard', icon: 'dashboard', route: '/' },
  {
    label: 'My alerts',
    icon: 'notifications',
    route: '/alerts',
    permissions: ['core.alert.view'],
  },
  {
    label: 'Complaints',
    icon: 'report',
    children: [
      // Raise complaint is the button on My complaints; Issue types is the button on Department complaints.
      // Every signed-in user may raise a complaint and see their own, whatever their role.
      {
        label: 'My complaints',
        icon: 'chat',
        route: '/complaints/mine',
      },
      {
        label: 'Department complaints',
        icon: 'inbox',
        route: '/complaints/department',
        permissions: [...COMPLAINT_MANAGE_PERMISSIONS],
      },
    ],
  },
  {
    label: 'Service',
    icon: 'build',
    children: [
      {
        label: 'Service calls',
        icon: 'support_agent',
        route: '/service/calls',
        permissions: [...SERVICE_CALL_VIEW_PERMISSIONS],
      },
      {
        label: 'Assign engineers',
        icon: 'assignment_ind',
        route: '/service/assign',
        permissions: [SERVICE_CALL_ASSIGN_PERMISSION],
      },
      {
        label: 'Parts requests',
        icon: 'build_circle',
        route: '/sales/part-requests',
        permissions: [SVC_PART_REQUEST_REVIEW],
      },
      {
        label: 'Machines',
        icon: 'precision_manufacturing',
        route: '/service/machines',
        permissions: [...MACHINE_VIEW_PERMISSIONS],
      },
      {
        label: 'ASC contracts',
        icon: 'verified',
        route: '/service/asc',
        permissions: [...ASC_VIEW_PERMISSIONS],
      },
      {
        label: 'My trips',
        icon: 'route',
        route: '/service/my-trips',
        permissions: [MY_TRIPS_PERMISSION],
      },
      {
        label: 'Service reports',
        icon: 'assignment',
        route: '/service/reports',
        permissions: [...SERVICE_CALL_OPEN_PERMISSIONS],
      },
      {
        label: 'Inspection checklists',
        icon: 'checklist',
        route: '/service/checklists',
        permissions: [...CHECKLIST_VIEW_PERMISSIONS],
      },
      {
        label: 'Import calls',
        icon: 'upload_file',
        route: '/service/calls/import',
        permissions: [SERVICE_CALL_IMPORT_PERMISSION],
      },
      {
        label: 'Import log',
        icon: 'history',
        route: '/service/imports',
        permissions: [...SERVICE_CALL_IMPORT_LOG_PERMISSIONS],
      },
    ],
  },
  {
    label: 'Warehouse Management',
    icon: 'warehouse',
    children: [
      {
        label: 'Warehouses & branches',
        icon: 'warehouse',
        route: '/admin/warehouses',
        permissions: [...WAREHOUSE_VIEW_PERMISSIONS],
      },
      {
        label: 'Storage locations',
        icon: 'shelves',
        route: '/inventory/locations',
        permissions: [...INV_ANY_PERMISSIONS],
      },
      {
        label: 'Rack-wise stock',
        icon: 'grid_view',
        route: '/inventory/bin-stock',
        permissions: [...INV_ANY_PERMISSIONS],
      },
      {
        label: 'Put-away & moves',
        icon: 'move_down',
        route: '/inventory/bin-moves',
        permissions: [INV_BINMOVE_MANAGE],
      },
      {
        label: 'Stock count',
        icon: 'fact_check',
        route: '/inventory/stock-counts',
        permissions: [INV_COUNT_MANAGE, INV_COUNT_APPROVE, INV_STOCK_VIEW],
      },
      {
        label: 'Scan & find',
        icon: 'qr_code_scanner',
        route: '/inventory/scan',
        permissions: [...INV_ANY_PERMISSIONS],
      },
      {
        label: 'Print labels',
        icon: 'print',
        route: '/inventory/labels',
        permissions: [INV_BARCODE_MANAGE, INV_LOCATION_MANAGE],
      },
    ],
  },
  {
    label: 'Inventory',
    icon: 'inventory_2',
    children: [
      {
        label: 'Items',
        icon: 'category',
        route: '/inventory/items',
        permissions: [...INV_ANY_PERMISSIONS],
      },
      {
        label: 'Item status',
        icon: 'manage_search',
        route: '/inventory/item-status',
        permissions: [...INV_STOCK_USER_PERMISSIONS],
      },
      {
        label: 'Stock by batch',
        icon: 'inventory',
        route: '/inventory/stock',
        permissions: [...INV_STOCK_USER_PERMISSIONS],
      },
      {
        label: 'Ageing report',
        icon: 'hourglass_bottom',
        route: '/inventory/ageing',
        permissions: [INV_STOCK_VIEW],
      },
      {
        label: 'Opening stock',
        icon: 'playlist_add',
        route: '/inventory/opening-stock',
        permissions: [...INV_GRN_VIEW_PERMISSIONS],
      },
      {
        label: 'Transfers',
        icon: 'swap_horiz',
        route: '/inventory/transfers',
        permissions: [...INV_TRANSFER_VIEW_PERMISSIONS],
      },
      {
        label: 'Adjustments',
        icon: 'tune',
        route: '/inventory/adjustments',
        permissions: [...INV_ADJUSTMENT_VIEW_PERMISSIONS],
      },
      {
        label: 'Item setup',
        icon: 'settings',
        route: '/inventory/setup',
        permissions: [...INV_ITEM_VIEW_PERMISSIONS],
      },
    ],
  },
  {
    label: 'Purchases',
    icon: 'shopping_cart',
    children: [
      {
        label: 'Purchase orders',
        icon: 'receipt',
        route: '/purchases/orders',
        permissions: [...PUR_PO_PERMISSIONS],
      },
      {
        label: 'Outstanding orders',
        icon: 'pending_actions',
        route: '/purchases/outstanding',
        permissions: [...PUR_PO_PERMISSIONS],
      },
      {
        label: 'Goods receipts (GRN)',
        icon: 'move_to_inbox',
        route: '/purchases/grns',
        permissions: [...PUR_GRN_PERMISSIONS],
      },
      {
        label: 'Supplier invoices',
        icon: 'receipt_long',
        route: '/purchases/invoices',
        permissions: [...PUR_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Payments',
        icon: 'payments',
        route: '/purchases/payments',
        permissions: [...PUR_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Credit notes',
        icon: 'assignment_return',
        route: '/purchases/credit-notes',
        permissions: [...PUR_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Allocations',
        icon: 'link',
        route: '/purchases/allocations',
        permissions: [...PUR_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Suppliers',
        icon: 'local_shipping',
        route: '/purchases/suppliers',
        permissions: [...PUR_SUPPLIER_PERMISSIONS],
      },
    ],
  },
  {
    label: 'Sales',
    icon: 'storefront',
    children: [
      {
        label: 'Parts requests',
        icon: 'build_circle',
        route: '/sales/part-requests',
        permissions: [SVC_PART_REQUEST_REVIEW],
      },
      {
        label: 'Quotations',
        icon: 'request_quote',
        route: '/sales/quotations',
        permissions: [...SAL_QUOTATION_PERMISSIONS],
      },
      {
        label: 'Sales orders',
        icon: 'shopping_bag',
        route: '/sales/orders',
        permissions: [...SAL_ORDER_PERMISSIONS],
      },
      {
        label: 'Orders to deliver',
        icon: 'pending_actions',
        route: '/sales/outstanding',
        permissions: [...SAL_ORDER_PERMISSIONS],
      },
      {
        label: 'Deliveries',
        icon: 'local_shipping',
        route: '/sales/deliveries',
        permissions: [...SAL_DELIVERY_PERMISSIONS],
      },
      {
        label: 'Sales invoices',
        icon: 'receipt_long',
        route: '/sales/invoices',
        permissions: [...SAL_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Receipts & advances',
        icon: 'payments',
        route: '/sales/receipts',
        permissions: [...SAL_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Allocations',
        icon: 'link',
        route: '/sales/allocations',
        permissions: [...SAL_ACCOUNT_PERMISSIONS],
      },
      {
        label: 'Customer accounts',
        icon: 'account_balance_wallet',
        route: '/sales/customers',
        permissions: [...SAL_USER_PERMISSIONS],
      },
    ],
  },
  {
    label: 'Administration',
    icon: 'admin_panel_settings',
    children: [
      {
        label: 'Customers',
        icon: 'groups',
        route: '/admin/customers',
        permissions: [...CUSTOMER_VIEW_PERMISSIONS],
      },
      {
        label: 'Users',
        icon: 'manage_accounts',
        route: '/admin/users',
        permissions: [...USER_VIEW_PERMISSIONS],
      },
      {
        label: 'Roles & permissions',
        icon: 'admin_panel_settings',
        route: '/admin/roles',
        permissions: [...ROLE_VIEW_PERMISSIONS],
      },
      {
        label: 'Companies & brands',
        icon: 'business',
        route: '/admin/brands',
        permissions: [BRAND_MANAGE_PERMISSION],
      },
      {
        label: 'Configuration',
        icon: 'tune',
        route: '/admin/configuration',
        permissions: [
          BRAND_MANAGE_PERMISSION,
          TRACKING_CONFIG_PERMISSION,
          SERVICE_CONFIG_PERMISSION,
          PRICE_APPROVE_PERMISSION,
        ],
      },
      {
        label: 'Teams',
        icon: 'groups',
        route: '/admin/teams',
        permissions: [...TEAM_VIEW_PERMISSIONS],
      },
      {
        label: 'Alert rules',
        icon: 'rule',
        route: '/admin/alert-rules',
        permissions: [...ALERT_RULE_VIEW_PERMISSIONS],
      },
      {
        label: 'Documents',
        icon: 'folder_open',
        route: '/admin/documents',
        permissions: [...DOCUMENT_VIEW_PERMISSIONS],
      },
    ],
  },
  {
    label: 'HR Management',
    icon: 'diversity_3',
    // Admin / HR only (core.employee.view | manage). Hidden from Employee, Manager, and other roles.
    permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
    children: [
      {
        label: 'HR Dashboard',
        icon: 'insights',
        route: '/hr/dashboard',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
      },
      {
        label: 'Employee Management',
        icon: 'badge',
        route: '/hr/employees',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
      },
      {
        label: 'Organization Management',
        icon: 'account_tree',
        route: '/hr/organization',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
        children: [
          {
            label: 'Organization',
            icon: 'corporate_fare',
            route: '/hr/organization',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Reporting Structure',
            icon: 'device_hub',
            route: '/hr/reporting',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
        ],
      },
      {
        label: 'Face Attendance',
        icon: 'face',
        route: '/hr/face-attendance/employees',
        permissions: [...FACE_ATTENDANCE_VIEW_PERMISSIONS],
        children: [
          {
            label: 'Employees',
            icon: 'badge',
            route: '/hr/face-attendance/employees',
            permissions: [...FACE_ATTENDANCE_VIEW_PERMISSIONS],
          },
          {
            label: 'Face approvals',
            icon: 'face',
            route: '/hr/face-attendance/faces',
            permissions: [FACE_REGISTER_PERMISSION, FACE_APPROVE_PERMISSION],
          },
          {
            label: 'Punches & review',
            icon: 'fact_check',
            route: '/hr/face-attendance/punches',
            permissions: [...FACE_PUNCH_VIEW_PERMISSIONS],
          },
          {
            label: 'Work locations',
            icon: 'location_on',
            route: '/hr/face-attendance/locations',
            permissions: [...FACE_ATTENDANCE_VIEW_PERMISSIONS],
          },
          {
            label: 'Policies',
            icon: 'rule',
            route: '/hr/face-attendance/policies',
            permissions: [...FACE_ATTENDANCE_VIEW_PERMISSIONS],
          },
        ],
      },
      {
        label: 'Attendance Management',
        icon: 'schedule',
        route: '/hr/attendance',
        permissions: [EMPLOYEE_MANAGE_PERMISSION],
        children: [
          {
            label: 'Attendance Dashboard',
            icon: 'insights',
            route: '/hr/attendance/dashboard',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Daily Attendance',
            icon: 'today',
            route: '/hr/attendance/daily',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Monthly Muster',
            icon: 'calendar_month',
            route: '/hr/attendance/monthly-muster',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Attendance Exceptions',
            icon: 'report_problem',
            route: '/hr/attendance/exceptions',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Attendance Regularization',
            icon: 'edit_calendar',
            route: '/hr/attendance/regularization',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Shift & Attendance Rules',
            icon: 'rule',
            route: '/hr/attendance/rules',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Attendance Finalization',
            icon: 'verified',
            route: '/hr/attendance/finalization',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
          {
            label: 'Attendance Reports',
            icon: 'assessment',
            route: '/hr/attendance/reports',
            permissions: [EMPLOYEE_MANAGE_PERMISSION],
          },
        ],
      },
      {
        label: 'Leave Management',
        icon: 'event_available',
        route: '/hr/leave/dashboard',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
        // Admin/HR leave admin screens. My Leave lives under My ESS for all roles.
        children: [
          {
            label: 'Leave Dashboard',
            icon: 'insights',
            route: '/hr/leave/dashboard',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Employee Leaves',
            icon: 'groups',
            route: '/hr/leave/employees',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Leave Requests',
            icon: 'fact_check',
            route: '/hr/leave/requests',
            permissions: [...LEAVE_REQUEST_PERMISSIONS],
          },
          {
            label: 'Leave Balance',
            icon: 'account_balance_wallet',
            route: '/hr/leave/balances',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Leave Calendar',
            icon: 'calendar_month',
            route: '/hr/leave/calendar',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Leave Policies',
            icon: 'policy',
            route: '/hr/leave/policies',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Leave Types',
            icon: 'category',
            route: '/hr/leave/types',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Holiday Calendar',
            icon: 'celebration',
            route: '/hr/leave/holidays',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
          {
            label: 'Leave Reports',
            icon: 'assessment',
            route: '/hr/leave/reports',
            permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
          },
        ],
      },
      {
        label: 'Payroll Management',
        icon: 'payments',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS],
        children: [
          {
            label: 'Payroll Dashboard',
            icon: 'insights',
            route: '/hr/payroll/dashboard',
          },
          {
            label: 'Employee Salary Structure',
            icon: 'account_balance',
            route: '/hr/payroll/salary-structure',
          },
          {
            label: 'Salary Components',
            icon: 'category',
            route: '/hr/payroll/components',
          },
          {
            label: 'Salary Templates',
            icon: 'layers',
            route: '/hr/payroll/templates',
          },
          {
            label: 'Payroll Processing',
            icon: 'play_circle',
            route: '/hr/payroll/processing',
          },
          {
            label: 'Payroll Approvals',
            icon: 'fact_check',
            route: '/hr/payroll/approvals',
          },
          {
            label: 'Payslips',
            icon: 'receipt_long',
            route: '/hr/payroll/payslips',
          },
          {
            label: 'Reimbursements & Claims',
            icon: 'request_quote',
            route: '/hr/payroll/claims',
          },
          {
            label: 'Service Engineer TA/DA Management',
            icon: 'two_wheeler',
            route: '/hr/payroll/tada',
          },
          {
            label: 'TA/DA Import',
            icon: 'upload_file',
            route: '/hr/payroll/tada-import',
          },
          {
            label: 'Statutory Compliance',
            icon: 'gavel',
            route: '/hr/payroll/compliance',
          },
          {
            label: 'Payroll Reports',
            icon: 'assessment',
            route: '/hr/payroll/reports',
          },
          {
            label: 'Payroll Settings',
            icon: 'settings',
            route: '/hr/payroll/settings',
          },
        ],
      },
    ],
  },
  {
    label: 'My ESS',
    icon: 'person',
    permissions: [
      ...EMPLOYEE_VIEW_PERMISSIONS,
      'hr.attendance.mark',
      'hr.attendance.view.team',
      ...LEAVE_VIEW_PERMISSIONS,
    ],
    children: [
      {
        label: 'Attendance',
        icon: 'schedule',
        route: '/hr/attendance/mine',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark'],
      },
      {
        label: 'My Attendance Calendar',
        icon: 'calendar_month',
        route: '/hr/attendance/calendar',
        permissions: [...EMPLOYEE_VIEW_PERMISSIONS, 'hr.attendance.mark'],
      },
      {
        label: 'My Punch Logs',
        icon: 'fingerprint',
        route: '/hr/attendance/punch-logs',
        permissions: [
          'hr.attendance.mark',
          'hr.attendance.view.team',
          EMPLOYEE_MANAGE_PERMISSION,
        ],
      },
      {
        label: 'My Regularization',
        icon: 'edit_note',
        route: '/hr/attendance/my-regularization',
        permissions: [
          'hr.attendance.mark',
          'hr.attendance.view.team',
          EMPLOYEE_MANAGE_PERMISSION,
        ],
      },
      {
        label: 'My Leave',
        icon: 'flight',
        route: '/hr/leave/mine',
        permissions: [...LEAVE_VIEW_PERMISSIONS],
      },
    ],
  },
  {
    label: 'My Approvals',
    icon: 'task_alt',
    route: '/hr/attendance/regularization',
    permissions: ['hr.attendance.view.team'],
    // Managers only — Admin/HR use Attendance Regularization under HR Management.
    excludePermissions: [...EMPLOYEE_VIEW_PERMISSIONS],
  },
];
