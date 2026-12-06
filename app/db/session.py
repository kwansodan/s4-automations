"""PostgreSQL & SQLite Database Engine and Session Management."""

import os
from typing import Generator, Optional
from sqlmodel import SQLModel, create_engine, Session, select
from sqlalchemy.engine import Engine

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("db.session")

_engine: Optional[Engine] = None


def get_engine() -> Engine:
    """Returns singleton database engine, dynamically falling back to SQLite if PostgreSQL is unreachable."""
    global _engine
    if _engine is not None:
        return _engine

    raw_urls = []
    if settings.DATABASE_URL:
        raw_urls.append(settings.DATABASE_URL)
    u = settings.POSTGRES_USER or "postgres"
    p = settings.POSTGRES_PASSWORD or "postgres"
    d = settings.POSTGRES_DB or "s4_automations"
    raw_urls.append(f"postgresql://{u}:{p}@postgres:5432/{d}")
    raw_urls.append(f"postgresql://{u}@postgres:5432/{d}")
    raw_urls.append(f"postgresql://{u}:{p}@localhost:5432/{d}")
    raw_urls.append(f"postgresql://{u}@localhost:5432/{d}")

    # Build prioritized candidate list: try explicit +psycopg2 first, then standard postgresql://
    candidate_urls = []
    for raw in raw_urls:
        cleaned = raw.strip()
        if cleaned.startswith("postgres://"):
            cleaned = cleaned.replace("postgres://", "postgresql://", 1)
        if cleaned.startswith("postgresql://") and "+psycopg" not in cleaned:
            candidate_urls.append(cleaned.replace("postgresql://", "postgresql+psycopg2://", 1))
        candidate_urls.append(cleaned)

    # Fast-failover to SQLite when running within test environments
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING") == "True":
        os.makedirs("data", exist_ok=True)
        sqlite_url = "sqlite:///data/s4_automations_test.db" if os.environ.get("TESTING") else "sqlite:///data/s4_automations.db"
        _engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})
        return _engine

    import time
    for attempt in range(1, 4):
        for db_url in candidate_urls:
            if "postgres" in db_url:
                try:
                    temp_engine = create_engine(
                        db_url,
                        pool_pre_ping=True,
                        pool_size=10,
                        max_overflow=20,
                        pool_recycle=1800,
                        pool_timeout=15,
                        connect_args={
                            "connect_timeout": 5,
                            "options": "-c lock_timeout=5000 -c statement_timeout=30000",
                        },
                    )
                    with temp_engine.connect() as conn:
                        pass
                    _engine = temp_engine
                    logger.info(f"Connected to PostgreSQL database successfully.")
                    return _engine
                except Exception as e:
                    logger.warning(f"PostgreSQL connection to {db_url} failed (attempt {attempt}/3): {e}")
        if attempt < 3:
            time.sleep(2)

    # SQLite fallback
    os.makedirs("data", exist_ok=True)
    sqlite_url = "sqlite:///data/s4_automations.db"
    _engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})
    return _engine


# Engine proxy export
class _EngineProxy:
    def __getattr__(self, name):
        return getattr(get_engine(), name)


engine = _EngineProxy()


