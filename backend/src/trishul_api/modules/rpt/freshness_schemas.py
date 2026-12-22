"""Data freshness: records that have stopped moving, and data feeds that have gone quiet."""

from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, UtcDateTime

FreshnessModule = Literal["Service", "Pre-sales"]
StaleRecordType = Literal["Service call", "Lead", "Deal", "Activity"]
FeedSource = Literal["Jobs service", "Biometric device", "Trip GPS"]
FeedHealth = Literal["OK", "Late", "Silent", "Never", "Off", "Unknown"]


class FreshnessCheck(ApiModel):
    """One rule and how many records break it now."""

    code: str
    module: FreshnessModule
    label: str
    rule: str = Field(description="The rule in words, with its threshold.")
    count: int
    unowned: int = Field(description="Of those, records with no responsible person.")


class StaleRecord(ApiModel):
    """A record that breaks a freshness rule: when it last moved, who touched it last and who should act."""

    check: str = Field(description="FreshnessCheck.code")
    module: FreshnessModule
    record_type: StaleRecordType
    record_id: int = Field(description="Id of the record to open (service call, lead, deal or activity).")
    record_no: str
    subject: str = Field(description="Customer or prospect.")
    status: str
    branch_name: str | None
    last_updated_at: UtcDateTime | None = Field(description="Last change to the record itself.")
    last_updated_by: str | None
    idle_since: UtcDateTime = Field(description="Since when nothing has happened, as the rule measures it.")
    idle_hours: int
    responsible_employee_id: int | None
    responsible_name: str | None = Field(description="Blank when nobody owns the record.")


class FeedStatus(ApiModel):
    """A source of data the system expects to hear from regularly."""

    source: FeedSource
    name: str
    last_received_at: UtcDateTime | None
    health: FeedHealth
    detail: str
    responsible: str = Field(description="Person, or the role that looks after this feed.")


class DataFreshness(ApiModel):
    """Sections are present only for users whose permissions cover them."""

    generated_at: UtcDateTime
    service: bool = Field(description="The Service checks were run (the user can see service calls).")
    presales: bool = Field(description="The Pre-sales checks were run (the user can see leads, deals or activities).")
    checks: list[FreshnessCheck] = Field(description="Every check run, including those with nothing found.")
    records: list[StaleRecord] = Field(description="Longest idle first, at most 500.")
    records_truncated: bool = Field(description="More records broke the rules than are listed.")
    feeds: list[FeedStatus] | None = Field(description="Null when the user may not see any feed.")
