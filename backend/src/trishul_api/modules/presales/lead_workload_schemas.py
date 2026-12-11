from pydantic import Field

from trishul_api.common.schemas import ApiModel


class LeadWorkloadItem(ApiModel):
    employee_id: int
    name: str
    branch_name: str | None
    open_leads: int = Field(description="Leads that are New, Contacted or Qualified.")
    not_contacted: int = Field(description="Of those, leads still New: nobody has contacted the prospect yet.")
    new_last_7_days: int = Field(description="Open leads captured in the last 7 days.")
    overdue_follow_ups: int = Field(description="Open leads whose next follow-up date has passed.")
    open_deals: int
    activities_today: int = Field(description="Visits, calls and tasks planned for today and not done yet.")
    is_lightest: bool = Field(description="The fewest open leads of the people listed.")