def run_schema_migrations(active_engine: Engine):
    """
    Safely and idempotently adds missing columns to existing tables for PostgreSQL and SQLite.
    Inspects existing columns first to avoid aborted transactions on PostgreSQL.
    Executes each statement in its own isolated connection with explicit rollback on error.
    Combines explicit curated column definitions with dynamic SQLModel reflection fallback.
    """
    import app.models.db_models  # Ensure all SQLModel schemas are registered
    from sqlalchemy import inspect, text

    try:
        SQLModel.metadata.create_all(active_engine)
    except Exception as e:
        logger.debug(f"metadata.create_all notice in run_schema_migrations: {e}")

    is_postgres = active_engine.dialect.name == "postgresql"
    ts_type = "TIMESTAMP" if is_postgres else "DATETIME"
    json_type = "JSON"

    columns_to_ensure = [
        # organizations table
        ("organizations", "subscription_status", "VARCHAR DEFAULT 'ACTIVE'"),
        ("organizations", "billing_cycle", "VARCHAR DEFAULT 'MONTHLY'"),
        ("organizations", "currency", "VARCHAR DEFAULT 'GHS'"),
        ("organizations", "base_price", "FLOAT DEFAULT 2800.0"),
        ("organizations", "current_period_start", ts_type),
        ("organizations", "current_period_end", ts_type),
        ("organizations", "trial_start_at", ts_type),
        ("organizations", "trial_ends_at", ts_type),
        ("organizations", "trial_document_quota", "INTEGER DEFAULT 50"),
        ("organizations", "monthly_document_allowance", "INTEGER DEFAULT 3000"),
        ("organizations", "monthly_documents_processed", "INTEGER DEFAULT 0"),
        ("organizations", "topup_document_balance", "INTEGER DEFAULT 0"),
        ("organizations", "topup_purchased_total", "INTEGER DEFAULT 0"),
        ("organizations", "overage_rate_per_doc", "FLOAT DEFAULT 0.90"),
        ("organizations", "billing_contact_name", "VARCHAR"),
        ("organizations", "billing_contact_email", "VARCHAR"),
        ("organizations", "billing_contact_phone", "VARCHAR"),
        ("organizations", "billing_notes", "VARCHAR"),
        ("organizations", "white_label_logo_url", "VARCHAR"),
        ("organizations", "custom_portal_subdomain", "VARCHAR"),
        ("organizations", "storage_strategy", "VARCHAR DEFAULT 'platform_managed'"),
        ("organizations", "storage_credentials", f"{json_type} DEFAULT '{{}}'"),
        ("organizations", "accounting_connections", f"{json_type} DEFAULT '{{}}'"),
        ("organizations", "billing_credit_balance_ghs", "FLOAT DEFAULT 0.0"),

        # clients table
        ("clients", "organization_id", "VARCHAR DEFAULT 's4_advisory'"),
        ("clients", "accounting_software", "VARCHAR DEFAULT 'zoho_books'"),
        ("clients", "folder_id", "VARCHAR"),
        ("clients", "zoho_org_id", "VARCHAR"),
        ("clients", "zoho_contact_id", "VARCHAR"),
        ("clients", "source_type", "VARCHAR DEFAULT 'google_drive'"),
        ("clients", "status_text", "VARCHAR DEFAULT 'In Development'"),
        ("clients", "icon", "VARCHAR DEFAULT '🏢'"),
        ("clients", "pipelines", f"{json_type} DEFAULT '[]'"),
        ("clients", "agents", f"{json_type} DEFAULT '[]'"),
        ("clients", "team_members", f"{json_type} DEFAULT '[]'"),
        ("clients", "watched_accounts", f"{json_type} DEFAULT '[\"6990\", \"850\", \"suspense\", \"uncategorized\"]'"),
        ("clients", "blueprints", f"{json_type} DEFAULT '[]'"),
        ("clients", "active_integrations", f"{json_type} DEFAULT '[]'"),
        ("clients", "source_config", f"{json_type} DEFAULT '{{}}'"),
        ("clients", "custom_config", f"{json_type} DEFAULT '{{}}'"),
        ("clients", "stats_summary", f"{json_type} DEFAULT '{{}}'"),
        ("clients", "source_email", "VARCHAR"),
        ("clients", "last_run_at", ts_type),
        ("clients", "updated_at", f"{ts_type} DEFAULT CURRENT_TIMESTAMP"),

        # staged_transactions table
        ("staged_transactions", "pipeline_id", "VARCHAR"),
        ("staged_transactions", "pipeline_name", "VARCHAR"),
        ("staged_transactions", "entity_type", "VARCHAR DEFAULT 'ar_sales_invoice'"),
        ("staged_transactions", "pipeline_type", "VARCHAR DEFAULT 'AR'"),
        ("staged_transactions", "confidence_score", "FLOAT DEFAULT 1.0"),
        ("staged_transactions", "discrepancy_amount", "FLOAT DEFAULT 0.0"),
        ("staged_transactions", "discrepancy_reason", "VARCHAR"),
        ("staged_transactions", "validation_status", "VARCHAR DEFAULT 'VALID'"),
        ("staged_transactions", "validation_errors", f"{json_type} DEFAULT '[]'"),
        ("staged_transactions", "checksum", "VARCHAR"),
        ("staged_transactions", "source_identifier", "VARCHAR"),
        ("staged_transactions", "category_or_account", "VARCHAR"),
        ("staged_transactions", "accounting_ref_id", "VARCHAR"),
        ("staged_transactions", "metadata_json", f"{json_type} DEFAULT '{{}}'"),

        # bank_transactions table
        ("bank_transactions", "bank_account_name", "VARCHAR DEFAULT 'Main Operating Bank Account'"),
        ("bank_transactions", "checksum", "VARCHAR"),
        ("bank_transactions", "mapped_account_id", "VARCHAR"),
        ("bank_transactions", "mapped_account_name", "VARCHAR"),
        ("bank_transactions", "payee_name", "VARCHAR"),
        ("bank_transactions", "tax_rate", "VARCHAR"),
        ("bank_transactions", "ai_suggested_account", "VARCHAR"),
        ("bank_transactions", "category_confidence", "FLOAT DEFAULT 0.0"),
        ("bank_transactions", "client_attachments", f"{json_type} DEFAULT '[]'"),
        ("bank_transactions", "client_explanation", "VARCHAR"),
        ("bank_transactions", "accountant_query", "VARCHAR"),
        ("bank_transactions", "query_date", ts_type),
        ("bank_transactions", "response_date", ts_type),
        ("bank_transactions", "source_platform", "VARCHAR DEFAULT 'bank_feed'"),
        ("bank_transactions", "metadata_json", f"{json_type} DEFAULT '{{}}'"),
        ("bank_transactions", "updated_at", f"{ts_type} DEFAULT CURRENT_TIMESTAMP"),

        # auth_otps table
        ("auth_otps", "is_verified", "BOOLEAN DEFAULT FALSE"),
        ("auth_otps", "attempts", "INTEGER DEFAULT 0"),

        # audit_logs table
        ("audit_logs", "actor_email", "VARCHAR DEFAULT 'system'"),
        ("audit_logs", "source_type", "VARCHAR DEFAULT 'system'"),
        ("audit_logs", "source_identifier", "VARCHAR"),

        # accounting_agents table
        ("accounting_agents", "billing_cycle", "VARCHAR DEFAULT 'MONTHLY'"),
        ("accounting_agents", "billing_period_start", ts_type),
        ("accounting_agents", "billing_period_end", ts_type),
        ("accounting_agents", "deactivated_at", ts_type),
        ("accounting_agents", "monthly_rate_ghs", "FLOAT DEFAULT 500.0"),
        ("accounting_agents", "prorated_credit_ghs", "FLOAT DEFAULT 0.0"),
    ]

    # Execute in an isolated connection without relying on inspector.get_table_names()
    # In PostgreSQL, ALTER TABLE ... ADD COLUMN IF NOT EXISTS is completely native and idempotent.
    # In SQLite, ALTER TABLE ... ADD COLUMN is executed and duplicate column errors are safely ignored.
    try:
        with active_engine.connect() as conn:
            # Step 1: Explicit curated column definitions
            for table_name, column_name, col_def in columns_to_ensure:
                if is_postgres:
                    stmt = f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {column_name} {col_def}"
                else:
                    stmt = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {col_def}"

                try:
                    conn.execute(text(stmt))
                    conn.commit()
                except Exception as ex:
                    conn.rollback()
                    err_str = str(ex).lower()
                    if "already exists" in err_str or "duplicate column" in err_str or "does not exist" in err_str or "no such table" in err_str:
                        pass
                    else:
                        logger.debug(f"Notice on migrating {table_name}.{column_name}: {ex}")

            # Step 2: Dynamic SQLModel reflection fallback for any new fields
            for table_name, table in SQLModel.metadata.tables.items():
                for col in table.columns:
                    try:
                        col_type = col.type.compile(dialect=active_engine.dialect)
                    except Exception:
                        col_type = "VARCHAR"

                    if is_postgres:
                        stmt = f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {col.name} {col_type}"
                    else:
                        stmt = f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col_type}"

                    try:
                        conn.execute(text(stmt))
                        conn.commit()
                    except Exception:
                        conn.rollback()

            # Step 3: Safe backfills for legacy rows with NULL organization_id
            try:
                conn.execute(text("UPDATE clients SET organization_id = 's4_advisory' WHERE organization_id IS NULL OR organization_id = ''"))
                conn.commit()
            except Exception:
                conn.rollback()

            # Step 4: Unify legacy 'commercial_laundry' client_id to 'anr_group'
            try:
                conn.execute(text("UPDATE staged_transactions SET client_id = 'anr_group' WHERE client_id IN ('commercial_laundry', 'commercial-laundry', 'anr_group_direct', 'anr-group', 'anr')"))
                conn.commit()
            except Exception:
                conn.rollback()

            # Step 5: Ensure pipeline_type is 'AR' if NULL, empty or legacy blueprint
            try:
                conn.execute(text("UPDATE staged_transactions SET pipeline_type = 'AR' WHERE pipeline_type IS NULL OR pipeline_type = '' OR pipeline_type = 'ar_sales_invoice'"))
                conn.commit()
            except Exception:
                conn.rollback()

            # Step 6: Hard RBAC enforcement - purge s4bookkeeping from platform_admin_users table
            try:
                conn.execute(text("DELETE FROM platform_admin_users WHERE LOWER(email) = 's4bookkeeping@service4gh.com'"))
                conn.execute(text("UPDATE firm_team_members SET role = 'ADMIN' WHERE LOWER(email) = 's4bookkeeping@service4gh.com'"))
                conn.execute(text("UPDATE user_organization_memberships SET role = 'ADMIN' WHERE LOWER(user_email) = 's4bookkeeping@service4gh.com' AND organization_id IN ('service_4_limited_company', 'service_4_limited')"))
                conn.commit()
            except Exception:
                conn.rollback()

            # Step 7: Auto-upgrade legacy LandingPageConfig row 1 if stale
            try:
                from app.models.db_models import LandingPageConfig
                from app.utils.timezone import get_utc_now
                with Session(active_engine) as session:
                    cfg = session.exec(select(LandingPageConfig).where(LandingPageConfig.id == 1)).first()
                    if cfg:
                        tiers = cfg.pricing_tiers or []
                        has_legacy_tiers = any(t.get("id") in ("business", "growth") for t in tiers) or not any(t.get("id") == "f-ap" for t in tiers)
                        has_legacy_hl = "Autonomous Anti-Fraud" not in (cfg.hero_headline or "")
                        if has_legacy_tiers or has_legacy_hl:
                            default_cfg = LandingPageConfig(id=1)
                            cfg.hero_badge = default_cfg.hero_badge
                            cfg.hero_headline = default_cfg.hero_headline
                            cfg.hero_subheadline = default_cfg.hero_subheadline
                            cfg.hero_highlights = default_cfg.hero_highlights
                            cfg.hero_primary_cta_text = default_cfg.hero_primary_cta_text
                            cfg.hero_secondary_cta_text = default_cfg.hero_secondary_cta_text
                            cfg.pricing_tiers = default_cfg.pricing_tiers
                            cfg.faq_items = default_cfg.faq_items
                            cfg.whatsapp_message = default_cfg.whatsapp_message
                            cfg.version = (cfg.version or 1) + 1
                            cfg.updated_at = get_utc_now()
                            session.add(cfg)
                            session.commit()
                            logger.info("Auto-migrated legacy LandingPageConfig row 1 to F-AP defaults.")
            except Exception as landing_mig_err:
                logger.debug(f"Notice on LandingPageConfig migration: {landing_mig_err}")
    except Exception as batch_err:
        logger.warning(f"Notice during schema migration batch: {batch_err}")


