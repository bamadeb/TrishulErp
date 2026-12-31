"""ORM models for every table, generated from the SQL scripts.

    generated/        one module per schema; never edit (scripts/generate_models.py writes it)
    base.py           Base and the Audited marker

Import models from here: `from trishul_api.db.models import ServiceCall`. To change a model, change
the SQL (a migration) or scripts/model_options.toml and re-run the generator.
"""

# Hand-written until the generator is re-run against the migrated DB (see trk.py).
from trishul_api.db.models import presales as _presales_columns  # noqa: F401  (extends generated tables)
from trishul_api.db.models.access_review import AccessReview
from trishul_api.db.models.accounting import (
    ACCOUNT_ROLES,
    AccountRole,
    BankMatch,
    BankMatchType,
    BankReconciliation,
    BankReconciliationStatus,
    BankStatementImport,
    BankStatementImportStatus,
    CompanyAccount,
    ItemCategoryAccount,
    TaxAccount,
    TaxAccountComponent,
    TaxAccountDirection,
    Voucher,
    VoucherLine,
    VoucherLineEntrySide,
    VoucherStatus,
    VoucherTemplate,
    VoucherTemplateLine,
    VoucherVoucherType,
)
from trishul_api.db.models.asc import ContractVisitDay
from trishul_api.db.models.asset import (
    AssetAmc,
    AssetCategory,
    AssetMaintenance,
    AssetMovement,
    AssetVerification,
    AssetVerificationLine,
)
from trishul_api.db.models.awards import (
    AwardCategory,
    AwardCommittee,
    AwardCommitteeAssignment,
    AwardCommitteeCategory,
    AwardCommitteeMember,
    AwardCommitteeVote,
    AwardNewsletter,
    AwardNomination,
    AwardNotice,
    AwardPolicy,
)
from trishul_api.db.models.base import Audited, Base
from trishul_api.db.models.biometric import (
    BiometricDevice,
    BiometricEmployeeMapping,
    BiometricPunchLog,
    BiometricSyncLog,
)
from trishul_api.db.models.company_document import (
    CompanyDocument,
    DocumentExemption,
    DocumentRequirement,
    DocumentType,
)
from trishul_api.db.models.complaint import Complaint, ComplaintHistory, ComplaintIssueType
from trishul_api.db.models.customer_site import MachineSiteHistory
from trishul_api.db.models.designation_access import DesignationAccess, DesignationAccessKind
from trishul_api.db.models.designation_duty import DesignationDuty
from trishul_api.db.models.employee_code import EmployeeCodeSequence
from trishul_api.db.models.employee_transfer import EmployeeTransfer, EmployeeTransferApproval
from trishul_api.db.models.face_attendance import (
    AttendanceAudit,
    AttendanceChallenge,
    AttendancePolicy,
    AttendancePunch,
    EmployeeAttendanceLocation,
    EmployeeAttendancePolicy,
    EmployeeFace,
    FaceModel,
    WorkLocation,
)
from trishul_api.db.models.former_employees import ExitReason, RehireApproval, RehireRequest
from trishul_api.db.models.generated import *  # noqa: F403
from trishul_api.db.models.generated import __all__ as _generated
from trishul_api.db.models.item_import import ItemImport, ItemImportLine
from trishul_api.db.models.leave import (
    CompOffAuthorization,
    CompOffCredit,
    CompOffLedger,
    LeaveAttendanceClass,
    LeaveBalanceTransaction,
    LeaveEntitlementRun,
    LeavePolicy,
    LeavePolicyAssignment,
    LeavePolicyLine,
    LeaveTypeSetting,
    LeaveWeeklyRestGrant,
)
from trishul_api.db.models.loan import LoanApplication
from trishul_api.db.models.machine import MachineEngineer
from trishul_api.db.models.machine_cover import MachineFinance, MachineInsurance
from trishul_api.db.models.machine_warranty import WarrantyType
from trishul_api.db.models.payroll_payment import PayrollPayment, PayrollPaymentBatch
from trishul_api.db.models.planned_service_change import PlannedServiceAction, PlannedServiceChange
from trishul_api.db.models.presales import LeadFeedback, OpportunityItem
from trishul_api.db.models.price_import import ItemPriceHistory, PriceImport, PriceImportLine
from trishul_api.db.models.rating import (
    EntityRating,
    PerformanceRating,
    PerformanceRule,
    RatingAssessment,
    RatingCriterion,
    RatingHistory,
    TaskCategory,
    TaskType,
)
from trishul_api.db.models.reporting import ReportingAssignment
from trishul_api.db.models.salary_template import (
    SalaryTemplate,
    SalaryTemplateAssignment,
    SalaryTemplateDesignation,
    SalaryTemplateGrade,
    SalaryTemplateLine,
)
from trishul_api.db.models.storage import (
    BinMove,
    BinMoveLine,
    BinMoveType,
    ItemStorageRule,
    ScanLog,
    ScanResolvedType,
    StockCountBin,
    StorageRack,
    StorageRackType,
)
from trishul_api.db.models.tada_rate import TadaRate
from trishul_api.db.models.trk import (
    TrackableActivity,
    TrackableActivityModule,
    TrkGpsDiagnosticEventType,
    TrkManualTravel,
    TrkTrackingConfig,
    TrkTrip,
    TrkTripDistanceAdjustment,
    TrkTripGpsDiagnostic,
    TrkTripGpsPoint,
    TrkTripStatusMaster,
    TrkTripTypeMaster,
    TrkTripVehicleTypeMaster,
)

