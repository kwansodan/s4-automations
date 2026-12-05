"""SQLModel Database Models for PostgreSQL / SQLite."""

from enum import Enum
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
from sqlmodel import SQLModel, Field, Column, JSON


def get_utc_now() -> datetime:
    """Returns current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class AccountingSection(str, Enum):
    """Core Accounting Workflow Sections."""
    AR = "AR"       # Accounts Receivable (Revenue, Customer Invoices, Payments, Credits)
    AP = "AP"       # Accounts Payable (Vendor Bills, Disbursements, Expenses, POs)
    BANK = "BANK"   # Banking & Treasury (Bank Statements, Feeds, MoMo, Reconciliation)
    GL = "GL"       # General Ledger (Manual Journals, Chart of Accounts, Closing Adjustments)
    FR = "FR"       # Financial Reporting (P&L, Balance Sheet, Cash Flow, Disclosures)


class AccountingEntityType(str, Enum):
    """Exhaustive Zoho Books Accounting Entities for Ingestion Pipelines."""
    # Accounts Receivable (AR)
    AR_SALES_INVOICE = "ar_sales_invoice"         # Zoho /invoices
    AR_CUSTOMER_PAYMENT = "ar_customer_payment"   # Zoho /customerpayments
    AR_CREDIT_NOTE = "ar_credit_note"             # Zoho /creditnotes
    AR_RETAINER_INVOICE = "ar_retainer_invoice"   # Zoho /retainerinvoices
    AR_ESTIMATE = "ar_estimate"                   # Zoho /estimates
    AR_DELIVERY_CHALLAN = "ar_delivery_challan"   # Zoho /deliverychallans
    
    # Accounts Payable (AP)
    AP_VENDOR_BILL = "ap_vendor_bill"             # Zoho /bills
    AP_VENDOR_PAYMENT = "ap_vendor_payment"       # Zoho /vendorpayments
    AP_DIRECT_EXPENSE = "ap_direct_expense"       # Zoho /expenses
    AP_PURCHASE_ORDER = "ap_purchase_order"       # Zoho /purchaseorders
    AP_VENDOR_CREDIT = "ap_vendor_credit"         # Zoho /vendorcredits
    
    # Banking & Treasury
    BANK_STATEMENT = "bank_statement"             # Zoho /banktransactions
    MOMO_STATEMENT = "momo_statement"             # Zoho /banktransactions (MoMo)
    BANK_FEED = "bank_feed"                       # Live Accounting Bank Feed & Suspense Sync
    
    # General Ledger & Reporting
    GL_JOURNAL = "gl_journal"                     # Zoho /journalentries
    FR_STATEMENT_PACK = "fr_statement_pack"       # Multi-statement reporting pack


class AccountingSoftware(str, Enum):
    """Supported Target Accounting Software Platforms in West Africa."""
    ZOHO_BOOKS = "zoho_books"                       # Live / Active
    QUICKBOOKS_ONLINE = "quickbooks_online"         # Live / Active
    SAGE_BUSINESS_CLOUD = "sage_business_cloud"     # In Progress
    XERO = "xero"                                   # Live / Active
    ODOO = "odoo"                                   # In Progress
    TALLY_PRIME = "tally_prime"                     # In Progress
    SAP_BUSINESS_ONE = "sap_business_one"           # In Progress
    MS_DYNAMICS_365 = "ms_dynamics_365"             # In Progress
    WAVE = "wave"                                   # In Progress
    BUSY_ACCOUNTING = "busy_accounting"             # In Progress


class OrganizationType(str, Enum):
    ACCOUNTING_FIRM = "ACCOUNTING_FIRM"           # Aggregator: Accounting / Audit Firm managing multiple clients
    INDIVIDUAL_BUSINESS = "INDIVIDUAL_BUSINESS"   # Direct: Single commercial enterprise / SMB managing own books


class UserOrgRole(str, Enum):
    OWNER = "OWNER"                   # Firm Partner or Company Managing Director
    ADMIN = "ADMIN"                   # Senior Accountant or Finance Controller
    STAFF = "STAFF"                   # Junior Bookkeeper or AP Clerk
    AUDITOR = "AUDITOR"               # Read-Only Audit Reviewer
    CLIENT_USER = "CLIENT_USER"       # External Portal Contact


class Organization(SQLModel, table=True):
    __tablename__ = "organizations"

    id: str = Field(primary_key=True, description="Organization slug identifier, e.g. s4_advisory or anr_group")
    name: str = Field(index=True, description="Organization display name")
    org_type: str = Field(default="ACCOUNTING_FIRM", description="ACCOUNTING_FIRM or INDIVIDUAL_BUSINESS")
    plan_tier: str = Field(default="pro", description="starter, pro, scale, enterprise")
    max_clients: int = Field(default=25, description="Max client quota for accounting firms, or 1 for individual business")
    industry: Optional[str] = Field(default="Accounting & Advisory", description="Industry domain")
    icon: str = Field(default="🏛️", description="Organization icon")
    
    # White-label & Portal Branding
    white_label_logo_url: Optional[str] = Field(default=None)
    custom_portal_subdomain: Optional[str] = Field(default=None)
    contact_email: Optional[str] = Field(default=None)
    
    # Storage Mode: platform_managed or byos
    storage_strategy: str = Field(default="platform_managed", description="platform_managed, byos_google, byos_onedrive")
    storage_credentials: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))

    # Multi-Platform Cloud Accounting App Connections (Zoho, QuickBooks, Xero, Wave, Sage)
    accounting_connections: Dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON),
        description="Connected cloud accounting platforms for this subscriber organization",
    )
    
    # Subscription & Billing Lifecycle
    subscription_status: str = Field(default="ACTIVE", description="ACTIVE, TRIALING, PAST_DUE, GRACE_PERIOD, CANCELED, SUSPENDED")
    billing_cycle: str = Field(default="MONTHLY", description="MONTHLY, ANNUALLY")
    currency: str = Field(default="GHS", description="GHS, USD")
    base_price: float = Field(default=2800.0, description="Monthly or annual base subscription fee")
    current_period_start: Optional[datetime] = Field(default=None)
    current_period_end: Optional[datetime] = Field(default=None)
    
    # Trial Lifecycle
    trial_start_at: Optional[datetime] = Field(default=None)
    trial_ends_at: Optional[datetime] = Field(default=None)
    trial_document_quota: int = Field(default=50, description="Free document extractions during trial")
    
    # Document Volume Allowances & Option 2 Booster Top-Up Packs
    monthly_document_allowance: int = Field(default=3000, description="Included document allowance per month")
    monthly_documents_processed: int = Field(default=0, description="Documents processed in current billing cycle")
    topup_document_balance: int = Field(default=0, description="Active rollover booster top-up balance (Option 2)")
    topup_purchased_total: int = Field(default=0, description="Lifetime booster pack slips purchased")
    billing_credit_balance_ghs: float = Field(default=0.0, description="Pro-rata billing credit balance from deactivated agent subscriptions")
    overage_rate_per_doc: float = Field(default=0.90, description="Overage rate per document")
    
    # Billing Contacts
    billing_contact_name: Optional[str] = Field(default=None)
    billing_contact_email: Optional[str] = Field(default=None)
    billing_contact_phone: Optional[str] = Field(default=None, description="Mobile Money phone number for payment notifications")
    billing_notes: Optional[str] = Field(default=None)

    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class CustomerPaymentRecord(SQLModel, table=True):
    """Tracks platform subscription payments, MoMo reconciliations, and booster purchases."""
    __tablename__ = "customer_payments"

    id: Optional[int] = Field(default=None, primary_key=True)
    organization_id: str = Field(index=True, description="Organization slug ID")
    invoice_number: str = Field(index=True, description="e.g. S4-INV-2026-0001")
    amount: float = Field(default=0.0)
    currency: str = Field(default="GHS")
    period_covered: str = Field(default="September 2026")
    payment_status: str = Field(default="PAID", index=True, description="PAID, PENDING_VERIFICATION, OVERDUE, FAILED, WAIVED_TRIAL")
    payment_channel: str = Field(default="MTN_MOMO", description="MTN_MOMO, VODAFONE_CASH, BANK_DEPOSIT, CARD, MANUAL_OVERRIDE")
    payment_type: str = Field(default="SUBSCRIPTION", description="SUBSCRIPTION, BOOSTER_PACK, OVERAGE, CUSTOM")
    transaction_reference: Optional[str] = Field(default=None, index=True, description="MoMo reference or bank wire slip number")
    due_date: Optional[datetime] = Field(default=None)
    paid_at: Optional[datetime] = Field(default=None)
    admin_notes: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class ApiKeyUsageLog(SQLModel, table=True):
    """Tracks non-blocking usage, token consumption, and estimated costs of paid 3rd-party services."""
    __tablename__ = "api_key_usage_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    service_name: str = Field(index=True, description="gemini, zoho, mailjet, google_drive, twitter, inngest")
    operation: str = Field(default="ocr_extraction", description="e.g. ocr_slip_extraction, zoho_create_invoice, send_otp")
    organization_id: Optional[str] = Field(default="s4_advisory", index=True)
    client_id: Optional[str] = Field(default=None, index=True)
    units_consumed: int = Field(default=1, description="Slips processed, requests, emails sent")
    prompt_tokens: int = Field(default=0)
    completion_tokens: int = Field(default=0)
    total_tokens: int = Field(default=0)
    estimated_cost_usd: float = Field(default=0.0)
    estimated_cost_ghs: float = Field(default=0.0)
    latency_ms: float = Field(default=0.0)
    is_success: bool = Field(default=True, index=True)
    status_code: Optional[int] = Field(default=200)
    error_message: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class UserOrganizationMembership(SQLModel, table=True):
    __tablename__ = "user_organization_memberships"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_email: str = Field(index=True, description="Staff / User email address")
    organization_id: str = Field(index=True, description="Organization slug ID")
    role: str = Field(default="ADMIN", description="OWNER, ADMIN, STAFF, AUDITOR, CLIENT_USER")
    title: Optional[str] = Field(default="Managing Partner")
    is_primary: bool = Field(default=True)
    created_at: datetime = Field(default_factory=get_utc_now)


class ClientOrganization(SQLModel, table=True):
    __tablename__ = "clients"

    id: str = Field(primary_key=True, description="Client slug identifier, e.g. anr_group")
    organization_id: Optional[str] = Field(default="s4_advisory", index=True, description="Parent Organization ID (Accounting Firm ID or self)")
    name: str = Field(index=True, description="Organization name")
    industry: str = Field(description="Business industry / domain tag")
    icon: str = Field(default="🏢", description="Emoji icon")
    status: str = Field(default="dev", description="live, dev, pending")
    status_text: str = Field(default="In Development")
    description: Optional[str] = Field(default=None)
    accounting_software: str = Field(default="zoho_books", description="Target accounting software platform")
    folder_id: Optional[str] = Field(default=None, description="Google Drive folder ID")
    zoho_org_id: Optional[str] = Field(default=None, description="Zoho Books Organization ID")
    zoho_contact_id: Optional[str] = Field(default=None, description="Zoho Contact/Customer ID")
    source_type: str = Field(default="google_drive", description="google_drive, onedrive, email, bank_feed, manual, webhook, whatsapp")
    source_email: Optional[str] = Field(default=None, description="Dedicated inbound email address")
    source_config: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    custom_config: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    active_integrations: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    blueprints: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    pipelines: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON), description="Configured autonomous accounting agents (legacy alias: pipelines)")
    agents: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON), description="Configured autonomous accounting agents")
    team_members: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON), description="Organization team members and alert routing")
    watched_accounts: List[str] = Field(default_factory=lambda: ["6990", "850", "suspense", "uncategorized"], sa_column=Column(JSON), description="Watched Chart of Account IDs/codes for uncategorized transactions")
    stats_summary: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    last_run_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class AuthOtpRecord(SQLModel, table=True):
    __tablename__ = "auth_otps"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True)
    otp_hash: str
    salt: str
    expires_at: datetime
    is_verified: bool = Field(default=False)
    attempts: int = Field(default=0)
    created_at: datetime = Field(default_factory=get_utc_now)


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True)
    action: str = Field(index=True, description="e.g. OCR_EXTRACT, ROW_APPROVED, INVOICE_GENERATED, CONFIG_UPDATE")
    actor_email: str = Field(default="system")
    details: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    source_type: Optional[str] = Field(default="system")
    source_identifier: Optional[str] = Field(default=None, description="Filename, email ID, or sheet row ID")
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class StagedTransaction(SQLModel, table=True):
    __tablename__ = "staged_transactions"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True)
    batch_id: str = Field(index=True)
    pipeline_id: Optional[str] = Field(default=None, index=True, description="ID of the specific ingestion pipeline")
    pipeline_name: Optional[str] = Field(default=None, description="Name of the pipeline")
    pipeline_type: str = Field(default="AR", description="AR, AP, BANK, GL")
    entity_type: str = Field(default="ar_sales_invoice", index=True, description="Exact target Zoho entity")
    transaction_date: str
    source_type: str = Field(default="google_drive")
    source_file_name: str
    source_identifier: Optional[str] = Field(default=None)
    checksum: Optional[str] = Field(default=None, index=True)
    item_or_description: str
    category_or_account: Optional[str] = Field(default=None)
    quantity_or_debit: float = Field(default=0.0)
    credit_amount: float = Field(default=0.0)
    rate_or_price: float = Field(default=0.0)
    total_amount: float = Field(default=0.0)
    confidence_score: float = Field(default=1.0)
    discrepancy_amount: float = Field(default=0.0)
    discrepancy_reason: Optional[str] = Field(default=None)
    accounting_ref_id: Optional[str] = Field(default=None, index=True)
    reviewed: bool = Field(default=False)
    approved: bool = Field(default=False)
    status: str = Field(default="PENDING", index=True)  # PENDING, PENDING_VALIDATION_ERROR, APPROVED, INVOICED, BILLED, JOURNAL_POSTED, REJECTED
    validation_status: str = Field(default="VALID", index=True)  # VALID, PENDING_VALIDATION_ERROR, RESOLVED
    validation_errors: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    metadata_json: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=get_utc_now)


class BankTransaction(SQLModel, table=True):
    __tablename__ = "bank_transactions"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True)
    transaction_date: str = Field(index=True)
    description: str
    amount: float = Field(default=0.0)
    transaction_type: str = Field(default="DEBIT", description="DEBIT or CREDIT")
    source_file_name: str = Field(default="Bank Feed")
    bank_account_name: Optional[str] = Field(default="Main Operating Bank Account")
    checksum: Optional[str] = Field(default=None, index=True)
    
    # Classification & Reconciling
    status: str = Field(default="UNMAPPED", index=True)  # UNMAPPED, CLARIFICATION_REQUESTED, CLIENT_ANSWERED, MAPPED, POSTED
    mapped_account_id: Optional[str] = Field(default=None)
    mapped_account_name: Optional[str] = Field(default=None)
    payee_name: Optional[str] = Field(default=None)
    tax_rate: Optional[str] = Field(default=None)
    ai_suggested_account: Optional[str] = Field(default=None)
    category_confidence: float = Field(default=0.0)
    
    # Client Portal & Query Communication
    client_explanation: Optional[str] = Field(default=None)
    accountant_query: Optional[str] = Field(default=None)
    client_attachments: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    query_date: Optional[datetime] = Field(default=None)
    response_date: Optional[datetime] = Field(default=None)
    source_platform: str = Field(default="bank_feed")
    
    metadata_json: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class FeatureRelease(SQLModel, table=True):
    """Tracks new features built, social broadcasts, and in-app changelog entries."""
    __tablename__ = "feature_releases"

    id: Optional[int] = Field(default=None, primary_key=True)
    version: str = Field(default="1.0.0", index=True)
    title: str = Field(index=True)
    category: str = Field(default="ACCOUNTING_AUTOMATION", index=True)  # AP, AR, BANK, OCR, INTEGRATION, PLATFORM
    summary: str
    commit_hash: Optional[str] = Field(default=None, index=True)
    
    # Generated Channel Texts
    linkedin_post: Optional[str] = Field(default=None)
    twitter_post: Optional[str] = Field(default=None)
    client_email_subject: Optional[str] = Field(default=None)
    client_email_html: Optional[str] = Field(default=None)
    changelog_entry: Optional[str] = Field(default=None)
    
    # Broadcast Dispatches & Delivery Logs
    channels_broadcasted: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    broadcast_status: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    is_published_to_changelog: bool = Field(default=True, index=True)
    
    created_at: datetime = Field(default_factory=get_utc_now)
    published_at: Optional[datetime] = Field(default=None)


class EmailSubscriber(SQLModel, table=True):
    """Tracks email recipients, newsletter subscribers, and outreach contacts for the release broadcaster and marketing."""
    __tablename__ = "email_subscribers"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True, description="Subscriber email address")
    name: Optional[str] = Field(default=None, description="Contact name")
    company: Optional[str] = Field(default=None, description="Company or firm name")
    role_or_title: Optional[str] = Field(default="Finance Lead", description="Job title")
    tier: str = Field(default="lead", description="lead, client, firm_partner, subscriber")
    tags: List[str] = Field(default_factory=lambda: ["general"], sa_column=Column(JSON), description="Audience segment tags")
    is_active: bool = Field(default=True, index=True)
    source: str = Field(default="manual", description="manual, csv_import, client_sync, landing_page, referral")
    notes: Optional[str] = Field(default=None)
    last_emailed_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class MarketingLead(SQLModel, table=True):
    """Tracks inbound public landing page demo bookings and pilot inquiries."""
    __tablename__ = "marketing_leads"

    id: Optional[int] = Field(default=None, primary_key=True)
    full_name: str = Field(index=True)
    email: str = Field(index=True)
    phone_or_whatsapp: Optional[str] = Field(default=None)
    company_name: str
    accounting_firm: bool = Field(default=False, description="True if accounting/audit firm, False if single business")
    client_count_estimate: Optional[str] = Field(default=None, description="e.g. 1-5, 6-20, 20+")
    primary_accounting_software: Optional[str] = Field(default="zoho_books")
    biggest_headache: Optional[str] = Field(default=None, description="paper receipts, bank reconciliation, manual entry, client delays")
    status: str = Field(default="NEW", index=True)  # NEW, CONTACTED, DEMO_SCHEDULED, PILOT_ACTIVE, CONVERTED, CLOSED
    source: str = Field(default="landing_page_demo")
    metadata_json: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=get_utc_now)


class ClientContact(SQLModel, table=True):
    """Tracks client stakeholders invited for information request purposes (clarifications, invoice uploads)."""
    __tablename__ = "client_contacts"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True, description="Client organization slug, e.g. anr_group")
    organization_id: str = Field(default="s4_advisory", index=True, description="Managing accounting firm ID")
    name: str = Field(index=True, description="Full name of contact, e.g. Kwame Mensah")
    email: str = Field(index=True, description="Contact email address")
    phone: Optional[str] = Field(default=None, description="Phone / WhatsApp number with country code")
    role: str = Field(default="CFO", description="CFO, Financial_Controller, Managing_Director, Operations_Lead, Internal_Accountant")
    portal_status: str = Field(default="INVITED", index=True, description="ACTIVE, INVITED, INACTIVE")
    magic_token: Optional[str] = Field(default=None, description="Current active 72-hour magic portal token")
    invite_sent_at: Optional[datetime] = Field(default=None)
    last_active_at: Optional[datetime] = Field(default=None)
    notification_channel: str = Field(default="both", description="email, whatsapp, both")
    notes: Optional[str] = Field(default=None, description="Internal notes regarding this contact")
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class FirmTeamMember(SQLModel, table=True):
    """Tracks accounting firm staff participating in client portfolio management."""
    __tablename__ = "firm_team_members"

    id: Optional[int] = Field(default=None, primary_key=True)
    organization_id: str = Field(default="s4_advisory", index=True, description="Accounting firm slug ID")
    name: str = Field(index=True, description="Full staff name, e.g. Charles Danso")
    email: str = Field(index=True, description="Staff corporate email address")
    phone: Optional[str] = Field(default=None, description="Phone number")
    role: str = Field(default="SENIOR_ACCOUNTANT", index=True, description="PARTNER, SENIOR_ACCOUNTANT, STAFF_ACCOUNTANT, AUDITOR")
    status: str = Field(default="ACTIVE", index=True, description="ACTIVE, INVITED, INACTIVE")
    assigned_client_ids: List[str] = Field(default_factory=lambda: ["*"], sa_column=Column(JSON), description="List of client IDs managed or ['*'] for all")
    permissions: Dict[str, bool] = Field(
        default_factory=lambda: {
            "can_query_clients": True,
            "can_categorize": True,
            "can_sync_accounting": True,
            "can_manage_clients": False,
        },
        sa_column=Column(JSON),
        description="Fine-grained feature permissions",
    )
    invite_sent_at: Optional[datetime] = Field(default=None)
    last_login_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class ClientVendor(SQLModel, table=True):
    """Tracks approved vendor master records for anti-fraud bank validation, statutory tax rates, and communication."""
    __tablename__ = "client_vendors"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True, description="Client organization slug, e.g. anr_group")
    vendor_name: str = Field(index=True, description="Legal vendor business name")
    vendor_code: Optional[str] = Field(default=None, index=True, description="Internal ERP vendor code")
    tin_number: Optional[str] = Field(default=None, index=True, description="Ghana Revenue Authority Tax ID (TIN)")
    bank_name: Optional[str] = Field(default=None, description="Approved remittance bank")
    bank_branch: Optional[str] = Field(default=None, description="Bank branch")
    account_number: Optional[str] = Field(default=None, description="Approved account number")
    account_name: Optional[str] = Field(default=None, description="Approved account title")
    momo_number: Optional[str] = Field(default=None, description="Approved Mobile Money number")
    momo_network: Optional[str] = Field(default=None, description="MTN, Telecel, or AT")
    momo_name: Optional[str] = Field(default=None, description="Registered MoMo account name")
    default_wht_rate: float = Field(default=0.03, description="Default WHT rate: 0.0, 0.03, 0.05, 0.075")
    payment_terms: str = Field(default="Net 14", description="Payment terms, e.g. Net 14, Net 30, Due on Receipt")
    contact_email: Optional[str] = Field(default=None, index=True, description="Vendor email address")
    contact_phone: Optional[str] = Field(default=None, description="Vendor phone or WhatsApp number")
    telegram_chat_id: Optional[str] = Field(default=None, description="Direct vendor chat ID or group space ID")
    preferred_channel: str = Field(default="EMAIL", description="Party-elected channel: EMAIL, TELEGRAM, WHATSAPP")
    status: str = Field(default="APPROVED", index=True, description="APPROVED, PENDING_VERIFICATION, BLOCKED")
    notes: Optional[str] = Field(default=None, description="Internal vendor compliance notes")
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class TelegramSpaceBinding(SQLModel, table=True):
    """Maps a Telegram group chat or 1-on-1 chat to a tenant context and space type with Segregation of Duties."""
    __tablename__ = "telegram_space_bindings"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True, description="Client organization slug, e.g. anr_group")
    chat_id: str = Field(index=True, description="Telegram chat ID (negative for groups)")
    space_type: str = Field(
        default="INTERNAL_CONTROLLER_SPACE",
        index=True,
        description="VENDOR_SPACE, CUSTOMER_SPACE, INTERNAL_CONTROLLER_SPACE, EXTERNAL_AUDITOR_SPACE",
    )
    linked_party_id: Optional[str] = Field(default=None, description="Linked vendor_id or customer_id")
    space_title: Optional[str] = Field(default=None, description="Human readable group title")
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class LandingPageConfig(SQLModel, table=True):
    """Stores full landing page configuration, visitor access modes, and section toggles."""
    __tablename__ = "landing_page_config"

    id: Optional[int] = Field(default=1, primary_key=True)
    mode: str = Field(default="public", description="public, login_only, maintenance")
    is_published: bool = Field(default=True)

    # Announcement Bar
    announcement_enabled: bool = Field(default=True)
    announcement_badge: str = Field(default="What's New")
    announcement_text: str = Field(default="🚀 Live: Multi-Pipeline Ingestion with Automatic Zoho & QuickBooks Reconciliation.")
    announcement_link: Optional[str] = Field(default="#how-it-works")

    # Hero Section
    hero_badge: str = Field(default="Autonomous AI Accounting Agents Fleet for Modern Finance Teams")
    hero_headline: str = Field(default="Autonomous Anti-Fraud AP & Accounting Agents for Modern Enterprises.")
    hero_subheadline: str = Field(
        default="S4 Automations deploys dedicated autonomous accounting agents into your finance workflow. The Forwarding Accounts Payable (F-AP) Agent intercepts supplier bills via email and Telegram, verifies bank accounts against your approved master, applies configurable tax and withholding rules, and posts verified draft bills into Zoho Books, QuickBooks, Xero, Wave, and Sage."
    )
    hero_primary_cta_text: str = Field(default="Start 14-Day Free F-AP Pilot")
    hero_primary_cta_action: str = Field(default="lead_modal")
    hero_secondary_cta_text: str = Field(default="Explore the Agents Fleet")
    hero_secondary_cta_action: str = Field(default="#how-it-works")
    hero_highlights: List[str] = Field(
        default_factory=lambda: [
            "Bank Fraud & Compromise Interception",
            "Configurable Tax & Withholding Engine",
            "1-Tap Mobile Controller Approvals",
        ],
        sa_column=Column(JSON),
    )

    # Section Visibility Toggles (Visitor Controls)
    show_announcement: bool = Field(default=True)
    show_hero: bool = Field(default=True)
    show_how_it_works: bool = Field(default=True)
    show_ocr_sandbox: bool = Field(default=True)
    show_roi_calculator: bool = Field(default=True)
    show_integrations: bool = Field(default=True)
    show_social_proof: bool = Field(default=True)
    show_pricing: bool = Field(default=True)
    show_faq: bool = Field(default=True)
    show_cta_banner: bool = Field(default=True)
    show_demo_modal: bool = Field(default=True)
    show_client_portal_link: bool = Field(default=True)

    # Contact & Quick Pilot
    whatsapp_number: str = Field(default="233200000000")
    whatsapp_message: str = Field(default="Hi S4 Team, I'd like to test the Forwarding Accounts Payable (F-AP) Agent for my business.")

    # ROI Parameters
    roi_hourly_rate_ghs: float = Field(default=75.0)
    roi_default_clients: int = Field(default=12)
    roi_default_slips: int = Field(default=180)

    # Custom FAQs (JSON list of {question, answer})
    faq_items: List[Dict[str, Any]] = Field(
        default_factory=lambda: [
            {
                "question": "How does the F-AP Agent prevent bank account fraud and Business Email Compromise?",
                "answer": "Every vendor bill received via email or Telegram is checked against your organization's Approved Vendor Master. If an invoice contains bank or remittance details differing from your approved records, the agent immediately holds the bill and alerts your controller via Telegram and email before anything reaches your accounting ledger.",
            },
            {
                "question": "How does the agent handle Withholding Tax (WHT), VAT/GST, and multi-jurisdiction tax rules?",
                "answer": "The F-AP Agent automatically extracts indirect taxes (VAT, GST, Sales Tax) and applies your client-configured withholding tax rules for goods, services, or exempt supplies, posting accurate tax lines directly into Zoho Books, QuickBooks, Xero, Wave, or Sage and exporting audit-ready tax schedules.",
            },
            {
                "question": "Do our suppliers need to install an app or log into a portal?",
                "answer": "No. Suppliers simply email invoices to your dedicated agent mailbox (e.g. company.f-ap@agents.service4gh.com) or send bill photos to our verified Telegram bot. The agent autonomously extracts and processes the bills.",
            },
            {
                "question": "Can we sync our existing vendors directly from Zoho Books, QuickBooks, or Xero?",
                "answer": "Yes. With 1 click, S4 pulls your active vendor directory from your connected cloud accounting platform into your master table, highlighting any suppliers that need remittance bank accounts configured.",
            },
            {
                "question": "How much does the F-AP Agent cost after the 14-day free pilot?",
                "answer": "Pricing is flat and transparent at GHS 500 / month per entity, which includes 500 processed bills, full bank fraud verification, automated tax calculations, email and Telegram bot ingestion, and mobile approvals.",
            },
        ],
        sa_column=Column(JSON),
    )

    # Pricing Tiers (JSON list of {id, title, subtitle, price_display, period, badge, features, cta_text, cta_action, is_popular})
    pricing_tiers: List[Dict[str, Any]] = Field(
        default_factory=lambda: [
            {
                "id": "f-ap",
                "title": "Forwarding Accounts Payable (F-AP) Agent",
                "subtitle": "Autonomous anti-fraud AP agent: vendor bill OCR, bank fraud verification, automated tax rules & 1-tap mobile sign-off.",
                "price_display": "GHS 500",
                "period": "/ month per entity",
                "badge": "Flagship Anti-Fraud Agent",
                "is_popular": True,
                "features": [
                    "Up to 500 vendor bills / month",
                    "Approved Vendor Master Anti-Fraud Bank Check",
                    "Business Email Compromise (BEC) Interception",
                    "Configurable Tax & Withholding Deduction",
                    "1-Click Monthly Tax Schedule CSV Export",
                    "Dedicated Virtual Mailbox & Telegram Bot",
                    "1-Tap Mobile Controller Approvals",
                ],
                "cta_text": "Start 14-Day Free Pilot",
                "cta_action": "lead_modal",
            },
            {
                "id": "ar",
                "title": "Daily Accounts Receivable (AR) Agent",
                "subtitle": "Daily customer waybills & sales slips ingestion with customer rate-card reconciliation & batch customer invoicing.",
                "price_display": "GHS 500",
                "period": "/ month per entity",
                "badge": "Revenue Billing Agent",
                "is_popular": False,
                "features": [
                    "Up to 500 sales waybills & slips / month",
                    "Customer Rate Card & SKU Price Reconciliation",
                    "Automated Batch Customer Invoicing in Zoho Books",
                    "Cross-Agent Ingestion Handover from F-AP",
                    "Discrepancy Exception Management",
                    "Direct Sync to Zoho Books & QuickBooks",
                ],
                "cta_text": "Start Free AR Pilot",
                "cta_action": "lead_modal",
            },
            {
                "id": "fleet",
                "title": "Multi-Entity Fleet & Custom Enterprise",
                "subtitle": "For multi-branch hospitality groups, commercial enterprises, and practices requiring custom high-volume pipelines.",
                "price_display": "Enterprise Fleet",
                "period": "custom dedicated deployment",
                "badge": "High Volume Fleet",
                "is_popular": False,
                "features": [
                    "Multi-agent fleet orchestration (AP, AR, GL, FR)",
                    "Multi-branch entity workspace routing",
                    "Dedicated cloud ingestion workers",
                    "Custom ERP & database connectors",
                    "Dedicated account manager & 99.9% uptime SLA",
                    "Priority Telegram & Email support channels",
                ],
                "cta_text": "Contact Enterprise Team",
                "cta_action": "whatsapp",
            },
        ],
        sa_column=Column(JSON),
    )

    # Maintenance Mode Details
    maintenance_headline: str = Field(default="S4 Automations is Upgrading")
    maintenance_message: str = Field(
        default="We are currently deploying high-throughput ingestion engine updates. Existing scheduled automated pipelines continue running in the background. Public registrations will re-open shortly."
    )
    maintenance_estimated_time: Optional[str] = Field(default="Resuming at 08:00 UTC")
    maintenance_support_email: Optional[str] = Field(default="support@service4gh.com")

    # Audit & Rollback
    version: int = Field(default=1)
    version_history: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    last_updated_by: Optional[str] = Field(default="System Administrator")
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class PlatformPricingConfig(SQLModel, table=True):
    """Global platform pricing tiers, Option 2 booster rates, trial policies, and FX conversion settings."""
    __tablename__ = "platform_pricing_config"

    id: Optional[int] = Field(default=1, primary_key=True)
    currency: str = Field(default="GHS")
    usd_to_ghs_rate: float = Field(default=13.50)

    # Free Trial & Grace Policies
    trial_days: int = Field(default=14, description="Standard free trial duration in days")
    trial_document_quota: int = Field(default=50, description="Complimentary slips during trial")
    grace_period_days: int = Field(default=3, description="Days before suspended status on past due accounts")

    # Standard Subscription Tiers
    tiers: List[Dict[str, Any]] = Field(
        default_factory=lambda: [
            {
                "tier_id": "f_ap",
                "name": "Forwarding Accounts Payable (F-AP) Agent",
                "description": "Autonomous anti-fraud vendor bill OCR, bank verification, Ghana WHT deduction & 1-tap mobile controller approvals",
                "price_ghs": 500.0,
                "price_annual_ghs": 5100.0,
                "document_allowance": 500,
                "max_clients": 1,
                "extra_client_price_ghs": 0.0,
                "overage_rate_ghs": 1.00,
                "badge": "Flagship Anti-Fraud Agent",
                "is_popular": True,
            },
            {
                "tier_id": "ar",
                "name": "Daily Accounts Receivable Agent (AR)",
                "description": "Daily customer waybills & sales slips ingestion with customer rate-card reconciliation & batch customer invoicing",
                "price_ghs": 500.0,
                "price_annual_ghs": 5100.0,
                "document_allowance": 500,
                "max_clients": 1,
                "extra_client_price_ghs": 0.0,
                "overage_rate_ghs": 1.00,
                "badge": "Revenue Billing Agent",
                "is_popular": False,
            },
            {
                "tier_id": "enterprise",
                "name": "Multi-Entity Fleet & Custom Enterprise",
                "description": "Large multi-branch enterprises, hospitality chains, and accounting practices",
                "price_ghs": 2500.0,
                "price_annual_ghs": 25500.0,
                "document_allowance": 5000,
                "max_clients": 25,
                "extra_client_price_ghs": 100.0,
                "overage_rate_ghs": 0.70,
                "badge": "Enterprise Fleet",
                "is_popular": False,
            },
        ],
        sa_column=Column(JSON),
    )

    # Option 2 Rollover Booster Top-Up Packs (Never Expire)
    booster_packs: List[Dict[str, Any]] = Field(
        default_factory=lambda: [
            {
                "id": "booster_250",
                "slips": 250,
                "price_ghs": 320.0,
                "unit_rate": 1.28,
                "badge": "Quick Top-Up",
                "is_popular": False,
            },
            {
                "id": "booster_500",
                "slips": 500,
                "price_ghs": 550.0,
                "unit_rate": 1.10,
                "badge": "Most Popular",
                "is_popular": True,
            },
            {
                "id": "booster_1000",
                "slips": 1000,
                "price_ghs": 950.0,
                "unit_rate": 0.95,
                "badge": "Best Value",
                "is_popular": False,
            },
        ],
        sa_column=Column(JSON),
    )

    sync_landing_page: bool = Field(default=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


class ClientKnowledgeEntry(SQLModel, table=True):
    """Stores structured, client-specific and agent-specific knowledge rules, aliases, COA mappings, and SOPs."""
    __tablename__ = "client_knowledge_entries"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True, description="Client organization slug, e.g. anr_group")
    agent_id: Optional[str] = Field(default="ALL", index=True, description="Specific agent ID or ALL for client-wide knowledge")
    section: str = Field(default="ALL", index=True, description="ALL, AR, AP, BANK, GL")
    category: str = Field(
        default="DOMAIN_FACT",
        index=True,
        description="ENTITY_ALIAS, SKU_PRICING_RULE, COA_MAPPING_RULE, TAX_AND_COMPLIANCE, WORKFLOW_SOP, DOMAIN_FACT",
    )
    title: str = Field(index=True, description="Concise summary of the knowledge rule")
    trigger_pattern: Optional[str] = Field(default=None, index=True, description="Keyword, shorthand, payee, or vendor trigger")
    target_value: Optional[str] = Field(default=None, description="Resolved entity name, GL account, or unit rate")
    rule_content: str = Field(description="Natural language rule or context injected into AI prompts")
    structured_data: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    source: str = Field(
        default="MANUAL_UI",
        index=True,
        description="MANUAL_UI, EMAIL_TEACHING, WHATSAPP_TEACHING, CORRECTION_AUTO_LEARNED, PORTAL_CLARIFICATION, AI_DISTILLED",
    )
    confidence: float = Field(default=1.0)
    usage_count: int = Field(default=0)
    is_active: bool = Field(default=True, index=True)
    created_by: str = Field(default="accountant")
    last_applied_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


class AgentMessage(SQLModel, table=True):
    """Tracks inbound and outbound Email, WhatsApp, and In-App conversations with autonomous accounting agents."""
    __tablename__ = "agent_messages"

    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: str = Field(index=True, description="Client organization ID")
    agent_id: str = Field(index=True, description="Agent instance ID")
    agent_name: str = Field(default="Accounting Agent")
    channel: str = Field(default="EMAIL", index=True, description="EMAIL, WHATSAPP, IN_APP")
    direction: str = Field(default="INBOUND", index=True, description="INBOUND, OUTBOUND")
    sender_address: str = Field(index=True, description="Sender email, phone number, or user handle")
    recipient_address: str = Field(index=True, description="Agent email address, WhatsApp number, or recipient")
    subject: Optional[str] = Field(default=None)
    body_text: str = Field(description="Plain-text message content")
    attachments: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    ai_metadata: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=get_utc_now, index=True)


class AgentExecutionRun(SQLModel, table=True):
    """Persists every autonomous, reactive, or command-triggered agent run with full ReAct reasoning steps and tool call telemetry."""
    __tablename__ = "agent_execution_runs"

    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: str = Field(index=True, unique=True, description="Unique execution run identifier")
    client_id: str = Field(index=True, description="Client organization ID")
    agent_id: str = Field(index=True, description="Agent instance ID")
    agent_name: str = Field(default="Accounting Agent")
    section: str = Field(default="AR", index=True, description="AR, AP, BANK, GL")
    trigger_type: str = Field(
        default="MANUAL_UI",
        index=True,
        description="SCHEDULED_HEARTBEAT, EMAIL_COMMAND, WHATSAPP_COMMAND, ATTACHMENT_INGEST, REACTIVE_EVENT, WATCHDOG_SLA, MANUAL_UI",
    )
    trigger_source: Optional[str] = Field(default=None, description="Sender email/phone, event name, or cron schedule")
    goal: str = Field(default="", description="Natural-language objective for the run")
    autonomy_level: str = Field(default="semi_autonomous", description="copilot, semi_autonomous, full_autonomous")
    status: str = Field(default="RUNNING", index=True, description="RUNNING, COMPLETED, PARTIAL, AWAITING_HUMAN, FAILED")
    reasoning_steps: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    actions_taken_count: int = Field(default=0)
    items_processed: int = Field(default=0)
    items_auto_approved: int = Field(default=0)
    items_categorized: int = Field(default=0)
    queries_dispatched: int = Field(default=0)
    invoices_drafted: int = Field(default=0)
    summary_report: str = Field(default="", description="Human-readable outcome narrative")
    started_at: datetime = Field(default_factory=get_utc_now, index=True)
    completed_at: Optional[datetime] = Field(default=None)


class PlatformAdminUser(SQLModel, table=True):
    """Explicit database allowlist for SaaS Platform Super-Admins."""
    __tablename__ = "platform_admin_users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True, description="Normalized lowercase operator email")
    name: str = Field(default="Platform Operator")
    is_active: bool = Field(default=True, index=True)
    is_root: bool = Field(default=False, description="True for root AUTH_EMAIL account")
    notes: Optional[str] = Field(default=None)
    added_by: str = Field(default="system")
    last_login_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now)
    updated_at: datetime = Field(default_factory=get_utc_now)


class ManualJournalWorkingPaper(SQLModel, table=True):
    """Auditable working papers and technical accounting memos for manual journals."""
    __tablename__ = "manual_journal_working_papers"

    id: Optional[int] = Field(default=None, primary_key=True)
    paper_id: str = Field(index=True, unique=True, description="Unique working paper identifier, e.g. wp_202610_001")
    client_id: str = Field(index=True, description="Client organization ID")
    journal_id: Optional[str] = Field(default=None, index=True, description="ERP journal entry ID (e.g. Zoho Books journal_id)")
    journal_reference: Optional[str] = Field(default=None, index=True, description="Journal number or reference code")
    title: str = Field(description="Descriptive title of the closing adjustment")
    adjustment_type: str = Field(
        default="ACCRUAL",
        index=True,
        description="PREPAYMENT, ACCRUAL, DEPRECIATION, FX_REVALUATION, TAX_PROVISION, LEASE_IFRS16, REVENUE_IFRS15, GENERAL_CLOSING",
    )
    standard_reference: Optional[str] = Field(default="IFRS", description="Applicable standard section (e.g. IAS 16, IFRS 16, IAS 37)")
    entity_policy_applied: Optional[str] = Field(default=None, description="Summary of client-specific policy evaluated")
    period_month: str = Field(description="Billing or closing month, e.g. October")
    period_year: int = Field(description="Closing fiscal year, e.g. 2026")
    currency: str = Field(default="GHS", description="Presentation currency")
    total_debit: float = Field(default=0.0)
    total_credit: float = Field(default=0.0)
    is_balanced: bool = Field(default=True)
    status: str = Field(default="DRAFT", index=True, description="DRAFT, SUGGESTED, APPROVED, POSTED_TO_ERP, REJECTED")
    journal_payload: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON), description="Double entry journal line items")
    math_schedules: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON), description="Tabular calculation schedules")
    memo_markdown: str = Field(default="", description="Technical white paper narrative memo")
    attachment_urls: List[str] = Field(default_factory=list, sa_column=Column(JSON), description="Cloud storage URLs for supporting schedules")
    prepared_by: str = Field(default="gl_accountant_agent", description="Agent or user identifier")
    approved_by: Optional[str] = Field(default=None)
    posted_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


class FinancialStatementReport(SQLModel, table=True):
    """Formal financial statement packs synthesized by the Financial Reporting Agent."""
    __tablename__ = "financial_statement_reports"

    id: Optional[int] = Field(default=None, primary_key=True)
    report_id: str = Field(index=True, unique=True, description="Unique report identifier, e.g. fs_2026_q3_anr")
    client_id: str = Field(index=True, description="Client organization ID")
    report_title: str = Field(description="Title of reporting pack")
    reporting_framework: str = Field(default="IFRS", description="IFRS, IFRS_FOR_SMES, GHANA_GAAP, US_GAAP")
    period_type: str = Field(default="MONTHLY", description="MONTHLY, QUARTERLY, ANNUAL")
    period_month: Optional[str] = Field(default=None)
    period_quarter: Optional[str] = Field(default=None)
    period_year: int = Field(index=True)
    currency: str = Field(default="GHS")
    is_audited: bool = Field(default=False)
    status: str = Field(default="DRAFT", index=True, description="DRAFT, CONTROLLER_REVIEWED, BOARD_READY, PUBLISHED")
    income_statement: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    balance_sheet: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    cash_flow_statement: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    equity_statement: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    notes_to_accounts: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    financial_ratios: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    executive_commentary: str = Field(default="")
    prepared_by: str = Field(default="financial_reporting_agent")
    published_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


class MonthEndCloseChecklist(SQLModel, table=True):
    """Persistent Month-End Close Checklist and Runbook for GL Closing Agent."""
    __tablename__ = "month_end_close_checklists"

    id: Optional[int] = Field(default=None, primary_key=True)
    checklist_id: str = Field(index=True, unique=True, description="e.g. close_2026_oct_anr")
    client_id: str = Field(index=True, description="Client organization ID")
    period_month: str = Field(description="Closing month, e.g. October")
    period_year: int = Field(index=True, description="Closing fiscal year, e.g. 2026")
    is_master_template: bool = Field(default=False, description="True if entity master template")
    status: str = Field(
        default="DRAFT",
        index=True,
        description="DRAFT, PREFLIGHT_COMPLETED, IN_PROGRESS, COMPLETED, EXCEPTION_FLAGGED"
    )
    autonomy_level: str = Field(default="semi_autonomous", description="copilot, semi_autonomous, fully_autonomous")
    total_steps_count: int = Field(default=0)
    completed_steps_count: int = Field(default=0)
    exceptions_count: int = Field(default=0)
    
    # Structured Closing Steps Array
    steps: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    
    # Inter-Agent Subledger Tie-Out Results (AR, AP, Bank)
    subledger_tie_outs: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    
    # Pre-Flight Anomaly & Coverage Audit Summary
    pre_flight_summary: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    
    # Post-Close ERP Verification Telemetry
    post_close_verification: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    
    started_at: Optional[datetime] = Field(default=None)
    completed_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=get_utc_now, index=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


class AccountingAgent(SQLModel, table=True):
    """
    Unified canonical database of all autonomous accounting agents and legacy pipelines.
    Serves as the single source of truth for both:
      1. Platform Stock Agent Templates (client_id='GLOBAL_STOCK', is_stock_template=True)
      2. Tenant-Deployed / Client-Specific Agents & Legacy Pipelines (client_id='anr_group', is_stock_template=False)
    """
    __tablename__ = "accounting_agents"

    id: str = Field(primary_key=True, description="Unique agent identifier, e.g. stock_f_ap, pipe_anr_daily_slips")
    client_id: Optional[str] = Field(default="GLOBAL_STOCK", index=True, description="Client slug or 'GLOBAL_STOCK' for stock templates")
    organization_id: Optional[str] = Field(default=None, index=True, description="Subscriber organization ID")
    name: str = Field(index=True, description="Full agent name, e.g. Daily Control Slips OCR, Forwarding AP Agent")
    short_name: Optional[str] = Field(default=None, description="Short name / label, e.g. F-AP Agent, Daily AR Agent")
    section: str = Field(default="AR", index=True, description="AR, AP, BANK, GL, FR")
    category: str = Field(default="Accounting Agent", description="Accounts Payable, Revenue & Billing, Cash & Treasury, etc.")
    is_stock_template: bool = Field(default=False, index=True, description="True for global stock templates, False for deployed client agents/pipelines")
    template_id: Optional[str] = Field(default=None, index=True, description="Stock template identifier: f-ap, ar, bank-recon, gl-accountant, financial-reporting")
    description: Optional[str] = Field(default=None)
    badge: Optional[str] = Field(default=None, description="Badge text, e.g. Anti-Fraud AP, Revenue Billing, Custom Pipeline")
    icon: str = Field(default="Bot")

    # Ingestion & Sources (covering legacy pipelines)
    source_type: str = Field(default="email", description="email, google_drive, bank_feed, webhook, manual, onedrive")
    source_identifier: Optional[str] = Field(default=None, description="Google Drive folder ID, email address, or sheet name")
    schedule: Optional[str] = Field(default="Daily @ 08:00 UTC", description="Cron or human schedule string")
    human_instructions: Optional[str] = Field(default=None, description="Detailed extraction or reconciliation instructions")

    # Omni-Channel Identities
    agent_email: Optional[str] = Field(default=None, index=True, description="Virtual inbound email e.g. anr-group.f-ap@agents.service4gh.com")
    whatsapp_enabled: bool = Field(default=True)
    whatsapp_mode: str = Field(default="platform_shared")
    whatsapp_phone_number: Optional[str] = Field(default=None)
    whatsapp_phone_number_id: Optional[str] = Field(default=None)
    whatsapp_routing_tag: Optional[str] = Field(default=None)
    whatsapp_webhook_url: Optional[str] = Field(default=None)
    telegram_enabled: bool = Field(default=True)
    telegram_bot_username: Optional[str] = Field(default=None)
    telegram_chat_id: Optional[str] = Field(default=None)
    telegram_webhook_url: Optional[str] = Field(default=None)
    email_webhook_url: Optional[str] = Field(default=None)
    preferred_channel: str = Field(default="EMAIL")

    # Autonomy & Capabilities
    autonomy_level: str = Field(default="semi_autonomous", description="copilot, semi_autonomous, fully_autonomous")
    capabilities: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    default_tools: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    requires_vendor_master: bool = Field(default=False)
    suggested_channels: List[str] = Field(default_factory=lambda: ["EMAIL"], sa_column=Column(JSON))

    # Operational State & Telemetry
    is_active: bool = Field(default=True, index=True)
    billing_cycle: str = Field(default="MONTHLY", description="MONTHLY, ANNUALLY, TRIAL")
    billing_period_start: Optional[datetime] = Field(default=None)
    billing_period_end: Optional[datetime] = Field(default=None)
    deactivated_at: Optional[datetime] = Field(default=None)
    monthly_rate_ghs: float = Field(default=500.0)
    prorated_credit_ghs: float = Field(default=0.0)
    total_runs_count: int = Field(default=0)
    last_run_at: Optional[datetime] = Field(default=None)
    last_run_status: Optional[str] = Field(default=None)
    last_heartbeat_at: Optional[datetime] = Field(default=None)
    last_run_summary: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    config_metadata: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))

    created_at: datetime = Field(default_factory=get_utc_now, index=True)
    updated_at: datetime = Field(default_factory=get_utc_now)


STOCK_AGENT_TEMPLATES: List[Dict[str, Any]] = [
    {
        "template_id": "f-ap",
        "id": "stock_f_ap",
        "name": "Forwarding Accounts Payable Agent (F-AP)",
        "short_name": "F-AP Agent",
        "section": "AP",
        "category": "Accounts Payable",
        "description": "Autonomous vendor bill OCR parsing, 3-way PO matching, bank fraud detection, configurable withholding tax deduction, and 1-tap mobile controller approvals.",
        "icon": "Receipt",
        "badge": "Anti-Fraud AP",
        "capabilities": [
            "Inbound Bill OCR Extraction (PDF and Image)",
            "Approved Vendor Master Anti-Fraud Bank Check",
            "Business Email Compromise (BEC) Interception",
            "Multi-Vector Duplicate Bill Prevention",
            "Configurable Tax & Withholding Calculation",
            "Direct Zoho / QuickBooks / Xero / Wave / Sage Posting",
        ],
        "default_tools": [
            "process_and_post_vendor_invoice",
            "auto_approve_verified_transactions",
            "raise_anomaly_clarification_requests",
            "followup_overdue_information_requests",
        ],
        "requires_vendor_master": True,
        "default_autonomy": "semi_autonomous",
        "suggested_channels": ["EMAIL", "TELEGRAM"],
        "ap_policy_config": {
            "vendor_bank_fraud_strictness": "STRICT_BLOCK",
            "wht_applicable": True,
            "default_wht_rate": 0.05,
            "wht_goods_rate": 0.03,
            "wht_services_rate": 0.05,
            "duplicate_window_days": 365,
            "auto_approve_max_amount": 1000.0,
            "unregistered_vendor_policy": "HOLD_FOR_APPROVAL",
            "po_matching_strictness": "EXACT_MATCH",
        },
    },
    {
        "template_id": "ar",
        "id": "stock_ar",
        "name": "Daily Accounts Receivable Agent (AR)",
        "short_name": "Daily AR Agent",
        "section": "AR",
        "category": "Accounts Receivable",
        "description": "Daily customer sales slips, delivery notes, and waybills ingestion with customer rate-card reconciliation and automated batch customer invoicing.",
        "icon": "FileSpreadsheet",
        "badge": "Revenue Billing",
        "capabilities": [
            "Customer Delivery Notes and Slips OCR Extraction",
            "Customer Rate Card and SKU Price Reconciliation",
            "Automated Batch Customer Invoicing in Zoho Books",
            "Cross-Agent Handover Ingestion from F-AP",
            "Discrepancy Exception Management",
        ],
        "default_tools": [
            "generate_draft_invoices_or_bills",
            "reconcile_storage_vs_ledger",
            "auto_approve_verified_transactions",
            "raise_anomaly_clarification_requests",
        ],
        "requires_vendor_master": False,
        "default_autonomy": "semi_autonomous",
        "suggested_channels": ["EMAIL", "WHATSAPP"],
    },
    {
        "template_id": "bank-recon",
        "id": "stock_bank_recon",
        "name": "Bank & Treasury Reconciliation Agent",
        "short_name": "Bank Recon Agent",
        "section": "BANK",
        "category": "Cash & Treasury",
        "description": "24/7 bank statement and Mobile Money feed parser with automated Chart of Accounts classification and proactive 72h SLA exception querying.",
        "icon": "Landmark",
        "badge": "Treasury Recon",
        "capabilities": [
            "Automated Bank and MoMo Statement Parsing",
            "AI-Assisted Chart of Accounts Classification",
            "MoMo Electronic Transfer Levy and Fee Posting",
            "Automated 72h SLA Proactive Clarification Inquiries",
            "Bank Ledger to Subledger Matching",
        ],
        "default_tools": [
            "categorize_bank_transactions",
            "raise_anomaly_clarification_requests",
            "followup_overdue_information_requests",
            "auto_approve_verified_transactions",
        ],
        "requires_vendor_master": False,
        "default_autonomy": "semi_autonomous",
        "suggested_channels": ["EMAIL", "WHATSAPP", "TELEGRAM"],
    },
    {
        "template_id": "gl-accountant",
        "id": "stock_gl_accountant",
        "name": "General Ledger Closing & Adjustments Agent",
        "short_name": "GL Closing Agent",
        "section": "GL",
        "category": "General Ledger",
        "description": "Autonomous month-end close orchestrator, accruals and depreciation schedule calculator, subledger-to-GL tie-out, and journal vouchers.",
        "icon": "Scale",
        "badge": "Period Close",
        "capabilities": [
            "Month-End Close Checklist and Runbook Automation",
            "Prepayments Amortization and Fixed Asset Depreciation",
            "Inter-Agent Subledger Tie-Out (AR, AP, Bank to GL)",
            "Pre-Flight Anomaly and Unposted Transactions Audit",
            "Draft Manual Adjusting Journal Preparation",
        ],
        "default_tools": [
            "suggest_closing_accrual_journals",
            "post_approved_journal_to_erp",
            "reconcile_storage_vs_ledger",
        ],
        "requires_vendor_master": False,
        "default_autonomy": "copilot",
        "suggested_channels": ["EMAIL", "TELEGRAM"],
    },
    {
        "template_id": "financial-reporting",
        "id": "stock_financial_reporting",
        "name": "Financial Statement & Board Pack Agent",
        "short_name": "Financial Reporting Agent",
        "section": "FR",
        "category": "Financial Reporting",
        "description": "Synthesizes IFRS and Ghana GAAP presentation-grade Balance Sheets, P&L, Cash Flow statements, financial ratios, and executive commentary.",
        "icon": "BarChart3",
        "badge": "Board Packs",
        "capabilities": [
            "IFRS and Ghana GAAP Compliant Balance Sheet and P&L",
            "Direct and Indirect Method Cash Flow Statements",
            "Liquidity, Solvency and Profitability Ratio Synthesis",
            "Executive Narrative and Variance Commentary",
            "Exportable Board Presentation Reporting Packs",
        ],
        "default_tools": [
            "synthesize_financial_statement_pack",
        ],
        "requires_vendor_master": False,
        "default_autonomy": "semi_autonomous",
        "suggested_channels": ["EMAIL"],
    },
]