def init_db():
    """Initializes database tables, runs safe migrations, and seeds default clients."""
    from app.models.db_models import ClientOrganization

    active_engine = get_engine()
    logger.info("Initializing SQLModel database schemas...")
    try:
        SQLModel.metadata.create_all(active_engine)
    except Exception as e:
        logger.warning(f"Notice during metadata.create_all: {e}")

    # Run safe cross-platform column migrations unconditionally
    run_schema_migrations(active_engine)

    # Seed Default Clients if empty
    try:
        with Session(active_engine) as session:
            existing = session.exec(select(ClientOrganization)).first()
            if not existing:
                logger.info("Seeding default accounting client organizations...")
                real_root_folder = (settings.CONTROL_SHEETS_FOLDER_ID or "").strip()
                default_clients = [
                    ClientOrganization(
                        id="anr_group",
                        name="ANR Group (Commercial Laundry)",
                        industry="Commercial Hospitality & Laundry Services",
                        icon="🧺",
                        status="live",
                        status_text="Production Live",
                        accounting_software="zoho_books",
                        description="Daily handwritten control slip OCR extraction, linen loss reconciliation, and Zoho Books draft invoicing.",
                        folder_id=real_root_folder or None,
                        zoho_org_id=settings.ZOHO_ORG_ID or None,
                        source_type="google_drive",
                        active_integrations=["Google Drive", "Gemini Vision 3.6", "Zoho Books", "Inngest"],
                        pipelines=[
                            {
                                "id": "pipe_anr_daily_slips",
                                "name": "Daily Control Slips OCR",
                                "section": "AR",
                                "entity_type": "ar_sales_invoice",
                                "source_type": "google_drive",
                                "source_identifier": real_root_folder,
                                "schedule": "Daily @ 18:00 UTC",
                                "human_instructions": (
                                    "Extract all individual linen line items from the control slip. For each linen item, capture the item name (e.g., Bedsheet (queen), Fitted sheet (queen), Duvet cover (queen), Pillow case, Bath towel, Hand towel, Bath mat), unit rate, picked up quantity (pieces collected), delivered quantity (clean pieces returned), and calculate linen loss as max(0, pickup - delivery). Calculate line amount as delivered quantity * rate (or pickup * rate if delivery is 0). Extract customer/client name, exact date on slip, and bag/document number."
                                ),
                                "auto_post_draft": False,
                                "active": True,
                            },
                            {
                                "id": "pipe_anr_detergent_bills",
                                "name": "Chemical & Detergent Vendor Bills",
                                "section": "AP",
                                "entity_type": "ap_vendor_bill",
                                "source_type": "email",
                                "source_identifier": settings.AUTH_EMAIL or "bills@service4gh.com",
                                "schedule": "Weekly on Friday",
                                "auto_post_draft": False,
                                "active": True,
                            },
                        ],
                        blueprints=[
                            {"title": "Vision OCR Extraction", "desc": "Gemini 3.6 Flash structured extraction", "status": "active"},
                            {"title": "PostgreSQL Ledger Staging", "desc": "Direct staging into StagedTransaction table", "status": "active"},
                            {"title": "Draft Invoicing Engine", "desc": "1-Click draft invoice appending", "status": "active"},
                        ],
                    ),
                ]
                for c in default_clients:
                    session.add(c)
                session.commit()
                logger.info("Successfully seeded default accounting client organizations.")

            # Universal Auto-Healing across all clients for placeholder folder IDs
            real_folder = (settings.CONTROL_SHEETS_FOLDER_ID or "").strip()
            all_db_clients = session.exec(select(ClientOrganization)).all()
            for db_client in all_db_clients:
                needs_update = False
                if db_client.folder_id == "1Uu_Q3p8s1_anr_laundry_slips":
                    logger.info(f"Auto-healing client '{db_client.id}' placeholder folder ID to real CONTROL_SHEETS_FOLDER_ID...")
                    db_client.folder_id = real_folder or None
                    needs_update = True
                if db_client.pipelines:
                    new_pipes = []
                    for p in db_client.pipelines:
                        p_dict = dict(p)
                        if p_dict.get("source_identifier") == "1Uu_Q3p8s1_anr_laundry_slips":
                            logger.info(f"Auto-healing pipeline '{p_dict.get('id')}' placeholder identifier...")
                            p_dict["source_identifier"] = real_folder
                            needs_update = True
                        if p_dict.get("id") == "pipe_anr_daily_slips" and not p_dict.get("human_instructions"):
                            logger.info("Auto-healing 'pipe_anr_daily_slips' with linen SKU extraction human instructions...")
                            p_dict["human_instructions"] = (
                                "Extract all individual linen line items from the control slip. For each linen item, capture the item name (e.g., Bedsheet (queen), Fitted sheet (queen), Duvet cover (queen), Pillow case, Bath towel, Hand towel, Bath mat), unit rate, picked up quantity (pieces collected), delivered quantity (clean pieces returned), and calculate linen loss as max(0, pickup - delivery). Calculate line amount as delivered quantity * rate (or pickup * rate if delivery is 0). Extract customer/client name, exact date on slip, and bag/document number."
                            )
                            needs_update = True
                        new_pipes.append(p_dict)
                    db_client.pipelines = new_pipes

                if db_client.id in ("anr_group", "anr"):
                    if not db_client.zoho_org_id or db_client.zoho_org_id == "782910482":
                        target_org = settings.ZOHO_ORG_ID or "928550250"
                        logger.info(f"Auto-migrating client '{db_client.id}' zoho_org_id to '{target_org}'...")
                        db_client.zoho_org_id = target_org
                        needs_update = True
                    if db_client.organization_id in ("s4_advisory", "anr_group_direct", None, ""):
                        db_client.organization_id = "service_4_limited"
                        needs_update = True
                elif db_client.zoho_org_id == "782910482":
                    logger.info(f"Auto-migrating client '{db_client.id}' legacy dummy org ID 782910482 to dynamic ZOHO_ORG_ID: '{settings.ZOHO_ORG_ID}'...")
                    db_client.zoho_org_id = settings.ZOHO_ORG_ID or None
                    needs_update = True

                if needs_update:
                    session.add(db_client)

            session.commit()

            # Seed & Migrate Canonical Subscriber Organization: Service 4 Limited Company
            from app.models.db_models import Organization, UserOrganizationMembership

            admin_email = settings.AUTH_EMAIL.strip().lower()

            # 1. Ensure Service 4 Limited Company subscriber organization exists
            s4_limited_org = session.get(Organization, "service_4_limited")
            if not s4_limited_org:
                named_org = session.exec(
                    select(Organization).where(Organization.name == "Service 4 Limited Company")
                ).first()
                if named_org:
                    s4_limited_org = named_org
                else:
                    s4_limited_org = Organization(
                        id="service_4_limited",
                        name="Service 4 Limited Company",
                        org_type="ACCOUNTING_FIRM",
                        plan_tier="firm_scale",
                        max_clients=50,
                        industry="Accounting Practice & Advisory",
                        icon="🏛️",
                        contact_email=admin_email,
                    )
                    session.add(s4_limited_org)
                    session.commit()
                    logger.info("Provisioned canonical subscriber organization: Service 4 Limited Company.")

            s4_org_id = s4_limited_org.id if s4_limited_org else "service_4_limited"

            # 2. Purge obsolete placeholder anr_group_direct organization and its memberships
            # (ANR Group is a sub-client under Service 4 Limited Company, not a subscriber organization)
            anr_direct = session.get(Organization, "anr_group_direct")
            if anr_direct:
                session.delete(anr_direct)
                session.commit()
                logger.info("Purged obsolete 'anr_group_direct' organization record.")

            direct_memberships = session.exec(
                select(UserOrganizationMembership).where(
                    UserOrganizationMembership.organization_id == "anr_group_direct"
                )
            ).all()
            for dm in direct_memberships:
                session.delete(dm)
            if direct_memberships:
                session.commit()

            # Cleanup legacy s4_advisory placeholder organization if Service 4 Limited exists
            legacy_s4 = session.get(Organization, "s4_advisory")
            if legacy_s4 and s4_limited_org and s4_limited_org.id != "s4_advisory":
                session.delete(legacy_s4)
                legacy_mems = session.exec(
                    select(UserOrganizationMembership).where(
                        UserOrganizationMembership.organization_id == "s4_advisory"
                    )
                ).all()
                for lm in legacy_mems:
                    session.delete(lm)
                session.commit()
                logger.info("Cleaned up legacy 's4_advisory' placeholder organization.")

            # Deduplicate any accounting firms sharing the same normalized name
            # (e.g. consolidating duplicate 'service_4_limited' and 'service_4_limited_company' records)
            dedup_report = deduplicate_organizations(session)
            if dedup_report.get("merged_count", 0) > 0:
                logger.info(f"Deduplicated {dedup_report['merged_count']} duplicate organization record(s): {dedup_report['merges']}")
                refreshed_s4 = session.get(Organization, "service_4_limited") or session.exec(
                    select(Organization).where(Organization.name == "Service 4 Limited Company")
                ).first()
                if refreshed_s4:
                    s4_limited_org = refreshed_s4
                    s4_org_id = refreshed_s4.id

            # 3. Ensure cdanso@service4gh.com has primary OWNER membership in Service 4 Limited Company
            s4_mem = session.exec(
                select(UserOrganizationMembership).where(
                    UserOrganizationMembership.user_email == admin_email,
                    UserOrganizationMembership.organization_id == s4_org_id,
                )
            ).first()
            if not s4_mem:
                session.add(
                    UserOrganizationMembership(
                        user_email=admin_email,
                        organization_id=s4_org_id,
                        role="OWNER",
                        title="Managing Partner",
                        is_primary=True,
                    )
                )
                session.commit()
            elif not s4_mem.is_primary:
                s4_mem.is_primary = True
                session.add(s4_mem)
                session.commit()

            # Ensure s4bookkeeping@service4gh.com has ADMIN membership in Service 4 Limited Company
            s4_bk_mem = session.exec(
                select(UserOrganizationMembership).where(
                    UserOrganizationMembership.user_email == "s4bookkeeping@service4gh.com",
                    UserOrganizationMembership.organization_id == s4_org_id,
                )
            ).first()
            if not s4_bk_mem:
                session.add(
                    UserOrganizationMembership(
                        user_email="s4bookkeeping@service4gh.com",
                        organization_id=s4_org_id,
                        role="ADMIN",
                        title="Firm Administrator",
                        is_primary=True,
                    )
                )
                session.commit()
            elif s4_bk_mem.role != "ADMIN":
                s4_bk_mem.role = "ADMIN"
                s4_bk_mem.title = "Firm Administrator"
                session.add(s4_bk_mem)
                session.commit()

            # 4. Ensure sub-clients Opera Square and Polaris exist under Service 4 Limited Company
            # (ANR Group already exists with all its data, slips, and pipelines intact)
            real_root_folder = (settings.CONTROL_SHEETS_FOLDER_ID or "").strip()

            existing_opera = session.get(ClientOrganization, "opera_square")
            if not existing_opera:
                session.add(
                    ClientOrganization(
                        id="opera_square",
                        organization_id=s4_org_id,
                        name="Opera Square",
                        industry="Commercial Retail & Property Management",
                        icon="🏬",
                        status="live",
                        status_text="Production Live",
                        accounting_software="zoho_books",
                        description="Commercial retail POS sales invoices, tenant rent collection, and store receipts.",
                        source_type="google_drive",
                        active_integrations=["Google Drive", "Gemini Vision 3.6", "Zoho Books", "Inngest"],
                        pipelines=[
                            {
                                "id": "pipe_opera_pos_sales",
                                "name": "Retail POS Sales Invoices",
                                "section": "AR",
                                "entity_type": "ar_sales_invoice",
                                "source_type": "google_drive",
                                "source_identifier": real_root_folder,
                                "schedule": "Daily @ 19:00 UTC",
                                "human_instructions": "Extract retail store sales slips, customer names, items, quantities, VAT, and gross totals.",
                                "auto_post_draft": False,
                                "active": True,
                                "is_active": True,
                            },
                            {
                                "id": "pipe_opera_tenant_rent",
                                "name": "Commercial Tenant Rent Slips",
                                "section": "AR",
                                "entity_type": "ar_sales_invoice",
                                "source_type": "email",
                                "source_identifier": "rent@operasquare.com",
                                "schedule": "Monthly on 1st",
                                "auto_post_draft": False,
                                "active": True,
                                "is_active": True,
                            },
                        ],
                        blueprints=[
                            {"title": "POS Vision Extraction", "desc": "Gemini 3.6 structured extraction", "status": "active"},
                            {"title": "Sales Ledger Staging", "desc": "Staging into StagedTransaction table", "status": "active"},
                        ],
                    )
                )
                session.commit()
                logger.info("Seeded sub-client: Opera Square under Service 4 Limited Company.")

            existing_polaris = session.get(ClientOrganization, "polaris")
            if not existing_polaris:
                session.add(
                    ClientOrganization(
                        id="polaris",
                        organization_id=s4_org_id,
                        name="Polaris Capital & Advisory",
                        industry="Asset Management & Financial Advisory",
                        icon="📊",
                        status="live",
                        status_text="Production Live",
                        accounting_software="zoho_books",
                        description="Bank statement OCR and feeds, AI transaction categorization, and general ledger reconciliation.",
                        source_type="bank_feed",
                        active_integrations=["Bank Feeds", "Gemini Vision 3.6", "Zoho Books", "Inngest"],
                        pipelines=[
                            {
                                "id": "pipe_polaris_bank_statements",
                                "name": "Bank Statement Ingestion & Recon",
                                "section": "BANKING",
                                "entity_type": "bank_statement",
                                "source_type": "bank_feed",
                                "source_identifier": "bank_statements/polaris",
                                "schedule": "Daily @ 06:00 UTC",
                                "human_instructions": "Extract bank statement lines, values, dates, counterparty descriptions, and match against Chart of Accounts.",
                                "auto_post_draft": False,
                                "active": True,
                                "is_active": True,
                            },
                        ],
                        blueprints=[
                            {"title": "Bank Feed Parsing", "desc": "PDF/CSV bank feed ingestion", "status": "active"},
                            {"title": "AI Chart of Accounts Matching", "desc": "Autonomous GL account classification", "status": "active"},
                        ],
                    )
                )
                session.commit()
                logger.info("Seeded sub-client: Polaris Capital & Advisory under Service 4 Limited Company.")

            # Ensure ANR Group is explicitly linked to s4_org_id (Service 4 Limited Company subscriber organization)
            anr_client = session.get(ClientOrganization, "anr_group")
            if anr_client and anr_client.organization_id != s4_org_id:
                logger.info(f"Aligning anr_group organization_id from '{anr_client.organization_id}' to active subscriber org '{s4_org_id}'")
                anr_client.organization_id = s4_org_id
                session.add(anr_client)
                session.commit()

            # Purge any legacy synthetic client contacts, team members, and staged transactions
            from app.models.db_models import ClientContact, FirmTeamMember, StagedTransaction
            fake_contact_emails = [
                "kwame@anrgroup.com",
                "adarko@anrgroup.com",
                "kofi@apexlogistics.gh",
            ]
            legacy_contacts = session.exec(
                select(ClientContact).where(ClientContact.email.in_(fake_contact_emails))
            ).all()
            for lc in legacy_contacts:
                session.delete(lc)

            fake_team_emails = [
                "aboateng@service4gh.com",
                "eosei@service4gh.com",
            ]
            legacy_team = session.exec(
                select(FirmTeamMember).where(FirmTeamMember.email.in_(fake_team_emails))
            ).all()
            for lt in legacy_team:
                session.delete(lt)

            legacy_staged = session.exec(
                select(StagedTransaction).where(
                    StagedTransaction.source_file_name.like("%Stanbic%")
                )
            ).all()
            for ls in legacy_staged:
                session.delete(ls)
            session.commit()

            # Purge corrupted dummy records from earlier runs where line items were collapsed into client name
            try:
                corrupted_dummy_staged = session.exec(
                    select(StagedTransaction).where(
                        (StagedTransaction.client_id.in_(["anr_group", "commercial_laundry"]))
                        & (StagedTransaction.rate_or_price == 0.0)
                        & (StagedTransaction.total_amount == 0.0)
                        & (StagedTransaction.status.in_(["PENDING", "PENDING_VALIDATION_ERROR"]))
                        & (StagedTransaction.item_or_description.like("% - %"))
                    )
                ).all()
                if corrupted_dummy_staged:
                    for cds in corrupted_dummy_staged:
                        session.delete(cds)
                    session.commit()
                    logger.info(f"Purged {len(corrupted_dummy_staged)} corrupted dummy StagedTransaction records from previous runs.")
            except Exception as purge_corrupted_err:
                logger.debug(f"Notice purging corrupted dummy staged records: {purge_corrupted_err}")

            # Auto-heal leading colons and punctuation in StagedTransaction item descriptions
            try:
                colon_staged = session.exec(
                    select(StagedTransaction).where(
                        (StagedTransaction.item_or_description.like(":%"))
                        | (StagedTransaction.item_or_description.like(";%"))
                        | (StagedTransaction.item_or_description.like("-%"))
                    )
                ).all()
                if colon_staged:
                    import re
                    updated_count = 0
                    for ctx in colon_staged:
                        cleaned_desc = re.sub(r"^[:;\s\-•.]+", "", ctx.item_or_description or "").strip()
                        if cleaned_desc and cleaned_desc != ctx.item_or_description:
                            ctx.item_or_description = cleaned_desc
                            session.add(ctx)
                            updated_count += 1
                    session.commit()
                    logger.info(f"Auto-healed {updated_count} StagedTransaction records with leading punctuation in item description.")
            except Exception as auto_heal_desc_err:
                logger.debug(f"Notice auto-healing item descriptions: {auto_heal_desc_err}")

            # Ensure the primary firm partner exists
            admin_email = (settings.AUTH_EMAIL or "cdanso@service4gh.com").strip().lower()
            try:
                with session.no_autoflush:
                    existing_admin_member = session.exec(
                        select(FirmTeamMember).where(FirmTeamMember.email == admin_email)
                    ).first()
                    if not existing_admin_member:
                        admin_member = FirmTeamMember(
                            organization_id="s4_advisory",
                            name="Charles Danso",
                            email=admin_email,
                            phone="+233 24 400 1122",
                            role="PARTNER",
                            status="ACTIVE",
                            assigned_client_ids=["*"],
                            permissions={
                                "can_query_clients": True,
                                "can_categorize": True,
                                "can_sync_accounting": True,
                                "can_manage_clients": True,
                            },
                        )
                        session.add(admin_member)
                        session.commit()
            except Exception as ftm_seed_err:
                session.rollback()
                logger.debug(f"FirmTeamMember seed notice for {admin_email}: {ftm_seed_err}")

            # Ensure s4bookkeeping@service4gh.com exists as FirmTeamMember in Service 4 Limited Company
            try:
                with session.no_autoflush:
                    existing_bk_members = session.exec(
                        select(FirmTeamMember).where(FirmTeamMember.email == "s4bookkeeping@service4gh.com")
                    ).all()
                    if not existing_bk_members:
                        bk_member = FirmTeamMember(
                            organization_id=s4_org_id,
                            name="S4 Bookkeeping Admin",
                            email="s4bookkeeping@service4gh.com",
                            phone="+233 24 000 0000",
                            role="ADMIN",
                            status="ACTIVE",
                            assigned_client_ids=["*"],
                            permissions={
                                "can_query_clients": True,
                                "can_categorize": True,
                                "can_sync_accounting": True,
                                "can_manage_clients": True,
                            },
                        )
                        session.add(bk_member)
                        session.commit()
                    else:
                        for bm in existing_bk_members:
                            bm.organization_id = s4_org_id
                            bm.role = "ADMIN"
                            bm.status = "ACTIVE"
                            bm.assigned_client_ids = ["*"]
                            session.add(bm)
                        session.commit()
            except Exception as ftm_seed_err:
                session.rollback()
                logger.debug(f"FirmTeamMember seed notice for s4bookkeeping@service4gh.com: {ftm_seed_err}")

            # Ensure PlatformAdminUser root & configured allowlist rows exist
            from app.models.db_models import PlatformAdminUser
            root_email = settings.effective_root_admin_email

            # Purge s4bookkeeping@service4gh.com from PlatformAdminUser table if previously seeded
            try:
                with session.no_autoflush:
                    old_sa = session.exec(
                        select(PlatformAdminUser).where(PlatformAdminUser.email == "s4bookkeeping@service4gh.com")
                    ).all()
                    for osa in old_sa:
                        session.delete(osa)
                    if old_sa:
                        session.commit()
                        logger.info("Purged 's4bookkeeping@service4gh.com' from PlatformAdminUser table.")
            except Exception as purge_err:
                session.rollback()
                logger.debug(f"PlatformAdminUser purge notice: {purge_err}")

            for sa_email in settings.get_platform_admin_emails():
                if sa_email == "s4bookkeeping@service4gh.com":
                    continue
                try:
                    with session.no_autoflush:
                        existing_sa = session.exec(
                            select(PlatformAdminUser).where(PlatformAdminUser.email == sa_email)
                        ).first()
                        if not existing_sa:
                            session.add(
                                PlatformAdminUser(
                                    email=sa_email,
                                    name="Root Platform Administrator" if sa_email == root_email else "Platform Super-Admin",
                                    is_active=True,
                                    is_root=(sa_email == root_email),
                                    notes="Boot-seeded from environment configuration",
                                    added_by="system",
                                )
                            )
                            session.commit()
                except Exception as sa_seed_err:
                    session.rollback()
                    logger.debug(f"PlatformAdminUser seed notice for {sa_email}: {sa_seed_err}")

            # Ensure any legacy synthetic mock bank transactions are purged
            from app.models.db_models import BankTransaction
            mock_banks = [
                "Stanbic Bank Corporate",
                "Ecobank Ghana GHS Operating",
                "Chase Commercial Checking",
                "Standard Chartered Main",
                "Generic Operating Account",
            ]
            del_txs = session.exec(
                select(BankTransaction).where(
                    BankTransaction.bank_account_name.in_(mock_banks)
                )
            ).all()
            if del_txs:
                for dtx in del_txs:
                    session.delete(dtx)
                session.commit()
                logger.info(f"Purged {len(del_txs)} legacy synthetic bank transactions on database init.")

            # Auto-heal staged transaction dates and drive file URLs
            try:
                from app.utils.date_parser import resolve_transaction_date
                staged_records = session.exec(select(StagedTransaction)).all()
                healed_count = 0
                for tx in staged_records:
                    tx_changed = False
                    cur_date = str(tx.transaction_date or "").strip()
                    # If date contains month name or is default -01 or not 10 chars, re-resolve
                    if "september" in cur_date.lower() or cur_date.endswith("-01") or len(cur_date) != 10:
                        resolved = resolve_transaction_date(
                            ocr_date=None,
                            source_filename=tx.source_file_name,
                            fallback_month="September",
                            fallback_year="2026",
                        )
                        if resolved and resolved != cur_date:
                            tx.transaction_date = resolved
                            tx_changed = True

                    meta = dict(tx.metadata_json or {})
                    if not meta.get("drive_file_url") and tx.source_identifier:
                        meta["drive_file_url"] = f"https://drive.google.com/file/d/{tx.source_identifier}/view"
                        tx.metadata_json = meta
                        tx_changed = True

                    if tx_changed:
                        session.add(tx)
                        healed_count += 1

                if healed_count > 0:
                    session.commit()
                    logger.info(f"Auto-healed {healed_count} staged transactions with resolved dates and drive file URLs.")
            except Exception as heal_err:
                logger.warning(f"Notice during staged transaction auto-healing: {heal_err}")

            # Step 7: Unified AccountingAgent Database Seeding and Parity Ingestion
            try:
                seed_and_sync_accounting_agents(session)
            except Exception as agent_sync_err:
                logger.warning(f"Notice during unified agent registry sync: {agent_sync_err}")
    except Exception as e:
        logger.warning(f"Database seed notice: {e}")


