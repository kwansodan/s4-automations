"""Application configuration using Pydantic Settings."""

import os
from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Inngest Configuration
    INNGEST_EVENT_KEY: str = Field(default="dev-event-key", description="Inngest Event Key")
    INNGEST_SIGNING_KEY: str = Field(default="dev-signing-key", description="Inngest Signing Key")
    INNGEST_APP_ID: str = Field(default="s4-automations", description="Inngest App Identifier")
    INNGEST_DEV_SERVER_URL: Optional[str] = Field(default=None, description="Optional Inngest Dev Server URL")

    # Google Gemini Vision OCR
    GEMINI_API_KEY: str = Field(default="", description="Google Gemini Developer API Key")
    GEMINI_MODEL: str = Field(default="gemini-3.6-flash", description="Gemini model identifier (e.g. gemini-3.6-flash, gemini-2.5-flash)")

    # Zoho Books API Credentials
    ZOHO_CLIENT_ID: str = Field(default="", description="Zoho OAuth2 Client ID")
    ZOHO_CLIENT_SECRET: str = Field(default="", description="Zoho OAuth2 Client Secret")
    ZOHO_REFRESH_TOKEN: str = Field(default="", description="Zoho OAuth2 Refresh Token")
    ZOHO_ORG_ID: str = Field(default="", description="Zoho Organization ID")
    ZOHO_ACCOUNTS_URL: str = Field(default="https://accounts.zoho.com", description="Zoho Accounts Auth Base URL")
    ZOHO_BOOKS_API_URL: str = Field(default="https://www.zohoapis.com/books/v3", description="Zoho Books API Base URL")
    ZOHO_REDIRECT_URI: Optional[str] = Field(default=None, description="Zoho OAuth2 Callback Redirect URI")

    # QuickBooks Online (Intuit) OAuth Credentials
    QUICKBOOKS_CLIENT_ID: Optional[str] = Field(default=None, description="QuickBooks OAuth2 Client ID")
    QUICKBOOKS_CLIENT_SECRET: Optional[str] = Field(default=None, description="QuickBooks OAuth2 Client Secret")
    QUICKBOOKS_REDIRECT_URI: Optional[str] = Field(default=None, description="QuickBooks OAuth2 Redirect URI")
    QUICKBOOKS_ENVIRONMENT: str = Field(default="sandbox", description="QuickBooks environment: sandbox or production")

    # Xero OAuth Credentials
    XERO_CLIENT_ID: Optional[str] = Field(default=None, description="Xero OAuth2 Client ID")
    XERO_CLIENT_SECRET: Optional[str] = Field(default=None, description="Xero OAuth2 Client Secret")
    XERO_REDIRECT_URI: Optional[str] = Field(default=None, description="Xero OAuth2 Redirect URI")

    # Wave Accounting OAuth / GraphQL API Credentials
    WAVE_CLIENT_ID: Optional[str] = Field(default=None, description="Wave OAuth2 Client ID")
    WAVE_CLIENT_SECRET: Optional[str] = Field(default=None, description="Wave OAuth2 Client Secret")
    WAVE_REDIRECT_URI: Optional[str] = Field(default=None, description="Wave OAuth2 Redirect URI")

    # Sage Business Cloud Accounting OAuth Credentials
    SAGE_CLIENT_ID: Optional[str] = Field(default=None, description="Sage Business Cloud OAuth2 Client ID")
    SAGE_CLIENT_SECRET: Optional[str] = Field(default=None, description="Sage Business Cloud OAuth2 Client Secret")
    SAGE_REDIRECT_URI: Optional[str] = Field(default=None, description="Sage Business Cloud OAuth2 Redirect URI")

    # Google Workspace (Drive & Sheets)
    GOOGLE_SERVICE_ACCOUNT_EMAIL: str = Field(
        default="s4-vision-ingest@s4-automations.iam.gserviceaccount.com",
        description="Google Cloud Service Account email used for Google Drive folder sharing",
    )
    CONTROL_SHEETS_FOLDER_ID: str = Field(default="", description="Google Drive root folder ID for control sheets")
    GOOGLE_SERVICE_ACCOUNT_JSON_BASE64: Optional[str] = Field(default=None, description="Base64-encoded Service Account JSON")
    GOOGLE_SERVICE_ACCOUNT_FILE: Optional[str] = Field(default=None, description="Path to Service Account JSON key file")

    # Authentication & Email OTP
    AUTH_EMAIL: str = Field(default="cdanso@service4gh.com", description="Primary root admin email for S4 Automations")
    ADMIN_MASTER_PASSWORD: Optional[str] = Field(
        default=None,
        description="Optional master platform super-admin login password loaded strictly from private environment",
    )
    PLATFORM_ADMIN_EMAILS: str = Field(
        default="cdanso@service4gh.com",
        description="Comma-separated list of emails granted Platform Super-Admin privileges",
    )
    AUTH_SECRET_KEY: str = Field(default="s4-bookkeeping-otp-secret-key-2026", description="Secret key for signing auth tokens")
    SECRET_KEY: str = Field(default="s4-bookkeeping-otp-secret-key-2026", description="Secret key for signing auth tokens and OAuth state")

    # Mailjet & Email Dispatch Configuration
    MAILJET_API_KEY: Optional[str] = Field(default=None, description="Mailjet Public API Key")
    MAILJET_SECRET_KEY: Optional[str] = Field(default=None, description="Mailjet Secret Key")
    MAILJET_FROM_EMAIL: str = Field(default="cdanso@service4gh.com", description="Verified Mailjet Sender Email")
    MAILJET_FROM_NAME: str = Field(default="S4 Automations Security", description="Sender display name")

    # SMTP Configuration (Mailjet or custom SMTP)
    SMTP_HOST: Optional[str] = Field(default="in-v3.mailjet.com", description="SMTP Server Host (Mailjet default: in-v3.mailjet.com)")
    SMTP_PORT: int = Field(default=587, description="SMTP Server Port")
    SMTP_USER: Optional[str] = Field(default=None, description="SMTP Username / Mailjet API Key")
    SMTP_PASSWORD: Optional[str] = Field(default=None, description="SMTP Password / Mailjet Secret Key")
    SMTP_FROM: str = Field(default="cdanso@service4gh.com", description="Sender Email Address")

    # Paystack Payment Gateway Configuration (Mobile Money & Card)
    PAYSTACK_SECRET_KEY: Optional[str] = Field(default=None, description="Paystack Secret API Key (sk_live or sk_test)")
    PAYSTACK_PUBLIC_KEY: Optional[str] = Field(default=None, description="Paystack Public API Key (pk_live or pk_test)")
    PAYSTACK_BASE_URL: str = Field(default="https://api.paystack.co", description="Paystack API Base URL")

    # Social & Community Broadcaster (LinkedIn & X/Twitter)
    LINKEDIN_ACCESS_TOKEN: Optional[str] = Field(default=None, description="LinkedIn OAuth2 User or Organization Access Token")
    LINKEDIN_AUTHOR_URN: Optional[str] = Field(default=None, description="LinkedIn Author URN (e.g. urn:li:person:XXXX or urn:li:organization:YYYY)")
    LINKEDIN_ORGANIZATION_ID: Optional[str] = Field(default=None, description="LinkedIn Organization/Company ID or Vanity Slug for Business Page")
    LINKEDIN_PAGE_NAME: Optional[str] = Field(default=None, description="LinkedIn Business Page Display Name")
    LINKEDIN_POSTING_MODE: str = Field(default="organization", description="'organization' for Business Page or 'person' for Personal Profile")
    LINKEDIN_CLIENT_ID: Optional[str] = Field(default=None, description="LinkedIn OAuth Client ID")
    LINKEDIN_CLIENT_SECRET: Optional[str] = Field(default=None, description="LinkedIn OAuth Client Secret")
    LINKEDIN_REDIRECT_URI: Optional[str] = Field(default=None, description="Custom LinkedIn OAuth Redirect URI")
    TWITTER_API_KEY: Optional[str] = Field(default=None, description="Twitter/X API Consumer Key")
    TWITTER_API_SECRET: Optional[str] = Field(default=None, description="Twitter/X API Consumer Secret")
    TWITTER_ACCESS_TOKEN: Optional[str] = Field(default=None, description="Twitter/X User Access Token")
    TWITTER_ACCESS_SECRET: Optional[str] = Field(default=None, description="Twitter/X User Access Secret")

    # Database Configuration (PostgreSQL / SQLModel)
    DATABASE_URL: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/s4_automations",
        description="PostgreSQL or SQLite database connection URL",
    )
    POSTGRES_USER: Optional[str] = Field(default=None, description="PostgreSQL Username")
    POSTGRES_PASSWORD: Optional[str] = Field(default=None, description="PostgreSQL Password")
    POSTGRES_DB: Optional[str] = Field(default=None, description="PostgreSQL Database Name")

    # System & Notification
    NOTIFICATION_EMAIL: str = Field(default="cdanso@service4gh.com", description="Notification email address")
    PORT: int = Field(default=8000, description="Server port")
    ENVIRONMENT: str = Field(default="development", description="Environment: development, staging, production")
    LOG_LEVEL: str = Field(default="INFO", description="Logging level")
    
    # Mock / Dry-Run Mode
    MOCK_MODE: bool = Field(default=False, description="Enable mock mode for testing without real credentials")

    # Application Frontend URL
    APP_BASE_URL: str = Field(
        default="https://aut.service4gh.com",
        description="Public base URL of the frontend application (used for email alerts and magic links)",
    )

    # Multi-Channel Agent Addressing (Email & WhatsApp Gateway)
    AGENT_EMAIL_DOMAIN: str = Field(
        default="agents.service4gh.com",
        description="Domain used for dedicated per-agent inbound email addresses",
    )
    INBOUND_EMAIL_PROVIDER: str = Field(
        default="cloudflare",
        description="Inbound email gateway provider: 'cloudflare' or 'mailjet'",
    )
    INBOUND_EMAIL_WEBHOOK_SECRET: Optional[str] = Field(
        default=None,
        description="Shared secret verified via X-S4-Webhook-Secret on inbound email webhooks",
    )
    WHATSAPP_PLATFORM_NUMBER: str = Field(
        default="233200000000",
        description="Platform shared WhatsApp Business gateway number for zero-setup onboarding",
    )
    WHATSAPP_PHONE_NUMBER_ID: Optional[str] = Field(
        default=None,
        description="Meta WhatsApp Cloud API Phone Number ID for the platform gateway",
    )
    WHATSAPP_ACCESS_TOKEN: Optional[str] = Field(
        default=None,
        description="Meta WhatsApp Cloud API System User Access Token",
    )
    WHATSAPP_VERIFY_TOKEN: str = Field(
        default="s4-whatsapp-webhook-verify-2026",
        description="Default webhook verification token for Meta WhatsApp Cloud API",
    )
    WHATSAPP_APP_SECRET: Optional[str] = Field(
        default=None,
        description="Meta App Secret for verifying X-Hub-Signature-256 on WhatsApp webhooks",
    )

    # Telegram Bot Gateway
    TELEGRAM_BOT_TOKEN: Optional[str] = Field(
        default=None,
        description="Global Telegram Bot API Token for multi-tenant notifications",
    )
    TELEGRAM_BOT_USERNAME: str = Field(
        default="S4AutomationsBot",
        description="Telegram Bot Username (e.g. S4AutomationsBot)",
    )
    TELEGRAM_WEBHOOK_SECRET: Optional[str] = Field(
        default=None,
        description="Secret token verified via X-Telegram-Bot-Api-Secret-Token on Telegram webhooks",
    )

    # Odoo ERP Integration Defaults
    ODOO_URL: Optional[str] = Field(
        default=None,
        description="Default Odoo Server URL (e.g. https://mycompany.odoo.com)",
    )
    ODOO_DB: Optional[str] = Field(
        default=None,
        description="Default Odoo Database Name",
    )
    ODOO_USERNAME: Optional[str] = Field(
        default=None,
        description="Default Odoo Username / User Email",
    )
    ODOO_API_KEY: Optional[str] = Field(
        default=None,
        description="Default Odoo API Key or Password",
    )

    # CORS Allowed Origins
    ALLOWED_ORIGINS: str = Field(
        default="https://aut.service4gh.com,https://autapi.service4gh.com,https://s4automations.service4gh.com,http://localhost:5173,http://localhost:3000,http://localhost:8000,http://127.0.0.1:5173,http://127.0.0.1:3000,http://127.0.0.1:8000",
        description="Comma-separated list of allowed CORS origins",
    )

    def get_cors_origins(self) -> list[str]:
        """Returns parsed list of allowed CORS origins."""
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def effective_root_admin_email(self) -> str:
        """Returns verified platform root administrative email (defaulting to cdanso@service4gh.com)."""
        root = (self.AUTH_EMAIL or "").strip().lower()
        if not root or root == "s4bookkeeping@service4gh.com":
            return "cdanso@service4gh.com"
        return root

    def get_platform_admin_emails(self) -> list[str]:
        """Returns normalized lowercase list of configured Platform Super-Admin emails."""
        emails = set()
        auth_root = (self.AUTH_EMAIL or "").strip().lower()
        if auth_root and auth_root != "s4bookkeeping@service4gh.com":
            emails.add(auth_root)
        else:
            emails.add("cdanso@service4gh.com")
        if self.PLATFORM_ADMIN_EMAILS:
            for item in self.PLATFORM_ADMIN_EMAILS.split(","):
                cleaned = item.strip().lower()
                if cleaned and cleaned != "s4bookkeeping@service4gh.com":
                    emails.add(cleaned)
        # CRITICAL: s4bookkeeping@service4gh.com is strictly an organization admin for subscriber
        # firm Service 4 Limited Company, never a platform super-admin of S4 Automations.
        emails.discard("s4bookkeeping@service4gh.com")
        if not emails:
            emails.add("cdanso@service4gh.com")
        return sorted(emails)

    def get_masked_dict(self) -> dict:
        """Returns configuration dictionary with secrets masked for safe frontend display."""
        def mask(val: str) -> str:
            if not val:
                return ""
            if len(val) <= 6:
                return "******"
            return val[:3] + "******" + val[-3:]

        return {
            "INNGEST_EVENT_KEY": mask(self.INNGEST_EVENT_KEY),
            "INNGEST_SIGNING_KEY": mask(self.INNGEST_SIGNING_KEY),
            "INNGEST_APP_ID": self.INNGEST_APP_ID,
            "INNGEST_DEV_SERVER_URL": self.INNGEST_DEV_SERVER_URL or "",
            "GEMINI_API_KEY": mask(self.GEMINI_API_KEY),
            "GEMINI_MODEL": self.GEMINI_MODEL,
            "ZOHO_CLIENT_ID": self.ZOHO_CLIENT_ID,
            "ZOHO_CLIENT_SECRET": mask(self.ZOHO_CLIENT_SECRET),
            "ZOHO_REFRESH_TOKEN": mask(self.ZOHO_REFRESH_TOKEN),
            "ZOHO_ORG_ID": self.ZOHO_ORG_ID,
            "ZOHO_ACCOUNTS_URL": self.ZOHO_ACCOUNTS_URL,
            "ZOHO_BOOKS_API_URL": self.ZOHO_BOOKS_API_URL,
            "QUICKBOOKS_CLIENT_ID": self.QUICKBOOKS_CLIENT_ID or "",
            "QUICKBOOKS_CLIENT_SECRET": mask(self.QUICKBOOKS_CLIENT_SECRET or ""),
            "QUICKBOOKS_ENVIRONMENT": self.QUICKBOOKS_ENVIRONMENT,
            "XERO_CLIENT_ID": self.XERO_CLIENT_ID or "",
            "XERO_CLIENT_SECRET": mask(self.XERO_CLIENT_SECRET or ""),
            "GOOGLE_SERVICE_ACCOUNT_EMAIL": self.GOOGLE_SERVICE_ACCOUNT_EMAIL,
            "CONTROL_SHEETS_FOLDER_ID": self.CONTROL_SHEETS_FOLDER_ID,
            "GOOGLE_SERVICE_ACCOUNT_JSON_BASE64": mask(self.GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 or ""),
            "GOOGLE_SERVICE_ACCOUNT_FILE": self.GOOGLE_SERVICE_ACCOUNT_FILE or "",
            "MAILJET_API_KEY": mask(self.MAILJET_API_KEY or ""),
            "MAILJET_SECRET_KEY": mask(self.MAILJET_SECRET_KEY or ""),
            "MAILJET_FROM_EMAIL": self.MAILJET_FROM_EMAIL,
            "MAILJET_FROM_NAME": self.MAILJET_FROM_NAME,
            "SMTP_HOST": self.SMTP_HOST or "",
            "SMTP_PORT": self.SMTP_PORT,
            "SMTP_USER": mask(self.SMTP_USER or ""),
            "SMTP_PASSWORD": mask(self.SMTP_PASSWORD or ""),
            "SMTP_FROM": self.SMTP_FROM,
            "AUTH_EMAIL": self.AUTH_EMAIL,
            "PLATFORM_ADMIN_EMAILS": self.PLATFORM_ADMIN_EMAILS,
            "NOTIFICATION_EMAIL": self.NOTIFICATION_EMAIL,
            "AGENT_EMAIL_DOMAIN": self.AGENT_EMAIL_DOMAIN,
            "WHATSAPP_PLATFORM_NUMBER": self.WHATSAPP_PLATFORM_NUMBER,
            "WHATSAPP_PHONE_NUMBER_ID": self.WHATSAPP_PHONE_NUMBER_ID or "",
            "WHATSAPP_ACCESS_TOKEN": mask(self.WHATSAPP_ACCESS_TOKEN or ""),
            "WHATSAPP_VERIFY_TOKEN": mask(self.WHATSAPP_VERIFY_TOKEN),
            "TELEGRAM_BOT_TOKEN": mask(self.TELEGRAM_BOT_TOKEN or ""),
            "TELEGRAM_BOT_USERNAME": self.TELEGRAM_BOT_USERNAME,
            "ODOO_URL": self.ODOO_URL or "",
            "ODOO_DB": self.ODOO_DB or "",
            "ODOO_USERNAME": self.ODOO_USERNAME or "",
            "ODOO_API_KEY": mask(self.ODOO_API_KEY or ""),
            "DATABASE_URL": mask(self.DATABASE_URL),
            "LINKEDIN_ACCESS_TOKEN": mask(self.LINKEDIN_ACCESS_TOKEN or ""),
            "LINKEDIN_AUTHOR_URN": self.LINKEDIN_AUTHOR_URN or "",
            "LINKEDIN_ORGANIZATION_ID": self.LINKEDIN_ORGANIZATION_ID or "",
            "LINKEDIN_PAGE_NAME": self.LINKEDIN_PAGE_NAME or "",
            "LINKEDIN_POSTING_MODE": self.LINKEDIN_POSTING_MODE or "organization",
            "LINKEDIN_CLIENT_ID": self.LINKEDIN_CLIENT_ID or "",
            "LINKEDIN_CLIENT_SECRET": mask(self.LINKEDIN_CLIENT_SECRET or ""),
            "LINKEDIN_REDIRECT_URI": self.LINKEDIN_REDIRECT_URI or "",
            "TWITTER_API_KEY": mask(self.TWITTER_API_KEY or ""),
            "TWITTER_API_SECRET": mask(self.TWITTER_API_SECRET or ""),
            "TWITTER_ACCESS_TOKEN": mask(self.TWITTER_ACCESS_TOKEN or ""),
            "TWITTER_ACCESS_SECRET": mask(self.TWITTER_ACCESS_SECRET or ""),
            "PORT": self.PORT,
            "ENVIRONMENT": self.ENVIRONMENT,
            "LOG_LEVEL": self.LOG_LEVEL,
            "MOCK_MODE": self.MOCK_MODE,
            "APP_BASE_URL": self.APP_BASE_URL,
            "ALLOWED_ORIGINS": self.ALLOWED_ORIGINS,
        }

    def update_values(self, new_values: dict):
        """Updates runtime settings with non-masked incoming values."""
        for key, val in new_values.items():
            if hasattr(self, key) and val is not None:
                # Do not overwrite with masked placeholder values
                if isinstance(val, str) and "******" in val:
                    continue
                setattr(self, key, val)

    def save_to_env_file(self, env_path: str = ".env"):
        """Persists current settings to the .env file."""
        lines = [
            f"INNGEST_EVENT_KEY={self.INNGEST_EVENT_KEY}",
            f"INNGEST_SIGNING_KEY={self.INNGEST_SIGNING_KEY}",
            f"INNGEST_APP_ID={self.INNGEST_APP_ID}",
            f"INNGEST_DEV_SERVER_URL={self.INNGEST_DEV_SERVER_URL or ''}",
            "",
            f"GEMINI_API_KEY={self.GEMINI_API_KEY}",
            f"GEMINI_MODEL={self.GEMINI_MODEL}",
            "",
            f"ZOHO_CLIENT_ID={self.ZOHO_CLIENT_ID}",
            f"ZOHO_CLIENT_SECRET={self.ZOHO_CLIENT_SECRET}",
            f"ZOHO_REFRESH_TOKEN={self.ZOHO_REFRESH_TOKEN}",
            f"ZOHO_ORG_ID={self.ZOHO_ORG_ID}",
            f"ZOHO_ACCOUNTS_URL={self.ZOHO_ACCOUNTS_URL}",
            f"ZOHO_BOOKS_API_URL={self.ZOHO_BOOKS_API_URL}",
            f"QUICKBOOKS_CLIENT_ID={self.QUICKBOOKS_CLIENT_ID or ''}",
            f"QUICKBOOKS_CLIENT_SECRET={self.QUICKBOOKS_CLIENT_SECRET or ''}",
            f"QUICKBOOKS_ENVIRONMENT={self.QUICKBOOKS_ENVIRONMENT}",
            f"XERO_CLIENT_ID={self.XERO_CLIENT_ID or ''}",
            f"XERO_CLIENT_SECRET={self.XERO_CLIENT_SECRET or ''}",
            "",
            f"GOOGLE_SERVICE_ACCOUNT_EMAIL={self.GOOGLE_SERVICE_ACCOUNT_EMAIL}",
            f"CONTROL_SHEETS_FOLDER_ID={self.CONTROL_SHEETS_FOLDER_ID}",
            f"GOOGLE_SERVICE_ACCOUNT_JSON_BASE64={self.GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 or ''}",
            f"GOOGLE_SERVICE_ACCOUNT_FILE={self.GOOGLE_SERVICE_ACCOUNT_FILE or ''}",
            "",
            f"AUTH_EMAIL={self.AUTH_EMAIL}",
            f"PLATFORM_ADMIN_EMAILS={self.PLATFORM_ADMIN_EMAILS}",
            f"MAILJET_API_KEY={self.MAILJET_API_KEY or ''}",
            f"MAILJET_SECRET_KEY={self.MAILJET_SECRET_KEY or ''}",
            f"MAILJET_FROM_EMAIL={self.MAILJET_FROM_EMAIL}",
            f"MAILJET_FROM_NAME={self.MAILJET_FROM_NAME}",
            f"SMTP_HOST={self.SMTP_HOST or ''}",
            f"SMTP_PORT={self.SMTP_PORT}",
            f"SMTP_USER={self.SMTP_USER or ''}",
            f"SMTP_PASSWORD={self.SMTP_PASSWORD or ''}",
            f"SMTP_FROM={self.SMTP_FROM}",
            f"NOTIFICATION_EMAIL={self.NOTIFICATION_EMAIL}",
            f"AGENT_EMAIL_DOMAIN={self.AGENT_EMAIL_DOMAIN}",
            f"WHATSAPP_PLATFORM_NUMBER={self.WHATSAPP_PLATFORM_NUMBER}",
            f"WHATSAPP_PHONE_NUMBER_ID={self.WHATSAPP_PHONE_NUMBER_ID or ''}",
            f"WHATSAPP_ACCESS_TOKEN={self.WHATSAPP_ACCESS_TOKEN or ''}",
            f"WHATSAPP_VERIFY_TOKEN={self.WHATSAPP_VERIFY_TOKEN}",
            f"DATABASE_URL={self.DATABASE_URL}",
            "",
            f"LINKEDIN_ACCESS_TOKEN={self.LINKEDIN_ACCESS_TOKEN or ''}",
            f"LINKEDIN_AUTHOR_URN={self.LINKEDIN_AUTHOR_URN or ''}",
            f"LINKEDIN_ORGANIZATION_ID={self.LINKEDIN_ORGANIZATION_ID or ''}",
            f"LINKEDIN_PAGE_NAME={self.LINKEDIN_PAGE_NAME or ''}",
            f"LINKEDIN_POSTING_MODE={self.LINKEDIN_POSTING_MODE or 'organization'}",
            f"LINKEDIN_CLIENT_ID={self.LINKEDIN_CLIENT_ID or ''}",
            f"LINKEDIN_CLIENT_SECRET={self.LINKEDIN_CLIENT_SECRET or ''}",
            f"LINKEDIN_REDIRECT_URI={self.LINKEDIN_REDIRECT_URI or ''}",
            "",
            f"PORT={self.PORT}",
            f"ENVIRONMENT={self.ENVIRONMENT}",
            f"LOG_LEVEL={self.LOG_LEVEL}",
            f"MOCK_MODE={'true' if self.MOCK_MODE else 'false'}",
            f"APP_BASE_URL={self.APP_BASE_URL}",
            f"ALLOWED_ORIGINS={self.ALLOWED_ORIGINS}",
        ]
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


settings = Settings()

if settings.ENVIRONMENT.lower() == "production" and not settings.MOCK_MODE:
    _default_secret = "s4-bookkeeping-otp-secret-key-2026"
    if settings.AUTH_SECRET_KEY == _default_secret or settings.SECRET_KEY == _default_secret:
        import logging
        logging.getLogger(__name__).critical(
            "SECURITY WARNING: AUTH_SECRET_KEY / SECRET_KEY is using the default development key in PRODUCTION. "
            "Configure strong random secrets in your environment variables."
        )
