from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel

LeadImportRowStatus = Literal["Ready", "Imported", "Skipped", "Error"]


class LeadImportRow(ApiModel):
    row_number: int = Field(description="The row in the file (the header is row 1 or later).")
    prospect_name: str | None
    phone: str | None
    status: LeadImportRowStatus
    lead_no: str | None = Field(None, description="Set once the lead has been created.")
    messages: list[str] = Field(description="Why the row was skipped or refused.")
    warnings: list[str] = Field(description="Things that were not matched and were left out or kept as text.")


class LeadImportResult(ApiModel):
    dry_run: bool = Field(description="True: nothing was saved, this is a preview.")
    file_name: str
    total_rows: int
    ready: int = Field(description="Rows that can be (dry run) or were (applied) imported.")
    skipped: int
    errors: int
    feedback_remarks: int = Field(description="Dated feedback remarks that come with the ready rows.")
    notes: list[str]
    rows: list[LeadImportRow]