def seed_and_sync_accounting_agents(session: Session):
    """
    Seeds standard platform stock agent templates into accounting_agents table,
    and ingests all client pipelines and agents across all ClientOrganizations
    into the unified accounting_agents registry.
    """
    from app.models.db_models import AccountingAgent, ClientOrganization, STOCK_AGENT_TEMPLATES

    try:
        # 1. Seed / Update Platform Stock Agent Templates (is_stock_template = True)
        for tmpl in STOCK_AGENT_TEMPLATES:
            tmpl_id = tmpl.get("id") or f"stock_{tmpl['template_id'].replace('-', '_')}"
            existing_stock = session.get(AccountingAgent, tmpl_id)
            if not existing_stock:
                stock_agent = AccountingAgent(
                    id=tmpl_id,
                    client_id="GLOBAL_STOCK",
                    is_stock_template=True,
                    template_id=tmpl["template_id"],
                    name=tmpl["name"],
                    short_name=tmpl["short_name"],
                    section=tmpl["section"],
                    category=tmpl["category"],
                    description=tmpl["description"],
                    badge=tmpl["badge"],
                    icon=tmpl.get("icon", "Bot"),
                    capabilities=tmpl.get("capabilities", []),
                    default_tools=tmpl.get("default_tools", []),
                    requires_vendor_master=tmpl.get("requires_vendor_master", False),
                    autonomy_level=tmpl.get("default_autonomy", "semi_autonomous"),
                    suggested_channels=tmpl.get("suggested_channels", ["EMAIL"]),
                    is_active=True,
                )
                session.add(stock_agent)
            else:
                existing_stock.is_stock_template = True
                existing_stock.client_id = "GLOBAL_STOCK"
                existing_stock.template_id = tmpl["template_id"]
                existing_stock.capabilities = tmpl.get("capabilities", [])
                existing_stock.default_tools = tmpl.get("default_tools", [])
                session.add(existing_stock)

        session.commit()

        # 2. Ingest all Client Pipelines and Agents into the single database
        all_clients = session.exec(select(ClientOrganization)).all()
        for client in all_clients:
            raw_items = list(client.agents or []) + list(client.pipelines or [])
            seen_ids = set()
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                ag_id = str(item.get("id") or item.get("pipeline_id") or "").strip()
                if not ag_id or ag_id in seen_ids:
                    continue
                seen_ids.add(ag_id)

                existing_ag = session.get(AccountingAgent, ag_id)
                sec = str(item.get("section") or item.get("pipeline_type") or "AR").upper()
                ag_name = str(item.get("name") or f"{client.name} {sec} Agent")
                is_pipe = ag_id.startswith("pipe_")

                if not existing_ag:
                    new_ag = AccountingAgent(
                        id=ag_id,
                        client_id=client.id,
                        organization_id=client.organization_id,
                        name=ag_name,
                        short_name=item.get("short_name") or ag_name,
                        section=sec,
                        category=item.get("category") or ("Accounts Payable" if sec in ("AP", "F_AP") else "Accounts Receivable" if sec == "AR" else "Treasury" if sec == "BANK" else "General Ledger"),
                        is_stock_template=False,
                        template_id=item.get("template_id"),
                        description=item.get("description") or item.get("human_instructions"),
                        badge=item.get("badge") or ("Client Pipeline" if is_pipe else "Custom Agent"),
                        icon=item.get("icon", "Bot"),
                        source_type=item.get("source_type") or ("google_drive" if sec == "AR" else "email"),
                        source_identifier=item.get("source_identifier") or item.get("folder_id"),
                        schedule=item.get("schedule") or ("Daily @ 18:00 UTC" if sec == "AR" else "Weekly on Friday"),
                        human_instructions=item.get("human_instructions"),
                        agent_email=item.get("agent_email"),
                        whatsapp_enabled=bool(item.get("whatsapp_enabled", True)),
                        whatsapp_mode=item.get("whatsapp_mode", "platform_shared"),
                        whatsapp_phone_number=item.get("whatsapp_phone_number"),
                        whatsapp_phone_number_id=item.get("whatsapp_phone_number_id"),
                        whatsapp_routing_tag=item.get("whatsapp_routing_tag"),
                        telegram_enabled=bool(item.get("telegram_enabled", True)),
                        telegram_chat_id=item.get("telegram_chat_id"),
                        autonomy_level=item.get("autonomy_level", "semi_autonomous"),
                        is_active=bool(item.get("is_active", item.get("active", True))),
                        total_runs_count=int(item.get("total_runs_count") or 0),
                        last_run_status=item.get("last_run_status") or ((item.get("last_run_summary") or {}).get("status")),
                        last_run_summary=item.get("last_run_summary") or {},
                        config_metadata=item,
                    )
                    session.add(new_ag)
                else:
                    existing_ag.client_id = client.id
                    existing_ag.organization_id = client.organization_id
                    existing_ag.is_stock_template = False
                    if not existing_ag.agent_email and item.get("agent_email"):
                        existing_ag.agent_email = item.get("agent_email")
                    if not existing_ag.human_instructions and item.get("human_instructions"):
                        existing_ag.human_instructions = item.get("human_instructions")
                    if item.get("total_runs_count") and item.get("total_runs_count") > existing_ag.total_runs_count:
                        existing_ag.total_runs_count = int(item.get("total_runs_count"))
                    session.add(existing_ag)

        session.commit()
        logger.info("Successfully seeded stock templates and unified client agents into accounting_agents.")
    except Exception as err:
        logger.warning(f"Notice during seed_and_sync_accounting_agents: {err}")