__all__ = [
    "AccessReview",
    "ACCOUNT_ROLES",
    "AccountRole",
    "BankMatch",
    "BankMatchType",
    "BankReconciliation",
    "BankReconciliationStatus",
    "BankStatementImport",
    "BankStatementImportStatus",
    "CompanyAccount",
    "ItemCategoryAccount",
    "TaxAccount",
    "TaxAccountComponent",
    "TaxAccountDirection",
    "Voucher",
    "VoucherLine",
    "VoucherLineEntrySide",
    "VoucherStatus",
    "VoucherTemplate",
    "VoucherTemplateLine",
    "VoucherVoucherType",
    "AttendanceAudit",
    "AttendanceChallenge",
    "AttendancePolicy",
    "AttendancePunch",
    "Audited",
    "Base",
    "BiometricDevice",
    "BiometricEmployeeMapping",
    "BiometricPunchLog",
    "BiometricSyncLog",
    "Complaint",
    "ComplaintHistory",
    "CompOffAuthorization",
    "CompOffCredit",
    "CompOffLedger",
    "ComplaintIssueType",
    "ContractVisitDay",
    "EmployeeAttendanceLocation",
    "EmployeeAttendancePolicy",
    "EmployeeFace",
    "FaceModel",
    "LeaveAttendanceClass",
    "LeaveBalanceTransaction",
    "LeaveEntitlementRun",
    "LeavePolicy",
    "LeavePolicyAssignment",
    "LeavePolicyLine",
    "LeaveTypeSetting",
    "LeaveWeeklyRestGrant",
    "AwardCategory",
    "AwardCommittee",
    "AwardCommitteeAssignment",
    "AwardCommitteeCategory",
    "AwardCommitteeMember",
    "AwardCommitteeVote",
    "AwardNewsletter",
    "AwardNotice",
    "AwardNomination",
    "AwardPolicy",
    "AssetAmc",
    "AssetCategory",
    "AssetMaintenance",
    "AssetMovement",
    "AssetVerification",
    "AssetVerificationLine",
    "CompanyDocument",
    "DocumentExemption",
    "DocumentRequirement",
    "DocumentType",
    "LoanApplication",
    "ItemImport",
    "ItemImportLine",
    "ItemPriceHistory",
    "MachineEngineer",
    "MachineFinance",
    "MachineInsurance",
    "MachineSiteHistory",
    "TadaRate",
    "PayrollPayment",
    "PayrollPaymentBatch",
    "PlannedServiceAction",
    "PlannedServiceChange",
    "PriceImport",
    "PriceImportLine",
    "ReportingAssignment",
    "DesignationAccess",
    "DesignationAccessKind",
    "DesignationDuty",
    "SalaryTemplate",
    "BinMove",
    "BinMoveLine",
    "StockCountBin",
    "BinMoveType",
    "ItemStorageRule",
    "ScanLog",
    "ScanResolvedType",
    "StorageRack",
    "StorageRackType",
    "SalaryTemplateAssignment",
    "SalaryTemplateDesignation",
    "SalaryTemplateGrade",
    "SalaryTemplateLine",
    "TrackableActivity",
    "TrackableActivityModule",
    "TrkGpsDiagnosticEventType",
    "TrkManualTravel",
    "TrkTrackingConfig",
    "TrkTrip",
    "TrkTripDistanceAdjustment",
    "TrkTripGpsDiagnostic",
    "TrkTripGpsPoint",
    "TrkTripStatusMaster",
    "TrkTripTypeMaster",
    "TrkTripVehicleTypeMaster",
    "WarrantyType",
    "WorkLocation",
    "EntityRating",
    "LeadFeedback",
    "OpportunityItem",
    "PerformanceRating",
    "RatingAssessment",
    "PerformanceRule",
    "RatingCriterion",
    "RatingHistory",
    "TaskCategory",
    "TaskType",
    "EmployeeTransfer",
    "EmployeeTransferApproval",
    "ExitReason",
    "RehireRequest",
    "RehireApproval",
    *_generated,
]
