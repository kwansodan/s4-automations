"""Unit tests for Inbound Email Triage, Cloud Storage Intake, and Security Shield."""

import pytest
from app.services.email_triage_service import EmailTriageService, EmailTriageCategory


def test_triage_detect_mailer_daemon_and_autoreply():
    # 1. Mailer daemon sender
    res1 = EmailTriageService.classify_inbound_email(
        sender="mailer-daemon@googlemail.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Delivery Status Notification (Failure)",
        body_text="Your message could not be delivered to the recipient.",
    )
    assert res1.category == EmailTriageCategory.BOUNCE_OR_AUTOREPLY
    assert res1.suppress_reply is True

    # 2. Auto-Submitted header
    res2 = EmailTriageService.classify_inbound_email(
        sender="finance@supplier.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Automatic reply: Out of office",
        body_text="I am currently on annual leave until next Monday.",
        headers={"Auto-Submitted": "auto-replied"},
    )
    assert res2.category == EmailTriageCategory.BOUNCE_OR_AUTOREPLY
    assert res2.suppress_reply is True

    # 3. Postmaster sender
    res3 = EmailTriageService.classify_inbound_email(
        sender="postmaster@vendor.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Undeliverable: Invoice INV-9002",
        body_text="The mailbox is full.",
    )
    assert res3.category == EmailTriageCategory.BOUNCE_OR_AUTOREPLY
    assert res3.suppress_reply is True


def test_triage_detect_bec_bank_modification():
    # 1. New bank account request
    res1 = EmailTriageService.classify_inbound_email(
        sender="billing@acme-hardware.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Urgent: Please update our banking details for pending invoices",
        body_text="Kindly note that we have changed our bank details. Please send all future payments to our new bank account at Stanbic Bank.",
    )
    assert res1.category == EmailTriageCategory.VENDOR_BANK_CHANGE_REQUEST
    assert res1.metadata.get("is_bec_risk") is True
    assert res1.suppress_reply is False

    # 2. New MoMo payout request
    res2 = EmailTriageService.classify_inbound_email(
        sender="sales@translog.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Payment update",
        body_text="Hello team, please use our new momo number 0244123456 for today's payout.",
    )
    assert res2.category == EmailTriageCategory.VENDOR_BANK_CHANGE_REQUEST
    assert res2.metadata.get("is_bec_risk") is True


def test_triage_detect_cloud_drive_sharing():
    # 1. OneDrive share link
    res1 = EmailTriageService.classify_inbound_email(
        sender="vendor@partner.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Vendor Invoices - November 2026",
        body_text="Hi team, I have shared a folder with you on OneDrive: https://1drv.ms/f/s!ApXYZ123 for all November bills.",
    )
    assert res1.category == EmailTriageCategory.CLOUD_DRIVE_INVITE
    assert res1.metadata.get("provider") == "OneDrive"
    assert "https://1drv.ms/f/s!ApXYZ123" in res1.metadata.get("primary_url")
    assert res1.suppress_reply is False

    # 2. Google Drive system share notification (no-reply)
    res2 = EmailTriageService.classify_inbound_email(
        sender="drive-shares-noreply@google.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Kwame Mensah shared a folder with you",
        body_text="Kwame Mensah (kwame@partner.com) has invited you to view https://drive.google.com/drive/folders/1a2b3c4d",
    )
    assert res2.category == EmailTriageCategory.CLOUD_DRIVE_INVITE
    assert res2.metadata.get("provider") == "Google Drive"
    assert res2.suppress_reply is True

    # 3. SharePoint share link
    res3 = EmailTriageService.classify_inbound_email(
        sender="procurement@corp.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Project Files",
        body_text="Access our bills via SharePoint: https://corp.sharepoint.com/:f:/s/finance/Eq789XYZ",
    )
    assert res3.category == EmailTriageCategory.CLOUD_DRIVE_INVITE
    assert res3.metadata.get("provider") == "SharePoint"


def test_triage_detect_missing_attachment():
    # 1. English missing attachment
    res1 = EmailTriageService.classify_inbound_email(
        sender="billing@supplier.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Monthly Invoice submission",
        body_text="Dear Accounts, please find attached our invoice for services rendered in November.",
        attachments=[],
    )
    assert res1.category == EmailTriageCategory.VENDOR_MISSING_ATTACHMENT
    assert res1.metadata.get("expected_attachment") is True

    # 2. French missing attachment
    res2 = EmailTriageService.classify_inbound_email(
        sender="compta@fournisseur.fr",
        recipient="client.fap@agents.service4gh.com",
        subject="Facture prestation",
        body_text="Bonjour, veuillez trouver ci-joint la facture de ce mois.",
        attachments=[],
    )
    assert res2.category == EmailTriageCategory.VENDOR_MISSING_ATTACHMENT

    # 3. If attachment IS present, it should NOT trigger missing attachment
    res3 = EmailTriageService.classify_inbound_email(
        sender="billing@supplier.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Monthly Invoice submission",
        body_text="Dear Accounts, please find attached our invoice.",
        attachments=[{"filename": "invoice_123.pdf", "content_type": "application/pdf"}],
    )
    assert res3.category == EmailTriageCategory.VENDOR_INVOICE_SUBMISSION


def test_triage_detect_service_security_code():
    # 1. Microsoft verification code
    res1 = EmailTriageService.classify_inbound_email(
        sender="account-security-noreply@accountprotection.microsoft.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Microsoft account security code",
        body_text="Please use verification code 498123 to verify your account identity.",
    )
    assert res1.category == EmailTriageCategory.SERVICE_SECURITY_CODE
    assert res1.metadata.get("code") == "498123"
    assert res1.metadata.get("service_name") == "Microsoft"
    assert res1.suppress_reply is True

    # 2. Google verification code
    res2 = EmailTriageService.classify_inbound_email(
        sender="noreply@google.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Your Google verification code",
        body_text="Your single-use code is 872341. Do not share this code with anyone.",
    )
    assert res2.category == EmailTriageCategory.SERVICE_SECURITY_CODE
    assert res2.metadata.get("code") == "872341"
    assert res2.metadata.get("service_name") == "Google"
    assert res2.suppress_reply is True


def test_triage_detect_spam_and_marketing():
    res = EmailTriageService.classify_inbound_email(
        sender="spammer@promotions-outreach.com",
        recipient="client.fap@agents.service4gh.com",
        subject="Increase your website traffic with SEO services",
        body_text="Hello, we are a digital marketing agency offering guest post opportunities and link building. Click unsubscribe to opt out.",
    )
    assert res.category == EmailTriageCategory.SPAM_OR_PHISHING
    assert res.suppress_reply is True