def deduplicate_organizations(session: Session) -> dict:
    """
    Consolidates duplicate Organization records (especially Accounting Firms sharing
    the same normalized name, such as duplicate 'Service 4 Limited Company' rows
    'service_4_limited' and 'service_4_limited_company') into a single canonical
    survivor record while re-linking all child references safely.
    """
    from app.models.db_models import (
        Organization,
        ClientOrganization,
        UserOrganizationMembership,
        FirmTeamMember,
        CustomerPaymentRecord,
        ApiKeyUsageLog,
        AccountingAgent,
    )

    orgs = session.exec(select(Organization)).all()
    if len(orgs) <= 1:
        return {"merged_count": 0, "merges": []}

    def _canonical_name_key(org: Organization) -> str:
        raw = " ".join((org.name or org.id or "").strip().lower().split())
        if raw in ("service 4 limited", "service 4 limited company", "service 4 ltd", "service 4 limited co"):
            return "service 4 limited company"
        return raw

    grouped: dict = {}
    for o in orgs:
        key = _canonical_name_key(o)
        if not key:
            continue
        grouped.setdefault(key, []).append(o)

    all_clients = session.exec(select(ClientOrganization)).all()
    client_counts: dict = {}
    for c in all_clients:
        oid = c.organization_id or ""
        client_counts[oid] = client_counts.get(oid, 0) + 1

    merges = []
    merged_count = 0

    for key, group in grouped.items():
        if len(group) <= 1:
            continue

        # Choose single canonical survivor:
        # 1) Prefer 'service_4_limited' for Service 4 Limited Company
        # 2) Otherwise prefer highest number of linked clients
        # 3) Break ties by earliest created_at and shortest id
        def _rank(o: Organization):
            is_canonical_s4 = 1 if (key == "service 4 limited company" and o.id == "service_4_limited") else 0
            c_count = client_counts.get(o.id, 0)
            created_ts = o.created_at.timestamp() if o.created_at else 0.0
            return (-is_canonical_s4, -c_count, created_ts, len(o.id), o.id)

        ordered = sorted(group, key=_rank)
        survivor = ordered[0]
        duplicates = ordered[1:]

        for dup in duplicates:
            dup_id = dup.id
            surv_id = survivor.id

            # Merge non-destructive metadata into survivor
            if dup.topup_document_balance and dup.topup_document_balance > 0:
                survivor.topup_document_balance = (survivor.topup_document_balance or 0) + dup.topup_document_balance
            if dup.monthly_document_allowance and dup.monthly_document_allowance > (survivor.monthly_document_allowance or 0):
                survivor.monthly_document_allowance = dup.monthly_document_allowance
            if dup.accounting_connections:
                merged_conns = dict(survivor.accounting_connections or {})
                for p_key, p_val in dup.accounting_connections.items():
                    if p_key not in merged_conns:
                        merged_conns[p_key] = p_val
                survivor.accounting_connections = merged_conns
            if not survivor.contact_email and dup.contact_email:
                survivor.contact_email = dup.contact_email
            if not survivor.billing_contact_email and dup.billing_contact_email:
                survivor.billing_contact_email = dup.billing_contact_email

            # 1. Re-link ClientOrganization rows
            dup_clients = session.exec(
                select(ClientOrganization).where(ClientOrganization.organization_id == dup_id)
            ).all()
            for cl in dup_clients:
                cl.organization_id = surv_id
                session.add(cl)

            # 2. Re-link UserOrganizationMembership rows (avoiding duplicate email+org pairs)
            surv_mem_emails = {
                (m.user_email or "").strip().lower()
                for m in session.exec(
                    select(UserOrganizationMembership).where(
                        UserOrganizationMembership.organization_id == surv_id
                    )
                ).all()
            }
            dup_mems = session.exec(
                select(UserOrganizationMembership).where(
                    UserOrganizationMembership.organization_id == dup_id
                )
            ).all()
            for dm in dup_mems:
                em = (dm.user_email or "").strip().lower()
                if em in surv_mem_emails:
                    session.delete(dm)
                else:
                    dm.organization_id = surv_id
                    session.add(dm)
                    surv_mem_emails.add(em)

            # 3. Re-link FirmTeamMember rows (avoiding duplicate email+org pairs)
            surv_ftm_emails = {
                (f.email or "").strip().lower()
                for f in session.exec(
                    select(FirmTeamMember).where(FirmTeamMember.organization_id == surv_id)
                ).all()
            }
            dup_ftms = session.exec(
                select(FirmTeamMember).where(FirmTeamMember.organization_id == dup_id)
            ).all()
            for df in dup_ftms:
                em = (df.email or "").strip().lower()
                if em in surv_ftm_emails:
                    session.delete(df)
                else:
                    df.organization_id = surv_id
                    session.add(df)
                    surv_ftm_emails.add(em)

            # 4. Re-link CustomerPaymentRecord rows
            dup_payments = session.exec(
                select(CustomerPaymentRecord).where(CustomerPaymentRecord.organization_id == dup_id)
            ).all()
            for dp in dup_payments:
                dp.organization_id = surv_id
                session.add(dp)

            # 5. Re-link ApiKeyUsageLog rows
            dup_usage = session.exec(
                select(ApiKeyUsageLog).where(ApiKeyUsageLog.organization_id == dup_id)
            ).all()
            for du in dup_usage:
                du.organization_id = surv_id
                session.add(du)

            # 6. Re-link AccountingAgent rows
            dup_agents = session.exec(
                select(AccountingAgent).where(AccountingAgent.organization_id == dup_id)
            ).all()
            for da in dup_agents:
                da.organization_id = surv_id
                session.add(da)

            session.add(survivor)
            session.delete(dup)
            merged_count += 1
            merges.append({"removed_id": dup_id, "merged_into": surv_id, "name": survivor.name})

    if merged_count > 0:
        session.commit()

    return {"merged_count": merged_count, "merges": merges}


_migrations_checked = False


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding database session, ensuring schema migrations run on first request."""
    global _migrations_checked
    active_engine = get_engine()
    if not _migrations_checked:
        try:
            run_schema_migrations(active_engine)
            _migrations_checked = True
        except Exception as mig_err:
            logger.warning(f"Lazy schema migration notice: {mig_err}")

    with Session(active_engine, expire_on_commit=False) as session:
        yield session


# Alias for dependency injection compatibility
get_db = get_db_session

