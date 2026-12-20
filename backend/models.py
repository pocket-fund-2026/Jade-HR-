from datetime import date, datetime, time
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class LoginRequest(BaseModel):
    employee_code: str
    password: str

    @field_validator("employee_code")
    @classmethod
    def _strip_code(cls, v: str) -> str:
        # Pasted/autofilled codes often carry stray spaces, which used to count as a failed attempt.
        v = v.strip()
        if len(v) > 64:
            raise ValueError("employee_code too long")
        return v

    @field_validator("password")
    @classmethod
    def _cap_password(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("password too long")  # bcrypt's limit; a clean 422 instead of a crash
        return v


class BootstrapAdminRequest(BaseModel):
    employee_code: str
    first_name: str
    last_name: str = ""
    password: str


class EmployeeCreate(BaseModel):
    employee_code: str = ""  # blank -> next free ID
    first_name: str
    last_name: str = ""
    designation: str = ""
    department: str = ""
    location: str = "Madhu Estate, Mumbai"
    date_of_joining: Optional[date] = None
    basic: float = 0
    hra: float = 0
    conveyance: float = 0
    other_allowance: float = 0
    monthly_bonus: float = 0
    retention: float = 0
    incentive: float = 0
    standard_hours_per_day: float = 8
    weekly_off_day: int = 6  # 0=Mon .. 6=Sun
    phone: str = ""
    email: str = ""
    role: str = "employee"
    requires_selfie_checkin: bool = False
    market_visit_checkin_enabled: bool = False
    market_visit_checkout_enabled: bool = False
    leave_approver_id: Optional[str] = None
    employee_category: str = "factory_retail"
    standard_working_days_per_month: Optional[float] = None
    is_intern: bool = False
    ot_applicable: bool = True
    standing_loan_emi: float = 0
    password: str = ""  # blank -> auto-generated temporary password


class EmployeeUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    designation: Optional[str] = None
    department: Optional[str] = None
    location: Optional[str] = None
    date_of_joining: Optional[date] = None
    basic: Optional[float] = None
    hra: Optional[float] = None
    conveyance: Optional[float] = None
    other_allowance: Optional[float] = None
    monthly_bonus: Optional[float] = None
    retention: Optional[float] = None
    incentive: Optional[float] = None
    standard_hours_per_day: Optional[float] = None
    weekly_off_day: Optional[int] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    requires_selfie_checkin: Optional[bool] = None
    market_visit_checkin_enabled: Optional[bool] = None
    market_visit_checkout_enabled: Optional[bool] = None
    leave_approver_id: Optional[str] = None
    employee_category: Optional[str] = None
    standard_working_days_per_month: Optional[float] = None
    is_intern: Optional[bool] = None
    ot_applicable: Optional[bool] = None
    ot_ceiling_exempt: Optional[bool] = None  # pay OT even above the OT_ELIGIBLE_GROSS_CEILING (sql/113)
    standing_loan_emi: Optional[float] = None
    password: Optional[str] = None
    # Bookkeeping written only by employee_roster_sync.py — see routers/employees.py.
    roster_last_seen_at: Optional[datetime] = None
    roster_unmatched_streak: Optional[int] = None


class BiometricPunch(BaseModel):
    EmployeeCode: str
    LogDate: str  # "yyyy-MM-dd HH:MM:SS"
    SerialNumber: str = ""
    PunchDirection: str = ""


class HrDisputeEntry(BaseModel):
    date: date
    issue_type: str = "both"
    claimed_in: Optional[time] = None
    claimed_out: Optional[time] = None
    claimed_out_date: Optional[date] = None
    note: str = ""  # anything written beside this day on the register


class HrFileDisputes(BaseModel):
    """HR files attendance disputes for someone else from a paper register / notes (disputes.manage)."""
    employee_code: str
    reason: str
    delay_reason: str
    entries: list[HrDisputeEntry]
    notify_manager: bool = True


class AttachmentIn(BaseModel):
    kind: str                     # image | cctv
    path: str                     # storage path returned by the upload step
    filename: str | None = None
    content_type: str | None = None
    taken_at: datetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    footage_time: str | None = None   # CCTV: the time shown on the footage, typed by the uploader
    note: str | None = None


class DisputeCreate(BaseModel):
    date: date
    issue_type: str  # missed_clock_in | missed_clock_out | both | late_coming | weekly_off | other
    claimed_in: Optional[time] = None
    claimed_out: Optional[time] = None
    reason: str
    # Required — a photo of the physical attendance register (or other
    # supporting evidence) must be attached; no default, so a request that
    # omits it is rejected by Pydantic before it reaches the handler.
    photo_path: str = ""   # optional since 2026-12-20: proof can be a CCTV clip or a geotag instead (dispute_rules.py)
    photo_filename: Optional[str] = None
    # What proof is being given: cctv | selfie | geotag. Required for missed-punch and late disputes.
    proof_kind: str = ""
    # Leave disputes only: worked | holiday | manager_approved | comp_off (see dispute_rules.LEAVE_OUTCOMES)
    leave_outcome: str = ""
    # Required, in detail, when the dispute is filed more than a day after the day it is about.
    delay_reason: str = ""
    # Night work: the clock-out may fall on a later date than the clock-in (the dispute's own date).
    claimed_out_date: Optional[date] = None
    # Extra evidence filed with the dispute: more photos and/or CCTV clips (see routers/disputes.py AttachmentIn).
    attachments: list[AttachmentIn] = []


class DisputePhotoUpload(BaseModel):
    filename: str
    content_base64: str  # may be a data: URL or raw base64
    content_type: str = "application/octet-stream"


class DisputeResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""
    # Admin can adjust the claimed times before approving.
    first_in: Optional[time] = None
    last_out: Optional[time] = None
    status_override: str = "present"  # present | absent | half_day | weekoff
    last_out_date: Optional[date] = None  # night work: clock-out date when later than the dispute's date


class AttendanceOverrideUpsert(BaseModel):
    """Direct correction of one employee/date's attendance from the
    Attendance Report — distinct from DisputeResolve (which only fires off
    an employee-filed dispute); this lets HR fix a record HR itself noticed
    was wrong, with no dispute required."""
    date: date
    status_override: str  # present | absent | half_day
    first_in: Optional[time] = None
    last_out: Optional[time] = None
    # True when last_out is on the NEXT calendar day (finished after midnight).
    last_out_next_day: bool = False
    note: str = ""
    # v3 doc §6/§17 — missed-punch verification source. There's no CCTV feed
    # integration here; this just records HOW HR established the time being
    # entered, distinct from an ordinary correction with no such backing.
    verification_source: Optional[str] = None  # "cctv" | "system_correction" | "other"


class AttendanceImportRow(BaseModel):
    employee_code: str
    date: date
    status_override: str = "present"  # present | absent | half_day | weekoff
    first_in: Optional[time] = None
    last_out: Optional[time] = None
    note: str = "Bulk import"


class AttendanceImportRequest(BaseModel):
    rows: list[AttendanceImportRow]


class SalaryImportRow(BaseModel):
    employee_code: str
    basic: float = 0
    hra: float = 0
    conveyance: float = 0
    other_allowance: float = 0
    incentive: float = 0


class SalaryImportRequest(BaseModel):
    rows: list[SalaryImportRow]
    # Effective date of the salary structure written for each employee.
    # Defaults to the 1st of the current month (or the date of joining, if later).
    effective_date: Optional[date] = None


class ReportingManagerImportRow(BaseModel):
    employee_code: str
    manager_employee_code: str


class ReportingManagerImportRequest(BaseModel):
    rows: list[ReportingManagerImportRow]


class ReportingManagerChange(BaseModel):
    employee_id: str
    manager_id: Optional[str] = None  # None clears the reporting manager


class ReportingManagerSaveRequest(BaseModel):
    changes: list[ReportingManagerChange]


class StatutoryFlagsImportRow(BaseModel):
    employee_code: str
    pf_applicable: bool = False
    eps_applicable: bool = False
    esic_applicable: bool = False
    pt_applicable: bool = False
    lwf_applicable: bool = False


class StatutoryFlagsImportRequest(BaseModel):
    rows: list[StatutoryFlagsImportRow]


class LeaveRequestCreate(BaseModel):
    leave_type: str  # paid | unpaid | other | paternity | maternity | compassionate | comp_off | half_day
    start_date: date
    end_date: date
    reason: str
    half_day_session: str | None = None  # half_day only: 'first' | 'second'
    # Set only when HR is filing on an employee's behalf (requires
    # leave.manage) — e.g. a documented Red Card exception, since the
    # employee's own self-service submission is blocked in that case.
    # Omitted/None for the normal self-service path.
    employee_id: str | None = None
    # Optional proof of approval (e.g. a screenshot of the manager's OK).
    # Uploaded first via POST /api/leave-requests/upload; never required.
    attachment_path: str | None = None
    attachment_filename: str | None = None


class LeaveResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""


class PayslipApprovalCreate(BaseModel):
    period_year: int
    period_month: int  # 1-12


class PayslipApprovalResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""


class SelfieCheckinRequest(BaseModel):
    photo_base64: str  # may be a data: URL or raw base64
    # Evidence stamp, all optional so older app versions keep working: where the phone says it is, and its own clock.
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy_m: Optional[float] = None
    device_time: Optional[datetime] = None


class MarketVisitCreate(BaseModel):
    photo_base64: str  # may be a data: URL or raw base64
    latitude: float
    longitude: float
    accuracy: float | None = None
    visit_type: str = "check_in"  # "check_in" | "check_out"
    # Where the check-in is (sql/093). Optional so older clients keep working.
    place_type: str = "market"  # market | store | factory | office | other
    place: str = ""  # e.g. the store name


class MarketVisitResolve(BaseModel):
    action: str  # "approve" | "reject"
    note: str = ""


class PermissionUpdate(BaseModel):
    hr_can_access: bool


class BulkOverrideRequest(BaseModel):
    employee_ids: list[str]
    permission_key: str
    granted: bool


class HolidayCreate(BaseModel):
    holiday_date: date
    description: str
    day_type: str = "closed"  # closed | day_off | open_statutory | open_till_4pm | open_normal | anniversary
    remarks: str = ""
    location: Optional[str] = None  # None = all locations; a city name; or "HQ" (Madhu Estate, Mumbai only)
    close_time: Optional[time] = None


class ForgotPasswordRequest(BaseModel):
    employee_code: str

    @field_validator("employee_code")
    @classmethod
    def _strip_code(cls, v: str) -> str:
        return v.strip()


class MagicLinkRequest(BaseModel):
    identifier: str  # employee code or email address

    @field_validator("identifier")
    @classmethod
    def _strip_identifier(cls, v: str) -> str:
        return v.strip()


class MagicLinkVerify(BaseModel):
    token: str


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


class PasswordReset(BaseModel):
    password: str


class PasswordChange(BaseModel):
    current_password: str = ""
    new_password: str


class CompOffGrant(BaseModel):
    employee_id: str
    earned_date: date
    units: float  # 0.5 or 1.0
    hours_worked: float = Field(gt=0, le=24)


class AIPCreate(BaseModel):
    """Policy v3 §15 — Attendance Improvement Plan. Dormant until v3 activates
    (see LATE_POLICY_V3_EFFECTIVE) but the request/close workflow itself is
    just record-keeping and safe to expose now."""
    employee_id: str
    duration_days: int  # 30 or 60 per the doc
    start_date: date
    notes: str = ""


class AIPClose(BaseModel):
    status: str  # "passed" | "failed"
    notes: str = ""


class WFHRequestCreate(BaseModel):
    start_date: date
    end_date: date
    reason: str


class WFHResolve(BaseModel):
    action: str  # "approve" | "reject"
    note: str = ""


class WFHCompletionConfirm(BaseModel):
    confirmed: bool
    note: str = ""


class LeaveLedgerEntryCreate(BaseModel):
    employee_id: str
    leave_type: str
    transaction_type: str  # credit | debit | adjustment | auto_credit
    amount: float  # signed — positive credits, negative debits
    remarks: str = ""
    entry_date: date


class UDFEntry(BaseModel):
    udf_name: str = ""
    udf_value: str = ""


class EmployeeProfileUpdate(BaseModel):

    @model_validator(mode="before")
    @classmethod
    def _blank_to_none(cls, data):
        """The edit form sends "" for an emptied number/date/yes-no box; that used to fail validation and the whole
        save (PF limit, VPF, PT amount, dates) with it. Treat a blank as 'not set' for every non-text field."""
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for name, field in cls.model_fields.items():
            if out.get(name) == "" and "str" not in str(field.annotation):
                out[name] = None
        return out

    # Personal
    gender: Optional[str] = None
    father_name: Optional[str] = None
    mother_name: Optional[str] = None
    spouse_name: Optional[str] = None
    blood_group: Optional[str] = None
    insurance: Optional[str] = None
    old_employee_code: Optional[str] = None
    highest_qualification: Optional[str] = None
    employee_type: Optional[str] = None
    aadhar_no: Optional[str] = None
    nationality: Optional[str] = None
    pan_no: Optional[str] = None
    marital_status: Optional[str] = None
    aadhar_card_path: Optional[str] = None
    pan_card_path: Optional[str] = None

    # Official
    company: Optional[str] = None
    sub_department: Optional[str] = None
    grade: Optional[str] = None
    category: Optional[str] = None
    level: Optional[str] = None
    cost_center: Optional[str] = None
    unit: Optional[str] = None
    shift_roster: Optional[str] = None
    shift_category: Optional[str] = None
    holiday_group: Optional[str] = None
    shift_group: Optional[str] = None
    time_slot: Optional[str] = None
    # Only meaningful when time_slot == "Flexible" — see sql/068 for why.
    flexible_reference_time_slot: Optional[str] = None
    saturday_extended_hours: Optional[bool] = None
    ess_role: Optional[str] = None
    head_of_department: Optional[bool] = None
    reporting_to: Optional[str] = None
    reporting_to_id: Optional[str] = None  # actual employee reference — also grants leave-approval rights
    reporting_to_email: Optional[str] = None  # for the work-absence form's approver notification, may not have a jade-hr login

    # Dates
    date_of_birth: Optional[date] = None
    probation_completion_date: Optional[date] = None
    confirmation_date: Optional[date] = None
    last_promotion_date: Optional[date] = None
    next_promotion_date: Optional[date] = None
    gratuity_date: Optional[date] = None
    transfer_date: Optional[date] = None
    marriage_date: Optional[date] = None
    retirement_date: Optional[date] = None
    contract_start_date: Optional[date] = None
    contract_end_date: Optional[date] = None
    last_reappointment_date: Optional[date] = None
    last_exit_date_rejoinee: Optional[date] = None
    scheduled_exit_date: Optional[date] = None
    exit_date: Optional[date] = None
    settlement_date: Optional[date] = None
    reason_of_leaving: Optional[str] = None
    employee_status: Optional[str] = None

    # Communication
    emergency_contact_no: Optional[str] = None
    personal_email_id: Optional[str] = None
    current_address: Optional[str] = None
    permanent_address: Optional[str] = None
    additional_contact_1_name: Optional[str] = None
    additional_contact_1_phone: Optional[str] = None
    additional_contact_2_name: Optional[str] = None
    additional_contact_2_phone: Optional[str] = None
    freeze_salary: Optional[bool] = None
    freeze_reason: Optional[str] = None
    mobile_punch: Optional[bool] = None
    mobile_punch_remarks: Optional[str] = None
    is_remarks_mandatory: Optional[bool] = None
    geo_location_selection: Optional[bool] = None
    geo_fencing: Optional[bool] = None
    system_punch: Optional[bool] = None
    sequential_punch_only: Optional[bool] = None

    # Job Profile
    job_profile: Optional[str] = None
    job_description: Optional[str] = None

    # Compliances
    pf_registration: Optional[str] = None
    pf_applicable: Optional[bool] = None
    pf_no: Optional[str] = None
    eps_applicable: Optional[bool] = None
    uan_no: Optional[str] = None
    epf_join_date: Optional[date] = None
    eps_join_date: Optional[date] = None
    pf_gross_limit: Optional[float] = None
    eps_exit_date: Optional[date] = None
    vpf_amount: Optional[float] = None
    esic_registration: Optional[str] = None
    esic_applicable: Optional[bool] = None
    esic_no: Optional[str] = None
    dispensary_name: Optional[str] = None
    pt_registration: Optional[str] = None
    pt_applicable: Optional[bool] = None
    pt_monthly_amount: Optional[float] = None  # fixed PT per month; None = state rule
    lwf_registration: Optional[str] = None
    lwf_applicable: Optional[bool] = None
    payment_mode: Optional[str] = None
    bank_name: Optional[str] = None
    bank_account_no: Optional[str] = None
    bank_ifsc: Optional[str] = None

    # Other Details
    identification_mark: Optional[str] = None
    is_senior_citizen: Optional[bool] = None
    is_super_senior_citizen: Optional[bool] = None
    severe_disability: Optional[bool] = None
    severe_disability_details: Optional[str] = None
    additional_info: Optional[str] = None

    # Authorization — used when generating letters/documents for this employee
    signatory_name: Optional[str] = None
    signatory_designation: Optional[str] = None
    signatory_email: Optional[str] = None
    approver_name: Optional[str] = None
    approver_email: Optional[str] = None

    # User Defined Fields — full list, replaces existing rows on save
    udfs: Optional[list[UDFEntry]] = None


class SalaryStructureSave(BaseModel):
    effective_date: date

    # Manual Entry (Prorata)
    me_basic: float = 0
    me_hra: float = 0
    me_conv: float = 0
    me_other_allow: float = 0
    me_monthly_bonus: float = 0
    me_retention: float = 0
    me_incentive: float = 0

    # Earning (Calculated)
    earn_basic: float = 0
    earn_hra: float = 0
    earn_conv: float = 0
    earn_other_allow: float = 0
    earn_ot_amt: float = 0
    earn_arrear: float = 0
    earn_bonus: float = 0
    earn_leave_encash: float = 0
    earn_monthly_bonus: float = 0
    earn_performance_linked_pay: float = 0
    earn_retention: float = 0
    earn_incentive: float = 0
    earn_ctc: float = 0
    earn_total_arr: float = 0

    # Deductions (Calculated)
    ded_pf: float = 0
    ded_pt: float = 0
    ded_vpf: float = 0
    ded_esic: float = 0
    ded_tds: float = 0
    ded_loan: float = 0
    ded_advance: float = 0
    ded_loan_int: float = 0
    ded_lwf: float = 0
    ded_other_ded: float = 0
    ded_salary_advance: float = 0
    ded_pf_arrear: float = 0

    # Others (Calculated)
    oth_pt_wages: float = 0
    oth_lwf_wages: float = 0
    oth_eps_wages: float = 0
    oth_eps: float = 0
    oth_epf: float = 0
    oth_edli_charges: float = 0
    oth_pf_admin_charges: float = 0
    oth_edli_admin_charges: float = 0
    oth_esic_wages: float = 0
    oth_esic_employer: float = 0
    oth_pf_wages: float = 0
    oth_edli_wages: float = 0

    salary_remarks: str = ""


class TaxDeclarationSave(BaseModel):
    financial_year: str  # e.g. '2026-27'
    regime: str = "new"  # old | new — new is the statutory default (Sec 115BAC)
    rent_paid_annual: float = 0
    landlord_pan: str = ""
    section_80c: float = 0
    section_80d: float = 0
    home_loan_interest: float = 0
    other_deductions: float = 0


class LetterTemplateUpdate(BaseModel):
    title: str
    body: str
    field_order: Optional[list[str]] = None   # only sent when HR re-ordered the input fields


class LetterTemplateCreate(BaseModel):
    title: str
    body: str
    letter_type: Optional[str] = None  # slug — derived from title if omitted


class ClauseCondition(BaseModel):
    field: str  # a letter form field key, e.g. department, location, ctc
    op: str  # eq | neq | in | contains | gt | gte | lt | lte
    value: str = ""


class LetterClauseIn(BaseModel):
    title: str = ""
    body: str = ""
    conditions: list[ClauseCondition] = []  # all must match for the clause to auto-apply
    letter_type: Optional[str] = None  # None = available on every letter
    default_on: bool = False
    sort_order: int = 0


class LetterGenerateRequest(BaseModel):
    letter_type: str
    employee_id: Optional[str] = None
    field_values: dict[str, str] = {}
    # Per-person clauses picked/edited/written in the generator.
    clauses: list[LetterClauseIn] = []
    # HR edited the whole letter by hand: this text is issued as-is instead of the rendered template.
    rendered_body: Optional[str] = None


class LetterBodyEdit(BaseModel):
    rendered_body: str


class LetterEmailRequest(BaseModel):
    to: str
    cc: list[str] = []
    subject: str
    message: str = ""
    # Optional client-rendered PDF of the letter (base64, no data: prefix) —
    # the exact page HR previewed, attached alongside the inline HTML copy.
    pdf_base64: Optional[str] = None
    pdf_filename: Optional[str] = None


class OnboardingUpload(BaseModel):
    filename: str
    content_base64: str  # may be a data: URL or raw base64
    content_type: str = "application/octet-stream"


class EmployeeDocumentUpload(BaseModel):
    filename: str
    content_base64: str  # may be a data: URL or raw base64
    content_type: str = "application/octet-stream"
    doc_type: str  # aadhar | pan


class OnboardingFieldIn(BaseModel):
    label: str
    field_type: str = "text"  # text | textarea | number | date | select | checkbox | file
    options: list[str] = []
    required: bool = False
    section: str = "Additional Details"
    help_text: str = ""
    sort_order: int = 0
    is_active: bool = True
    hr_only: bool = False  # filled in by HR on the submission, not asked on the public form


class OnboardingLocationIn(BaseModel):
    value: str
    address: str = ""
    is_hq: bool = False
    sort_order: int = 0
    is_active: bool = True


class OnboardingSubmissionCreate(BaseModel):
    # Answers to HR-defined extra fields, keyed by field_key (see hr_onboarding_fields).
    custom_values: dict[str, Any] = {}

    # Personal
    full_name: str
    date_of_birth: Optional[date] = None
    mobile: str = ""
    emergency_contact_no: str = ""
    email: str = ""

    # Permanent address, as 4 lines (flat/house, road/street, landmark/area,
    # city-pin-country) matching the source form.
    address_line1: str = ""
    address_line2: str = ""
    address_line3: str = ""
    address_line4: str = ""
    # Current address (sql/114). current_same_as_permanent copies the permanent lines on the server.
    current_address_line1: str = ""
    current_address_line2: str = ""
    current_address_line3: str = ""
    current_address_line4: str = ""
    current_same_as_permanent: bool = False

    # Employment
    date_of_joining: Optional[date] = None
    is_fresher: bool = False
    designation: str = ""
    department: str = ""
    kra: str = ""
    requires_personal_email: bool = False
    requires_oms_login: bool = False
    place_of_work: str = ""
    timings_and_days: str = ""

    # Bank
    bank_name: str = ""
    bank_account_no: str = ""
    bank_ifsc: str = ""

    # Documents — *_path fields are storage paths returned by
    # POST /api/onboarding/upload, not raw file data.
    aadhar_no: str = ""
    aadhar_front_path: str = ""
    aadhar_back_path: str = ""
    pan_no: str = ""
    pan_card_path: str = ""
    salary_slip_paths: list[str] = []
    photo_path: str = ""
    resume_path: str = ""
    date_of_offer_letter: Optional[date] = None

    # Compensation
    basic: float = 0
    hra: float = 0
    conveyance: float = 0
    other_allowance: float = 0
    monthly_ctc: float = 0

    # Authorization
    signatory_name: str = ""
    signatory_designation: str = ""
    signatory_email: str = ""
    approver_name: str = ""
    approver_email: str = ""
    signature_confirmed: bool = False


class OnboardingResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""
    # Official details HR confirms at approval (prefilled from the candidate's offer letter); blank keeps what the form had.
    company: Optional[str] = None
    department: Optional[str] = None
    designation: Optional[str] = None
    reporting_to_id: Optional[str] = None
    # Shift length per day: 8, 8.5 or 9 (from the offer letter hours); blank keeps the 8 default.
    standard_hours_per_day: Optional[float] = None
    # Required for action == "approve" — employee_code must match the
    # biometric device code assigned to this joinee (an external, physical
    # process this form doesn't drive), password is their initial login.
    employee_code: Optional[str] = None
    password: Optional[str] = None
    employee_category: str = "factory_retail"  # corporate | factory_retail | intern (preset: factory_retail + is_intern + intern shift)
    # Optional overrides set in the approve dialog, for any category (interns included).
    # time_slot: a registered shift label (or "Flexible"); blank keeps the category default.
    # pay: monthly basic/hra/conveyance/other_allowance; needs salary.edit, blank keeps the form's figures.
    time_slot: Optional[str] = None
    pay: Optional[dict] = None


class LumpsumSave(BaseModel):
    """The Lumpsum Report's editable one-off line items for a specific pay
    period — a subset of SalaryStructureSave. TDS isn't included: it's
    computed from the employee's Tax Declaration (see tds.py), not a manual
    salary-structure entry, so it's read-only in that report."""

    period_year: int
    period_month: int
    earn_arrear: float = 0
    earn_bonus: float = 0
    earn_leave_encash: float = 0
    earn_performance_linked_pay: float = 0
    ded_loan_int: float = 0
    ded_other_ded: float = 0
    ded_salary_advance: float = 0
    ded_pf_arrear: float = 0


class AbsenceUpload(BaseModel):
    filename: str
    content_base64: str  # may be a data: URL or raw base64
    content_type: str = "application/octet-stream"


class AbsenceRequestCreate(BaseModel):
    department: str = ""
    start_date: date
    end_date: date
    number_of_days: float
    details: str
    approver_name: str
    approver_email: str
    attachment_path: Optional[str] = None
    attachment_filename: Optional[str] = None
    # Optional punch times for night work; the out date may be later than the in date.
    punch_in_date: Optional[date] = None
    punch_in_time: Optional[time] = None
    punch_out_date: Optional[date] = None
    punch_out_time: Optional[time] = None
    save_approver: bool = True  # persist approver_name/email onto the employee's profile for next time


class AbsenceResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""


class SalaryHoldUpdate(BaseModel):
    salary_hold: bool
    reason: str = ""


class ExitInitiate(BaseModel):
    employee_id: str
    resignation_date: date
    last_working_day: date
    # Per-exit sign-off owners chosen by HR: [{"row_department": "Admin", "owner": "14027 or name@jadecouture.com"}].
    # A row left out keeps its standing owner.
    signers: list[dict] = []


class ExitSignersUpdate(BaseModel):
    signers: list[dict] = []  # same shape; an empty "owner" puts that row back to its standing owner


class LeaverAlert(BaseModel):
    employee_ids: list[str]


class ExitDatesUpdate(BaseModel):
    resignation_date: Optional[date] = None
    last_working_day: Optional[date] = None


class ExitAssetUpdate(BaseModel):
    system_no: Optional[str] = None
    monitor_returned: Optional[bool] = None
    keyboard_returned: Optional[bool] = None
    mouse_returned: Optional[bool] = None
    system_password_reset: Optional[bool] = None
    email_password_reset: Optional[bool] = None


class ExitChecklistItemUpdate(BaseModel):
    status: str  # pending | completed
    signed_by: str = ""
    notes: str = ""


class ExitInterviewSubmit(BaseModel):
    reasons_for_leaving: list[str] = []
    reason_other: str = ""
    role_feedback: str = ""
    management_feedback: str = ""
    work_environment_feedback: str = ""
    retention_insight: str = ""
    would_rejoin: str = ""
    would_recommend: str = ""
    interviewee_signature: str = ""
    interviewer_signature: str = ""


class LoanRequestCreate(BaseModel):
    department: str = ""
    amount: float
    reason: str
    repayment_months: int = 1
    guarantor_name: str = ""
    guarantor_employee_code: str = ""
    guarantor_details: str = ""
    pdc_details: str = ""


class LoanTermsUpdate(BaseModel):
    """Edit one employee's running loan. emi omitted -> worked out from the terms."""
    loan_principal: float = 0
    loan_interest_rate: float = 0  # % per year, reducing balance
    loan_tenure_months: int = 0
    loan_start_date: Optional[str] = None
    loan_note: str = ""
    emi: Optional[float] = None


class InternLedgerEntry(BaseModel):
    employee_id: Optional[str] = None
    transaction_type: str = "credit"  # credit | debit | adjustment
    amount: float  # signed days: + adds, - removes
    remarks: str = ""
    entry_date: date


class LoanResolve(BaseModel):
    action: str  # approve | reject
    admin_note: str = ""


class PersonalInfoUpdate(BaseModel):
    # The self-service-safe subset of EmployeeProfileUpdate required by the
    # mandatory "Personal Information" login gate (see
    # routers/personal_info.py) — personal/ID/bank/medical/emergency-contact
    # fields the employee themselves is the authority on, so an employee can
    # never touch anything HR/Accounts-controlled (role, salary structure,
    # etc.) through this endpoint.
    #
    # reporting_to / reporting_to_email ARE included here (unlike
    # reporting_to_id) — an employee stating who their manager is by name/email
    # is just information HR reviews and matches to a real employee_code (see
    # employees.py's reporting_manager_suggestions/bulk_import_reporting_manager),
    # not a grant of anything. Only reporting_to_id actually confers
    # leave-approval authority, and that stays HR/Accounts-only, set via
    # EmployeeProfileUpdate.
    gender: Optional[str] = None
    date_of_birth: Optional[date] = None
    marital_status: Optional[str] = None
    father_name: Optional[str] = None
    mother_name: Optional[str] = None
    spouse_name: Optional[str] = None
    personal_email_id: Optional[str] = None
    current_address: Optional[str] = None
    aadhar_no: Optional[str] = None
    pan_no: Optional[str] = None
    bank_name: Optional[str] = None
    bank_account_no: Optional[str] = None
    bank_ifsc: Optional[str] = None
    blood_group: Optional[str] = None
    insurance: Optional[str] = None
    additional_contact_1_name: Optional[str] = None
    additional_contact_1_phone: Optional[str] = None
    additional_contact_2_name: Optional[str] = None
    additional_contact_2_phone: Optional[str] = None
    reporting_to: Optional[str] = None
    reporting_to_email: Optional[str] = None


class PolicyAcknowledgementCreate(BaseModel):
    # Keys of the policy documents the user opened and read to the end — the
    # console requires all of them before it lets the acknowledgement through
    # (see routers/policy_ack.py POLICY_DOCUMENTS).
    documents_read: list[str] = []


class PolicyQuizAnswer(BaseModel):
    question_id: str
    selected_index: int
    correct: bool


class PolicyQuizSubmit(BaseModel):
    policy_version: str
    score: int
    total: int
    answers: list[PolicyQuizAnswer] = []


class ArrearCreate(BaseModel):
    # Standalone arrear (hr_arrears) — deliberately NOT hr_salary_structure's
    # earn_arrear, which needs a full versioned CTC revision per employee.
    # `pay_year/pay_month` is the payroll period it is PAID in; `period_from/
    # period_to` is the (optional) period it RELATES to. Only approved rows
    # reach net pay.
    employee_id: str
    pay_year: int
    pay_month: int = Field(ge=1, le=12)
    arrear_amount: float = 0
    # Arrears can be entered as a number of days instead of an amount; the amount is
    # worked out server-side from the employee's own pay, so the person entering
    # days never needs (or sees) salary figures. Half days allowed (0.5).
    arrear_days: float | None = Field(default=None, gt=0, le=31)
    tds_amount: float = Field(default=0, ge=0)
    reason: str = "other"
    period_from: date | None = None
    period_to: date | None = None
    remarks: str = ""
    approve_now: bool = False


class ArrearCancel(BaseModel):
    reason: str = ""


class ArrearCalcRequest(BaseModel):
    old_monthly: float = Field(ge=0)
    new_monthly: float = Field(ge=0)
    from_date: date
    to_date: date


class SalaryPaidUpdate(BaseModel):
    year: int
    month: int
    paid: bool


class HrTaskCreate(BaseModel):
    title: str
    description: str = ""
    assigned_to: Optional[str] = None
    due_date: Optional[date] = None
    priority: str = "normal"  # low | normal | high | urgent


class HrTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    assigned_to: Optional[str] = None
    due_date: Optional[date] = None
    status: Optional[str] = None  # open | done
    priority: Optional[str] = None  # low | normal | high | urgent


class AvatarUpload(BaseModel):
    content_base64: str  # data: URL or raw base64; the browser sends a 256px JPEG
    content_type: str = "image/jpeg"


class InvoiceSubmit(BaseModel):
    vendor_name: str = Field(max_length=200)
    vendor_email: str = Field(max_length=254)
    vendor_phone: str = Field(max_length=30)
    invoice_number: str = Field(max_length=60)
    amount: float
    invoice_date: Optional[date] = None
    bill_details: str = Field(default="", max_length=2000)
    attachment_path: str = Field(max_length=120)
    hod_id: Optional[str] = Field(default=None, max_length=64)       # the HOD this vendor bill is routed to


class FinalSignoff(BaseModel):
    approve: bool = True
    note: str = Field(default="", max_length=1000)
    name: str = Field(default="", max_length=100)


class EmployeeBillSubmit(BaseModel):
    merchant: str = Field(max_length=200)                      # who the bill is from
    amount: float
    bill_number: str = Field(default="", max_length=60)              # blank is fine (taxi/meal receipts): one is generated
    bill_date: Optional[date] = None
    category: str = Field(default="Other", max_length=40)
    submission_type: str = Field(default="", max_length=80)         # Zoho Expense Voucher "Type of submission"
    bill_details: str = Field(default="", max_length=2000)
    attachment_path: str = Field(max_length=120)


class PhotoshootBill(BaseModel):
    pr_invoice_id: str
    shoot_id: str = ""
    shoot_name: str = ""
    vendor: str
    invoice_number: str = ""
    amount: float
    invoice_date: Optional[date] = None
    category: str = "other"
    description: str = ""
    submitted_by: str = ""
    attachment_path: str


class RerouteHod(BaseModel):
    hod_id: str = Field(max_length=64)
    note: str = Field(default="", max_length=1000)


class InvoiceDecision(BaseModel):
    note: str = Field(default="", max_length=1000)


class InvoicePay(BaseModel):
    payment_ref: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=1000)


class ReconcilePreview(BaseModel):
    csv_text: str


class ReconcileLine(BaseModel):
    hash: str
    date: str
    description: str = ""
    reference: str = ""
    amount_paise: int
    invoice_id: Optional[str] = None  # None = record as an unmatched payment
    note: str = ""


class ReconcileConfirm(BaseModel):
    matches: list[ReconcileLine]


class ExitSignoff(BaseModel):
    typed_name: str = ""
    confirm: bool = False
    notes: str = ""


class ExitAssetSubmit(BaseModel):
    system_no: str = ""  # optional
    system_password: str  # mandatory


class ExitSignerCreate(BaseModel):
    row_department: str
    employee_id: str
    scope_department: Optional[str] = None  # only for the "Department Head" row: the leaver's department this person heads


class ReorderIn(BaseModel):
    ids: list[str]


class ShiftTimingSet(BaseModel):
    start_time: time
    end_time: time
