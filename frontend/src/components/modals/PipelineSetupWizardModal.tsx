import React, { useState, useEffect, useRef } from 'react';
import type {
  IngestionPipeline,
  AccountingSection,
  AccountingEntityType,
  TriggerType,
  PipelineSimulationResult,
  ChartOfAccountItem,
  BankAccountItem,
  FolderStructurePattern,
  InvoiceDateRule,
  PaymentTermsRule,
  AgentAutonomyLevel,
  APAgentPolicyConfig,
} from '../../types/client';
import { ACCOUNTING_PLATFORMS } from '../../types/client';
import {
  probeExternalConnection,
  simulatePipelineExtraction,
  fetchChartOfAccounts,
  fetchClientBankAccounts,
  updateWatchedAccounts,
  fetchClientVendors,
  syncClientVendorsFromErp,
  importClientVendorsCsv,
} from '../../lib/api';
import { useAutomation } from '../../context/AutomationContext';
import {
  X,
  Check,
  Sparkles,
  Cloud,
  Folder,
  FolderTree,
  Mail,
  Zap,
  Clock,
  Calendar,
  Building2,
  SlidersHorizontal,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  Copy,
  Info,
  CheckCircle2,
  AlertTriangle,
  PlayCircle,
  RefreshCw,
  Save,
  MessageSquare,
  FileText,
  DollarSign,
  ArrowRight,
  Upload,
  Bot,
  Code,
  Wand2,
  FileSpreadsheet,
  RotateCcw,
  Landmark,
  Plus,
  Scale,
  BarChart3,
  ShieldCheck,
  Download,
  Send,
} from 'lucide-react';

interface PipelineSetupWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (pipelineData: IngestionPipeline) => Promise<void>;
  clientId: string;
  clientName: string;
  initialPipeline?: IngestionPipeline | null;
  targetAccountingSoftware?: string;
  defaultSection?: AccountingSection;
  initialStep?: number;
}

const SERVICE_ACCOUNT_EMAIL = 's4-vision-ingest@s4-automations.iam.gserviceaccount.com';

const DOMAIN_TEMPLATES: {
  id: string;
  title: string;
  badge: string;
  entities: AccountingEntityType[];
  template: string;
}[] = [
  {
    id: 'ap_vendor_bill',
    title: '🧾 Supplier Bills & AP',
    badge: 'Accounts Payable',
    entities: ['ap_vendor_bill', 'ap_direct_expense', 'ap_vendor_payment', 'ap_purchase_order', 'ap_vendor_credit'],
    template: `[DOCUMENT IDENTITY]
1. Document Type: Supplier Invoice / Vendor Bill
2. Vendor Name: Extract supplier name from header. Map to existing contact.

[KEY HEADERS]
3. Reference Number: Extract Bill / Invoice Number from top header.
4. Document Date: Extract Bill Date (YYYY-MM-DD). If Due Date is stated, extract it; else default Net 30.
5. Currency: Default to GHS unless USD/EUR symbol is present.

[LINE ITEMS & MATH RULES]
6. Line Items: Extract each row with Description, Quantity, Unit Rate, and Total Amount.
7. Math Check: Verify Total Amount = Quantity × Unit Rate.
8. Ancillary Fees: Add shipping, handling, or delivery fees as separate line items.

[CHART OF ACCOUNTS ROUTING]
9. Default Expense Account: 50000 - Operating Expenses (or stream default account).
10. Keyword Overrides:
    - "Detergent / Bleach / Chemicals" -> Cleaning & Direct Supplies
    - "Fuel / Diesel / Transportation" -> Motor Vehicle Expenses
    - "Repairs / Spare Parts" -> Maintenance & Repairs

[TAX & REVIEW FLAGS]
11. Tax Handling: Extract VAT (15%), NHIL (2.5%), and GETFund (2.5%) if itemized.
12. Flag for Review if: Calculated total differs from invoice total by > GHS 1.00, or supplier is unknown.`,
  },
  {
    id: 'laundry_control_slips',
    title: '🧺 Control & Delivery Slips',
    badge: 'Sales & Invoicing',
    entities: ['ar_sales_invoice', 'ar_delivery_challan', 'ar_customer_payment', 'ar_credit_note'],
    template: `[DOCUMENT IDENTITY]
1. Document Type: Handwritten Pickup & Delivery Control Slip
2. Customer Name: Map hotel or commercial client name to Customer ID.

[KEY HEADERS]
3. Reference Number: Extract Slip Number / Control Sheet Number.
4. Document Date: Extract Delivery Date (YYYY-MM-DD).
5. Slip Mode: Check if Marked Delivered (D) or Pickup (P).

[LINE ITEMS & DISCREPANCY MATH]
6. Column Mapping: Column P is Pickup Count, Column D is Delivery Count.
7. Discrepancy Formula: Calculate Discrepancy = Pickup - Delivery.
8. Invoicing Rule: Price line items based on Delivered count (Col D) × contracted catalog rate.
9. Linen Loss Rule: If Discrepancy > 0, log as linen discrepancy count.

[CHART OF ACCOUNTS ROUTING]
10. Default Revenue Account: 4000 - Commercial Sales Revenue.
11. Discrepancy Revenue: Map linen loss replacement charges to 4050 - Linen Loss Recovery.

[TAX & REVIEW FLAGS]
12. Flag for Review if: Discrepancy > 5 pieces, driver signature missing, or handwriting is illegible.`,
  },
  {
    id: 'bank_momo_statement',
    title: '💳 Bank & MoMo Statements',
    badge: 'Banking & Feeds',
    entities: ['bank_statement', 'momo_statement', 'bank_feed'],
    template: `[DOCUMENT IDENTITY]
1. Document Type: Bank Account Statement / MTN / Telecel Mobile Money Statement.
2. Account: Match to primary operating bank account or MoMo cash wallet.

[KEY HEADERS]
3. Statement Period: Extract opening statement date and closing statement date.
4. Balances: Extract stated Opening Balance and Closing Balance.

[TRANSACTION PARSING RULES]
5. Transaction Rows: Extract Date, Narration/Description, Money Out (Debit), Money In (Credit), and Balance.
6. MoMo Reference: Extract Transaction ID / Reference Code from transfer narration.
7. Counterparty: Parse recipient/sender phone number or name from transfer description.

[CHART OF ACCOUNTS ROUTING]
8. Money Out (Debits): Default to 50000 - Operating Expenses or Suspense Clearing.
9. Money In (Credits): Default to 40000 - Customer Collections & Revenue.
10. Bank Charges: Route "E-Levy", "SMS Alert Fee", or "Service Charge" to 50900 - Bank & MoMo Charges.

[TAX & REVIEW FLAGS]
11. Flag for Review if: Calculated net transactions do not reconcile with closing balance.`,
  },
  {
    id: 'tenant_property_rent',
    title: '🏢 Tenant Rent & Leases',
    badge: 'Property & Real Estate',
    entities: ['ar_retainer_invoice', 'gl_journal'],
    template: `[DOCUMENT IDENTITY]
1. Document Type: Property Tenant Rent Payment / Lease Slip.
2. Tenant / Unit: Map Tenant Name and Unit/Apartment Number to customer ledger.

[KEY HEADERS]
3. Reference Number: Extract Rent Receipt / Payment Ref number.
4. Rental Period: Extract rental period covered (e.g. Oct 2026 - Dec 2026).
5. Payment Date: Extract Date Paid (YYYY-MM-DD).

[LINE ITEMS & APPORTIONMENT]
6. Base Rent: Apportion base monthly rental amount.
7. Utilities & Common Fees: Separate electricity, water, and service charge fees into distinct line items.
8. Withholding Tax: If rent withholding tax (8% / 10%) was deducted, record as Withholding Tax Receivable.

[CHART OF ACCOUNTS ROUTING]
9. Rental Income: Route base rent to 4100 - Rental Property Income.
10. Utility Recoveries: Route service charges to 4150 - Tenant Utility Recoveries.
11. Security Deposits: Route deposits to 2100 - Tenant Security Deposit Liability.

[TAX & REVIEW FLAGS]
12. Flag for Review if: Receipt does not specify unit number or covers an expired lease.`,
  },
  {
    id: 'universal_questionnaire',
    title: '📋 Universal Questionnaire Form',
    badge: 'Fill-in-the-Blank',
    entities: [],
    template: `[DOCUMENT IDENTIFICATION]
1. Document Type: [e.g. Supplier Invoice / Delivery Slip / Bank Statement / POS Receipt]
2. Counterparty Name: [e.g. Extract name from top left; map to existing client contact]

[HEADER & REFERENCE FIELDS]
3. Reference Number: [e.g. Extract "Invoice No." or generate "REF-{Date}-{Row}"]
4. Date Handling: [e.g. Extract "Date" in YYYY-MM-DD format. If missing, use today's date]
5. Currency: [e.g. Default GHS unless USD / EUR symbol is present]

[LINE ITEMS & MATH RULES]
6. Table Structure: [e.g. Extract Description, Quantity, Unit Rate, and Total Amount]
7. Formulas & Calculations: [e.g. Total = Qty × Rate. Calculate Net = Gross - Discount]
8. Discrepancy Checks: [e.g. Discrepancy = Expected - Actual. Flag if difference > 0]

[CHART OF ACCOUNTS ROUTING]
9. Default Account: [e.g. 50000 - Operating Expenses or 4000 - Sales Revenue]
10. Keyword Overrides:
    - "[keyword 1]" -> [Account Code / Name]
    - "[keyword 2]" -> [Account Code / Name]

[TAX & REVIEW CRITERIA]
11. Tax Handling: [e.g. Extract VAT / NHIL / GETFund if printed; otherwise treat as exempt]
12. Review Thresholds: [e.g. Flag if total > GHS 5,000, signature missing, or handwriting is unclear]`,
  },
  {
    id: 'blank_canvas',
    title: '✨ Blank / Custom Prompt',
    badge: 'Empty Canvas (From Scratch)',
    entities: [],
    template: '',
  },
];

const getTailoredTemplate = (entity: AccountingEntityType): string => {
  const match = DOMAIN_TEMPLATES.find((t) => t.entities.includes(entity));
  if (match) return match.template;
  const universal = DOMAIN_TEMPLATES.find((t) => t.id === 'universal_questionnaire');
  return universal ? universal.template : '';
};

const formatAccountOptionValue = (acc: ChartOfAccountItem): string => {
  if (acc.account_code) {
    return `${acc.account_code} - ${acc.account_name}`;
  }
  return acc.account_name;
};

export const UNIVERSAL_ACCOUNTING_PRIMITIVES = [
  {
    key: 'item_or_description',
    label: 'Item / Service Description',
    required: true,
    description: 'Product name, service description, or line item label',
    badge: 'Line Item',
    heuristics: ['item', 'description', 'name', 'product', 'particulars', 'article', 'title', 'goods', 'service'],
  },
  {
    key: 'quantity',
    label: 'Quantity / Units (Debit)',
    required: true,
    description: 'Units billed, delivered count, or primary quantity',
    badge: 'Quantity',
    heuristics: ['quantity', 'qty', 'delivered', 'units', 'pieces', 'count', 'hrs', 'hours', 'delivered_qty'],
  },
  {
    key: 'rate_or_price',
    label: 'Unit Rate / Price',
    required: false,
    description: 'Price per individual unit or service rate',
    badge: 'Price / Rate',
    heuristics: ['rate', 'price', 'unit_price', 'unit_rate', 'cost', 'unitprice'],
  },
  {
    key: 'total_amount',
    label: 'Line Total Amount',
    required: true,
    description: 'Line total financial charge (Quantity × Rate)',
    badge: 'Amount',
    heuristics: ['total', 'amount', 'total_amount', 'line_total', 'net_amount', 'subtotal', 'gross'],
  },
  {
    key: 'transaction_date',
    label: 'Transaction / Document Date',
    required: false,
    description: 'Document date, bill date, or service date (YYYY-MM-DD)',
    badge: 'Header Date',
    heuristics: ['date', 'invoice_date', 'bill_date', 'slip_date', 'document_date', 'tx_date'],
  },
  {
    key: 'source_file_name',
    label: 'Document / Reference #',
    required: false,
    description: 'Invoice #, control slip #, bill #, or receipt reference',
    badge: 'Reference',
    heuristics: ['invoice_number', 'bill_number', 'slip_number', 'reference', 'ref', 'doc_no', 'receipt_no', 'number', 'slip_no'],
  },
  {
    key: 'customer',
    label: 'Customer / Counterparty',
    required: false,
    description: 'Customer, vendor, supplier, or hotel name',
    badge: 'Counterparty',
    heuristics: ['customer', 'vendor', 'client', 'supplier', 'hotel', 'tenant', 'party_name', 'counterparty'],
  },
  {
    key: 'custody_quantity',
    label: 'Secondary / Custody Qty (Optional)',
    required: false,
    description: 'Pickup / return count for 2-stage custody tracking',
    badge: 'Custody Only',
    heuristics: ['pickup', 'picked_up', 'return', 'inward', 'custody', 'pickup_qty'],
  },
];

export const PipelineSetupWizardModal: React.FC<PipelineSetupWizardModalProps> = ({
  isOpen,
  onClose,
  onSave,
  clientId,
  clientName,
  initialPipeline,
  targetAccountingSoftware = 'zoho_books',
  defaultSection,
  initialStep = 1,
}) => {
  const { addLog, config } = useAutomation();
  const serviceAccountEmail = config?.GOOGLE_SERVICE_ACCOUNT_EMAIL || SERVICE_ACCOUNT_EMAIL;

  const [step, setStep] = useState<number>(initialStep || 1);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Form State
  const [pipeId, setPipeId] = useState<string>('');
  const [name, setName] = useState<string>('');
  const [agentEmail, setAgentEmail] = useState<string>('');
  const [section, setSection] = useState<AccountingSection>('AR');
  const [entityType, setEntityType] = useState<AccountingEntityType>('ar_sales_invoice');
  const [sourceType, setSourceType] = useState<'google_drive' | 'onedrive' | 'email' | 'webhook' | 'telegram' | 'manual' | 'bank_feed'>('google_drive');
  const [sourceIdentifier, setSourceIdentifier] = useState<string>('');
  const [telegramBotToken, setTelegramBotToken] = useState<string>('');
  const [telegramChatId, setTelegramChatId] = useState<string>('');
  const [telegramBotUsername, setTelegramBotUsername] = useState<string>('');
  const [defaultAccountCode, setDefaultAccountCode] = useState<string>('');
  const [autoPostToZoho, setAutoPostToZoho] = useState<boolean>(false);
  const [isActive, setIsActive] = useState<boolean>(true);

  // Watched Bank Accounts Configuration (for BANK streams)
  const [watchedAccounts, setWatchedAccounts] = useState<string[]>([]);
  const [customWatchedInput, setCustomWatchedInput] = useState<string>('');
  const [bankAccounts, setBankAccounts] = useState<BankAccountItem[]>([]);
  const [isLoadingBankAccounts, setIsLoadingBankAccounts] = useState<boolean>(false);

  // Client-specific Chart of Accounts State
  const [accounts, setAccounts] = useState<ChartOfAccountItem[]>([]);
  const [isOauthPending, setIsOauthPending] = useState<boolean>(false);
  const [isLoadingAccounts, setIsLoadingAccounts] = useState<boolean>(false);
  const [isCustomMode, setIsCustomMode] = useState<boolean>(false);

  // Simulation & Human Instructions State
  const [humanInstructions, setHumanInstructions] = useState<string>('');
  const [sampleFile, setSampleFile] = useState<File | null>(null);
  const [sampleText, setSampleText] = useState<string>('');
  const [sampleMode, setSampleMode] = useState<'file' | 'text'>('file');
  const [isSimulating, setIsSimulating] = useState<boolean>(false);
  const [simulationResult, setSimulationResult] = useState<PipelineSimulationResult | null>(null);
  const [simulationError, setSimulationError] = useState<string | null>(null);

  // Universal Accounting Primitive Field Mappings
  const [fieldMappings, setFieldMappings] = useState<Record<string, string>>({});

  // Trigger State
  const [triggerType, setTriggerType] = useState<TriggerType>('scheduled_cron');
  const [cronExpression, setCronExpression] = useState<string>('0 20 * * *');
  const [cronScheduleHuman, setCronScheduleHuman] = useState<string>('Daily at 8:00 PM');
  const [autonomyLevel, setAutonomyLevel] = useState<AgentAutonomyLevel>('semi_autonomous');
  const [scheduleFrequency, setScheduleFrequency] = useState<string>('daily_morning');
  const [autoApproveThreshold, setAutoApproveThreshold] = useState<number>(0.92);
  const [autoApplyKnowledge, setAutoApplyKnowledge] = useState<boolean>(true);
  const [autoQueryAnomalies, setAutoQueryAnomalies] = useState<boolean>(false);
  const [proactiveSlaReminders, setProactiveSlaReminders] = useState<boolean>(true);

  // Channel External Configuration Details
  const [allowedSenders, setAllowedSenders] = useState<string>('');
  const [oneDriveTenantId, setOneDriveTenantId] = useState<string>('');
  const [oneDriveClientId, setOneDriveClientId] = useState<string>('');
  const [oneDriveSecret, setOneDriveSecret] = useState<string>('');

  // Dynamic Month & Folder Hierarchy State
  const [folderStructure, setFolderStructure] = useState<FolderStructurePattern>('auto_detect');
  const [enableLookbackWindow, setEnableLookbackWindow] = useState<boolean>(true);
  const [autoCreateMonthFolder, setAutoCreateMonthFolder] = useState<boolean>(false);
  const [moveProcessedFiles, setMoveProcessedFiles] = useState<boolean>(false);
  const [archiveLocation, setArchiveLocation] = useState<'immediate_parent' | 'month_folder' | 'disabled'>('immediate_parent');

  // Accounting Master Data Auto-Provisioning State (Zoho)
  const [autoCreateMissingContacts, setAutoCreateMissingContacts] = useState<boolean>(false);
  const [autoCreateMissingItems, setAutoCreateMissingItems] = useState<boolean>(false);

  // Missing Slip / Document Gap Cadence Reporting
  const [missingCadence, setMissingCadence] = useState<'daily' | 'weekly' | 'fortnightly' | 'monthly' | 'disabled'>('daily');

  // Stream-Level Invoicing Date & Payment Terms Override State
  const [overrideDateRules, setOverrideDateRules] = useState<boolean>(false);
  const [invoiceDateRule, setInvoiceDateRule] = useState<InvoiceDateRule>('LAST_DAY_OF_MONTH');
  const [fixedInvoiceDay, setFixedInvoiceDay] = useState<number>(1);
  const [paymentTermsRule, setPaymentTermsRule] = useState<PaymentTermsRule>('NET_14');
  const [customDueDays, setCustomDueDays] = useState<number>(14);
  const [customTermsNote, setCustomTermsNote] = useState<string>('');

  // GL Closing Policy State
  const [glReportingFramework, setGlReportingFramework] = useState<string>('IFRS');
  const [glDepreciationMethod, setGlDepreciationMethod] = useState<string>('straight_line');
  const [glMachineryUsefulYears, setGlMachineryUsefulYears] = useState<number>(5);
  const [glVehiclesUsefulYears, setGlVehiclesUsefulYears] = useState<number>(4);
  const [glFurnitureUsefulYears, setGlFurnitureUsefulYears] = useState<number>(6);
  const [glComputerUsefulYears, setGlComputerUsefulYears] = useState<number>(3);
  const [glBuildingsUsefulYears, setGlBuildingsUsefulYears] = useState<number>(25);
  const [glPrepaymentAmortization, setGlPrepaymentAmortization] = useState<string>('monthly_pro_rata');
  const [glStatutoryTaxRate, setGlStatutoryTaxRate] = useState<number>(25.0);
  const [glFxRevaluationRequired, setGlFxRevaluationRequired] = useState<boolean>(true);

  // Financial Reporting Policy State
  const [frReportingFramework, setFrReportingFramework] = useState<string>('IFRS');
  const [frReportingFrequency, setFrReportingFrequency] = useState<string>('MONTHLY');
  const [frIncludedStatements, setFrIncludedStatements] = useState<string[]>([
    'income_statement',
    'balance_sheet',
    'cash_flow_statement',
    'equity_statement',
    'notes_to_accounts',
    'financial_ratios',
    'executive_commentary',
  ]);

  // Accounts Payable & Anti-Fraud Policy State
  const [apBankFraudStrictness, setApBankFraudStrictness] = useState<'STRICT_BLOCK' | 'FLAG_ANOMALY' | 'DISABLED'>('STRICT_BLOCK');
  const [apWhtApplicable, setApWhtApplicable] = useState<boolean>(true);
  const [apWhtGoodsRate, setApWhtGoodsRate] = useState<number>(3.0);
  const [apWhtServicesRate, setApWhtServicesRate] = useState<number>(5.0);
  const [apDuplicateWindowDays, setApDuplicateWindowDays] = useState<number>(365);
  const [apAutoApproveMaxAmount, setApAutoApproveMaxAmount] = useState<number>(1000);
  const [apUnregisteredVendorPolicy, setApUnregisteredVendorPolicy] = useState<'HOLD_FOR_APPROVAL' | 'PROVISIONAL_DRAFT' | 'AUTO_PROVISION'>('HOLD_FOR_APPROVAL');
  const [apPoMatchingStrictness, setApPoMatchingStrictness] = useState<'EXACT_MATCH' | 'TOLERANCE_2_PERCENT' | 'NONE'>('EXACT_MATCH');

  // Vendor Master & Anti-Fraud States (AP Agent)
  const [syncedVendorCount, setSyncedVendorCount] = useState<number | null>(null);
  const [pendingBankCount, setPendingBankCount] = useState<number | null>(null);
  const [isSyncingVendors, setIsSyncingVendors] = useState(false);
  const [isImportingVendors, setIsImportingVendors] = useState(false);
  const [vendorSyncMessage, setVendorSyncMessage] = useState<string | null>(null);
  const [copilotDisclaimerAccepted, setCopilotDisclaimerAccepted] = useState(false);
  const vendorCsvInputRef = useRef<HTMLInputElement>(null);

  const handleSyncVendorsFromErp = async () => {
    if (!clientId) return;
    setIsSyncingVendors(true);
    setVendorSyncMessage(null);
    try {
      const res = await syncClientVendorsFromErp(clientId);
      setSyncedVendorCount(res.total_vendors || res.synced_count);
      setPendingBankCount(res.pending_bank_count);
      setVendorSyncMessage(`Successfully synced ${res.synced_count} vendors (${res.pending_bank_count} pending bank details).`);
    } catch (err: any) {
      setVendorSyncMessage(`Sync notice: ${err.message || 'Could not connect to accounting software'}`);
    } finally {
      setIsSyncingVendors(false);
    }
  };

  const handleImportVendorsCsv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !clientId) return;
    setIsImportingVendors(true);
    setVendorSyncMessage(null);
    try {
      const text = await file.text();
      const res = await importClientVendorsCsv(clientId, text);
      setSyncedVendorCount(res.imported_count);
      setVendorSyncMessage(`Imported ${res.imported_count} vendors from CSV.`);
    } catch (err: any) {
      setVendorSyncMessage(`CSV import error: ${err.message}`);
    } finally {
      setIsImportingVendors(false);
      if (vendorCsvInputRef.current) vendorCsvInputRef.current.value = '';
    }
  };

  // Probing State
  const [isProbing, setIsProbing] = useState<boolean>(false);
  const [probeResult, setProbeResult] = useState<{ success: boolean; message: string; details?: any; detected_month_folders?: string[]; suggested_hierarchy?: string } | null>(null);

  // Load client-specific Chart of Accounts and Banking Module Accounts when modal opens or clientId changes
  useEffect(() => {
    if (!isOpen || !clientId) return;
    let isCancelled = false;
    setIsLoadingAccounts(true);
    setIsLoadingBankAccounts(true);

    fetchChartOfAccounts(clientId)
      .then((data) => {
        if (!isCancelled && data) {
          if (data.oauth_pending || !data.accounts || data.accounts.length === 0) {
            setIsOauthPending(true);
            setAccounts([]);
            setIsCustomMode(true);
          } else {
            setIsOauthPending(false);
            setAccounts(data.accounts);
          }
        }
      })
      .catch((err) => {
        console.warn('Could not fetch client chart of accounts for pipeline wizard:', err);
        if (!isCancelled) {
          setIsOauthPending(true);
          setAccounts([]);
          setIsCustomMode(true);
        }
      })
      .finally(() => {
        if (!isCancelled) {
          setIsLoadingAccounts(false);
        }
      });

    fetchClientBankAccounts(clientId)
      .then((data) => {
        if (!isCancelled && data) {
          setBankAccounts(Array.isArray(data.bank_accounts) ? data.bank_accounts : []);
          if (data.watched_bank_accounts && Array.isArray(data.watched_bank_accounts)) {
            setWatchedAccounts((prev) => (prev.length === 0 ? data.watched_bank_accounts : prev));
          }
        }
      })
      .catch((err) => {
        console.warn('Could not fetch client banking accounts for pipeline wizard:', err);
        if (!isCancelled) {
          setBankAccounts([]);
        }
      })
      .finally(() => {
        if (!isCancelled) {
          setIsLoadingBankAccounts(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [isOpen, clientId]);

  // Group client accounts by accounting classification
  const groupedAccounts = React.useMemo(() => {
    const groups: { [key: string]: ChartOfAccountItem[] } = {
      'Income & Revenue': [],
      'Cost of Goods & Expenses': [],
      'Bank, Cash & Clearing Accounts': [],
      'Liabilities & Equity': [],
      'Other Accounts': [],
    };

    accounts.forEach((acc) => {
      const type = (acc.account_type || '').toLowerCase();
      const name = (acc.account_name || '').toLowerCase();
      if (type.includes('income') || type.includes('revenue') || type.includes('sales')) {
        groups['Income & Revenue'].push(acc);
      } else if (type.includes('expense') || type.includes('cost of goods') || type.includes('cogs')) {
        groups['Cost of Goods & Expenses'].push(acc);
      } else if (
        type.includes('bank') ||
        type.includes('cash') ||
        type.includes('clearing') ||
        type.includes('current asset') ||
        name.includes('momo') ||
        name.includes('clearing') ||
        acc.is_suspense
      ) {
        groups['Bank, Cash & Clearing Accounts'].push(acc);
      } else if (type.includes('liability') || type.includes('equity') || type.includes('loan')) {
        groups['Liabilities & Equity'].push(acc);
      } else {
        groups['Other Accounts'].push(acc);
      }
    });

    return Object.entries(groups).filter(([_, items]) => items.length > 0);
  }, [accounts]);

  // Resolve matching selected account code value
  const selectedValue = React.useMemo(() => {
    if (!defaultAccountCode) return '';
    const exactMatch = accounts.find((acc) => formatAccountOptionValue(acc) === defaultAccountCode);
    if (exactMatch) return formatAccountOptionValue(exactMatch);
    const codeMatch = accounts.find(
      (acc) =>
        acc.account_code &&
        (acc.account_code === defaultAccountCode ||
          defaultAccountCode.startsWith(`${acc.account_code} `) ||
          defaultAccountCode.startsWith(`${acc.account_code} -`))
    );
    if (codeMatch) return formatAccountOptionValue(codeMatch);
    return defaultAccountCode;
  }, [defaultAccountCode, accounts]);

  const hasMatchingAccount = React.useMemo(() => {
    return accounts.some((acc) => {
      const fullVal = formatAccountOptionValue(acc);
      return fullVal === selectedValue || acc.account_code === selectedValue;
    });
  }, [accounts, selectedValue]);

  // Initialize or reset form when modal opens
  useEffect(() => {
    if (isOpen) {
      setStep(initialStep || 1);
      setIsCustomMode(false);
      if (initialPipeline) {
        setPipeId(initialPipeline.id);
        setName(initialPipeline.name);
        setAgentEmail(initialPipeline.agent_email || '');
        setTelegramBotToken(initialPipeline.telegram_bot_token || initialPipeline.source_config?.telegram_bot_token || '');
        setTelegramChatId(initialPipeline.telegram_chat_id || initialPipeline.source_config?.telegram_chat_id || '');
        setTelegramBotUsername(initialPipeline.telegram_bot_username || initialPipeline.source_config?.telegram_bot_username || '');
        setSection(initialPipeline.section);
        setEntityType(initialPipeline.entity_type);
        setSourceType(initialPipeline.source_type as any || 'google_drive');
        setSourceIdentifier(
          initialPipeline.source_identifier ||
          initialPipeline.folder_id ||
          (initialPipeline as any).folderId ||
          initialPipeline.source_email ||
          (initialPipeline as any).sourceEmail ||
          ''
        );
        setDefaultAccountCode(
          initialPipeline.default_account_code ||
          (initialPipeline.section === 'AR'
            ? '4000 - Commercial Sales Revenue'
            : initialPipeline.section === 'AP'
            ? '5000 - Operating Expenses'
            : '1001 - Main Operating Account')
        );
        setAutoPostToZoho(!!(initialPipeline.auto_post_to_zoho ?? initialPipeline.auto_post_draft));
        setIsActive(initialPipeline.is_active !== false && initialPipeline.active !== false);
        setTriggerType(initialPipeline.trigger_type || 'scheduled_cron');
        setCronExpression(initialPipeline.cron_expression || '0 20 * * *');
        setCronScheduleHuman(initialPipeline.cron_schedule_human || initialPipeline.schedule || 'Daily at 8:00 PM');
        setAutonomyLevel(initialPipeline.autonomy_level || 'semi_autonomous');
        setScheduleFrequency(
          initialPipeline.schedule_frequency === 'daily'
            ? 'daily_morning'
            : initialPipeline.schedule_frequency || 'daily_morning'
        );
        setAutoApproveThreshold(
          typeof initialPipeline.auto_approve_threshold === 'number'
            ? initialPipeline.auto_approve_threshold
            : 0.92
        );
        setAutoApplyKnowledge(initialPipeline.auto_apply_knowledge !== false);
        setAutoQueryAnomalies(Boolean(initialPipeline.auto_query_anomalies));
        setProactiveSlaReminders(initialPipeline.proactive_SLA_reminders !== false);
        setHumanInstructions(initialPipeline.human_instructions || '');
        setAllowedSenders(initialPipeline.source_config?.allowed_senders || '');
        setOneDriveTenantId(initialPipeline.source_config?.tenant_id || '');
        setOneDriveClientId(initialPipeline.source_config?.client_id || '');
        setOneDriveSecret(initialPipeline.source_config?.secret || '');
        setFolderStructure(initialPipeline.source_config?.folder_structure || 'auto_detect');
        setEnableLookbackWindow(initialPipeline.source_config?.enable_lookback_window !== false);
        setAutoCreateMonthFolder(!!initialPipeline.source_config?.auto_create_month_folder);
        const initialArchiveLoc = (initialPipeline.source_config?.archive_location as 'immediate_parent' | 'month_folder' | 'disabled') 
          || (initialPipeline.source_config?.move_processed_files === false ? 'disabled' : 'immediate_parent');
        setArchiveLocation(initialArchiveLoc);
        setMoveProcessedFiles(initialArchiveLoc !== 'disabled');
        setAutoCreateMissingContacts(Boolean(initialPipeline.auto_create_missing_contacts ?? initialPipeline.source_config?.auto_create_missing_contacts));
        setAutoCreateMissingItems(Boolean(initialPipeline.auto_create_missing_items ?? initialPipeline.source_config?.auto_create_missing_items));
        const initialCadence = (initialPipeline.source_config?.missing_cadence as any) || (initialPipeline as any).missing_cadence || 'daily';
        setMissingCadence(initialCadence);
        setFieldMappings(initialPipeline.field_mappings || {});

        const sc = initialPipeline.source_config || {};
        const hasDateOverride = Boolean(sc.override_date_rules || sc.invoice_date_rule || sc.payment_terms_rule);
        setOverrideDateRules(hasDateOverride);
        setInvoiceDateRule(sc.invoice_date_rule || 'LAST_DAY_OF_MONTH');
        setFixedInvoiceDay(sc.fixed_invoice_day || 1);
        setPaymentTermsRule(sc.payment_terms_rule || 'NET_14');
        setCustomDueDays(sc.custom_due_days || 14);
        setCustomTermsNote(sc.custom_terms_note || '');
        if (initialPipeline.gl_policy_config) {
          const g = initialPipeline.gl_policy_config;
          setGlReportingFramework(g.reporting_framework || 'IFRS');
          setGlDepreciationMethod(g.depreciation_method || 'straight_line');
          setGlMachineryUsefulYears(g.machinery_useful_years || 5);
          setGlVehiclesUsefulYears(g.vehicles_useful_years || 4);
          setGlFurnitureUsefulYears(g.furniture_useful_years || 6);
          setGlComputerUsefulYears(g.computer_useful_years || 3);
          setGlBuildingsUsefulYears(g.buildings_useful_years || 25);
          setGlPrepaymentAmortization(g.prepayment_amortization || 'monthly_pro_rata');
          setGlStatutoryTaxRate(typeof g.statutory_tax_rate === 'number' ? g.statutory_tax_rate * 100 : 25.0);
          setGlFxRevaluationRequired(g.fx_revaluation_required !== false);
        }
        if (initialPipeline.fr_policy_config) {
          const f = initialPipeline.fr_policy_config;
          setFrReportingFramework(f.reporting_framework || 'IFRS');
          setFrReportingFrequency(f.reporting_frequency || 'MONTHLY');
          if (Array.isArray(f.included_statements)) {
            setFrIncludedStatements(f.included_statements);
          }
        }
        if (initialPipeline.ap_policy_config) {
          const a = initialPipeline.ap_policy_config;
          setApBankFraudStrictness(a.vendor_bank_fraud_strictness || 'STRICT_BLOCK');
          setApWhtApplicable(a.wht_applicable !== false);
          setApWhtGoodsRate(typeof a.wht_goods_rate === 'number' ? a.wht_goods_rate * 100 : 3.0);
          setApWhtServicesRate(typeof a.wht_services_rate === 'number' ? a.wht_services_rate * 100 : 5.0);
          setApDuplicateWindowDays(a.duplicate_window_days ?? 365);
          setApAutoApproveMaxAmount(typeof a.auto_approve_max_amount === 'number' ? a.auto_approve_max_amount : 1000);
          setApUnregisteredVendorPolicy(a.unregistered_vendor_policy || 'HOLD_FOR_APPROVAL');
          setApPoMatchingStrictness(a.po_matching_strictness || 'EXACT_MATCH');
        }
        if (initialPipeline.watched_accounts && Array.isArray(initialPipeline.watched_accounts)) {
          const legacyGl = new Set(['6990', '850', '999', 'suspense', 'uncategorized', 'all']);
          const cleaned = initialPipeline.watched_accounts.filter(
            (w) => w && !legacyGl.has(String(w).trim().toLowerCase())
          );
          setWatchedAccounts(cleaned);
        } else {
          setWatchedAccounts([]);
        }
      } else {
        const newId = `pipe_${Date.now()}`;
        setPipeId(newId);
        setName('');
        setAgentEmail('');
        setTelegramBotToken('');
        setTelegramChatId('');
        setTelegramBotUsername('');
        const initialSec = defaultSection || 'AR';
        setSection(initialSec);
        if (initialSec === 'BANK') {
          setEntityType('bank_feed');
          setSourceType('bank_feed');
          setDefaultAccountCode('1001 - Main Operating Bank Account');
        } else if (initialSec === 'AP') {
          setName(`${clientName} F-AP Agent`);
          setEntityType('ap_vendor_bill');
          setSourceType('email');
          setDefaultAccountCode('5000 - Cost of Goods Sold (Inventory)');
          setScheduleFrequency('realtime_event');
          setCronScheduleHuman('Real-Time on Inbound Email/Telegram');
          setApBankFraudStrictness('STRICT_BLOCK');
          setApWhtApplicable(true);
          setApWhtGoodsRate(3.0);
          setApWhtServicesRate(5.0);
          setApDuplicateWindowDays(365);
          setApAutoApproveMaxAmount(1000);
          setApUnregisteredVendorPolicy('HOLD_FOR_APPROVAL');
          setApPoMatchingStrictness('EXACT_MATCH');
        } else if (initialSec === 'GL') {
          setName('General Ledger & Closing Accountant');
          setEntityType('gl_journal');
          setSourceType('manual');
          setSourceIdentifier('zoho_books_ledger');
          setDefaultAccountCode('9000 - General Ledger Accruals');
          setScheduleFrequency('monthly_cutoff');
          setCronScheduleHuman('Monthly at Period Close');
        } else if (initialSec === 'FR') {
          setName('Financial Reporting & Disclosures Agent');
          setEntityType('fr_statement_pack');
          setSourceType('manual');
          setSourceIdentifier('financial_statements');
          setDefaultAccountCode('9100 - Financial Statement Pack');
          setAutonomyLevel('copilot');
          setScheduleFrequency('monthly_cutoff');
          setCronScheduleHuman('Monthly Post-Closing');
        } else {
          setEntityType('ar_sales_invoice');
          setSourceType('google_drive');
          setDefaultAccountCode('4000 - Commercial Sales Revenue');
        }
        setWatchedAccounts([]);
        setSourceIdentifier('');
        setAutoPostToZoho(false);
        setIsActive(true);
        setTriggerType('scheduled_cron');
        setCronExpression('0 20 * * *');
        setCronScheduleHuman('Daily at 8:00 PM');
        setAutonomyLevel('semi_autonomous');
        setScheduleFrequency('daily_morning');
        setAutoApproveThreshold(0.92);
        setAutoApplyKnowledge(true);
        setAutoQueryAnomalies(false);
        setProactiveSlaReminders(true);
        setAllowedSenders('');
        setOneDriveTenantId('');
        setOneDriveClientId('');
        setOneDriveSecret('');
        setFolderStructure('auto_detect');
        setEnableLookbackWindow(true);
        setAutoCreateMonthFolder(false);
        setArchiveLocation('immediate_parent');
        setMoveProcessedFiles(true);
        setAutoCreateMissingContacts(false);
        setAutoCreateMissingItems(false);
        setMissingCadence('daily');
        setOverrideDateRules(false);
        setInvoiceDateRule('LAST_DAY_OF_MONTH');
        setFixedInvoiceDay(1);
        setPaymentTermsRule('NET_14');
        setCustomDueDays(14);
        setCustomTermsNote('');
        setHumanInstructions('');
        setFieldMappings({});
      }
      setStep(1);
      setProbeResult(null);
      setSampleFile(null);
      setSampleText('');
      setSimulationResult(null);
      setSimulationError(null);
    }
  }, [isOpen, initialPipeline, defaultSection]);

  // Detected field keys from sample document simulation
  const detectedKeys = React.useMemo(() => {
    const keys = new Set<string>();
    if (simulationResult?.raw_datapoints) {
      simulationResult.raw_datapoints.forEach((dp) => {
        if (dp.key) keys.add(dp.key.trim());
      });
    }
    const payload = simulationResult?.transposed_payload;
    if (payload) {
      Object.keys(payload).forEach((k) => {
        if (typeof payload[k] !== 'object' && payload[k] !== null) keys.add(k);
      });
      const items = (payload as any).line_items || (payload as any).items || [];
      if (Array.isArray(items) && items.length > 0 && typeof items[0] === 'object' && items[0] !== null) {
        Object.keys(items[0]).forEach((k) => keys.add(k));
      }
    }
    return Array.from(keys);
  }, [simulationResult]);

  // Auto-map detected sample keys to universal accounting primitives
  useEffect(() => {
    if (detectedKeys.length > 0) {
      setFieldMappings((prev) => {
        const next = { ...prev };
        let hasChanges = false;
        UNIVERSAL_ACCOUNTING_PRIMITIVES.forEach((prim) => {
          if (!next[prim.key]) {
            const found = detectedKeys.find((dk) =>
              prim.heuristics.some((h) => dk.toLowerCase().includes(h))
            );
            if (found) {
              next[prim.key] = found;
              hasChanges = true;
            }
          }
        });
        return hasChanges ? next : prev;
      });
    }
  }, [detectedKeys]);

  if (!isOpen) return null;

  const copyToClipboard = (text: string, key: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const handleTestChannel = async () => {
    if (sourceType === 'google_drive' && !sourceIdentifier.trim()) {
      setProbeResult({
        success: false,
        message: 'Please enter a Google Drive Root Folder ID first.',
      });
      return;
    }
    if (sourceType === 'telegram' && !telegramBotToken.trim()) {
      setProbeResult({
        success: false,
        message: 'Please enter a Telegram Bot Token first.',
      });
      return;
    }
    setIsProbing(true);
    setProbeResult(null);
    try {
      const res = await probeExternalConnection({
        source_type: sourceType,
        folder_id: sourceType === 'google_drive' ? sourceIdentifier : undefined,
        source_email: sourceType === 'email' ? sourceIdentifier : undefined,
        source_config: {
          tenant_id: oneDriveTenantId,
          client_id: oneDriveClientId,
          drive_id: sourceType === 'onedrive' ? sourceIdentifier : undefined,
          telegram_bot_token: telegramBotToken.trim() || undefined,
          telegram_chat_id: telegramChatId.trim() || undefined,
        },
      });
      const driveCheck = res.checks?.find((c: any) => c.target === 'Google Drive Folder');
      const tgCheck = res.checks?.find((c: any) => c.target === 'Telegram Bot API Channel');
      setProbeResult({
        success: res.success !== false,
        message: tgCheck?.message || driveCheck?.message || res.summary || `Channel connectivity confirmed for ${sourceType}.`,
        details: res.checks,
        detected_month_folders: driveCheck?.detected_month_folders,
        suggested_hierarchy: driveCheck?.suggested_hierarchy,
      });
      if (tgCheck?.bot_username) {
        setTelegramBotUsername(tgCheck.bot_username);
      }
      addLog('success', `✅ [STREAM PROBE] Successfully probed ${sourceType} connection for stream "${name}".`);
    } catch (err: any) {
      setProbeResult({
        success: false,
        message: err.message || `Channel probe failed for ${sourceType}.`,
      });
      addLog('warning', `⚠️ [STREAM PROBE] Channel probe failed: ${err.message}`);
    } finally {
      setIsProbing(false);
    }
  };

  const handleSimulate = async () => {
    setIsSimulating(true);
    setSimulationError(null);
    try {
      const formData = new FormData();
      if (sampleFile) {
        formData.append('file', sampleFile);
      }
      if (sampleText.trim()) {
        formData.append('sample_text', sampleText.trim());
      }
      formData.append('entity_type', entityType);
      formData.append('client_id', clientId);
      formData.append('client_name', clientName);
      formData.append('accounting_software', targetAccountingSoftware);
      if (humanInstructions.trim()) {
        formData.append('human_instructions', humanInstructions.trim());
      }
      if (Object.keys(fieldMappings).length > 0) {
        formData.append('field_mappings', JSON.stringify(fieldMappings));
      }

      const res = await simulatePipelineExtraction(formData);
      setSimulationResult(res);
      addLog('success', `🧪 [AI SIMULATION] Simulated transposition for "${name || 'stream'}" (${res.validation_status}).`);
    } catch (err: any) {
      setSimulationError(err.message || 'Simulation failed');
      addLog('error', `❌ [AI SIMULATION FAIL] ${err.message}`);
    } finally {
      setIsSimulating(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setIsSaving(true);
    try {
      const pipelineData: IngestionPipeline = {
        id: pipeId || `pipe_${Date.now()}`,
        name: name.trim(),
        agent_email: agentEmail.trim() || undefined,
        telegram_enabled: sourceType === 'telegram' || Boolean(telegramBotToken.trim()),
        telegram_bot_token: telegramBotToken.trim() || undefined,
        telegram_chat_id: telegramChatId.trim() || undefined,
        telegram_bot_username: telegramBotUsername.trim() || undefined,
        section,
        entity_type: entityType,
        source_type: sourceType,
        source_identifier: sourceIdentifier.trim(),
        folder_id: sourceType === 'google_drive' ? sourceIdentifier.trim() : (initialPipeline?.folder_id || undefined),
        source_email: sourceType === 'email' ? sourceIdentifier.trim() : (initialPipeline?.source_email || undefined),
        default_account_code: defaultAccountCode.trim(),
        watched_accounts: section === 'BANK' ? watchedAccounts : undefined,
        auto_post_to_zoho: autoPostToZoho,
        auto_post_draft: autoPostToZoho,
        auto_create_missing_contacts: autoCreateMissingContacts,
        auto_create_missing_items: autoCreateMissingItems,
        is_active: isActive,
        active: isActive,
        trigger_type: triggerType,
        cron_expression: triggerType === 'scheduled_cron' ? cronExpression : undefined,
        cron_schedule_human: triggerType === 'scheduled_cron' ? cronScheduleHuman : undefined,
        schedule: triggerType === 'scheduled_cron' ? (cronScheduleHuman || 'Daily') : (triggerType === 'realtime_webhook' ? 'Realtime Webhook' : 'Manual Only'),
        webhook_slug: triggerType === 'realtime_webhook' ? `pipe_${pipeId || 'stream'}` : undefined,
        autonomy_level: autonomyLevel,
        schedule_frequency: scheduleFrequency === 'daily' ? 'daily_morning' : scheduleFrequency,
        auto_approve_threshold: autoApproveThreshold,
        auto_apply_knowledge: autoApplyKnowledge,
        auto_query_anomalies: autoQueryAnomalies,
        proactive_SLA_reminders: proactiveSlaReminders,
        human_instructions: humanInstructions.trim() || undefined,
        field_mappings: Object.keys(fieldMappings).length > 0 ? fieldMappings : undefined,
        missing_cadence: missingCadence,
        gl_policy_config: section === 'GL' ? {
          reporting_framework: glReportingFramework,
          depreciation_method: glDepreciationMethod,
          machinery_useful_years: Number(glMachineryUsefulYears),
          vehicles_useful_years: Number(glVehiclesUsefulYears),
          furniture_useful_years: Number(glFurnitureUsefulYears),
          computer_useful_years: Number(glComputerUsefulYears),
          buildings_useful_years: Number(glBuildingsUsefulYears),
          prepayment_amortization: glPrepaymentAmortization,
          statutory_tax_rate: Number(glStatutoryTaxRate) / 100.0,
          fx_revaluation_required: glFxRevaluationRequired,
        } : undefined,
        fr_policy_config: section === 'FR' ? {
          reporting_framework: frReportingFramework,
          reporting_frequency: frReportingFrequency,
          included_statements: frIncludedStatements,
          is_audited: false,
        } : undefined,
        ap_policy_config: section === 'AP' ? {
          vendor_bank_fraud_strictness: apBankFraudStrictness,
          wht_applicable: apWhtApplicable,
          default_wht_rate: Number(apWhtServicesRate) / 100.0,
          wht_goods_rate: Number(apWhtGoodsRate) / 100.0,
          wht_services_rate: Number(apWhtServicesRate) / 100.0,
          duplicate_window_days: Number(apDuplicateWindowDays),
          auto_approve_max_amount: Number(apAutoApproveMaxAmount),
          unregistered_vendor_policy: apUnregisteredVendorPolicy,
          po_matching_strictness: apPoMatchingStrictness,
        } : undefined,
        source_config: {
          folder_structure: folderStructure,
          enable_lookback_window: enableLookbackWindow,
          auto_create_month_folder: autoCreateMonthFolder,
          move_processed_files: archiveLocation !== 'disabled',
          archive_location: archiveLocation,
          auto_create_missing_contacts: autoCreateMissingContacts,
          auto_create_missing_items: autoCreateMissingItems,
          missing_cadence: missingCadence,
          allowed_senders: allowedSenders.trim() || undefined,
          tenant_id: oneDriveTenantId.trim() || undefined,
          client_id: oneDriveClientId.trim() || undefined,
          secret: oneDriveSecret.trim() || undefined,
          override_date_rules: overrideDateRules,
          invoice_date_rule: overrideDateRules ? invoiceDateRule : undefined,
          fixed_invoice_day:
            overrideDateRules && (invoiceDateRule === 'FIXED_DAY' || (invoiceDateRule as any) === 'fixed_day')
              ? Number(fixedInvoiceDay)
              : undefined,
          payment_terms_rule: overrideDateRules ? paymentTermsRule : undefined,
          custom_due_days:
            overrideDateRules &&
            (paymentTermsRule === 'CUSTOM' ||
              (paymentTermsRule as any) === 'custom' ||
              (paymentTermsRule as any) === 'custom_offset')
              ? Number(customDueDays)
              : undefined,
          custom_terms_note: overrideDateRules && customTermsNote.trim() ? customTermsNote.trim() : undefined,
          telegram_bot_token: telegramBotToken.trim() || undefined,
          telegram_chat_id: telegramChatId.trim() || undefined,
          telegram_bot_username: telegramBotUsername.trim() || undefined,
        },
      };

      await onSave(pipelineData);

      if (section === 'BANK') {
        try {
          await updateWatchedAccounts(clientId, watchedAccounts);
        } catch (syncErr: any) {
          console.warn('Could not sync watched bank accounts to client organization:', syncErr);
        }
      }

      onClose();
    } catch (err: any) {
      addLog('error', `Failed to save agent: ${err.message}`);
    } finally {
      setIsSaving(false);
    }
  };

  const stepsList = [
    { num: 1, title: 'Agent Identity & Entity', icon: SlidersHorizontal },
    { num: 2, title: 'Channel & Storage', icon: Cloud },
    { num: 3, title: 'AI Simulation & Rules', icon: Sparkles },
    { num: 4, title: 'Trigger & Schedule', icon: Clock },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 bg-slate-900/40 backdrop-blur-xs animate-in fade-in duration-200">
      <div className="bg-white border border-[#E2E8F0] rounded-2xl w-full max-w-2xl shadow-2xl flex flex-col max-h-[90vh] overflow-hidden text-[#0F172A]">
        
        {/* Header */}
        <div className="px-6 py-4 bg-[#F8FAFC] border-b border-[#E2E8F0] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-[#0284C7] to-[#0EA5E9] flex items-center justify-center text-white shadow-xs">
              <Bot className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-[#0F172A] tracking-tight">
                  {initialPipeline ? 'Edit Autonomous Accounting Agent' : 'Configure New Autonomous Accounting Agent'}
                </h2>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-[#F0F9FF] border border-[#BAE6FD] text-[#0284C7]">
                  {clientName}
                </span>
              </div>
              <p className="text-xs text-[#64748B]">
                Define agent identity, dedicated email &amp; Telegram channels, document classification, and schedule.
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            className="w-8 h-8 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-400 hover:text-slate-700 border border-[#E2E8F0] flex items-center justify-center transition cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Step Navigation Bar */}
        <div className="px-6 py-3 bg-[#F8FAFC] border-b border-[#E2E8F0] flex items-center justify-between">
          <div className="flex items-center gap-2 sm:gap-4 overflow-x-auto">
            {stepsList.map((s) => {
              const IconComp = s.icon;
              const isCurrent = step === s.num;
              const isPassed = step > s.num;
              return (
                <button
                  key={s.num}
                  type="button"
                  onClick={() => setStep(s.num)}
                  className={`flex items-center gap-2 text-xs font-semibold py-1 px-2.5 rounded-lg transition cursor-pointer ${
                    isCurrent
                      ? 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD]'
                      : isPassed
                      ? 'text-emerald-700 hover:bg-[#ECFDF5]'
                      : 'text-slate-400 hover:text-slate-600'
                  }`}
                >
                  <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-bold ${
                    isCurrent ? 'bg-[#0284C7] text-white' : isPassed ? 'bg-emerald-600 text-white' : 'bg-slate-100 text-slate-400'
                  }`}>
                    {isPassed ? '✓' : s.num}
                  </span>
                  <span>{s.title}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Step Content */}
        <div className="flex-1 overflow-y-auto p-6 custom-scrollbar">
          
          {/* STEP 1: Accounting Classification & Target Entity */}
          {step === 1 && (
            <div className="space-y-4 animate-in fade-in">
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Accounting Agent Name <span className="text-red-400">*</span>
                </label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Counter Sales Delivery Slips Agent, Vendor Bills Agent, Treasury Bank Agent"
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  required
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Dedicated Agent Email Address (Optional Override)
                </label>
                <input
                  type="text"
                  value={agentEmail}
                  onChange={(e) => setAgentEmail(e.target.value)}
                  placeholder="Auto-generated (e.g. org-client-uid.f-ap@agents.service4gh.com)"
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2 text-xs text-sky-300 font-mono placeholder-slate-500 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Accounting Workflow Section
                  </label>
                  <select
                    value={section}
                    onChange={(e) => {
                      const sec = e.target.value as AccountingSection;
                      setSection(sec);
                      if (sec === 'AR') {
                        setEntityType('ar_sales_invoice');
                        const defaultAr = accounts.find((a) => (a.account_type || '').toLowerCase().includes('income') || (a.account_type || '').toLowerCase().includes('sales'));
                        setDefaultAccountCode(defaultAr ? formatAccountOptionValue(defaultAr) : '4000 - Commercial Sales Revenue');
                      } else if (sec === 'AP') {
                        setEntityType('ap_vendor_bill');
                        const defaultAp = accounts.find((a) => (a.account_type || '').toLowerCase().includes('expense') || (a.account_type || '').toLowerCase().includes('cogs'));
                        setDefaultAccountCode(defaultAp ? formatAccountOptionValue(defaultAp) : '5000 - Cost of Goods Sold (Inventory)');
                      } else if (sec === 'BANK') {
                        setEntityType('bank_feed');
                        setSourceType('bank_feed');
                        const defaultBank = accounts.find((a) => (a.account_type || '').toLowerCase().includes('bank') || (a.account_type || '').toLowerCase().includes('current asset'));
                        setDefaultAccountCode(defaultBank ? formatAccountOptionValue(defaultBank) : '1001 - Main Operating Bank Account');
                      } else if (sec === 'GL') {
                        setEntityType('gl_journal');
                        setSourceType('manual');
                        setSourceIdentifier('zoho_books_ledger');
                        const defaultGl = accounts.find((a) => a.account_code === '9000' || (a.account_type || '').toLowerCase().includes('equity'));
                        setDefaultAccountCode(defaultGl ? formatAccountOptionValue(defaultGl) : '9000 - General Ledger Accruals');
                      } else if (sec === 'FR') {
                        setEntityType('fr_statement_pack');
                        setSourceType('manual');
                        setSourceIdentifier('financial_statements');
                        setDefaultAccountCode('9100 - Financial Statement Pack');
                        setAutonomyLevel('copilot');
                      }
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                  >
                    <option value="AR">🔵 Accounts Receivable (AR) - Revenue &amp; Customer Invoices</option>
                    <option value="AP">🟠 Accounts Payable (AP) - Vendor Bills &amp; Expenses</option>
                    <option value="BANK">🟢 Banking &amp; Treasury (BANK) - Statements &amp; MoMo Feeds</option>
                    <option value="GL">🟣 General Ledger (GL) - Closing Accountant &amp; Manual Adjustments</option>
                    <option value="FR">📊 Financial Reporting (FR) - Statement Pack &amp; Disclosures Synthesizer</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Target Accounting Entity (API Schema)
                  </label>
                  <select
                    value={entityType}
                    onChange={(e) => {
                      const nextEntity = e.target.value as AccountingEntityType;
                      setEntityType(nextEntity);
                      if (nextEntity === 'bank_feed') {
                        setSourceType('bank_feed');
                      } else if (sourceType === 'bank_feed') {
                        setSourceType('google_drive');
                      }
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                  >
                    {section === 'AR' && (
                      <>
                        <option value="ar_sales_invoice">Sales Invoice &amp; Delivery Slips (/invoices)</option>
                        <option value="ar_customer_payment">Customer Payment &amp; MoMo Proofs (/customerpayments)</option>
                        <option value="ar_credit_note">Credit Note &amp; Return Slips (/creditnotes)</option>
                        <option value="ar_retainer_invoice">Retainer Invoice (/retainerinvoices)</option>
                        <option value="ar_estimate">Sales Estimate / Quote (/estimates)</option>
                      </>
                    )}
                    {section === 'AP' && (
                      <>
                        <option value="ap_vendor_bill">Vendor / Supplier Bill (/bills)</option>
                        <option value="ap_vendor_payment">Vendor Payment &amp; Wire Proof (/vendorpayments)</option>
                        <option value="ap_direct_expense">Direct Expense &amp; Petty Cash (/expenses)</option>
                        <option value="ap_purchase_order">Purchase Order (/purchaseorders)</option>
                        <option value="ap_vendor_credit">Vendor Credit (/vendorcredits)</option>
                      </>
                    )}
                    {section === 'BANK' && (
                      <>
                        <option value="bank_feed">Live Accounting Bank Feed &amp; Suspense Sync</option>
                        <option value="bank_statement">Bank Statement PDF / Ingestion (/banktransactions)</option>
                        <option value="momo_statement">Mobile Money (MoMo) Statement (/banktransactions)</option>
                      </>
                    )}
                    {section === 'GL' && (
                      <option value="gl_journal">Manual Double-Entry Journal Entry (/journalentries)</option>
                    )}
                    {section === 'FR' && (
                      <option value="fr_statement_pack">Financial Statement Pack &amp; Disclosures (/reports)</option>
                    )}
                  </select>
                </div>
              </div>

              {entityType !== 'bank_feed' && entityType !== 'fr_statement_pack' && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="block text-xs font-semibold text-slate-300">
                    Default Chart of Accounts Code for this Stream
                  </label>
                  <div className="flex items-center gap-2">
                    {isLoadingAccounts && (
                      <span className="text-[10px] text-sky-400 flex items-center gap-1">
                        <RefreshCw className="w-2.5 h-2.5 animate-spin" />
                        <span>Loading CoA...</span>
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => setIsCustomMode(!isCustomMode)}
                      className="text-[11px] text-sky-400 hover:text-sky-300 transition underline cursor-pointer"
                    >
                      {isCustomMode ? 'Select from Client Accounts' : 'Enter Custom Code'}
                    </button>
                  </div>
                </div>

                {isOauthPending && (
                  <div className="mb-2 p-3 bg-amber-500/10 border border-amber-500/30 rounded-xl flex items-start gap-2.5">
                    <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                    <div className="text-xs text-amber-200">
                      <span className="font-semibold block mb-0.5">⚠️ OAuth Authorization Pending</span>
                      <span>OAuth connection for this client is pending. Complete OAuth authorization in Client Settings to flow your live Chart of Accounts. Manual code entry mode is enabled below.</span>
                    </div>
                  </div>
                )}

                {isCustomMode ? (
                  <div className="space-y-1.5">
                    <input
                      type="text"
                      value={defaultAccountCode}
                      onChange={(e) => setDefaultAccountCode(e.target.value)}
                      placeholder="e.g. 4000 - Sales Revenue or 5000 - Inventory COGS"
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white font-mono placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    />
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] text-slate-400">
                        Manual account code entry mode.
                      </span>
                      <button
                        type="button"
                        onClick={() => setIsCustomMode(false)}
                        className="text-[10px] text-slate-400 hover:text-slate-200 underline cursor-pointer"
                      >
                        Switch back to dropdown
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="relative">
                    <select
                      value={selectedValue}
                      onChange={(e) => {
                        if (e.target.value === '__custom__') {
                          setIsCustomMode(true);
                        } else {
                          setDefaultAccountCode(e.target.value);
                        }
                      }}
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500 cursor-pointer appearance-none pr-8"
                    >
                      {defaultAccountCode && !hasMatchingAccount && (
                        <option value={defaultAccountCode} className="bg-slate-950 text-amber-300">
                          📌 Current: {defaultAccountCode}
                        </option>
                      )}
                      {groupedAccounts.map(([groupName, groupItems]) => (
                        <optgroup
                          key={groupName}
                          label={groupName}
                          className="bg-slate-900 text-sky-400 font-sans font-bold"
                        >
                          {groupItems.map((acc) => {
                            const optVal = formatAccountOptionValue(acc);
                            return (
                              <option
                                key={acc.account_id || optVal}
                                value={optVal}
                                className="bg-slate-950 text-slate-200 font-mono py-1"
                              >
                                {acc.account_code ? `[${acc.account_code}] ` : ''}{acc.account_name} {acc.account_type ? `(${acc.account_type})` : ''}
                              </option>
                            );
                          })}
                        </optgroup>
                      ))}
                      <option value="__custom__" className="bg-slate-900 text-sky-400 font-sans font-semibold">
                        ✏️ Enter Custom Code...
                      </option>
                    </select>
                    <div className="pointer-events-none absolute inset-y-0 right-0 flex items-center px-3 text-slate-400">
                      <ChevronDown className="w-3.5 h-3.5" />
                    </div>
                  </div>
                )}

                <span className="text-[10px] text-slate-400 mt-1 block">
                  Line items extracted from this stream's documents will default to this account if not explicitly overridden by AI SKU matching.
                </span>
              </div>
              )}

              {/* Monitored Bank Accounts Configuration for Banking Streams */}
              {section === 'BANK' && (
                <div className="p-4 bg-emerald-950/20 border border-emerald-800/40 rounded-xl space-y-3 mt-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Landmark className="w-4 h-4 text-emerald-400" />
                      <label className="text-xs font-semibold text-white">
                        Monitored Bank Accounts (Banking Section)
                      </label>
                    </div>
                    <span className="text-[10px] font-mono font-bold text-emerald-400 bg-emerald-950/80 border border-emerald-700/50 px-2 py-0.5 rounded-full">
                      {watchedAccounts.length === 0 ? 'All Active Bank Accounts' : `${watchedAccounts.length} Selected`}
                    </span>
                  </div>

                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    Uncategorized transactions are pulled strictly from the <strong className="text-slate-200">Banking section</strong> of your connected accounting software (Bank, Credit Card, and Mobile Money accounts), not from Chart of Accounts GL codes. Choose to sync all active bank accounts or filter to specific banking accounts below.
                  </p>

                  {/* Scope Mode Toggle */}
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setWatchedAccounts([])}
                      className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition cursor-pointer flex items-center gap-1.5 ${
                        watchedAccounts.length === 0
                          ? 'bg-emerald-600/30 border-emerald-500 text-emerald-200'
                          : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>All Active Bank Accounts (Recommended)</span>
                    </button>
                    {bankAccounts.length > 0 && watchedAccounts.length === 0 && (
                      <span className="text-[11px] text-slate-400">
                        ({bankAccounts.length} banking account{bankAccounts.length === 1 ? '' : 's'} detected)
                      </span>
                    )}
                  </div>

                  {/* Connected Banking Module Accounts List */}
                  {isLoadingBankAccounts ? (
                    <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl text-xs text-slate-400 flex items-center gap-2">
                      <RefreshCw className="w-3.5 h-3.5 animate-spin text-emerald-400" />
                      <span>Loading accounts from Banking section...</span>
                    </div>
                  ) : bankAccounts.length > 0 ? (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
                        Click to filter to specific Banking accounts (or leave unselected to monitor all):
                      </span>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {bankAccounts.map((bAcc) => {
                          const accName = bAcc.account_name;
                          const isSelected = watchedAccounts.includes(accName) || (bAcc.account_id ? watchedAccounts.includes(bAcc.account_id) : false);
                          return (
                            <button
                              key={bAcc.account_id || accName}
                              type="button"
                              onClick={() => {
                                if (isSelected) {
                                  setWatchedAccounts(
                                    watchedAccounts.filter((w) => w !== accName && w !== bAcc.account_id)
                                  );
                                } else {
                                  setWatchedAccounts([...watchedAccounts, accName]);
                                }
                              }}
                              className={`p-2.5 rounded-xl border text-left transition cursor-pointer flex items-center justify-between gap-2 ${
                                isSelected
                                  ? 'bg-emerald-950/60 border-emerald-500/60 text-emerald-200'
                                  : 'bg-slate-950 border-slate-800 text-slate-300 hover:border-slate-700'
                              }`}
                            >
                              <div className="min-w-0">
                                <div className="text-xs font-semibold truncate flex items-center gap-1.5">
                                  <Landmark className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                                  <span className="truncate">{accName}</span>
                                </div>
                                <div className="text-[10px] text-slate-400 font-mono mt-0.5">
                                  {(bAcc.account_type || 'bank').replace('_', ' ').toUpperCase()} &bull; {bAcc.currency || 'GHS'}
                                  {typeof bAcc.uncategorized_transactions === 'number' && bAcc.uncategorized_transactions > 0
                                    ? ` • ${bAcc.uncategorized_transactions} uncategorized`
                                    : ''}
                                </div>
                              </div>
                              <div className={`w-4 h-4 rounded flex items-center justify-center border shrink-0 ${
                                isSelected ? 'bg-emerald-500 border-emerald-400 text-slate-950' : 'border-slate-700'
                              }`}>
                                {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}

                  {/* Selected Bank Account Chips */}
                  {watchedAccounts.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 min-h-[34px] p-2 bg-slate-950 border border-slate-800 rounded-xl">
                      {watchedAccounts.map((acc, accIdx) => (
                        <span
                          key={accIdx}
                          className="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-lg bg-emerald-900/40 text-emerald-300 border border-emerald-700/50"
                        >
                          <Landmark className="w-3 h-3 text-emerald-400" />
                          <span>{acc}</span>
                          <button
                            type="button"
                            onClick={() => setWatchedAccounts(watchedAccounts.filter((_, i) => i !== accIdx))}
                            className="text-emerald-400 hover:text-red-400 transition cursor-pointer"
                            title="Remove bank account filter"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Manual Bank Account Name Input (if needed) */}
                  <div className="flex gap-2 pt-1">
                    <input
                      type="text"
                      value={customWatchedInput}
                      onChange={(e) => setCustomWatchedInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          const val = customWatchedInput.trim();
                          if (val && !watchedAccounts.includes(val)) {
                            setWatchedAccounts([...watchedAccounts, val]);
                            setCustomWatchedInput('');
                          }
                        }
                      }}
                      placeholder="Or type a specific Bank / MoMo account name (e.g. Ecobank GHS, MTN MoMo)"
                      className="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const val = customWatchedInput.trim();
                        if (val && !watchedAccounts.includes(val)) {
                          setWatchedAccounts([...watchedAccounts, val]);
                          setCustomWatchedInput('');
                        }
                      }}
                      className="bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold px-3 py-2 rounded-xl transition cursor-pointer flex items-center gap-1 shrink-0"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>Add Bank</span>
                    </button>
                  </div>
                </div>
              )}

              {/* General Ledger & Closing Accounting Policies Configuration */}
              {section === 'GL' && (
                <div className="p-4 bg-purple-950/20 border border-purple-800/40 rounded-xl space-y-3.5 mt-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Scale className="w-4 h-4 text-purple-400" />
                      <label className="text-xs font-semibold text-white">
                        General Ledger &amp; Closing Accounting Policies
                      </label>
                    </div>
                    <span className="text-[10px] font-mono font-bold text-purple-300 bg-purple-950/80 border border-purple-700/50 px-2 py-0.5 rounded-full">
                      Standards &amp; Statutory Rules
                    </span>
                  </div>

                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    Configure the accounting standard and statutory policies the GL Accountant Agent applies when reviewing the Trial Balance and formulating manual adjusting journals.
                  </p>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Accounting Standard Framework
                      </label>
                      <select
                        value={glReportingFramework}
                        onChange={(e) => setGlReportingFramework(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-purple-500"
                      >
                        <option value="IFRS">IFRS (Full Standards)</option>
                        <option value="IFRS_FOR_SMES">IFRS for SMEs</option>
                        <option value="GHANA_GAAP">Ghana GAAP (GRA Statutory)</option>
                        <option value="US_GAAP">US GAAP</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Statutory Corporate Tax Rate (%)
                      </label>
                      <input
                        type="number"
                        min="0"
                        max="100"
                        step="0.5"
                        value={glStatutoryTaxRate}
                        onChange={(e) => setGlStatutoryTaxRate(parseFloat(e.target.value) || 0)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-purple-500"
                      />
                      <span className="text-[10px] text-slate-500 mt-0.5 block">
                        Ghana GRA standard corporate rate is 25.0% (Act 896).
                      </span>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Depreciation Method (IAS 16)
                      </label>
                      <select
                        value={glDepreciationMethod}
                        onChange={(e) => setGlDepreciationMethod(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-purple-500"
                      >
                        <option value="straight_line">Straight-Line Depreciation</option>
                        <option value="reducing_balance">Reducing Balance Method</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Prepayment Amortization (IAS 1)
                      </label>
                      <select
                        value={glPrepaymentAmortization}
                        onChange={(e) => setGlPrepaymentAmortization(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-purple-500"
                      >
                        <option value="monthly_pro_rata">Monthly Pro-Rata Straight-Line</option>
                        <option value="immediate">Immediate Expense Recognition</option>
                      </select>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-purple-900/40">
                    <label className="block text-[11px] font-medium text-slate-300 mb-1.5">
                      Asset Category Useful Life Schedules (Years)
                    </label>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 block">Plant &amp; Machinery</span>
                        <input
                          type="number"
                          min="1"
                          max="50"
                          value={glMachineryUsefulYears}
                          onChange={(e) => setGlMachineryUsefulYears(parseInt(e.target.value) || 5)}
                          className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                        />
                      </div>
                      <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 block">Motor Vehicles</span>
                        <input
                          type="number"
                          min="1"
                          max="30"
                          value={glVehiclesUsefulYears}
                          onChange={(e) => setGlVehiclesUsefulYears(parseInt(e.target.value) || 4)}
                          className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                        />
                      </div>
                      <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 block">Furniture &amp; Fittings</span>
                        <input
                          type="number"
                          min="1"
                          max="30"
                          value={glFurnitureUsefulYears}
                          onChange={(e) => setGlFurnitureUsefulYears(parseInt(e.target.value) || 6)}
                          className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                        />
                      </div>
                      <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                        <span className="text-[10px] text-slate-400 block">Computers &amp; IT</span>
                        <input
                          type="number"
                          min="1"
                          max="20"
                          value={glComputerUsefulYears}
                          onChange={(e) => setGlComputerUsefulYears(parseInt(e.target.value) || 3)}
                          className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                        />
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between pt-1 text-xs">
                    <span className="text-slate-300">Month-End Foreign Exchange Revaluation (IAS 21)</span>
                    <input
                      type="checkbox"
                      checked={glFxRevaluationRequired}
                      onChange={(e) => setGlFxRevaluationRequired(e.target.checked)}
                      className="rounded border-slate-700 bg-slate-900 text-purple-600 focus:ring-purple-500 cursor-pointer"
                    />
                  </div>
                </div>
              )}

              {/* Financial Reporting & Disclosures Policy Configuration */}
              {section === 'FR' && (
                <div className="p-4 bg-sky-950/20 border border-sky-800/40 rounded-xl space-y-3.5 mt-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <BarChart3 className="w-4 h-4 text-sky-400" />
                      <label className="text-xs font-semibold text-white">
                        Financial Reporting &amp; Disclosures Framework
                      </label>
                    </div>
                    <span className="text-[10px] font-mono font-bold text-sky-300 bg-sky-950/80 border border-sky-700/50 px-2 py-0.5 rounded-full">
                      Presentation Synthesis
                    </span>
                  </div>

                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    Configure the financial statement pack standards and reporting cadence. The Financial Reporting Agent is strictly read-only: it synthesizes board-ready presentation packs from the adjusted Trial Balance and does not draft invoices, bills, or mutate the ledger.
                  </p>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Elected Reporting Standard
                      </label>
                      <select
                        value={frReportingFramework}
                        onChange={(e) => setFrReportingFramework(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-sky-500"
                      >
                        <option value="IFRS">IFRS (International Financial Reporting Standards)</option>
                        <option value="IFRS_FOR_SMES">IFRS for SMEs</option>
                        <option value="GHANA_GAAP">Ghana GAAP (GRA Statutory)</option>
                        <option value="US_GAAP">US GAAP</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Reporting Cycle / Cadence
                      </label>
                      <select
                        value={frReportingFrequency}
                        onChange={(e) => setFrReportingFrequency(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-sky-500"
                      >
                        <option value="MONTHLY">Monthly Pack</option>
                        <option value="QUARTERLY">Quarterly Pack</option>
                        <option value="ANNUAL">Annual Statutory Pack</option>
                      </select>
                    </div>
                  </div>

                  <div className="p-3 bg-slate-950/80 rounded-xl border border-slate-800 space-y-1.5 text-xs">
                    <span className="font-semibold text-slate-200 block text-[11px]">
                      Standard Statement Pack Components Included:
                    </span>
                    <ul className="grid grid-cols-2 gap-1 text-[11px] text-slate-400">
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Income Statement (P&amp;L)</li>
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Balance Sheet (Assets = Liab + Equity)</li>
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Statement of Cash Flows (IAS 7 Indirect)</li>
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Statement of Changes in Equity</li>
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Statutory Notes to Accounts (Notes 1-5)</li>
                      <li className="flex items-center gap-1.5"><Check className="w-3 h-3 text-sky-400" /> Financial Ratios &amp; Headroom</li>
                      <li className="flex items-center gap-1.5 col-span-2"><Check className="w-3 h-3 text-sky-400" /> Executive Commentary &amp; Performance Review (MD&amp;A)</li>
                    </ul>
                  </div>
                </div>
              )}

              {/* Accounts Payable & Anti-Fraud Policies Configuration */}
              {section === 'AP' && (
                <div className="p-4 bg-emerald-950/20 border border-emerald-800/40 rounded-xl space-y-3.5 mt-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                      <label className="text-xs font-semibold text-white">
                        Accounts Payable &amp; Anti-Fraud Policies
                      </label>
                    </div>
                    <span className="text-[10px] font-mono font-bold text-emerald-300 bg-emerald-950/80 border border-emerald-700/50 px-2 py-0.5 rounded-full">
                      Anti-Fraud &amp; Tax Safeguards
                    </span>
                  </div>

                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    Configure anti-fraud safeguards, approved vendor master bank matching strictness, Ghana GRA Withholding Tax (Act 896), and duplicate bill detection window for this client.
                  </p>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Vendor Master Bank Verification Strictness
                      </label>
                      <select
                        value={apBankFraudStrictness}
                        onChange={(e) => setApBankFraudStrictness(e.target.value as any)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                      >
                        <option value="STRICT_BLOCK">Strict Block (Halt bill creation and alert controller)</option>
                        <option value="FLAG_ANOMALY">Flag Anomaly (Create bill draft but hold for review)</option>
                        <option value="DISABLED">Disabled (Bypass bank account verification)</option>
                      </select>
                      <span className="text-[10px] text-slate-500 mt-0.5 block">
                        Cross-checks invoice bank and MoMo against approved vendor master.
                      </span>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Unregistered Vendor Policy
                      </label>
                      <select
                        value={apUnregisteredVendorPolicy}
                        onChange={(e) => setApUnregisteredVendorPolicy(e.target.value as any)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                      >
                        <option value="HOLD_FOR_APPROVAL">Hold For Approval (Require manual controller sign-off)</option>
                        <option value="PROVISIONAL_DRAFT">Provisional Draft (Draft bill with provisional tag)</option>
                        <option value="AUTO_PROVISION">Auto Provision (Create vendor contact automatically)</option>
                      </select>
                      <span className="text-[10px] text-slate-500 mt-0.5 block">
                        Action when an invoice is received from an unrecognized supplier.
                      </span>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Duplicate Bill Prevention Window
                      </label>
                      <select
                        value={apDuplicateWindowDays}
                        onChange={(e) => setApDuplicateWindowDays(parseInt(e.target.value) || 365)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                      >
                        <option value={365}>365 Days (Full Fiscal Year Lookback)</option>
                        <option value={180}>180 Days (Half Year Lookback)</option>
                        <option value={90}>90 Days (Quarterly Lookback)</option>
                        <option value={0}>Disabled (No Duplicate Check)</option>
                      </select>
                      <span className="text-[10px] text-slate-500 mt-0.5 block">
                        Prevents multi-vector duplicate bill submission and SHA-256 collision.
                      </span>
                    </div>

                    <div>
                      <label className="block text-[11px] font-medium text-slate-300 mb-1">
                        Max Autopilot Auto-Approval (GHS)
                      </label>
                      <input
                        type="number"
                        min="0"
                        step="100"
                        value={apAutoApproveMaxAmount}
                        onChange={(e) => setApAutoApproveMaxAmount(parseFloat(e.target.value) || 0)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                      />
                      <span className="text-[10px] text-slate-500 mt-0.5 block">
                        Bills above this amount always require 1-tap controller confirmation.
                      </span>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-emerald-900/40 space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          id="ap-wht-toggle"
                          checked={apWhtApplicable}
                          onChange={(e) => setApWhtApplicable(e.target.checked)}
                          className="rounded border-slate-700 bg-slate-900 text-emerald-600 focus:ring-emerald-500 cursor-pointer"
                        />
                        <label htmlFor="ap-wht-toggle" className="text-xs font-medium text-slate-200 cursor-pointer">
                          Ghana Withholding Tax (WHT) Automation (Act 896)
                        </label>
                      </div>
                      <span className="text-[10px] text-emerald-400 font-mono">
                        {apWhtApplicable ? 'Active (Auto-calculated on bills)' : 'Disabled'}
                      </span>
                    </div>

                    {apWhtApplicable && (
                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 pt-1">
                        <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                          <span className="text-[10px] text-slate-400 block">Supply of Goods (%)</span>
                          <input
                            type="number"
                            min="0"
                            max="30"
                            step="0.5"
                            value={apWhtGoodsRate}
                            onChange={(e) => setApWhtGoodsRate(parseFloat(e.target.value) || 0)}
                            className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                          />
                          <span className="text-[9px] text-slate-500 block mt-0.5">GRA Standard: 3.0%</span>
                        </div>
                        <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800">
                          <span className="text-[10px] text-slate-400 block">Supply of Services (%)</span>
                          <input
                            type="number"
                            min="0"
                            max="30"
                            step="0.5"
                            value={apWhtServicesRate}
                            onChange={(e) => setApWhtServicesRate(parseFloat(e.target.value) || 0)}
                            className="w-full bg-transparent text-xs text-white font-mono mt-0.5 focus:outline-none"
                          />
                          <span className="text-[9px] text-slate-500 block mt-0.5">GRA Standard: 5.0%</span>
                        </div>
                        <div className="p-2 bg-slate-950/80 rounded-lg border border-slate-800 col-span-2 sm:col-span-1">
                          <span className="text-[10px] text-slate-400 block">PO Matching Strictness</span>
                          <select
                            value={apPoMatchingStrictness}
                            onChange={(e) => setApPoMatchingStrictness(e.target.value as any)}
                            className="w-full bg-transparent text-xs text-white font-medium mt-0.5 focus:outline-none"
                          >
                            <option value="EXACT_MATCH" className="bg-slate-900">Exact Match</option>
                            <option value="TOLERANCE_2_PERCENT" className="bg-slate-900">&plusmn; 2% Tolerance</option>
                            <option value="NONE" className="bg-slate-900">No PO Check</option>
                          </select>
                          <span className="text-[9px] text-slate-500 block mt-0.5">3-Way PO Variance</span>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Vendor Master 1-Click Sync & CSV Management */}
                  <div className="pt-3 border-t border-emerald-900/40 space-y-2.5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div>
                        <span className="text-xs font-semibold text-white flex items-center gap-1.5">
                          <Building2 className="w-3.5 h-3.5 text-sky-400" />
                          <span>Approved Vendor Master Bank Registry</span>
                        </span>
                        <span className="text-[10px] text-slate-400 block mt-0.5">
                          Sync vendors directly from your cloud ERP. Inbound bills will be validated against this registry.
                        </span>
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={handleSyncVendorsFromErp}
                          disabled={isSyncingVendors}
                          className="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-[11px] font-semibold transition cursor-pointer flex items-center gap-1 shadow-xs disabled:opacity-50"
                        >
                          <RefreshCw className={`w-3 h-3 ${isSyncingVendors ? 'animate-spin' : ''}`} />
                          <span>{isSyncingVendors ? 'Syncing...' : 'Sync from ERP'}</span>
                        </button>

                        <a
                          href={`/api/v1/clients/${clientId}/vendors/template-csv`}
                          download="vendor_master_template.csv"
                          className="px-2 py-1 bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 rounded-lg text-[11px] font-medium transition cursor-pointer flex items-center gap-1"
                        >
                          <Download className="w-3 h-3 text-slate-400" />
                          <span>Template</span>
                        </a>

                        <button
                          type="button"
                          onClick={() => vendorCsvInputRef.current?.click()}
                          disabled={isImportingVendors}
                          className="px-2 py-1 bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 rounded-lg text-[11px] font-medium transition cursor-pointer flex items-center gap-1 disabled:opacity-50"
                        >
                          <Upload className="w-3 h-3 text-slate-400" />
                          <span>{isImportingVendors ? '...' : 'Import CSV'}</span>
                        </button>
                        <input
                          type="file"
                          ref={vendorCsvInputRef}
                          accept=".csv"
                          onChange={handleImportVendorsCsv}
                          className="hidden"
                        />
                      </div>
                    </div>

                    {syncedVendorCount !== null && (
                      <div className="flex items-center gap-2 text-[11px] font-mono">
                        <span className="px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300">
                          {syncedVendorCount} Vendors in Master
                        </span>
                        {pendingBankCount !== null && pendingBankCount > 0 ? (
                          <span className="px-2 py-0.5 rounded bg-amber-950/80 border border-amber-500/40 text-amber-300">
                            {pendingBankCount} Need Bank Details
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded bg-emerald-950/80 border border-emerald-500/40 text-emerald-300">
                            All Bank Details Verified
                          </span>
                        )}
                      </div>
                    )}

                    {vendorSyncMessage && (
                      <div className="p-2 bg-slate-950 rounded border border-emerald-500/30 text-[11px] text-emerald-300 flex items-center gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                        <span>{vendorSyncMessage}</span>
                      </div>
                    )}

                    {/* Assistive Copilot Disclaimer */}
                    <div className="pt-2 border-t border-slate-800">
                      <label className="flex items-start gap-2 text-[11px] text-slate-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={copilotDisclaimerAccepted}
                          onChange={(e) => setCopilotDisclaimerAccepted(e.target.checked)}
                          className="rounded border-slate-700 bg-slate-900 text-emerald-600 focus:ring-emerald-500 mt-0.5 cursor-pointer"
                        />
                        <span className="leading-relaxed">
                          I acknowledge that F-AP Agent is an assistive accounting copilot and final payment disbursement release rests with our authorized bank signatories.
                        </span>
                      </label>
                    </div>
                  </div>
                </div>
              )}

              {/* Stream-Level Invoicing Date & Payment Terms Override */}
              {section === 'AR' && (
                <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-4 space-y-3.5 mt-2">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-2">
                      <Calendar className="w-4 h-4 text-emerald-400 shrink-0" />
                      <div>
                        <span className="text-xs font-bold text-white block">
                          Invoice Date &amp; Payment Terms Stream Override
                        </span>
                        <span className="text-[11px] text-slate-400 block mt-0.5">
                          Override the client organization default invoice date and due date rules specifically for this stream.
                        </span>
                      </div>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer shrink-0">
                      <input
                        type="checkbox"
                        checked={overrideDateRules}
                        onChange={(e) => setOverrideDateRules(e.target.checked)}
                        className="sr-only peer"
                      />
                      <div className="w-9 h-5 bg-slate-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-emerald-600"></div>
                    </label>
                  </div>

                  {overrideDateRules && (
                    <div className="space-y-3.5 pt-3 border-t border-slate-850 animate-in fade-in">
                      {/* Invoice Date Rule */}
                      <div className="space-y-1.5">
                        <label className="block text-[11px] font-semibold text-slate-300">
                          Stream Invoice Date Rule
                        </label>
                        <select
                          value={invoiceDateRule}
                          onChange={(e) => setInvoiceDateRule(e.target.value as InvoiceDateRule)}
                          className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500 cursor-pointer"
                        >
                          <option value="LAST_DAY_OF_MONTH">Last day of billing month (Default, e.g. Aug 31)</option>
                          <option value="FIRST_DAY_OF_NEXT_MONTH">First day of following month (e.g. Sep 1)</option>
                          <option value="TODAY">Today (Date of invoice generation)</option>
                          <option value="FIXED_DAY">Fixed day of month (e.g. 15th)</option>
                        </select>

                        {(invoiceDateRule === 'FIXED_DAY' || (invoiceDateRule as any) === 'fixed_day') && (
                          <div className="pl-3 border-l-2 border-emerald-500/40 space-y-1 pt-1">
                            <label className="block text-[10px] font-semibold text-slate-400">
                              Fixed Day of Month (1 - 31)
                            </label>
                            <input
                              type="number"
                              min={1}
                              max={31}
                              value={fixedInvoiceDay}
                              onChange={(e) => setFixedInvoiceDay(Math.min(Math.max(Number(e.target.value) || 1, 1), 31))}
                              className="w-32 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                            />
                          </div>
                        )}
                      </div>

                      {/* Payment Terms Rule */}
                      <div className="space-y-1.5">
                        <label className="block text-[11px] font-semibold text-slate-300">
                          Stream Payment Terms / Due Date Rule
                        </label>
                        <select
                          value={paymentTermsRule}
                          onChange={(e) => setPaymentTermsRule(e.target.value as PaymentTermsRule)}
                          className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500 cursor-pointer"
                        >
                          <option value="NET_0">Net 0 / Due on Receipt</option>
                          <option value="NET_7">Net 7 (7 days from invoice date)</option>
                          <option value="NET_14">Net 14 (Default, 14 days from invoice date)</option>
                          <option value="NET_30">Net 30 (30 days from invoice date)</option>
                          <option value="NET_60">Net 60 (60 days from invoice date)</option>
                          <option value="CUSTOM">Custom Day Offset</option>
                        </select>

                        {(paymentTermsRule === 'CUSTOM' || (paymentTermsRule as any) === 'custom' || (paymentTermsRule as any) === 'custom_offset') && (
                          <div className="pl-3 border-l-2 border-emerald-500/40 space-y-1 pt-1">
                            <label className="block text-[10px] font-semibold text-slate-400">
                              Custom Due Days from Invoice Date
                            </label>
                            <input
                              type="number"
                              min={0}
                              max={365}
                              value={customDueDays}
                              onChange={(e) => setCustomDueDays(Math.max(Number(e.target.value) || 0, 0))}
                              className="w-32 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                            />
                          </div>
                        )}
                      </div>

                      {/* Custom Terms Note */}
                      <div className="space-y-1">
                        <label className="block text-[11px] font-semibold text-slate-300">
                          Stream Payment Terms Note
                        </label>
                        <textarea
                          rows={2}
                          placeholder="e.g. Payment due within 14 days of invoice date. Bank transfer to Account No: 1234567890."
                          value={customTermsNote}
                          onChange={(e) => setCustomTermsNote(e.target.value)}
                          className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                        />
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* STEP 2: Dedicated Ingestion Channel & Storage Setup */}
          {step === 2 && (
            <div className="space-y-4 animate-in fade-in">
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-2">
                  Select Ingestion Channel for "{name || 'this stream'}"
                </label>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {[
                    ...(section === 'BANK'
                      ? [{ id: 'bank_feed', label: 'Accounting Bank Feed', icon: Landmark, desc: 'Zoho / QBO / Xero sync' }]
                      : []),
                    ...(section === 'AP'
                      ? [
                          { id: 'email', label: 'Inbound Email Forwarding', icon: Mail, desc: 'Dedicated agent mailbox' },
                          { id: 'telegram', label: 'Telegram Bot', icon: Send, desc: 'Instant chat & mobile bills' },
                          { id: 'google_drive', label: 'Google Drive', icon: Folder, desc: 'Optional batch folder' },
                          { id: 'onedrive', label: 'OneDrive / SharePoint', icon: Cloud, desc: 'Microsoft 365 drive' },
                          { id: 'webhook', label: 'Inbound Webhook', icon: Zap, desc: 'ERP / POS push' },
                          { id: 'manual', label: 'Manual Upload', icon: FileText, desc: 'Staging dropzone' },
                        ]
                      : [
                          { id: 'google_drive', label: 'Google Drive', icon: Folder, desc: 'Shared folder' },
                          { id: 'onedrive', label: 'OneDrive / SharePoint', icon: Cloud, desc: 'Microsoft 365 drive' },
                          { id: 'email', label: 'Inbound Email Alias', icon: Mail, desc: 'Forwarding mailbox' },
                          { id: 'telegram', label: 'Telegram Bot', icon: Send, desc: 'Instant chat & customer slips' },
                          { id: 'webhook', label: 'Inbound Webhook', icon: Zap, desc: 'ERP / POS push' },
                          { id: 'manual', label: 'Manual Upload', icon: FileText, desc: 'Staging dropzone' },
                        ]),
                  ].map((type) => {
                    const IconComp = type.icon;
                    const isSel = sourceType === type.id;
                    return (
                      <button
                        key={type.id}
                        type="button"
                        onClick={() => {
                          const newType = type.id as any;
                          setSourceType(newType);
                          if (newType === 'bank_feed') {
                            setEntityType('bank_feed');
                          } else if (entityType === 'bank_feed') {
                            setEntityType('bank_statement');
                          }
                          if (newType === 'google_drive' && sourceIdentifier.includes('@')) {
                            setSourceIdentifier('');
                          } else if (newType === 'email' && !sourceIdentifier.includes('@')) {
                            setSourceIdentifier('');
                          }
                        }}
                        className={`p-3 rounded-xl border text-left transition cursor-pointer flex flex-col justify-between space-y-1 ${
                          isSel
                            ? 'bg-sky-950/60 border-sky-500 text-white shadow-lg shadow-sky-500/10'
                            : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-1.5">
                          <IconComp className={`w-4 h-4 ${isSel ? 'text-sky-400' : 'text-slate-400'}`} />
                          <span className="text-xs font-bold text-white">{type.label}</span>
                        </div>
                        <span className="text-[10px] text-slate-500">{type.desc}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Direct Bank Feed Notice */}
              {(entityType === 'bank_feed' || sourceType === 'bank_feed') && (
                <div className="bg-emerald-950/30 border border-emerald-800/50 rounded-xl p-4 space-y-2.5">
                  <div className="flex items-center gap-2">
                    <Landmark className="w-4 h-4 text-emerald-400" />
                    <span className="text-xs font-bold text-white">
                      Direct {targetAccountingSoftware?.replace('_', ' ').toUpperCase() || 'ACCOUNTING'} Bank Feed Sync
                    </span>
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">
                    This pipeline connects directly to your accounting platform API. Uncategorized bank transactions and monitored suspense account entries are pulled automatically into the Bank &amp; Reconciliations queue without requiring external cloud drive configuration.
                  </p>
                  <div className="text-[11px] text-emerald-400 flex items-center gap-1 font-semibold">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>API endpoint: /api/v1/bank/clients/{clientId}/sync-accounting</span>
                  </div>
                </div>
              )}

              {/* Channel Identifier Inputs */}
              {sourceType === 'google_drive' && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div className="bg-slate-950 border border-slate-800 rounded-xl p-3.5 space-y-2 text-xs text-slate-300">
                    <span className="font-bold text-white block">Google Service Account Instructions:</span>
                    <p className="text-slate-400">
                      Share your client's target Google Drive folder with the Service Account email below as <strong>Viewer</strong> or <strong>Editor</strong>:
                    </p>
                    <div className="p-2 bg-slate-900 border border-slate-700 rounded font-mono text-[11px] text-sky-300 flex items-center justify-between">
                      <span className="truncate">{serviceAccountEmail}</span>
                      <button
                        type="button"
                        onClick={() => copyToClipboard(serviceAccountEmail, 'sa_email')}
                        className="bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] px-2 py-0.5 rounded cursor-pointer ml-2"
                      >
                        {copiedKey === 'sa_email' ? 'Copied' : 'Copy'}
                      </button>
                    </div>
                  </div>

                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="block text-xs font-semibold text-slate-300">
                        Google Drive Root Source Folder ID *
                      </label>
                      <span className="text-[10px] text-sky-400 font-medium">Static Parent Folder ID</span>
                    </div>
                    <input
                      type="text"
                      placeholder="e.g. 1A2b3C4d5E6f7G8h9I0jK (from root drive folder URL)"
                      value={sourceIdentifier}
                      onChange={(e) => setSourceIdentifier(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                    />
                    <span className="text-[10px] text-slate-400 mt-1 block">
                      Provide the top-level root folder ID. The pipeline dynamically navigates into each month's subfolder at runtime without needing reconfiguration each month.
                    </span>
                  </div>

                  {/* Dynamic Month & Folder Hierarchy Selector */}
                  <div className="space-y-1.5 pt-2 border-t border-slate-800/80">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                        <FolderTree className="w-3.5 h-3.5 text-sky-400" />
                        <span>Dynamic Month &amp; Folder Hierarchy Pattern</span>
                      </label>
                      <span className="text-[10px] text-slate-400">Controls runtime periodic discovery</span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {[
                        {
                          id: 'auto_detect',
                          title: '🌐 Auto-Detect Structure (Recommended)',
                          desc: 'Scans month aliases (e.g. August 2026, 2026-08), customer subfolders, or flat files automatically.',
                          badge: 'Multi-Convention',
                        },
                        {
                          id: 'month_then_party',
                          title: '📁 Root ➔ Month Year ➔ Customer/Vendor ➔ Files',
                          desc: 'Party subfolders inside each month. Subfolder names are automatically tagged as customer/vendor names.',
                          badge: 'Most Popular for AP & AR',
                        },
                        {
                          id: 'month_direct',
                          title: '📄 Root ➔ Month Year ➔ Invoices/Bills',
                          desc: 'Direct PDF or image documents placed immediately inside each month’s folder.',
                          badge: 'Direct Files',
                        },
                        {
                          id: 'party_then_month',
                          title: '🏢 Root ➔ Customer/Vendor ➔ Month Year ➔ Files',
                          desc: 'Organized by customer/vendor at root, with nested month subfolders inside each.',
                          badge: 'Client Portfolios',
                        },
                      ].map((item) => {
                        const isSelected = folderStructure === item.id;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => setFolderStructure(item.id as FolderStructurePattern)}
                            className={`p-2.5 rounded-xl border text-left transition cursor-pointer flex flex-col justify-between ${
                              isSelected
                                ? 'bg-sky-950/60 border-sky-500 shadow-md shadow-sky-500/10'
                                : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                            }`}
                          >
                            <div>
                              <div className="flex items-center justify-between">
                                <span className={`text-xs font-bold ${isSelected ? 'text-white' : 'text-slate-300'}`}>{item.title}</span>
                              </div>
                              <p className="text-[10px] text-slate-400 mt-1 leading-relaxed">{item.desc}</p>
                            </div>
                            <span className="text-[9px] font-semibold text-sky-400 mt-2">{item.badge}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Visual Drive Structure Preview */}
                  <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl space-y-1.5 font-mono text-[11px]">
                    <span className="text-[10px] text-slate-400 font-sans font-bold uppercase tracking-wider block">
                      📁 Live Folder Hierarchy Preview:
                    </span>
                    <div className="text-slate-300 pl-1 leading-relaxed">
                      {folderStructure === 'month_then_party' && (
                        <>
                          <div className="text-sky-400">📂 [Root Source Folder: {sourceIdentifier || '1A2b3C...'}]</div>
                          <div className="pl-4 text-emerald-400">└── 📁 August 2026 / 2026-08 (Dynamically resolved by current period)</div>
                          <div className="pl-8 text-amber-300">├── 📁 Luxwood Hotel / Supplier A (Auto-tagged as Contact Hint)</div>
                          <div className="pl-12 text-slate-400">└── 📄 bill_001.pdf</div>
                          <div className="pl-8 text-amber-300">└── 📁 Active 8 Spintex / Supplier B</div>
                          <div className="pl-12 text-slate-400">└── 📄 slip_002.jpg</div>
                        </>
                      )}
                      {folderStructure === 'month_direct' && (
                        <>
                          <div className="text-sky-400">📂 [Root Source Folder: {sourceIdentifier || '1A2b3C...'}]</div>
                          <div className="pl-4 text-emerald-400">└── 📁 August 2026 / 2026-08 (Dynamically resolved by current period)</div>
                          <div className="pl-8 text-slate-400">├── 📄 invoice_001.pdf</div>
                          <div className="pl-8 text-slate-400">└── 📄 bill_002.pdf</div>
                        </>
                      )}
                      {folderStructure === 'party_then_month' && (
                        <>
                          <div className="text-sky-400">📂 [Root Source Folder: {sourceIdentifier || '1A2b3C...'}]</div>
                          <div className="pl-4 text-amber-300">├── 📁 Luxwood Hotel (Customer / Vendor)</div>
                          <div className="pl-8 text-emerald-400">└── 📁 August 2026 / 2026-08</div>
                          <div className="pl-12 text-slate-400">└── 📄 slip_001.jpg</div>
                        </>
                      )}
                      {folderStructure === 'auto_detect' && (
                        <>
                          <div className="text-sky-400">📂 [Root Source Folder: {sourceIdentifier || '1A2b3C...'}]</div>
                          <div className="pl-4 text-emerald-400">└── 📁 August 2026 / 2026-08 (Auto-matched by alias)</div>
                          <div className="pl-8 text-amber-300">├── 📁 [Customer / Vendor Subfolders] (Auto-detects contact names)</div>
                          <div className="pl-8 text-slate-400">└── 📄 [Direct Loose PDFs or Images]</div>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Runtime Execution Options */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                    <label className="flex items-start gap-2 p-2.5 bg-slate-950 border border-slate-800 rounded-xl cursor-pointer text-xs text-slate-300 hover:border-slate-700">
                      <input
                        type="checkbox"
                        checked={enableLookbackWindow}
                        onChange={(e) => setEnableLookbackWindow(e.target.checked)}
                        className="rounded border-slate-700 text-sky-500 mt-0.5"
                      />
                      <div>
                        <span className="font-semibold text-white block">Lookback Grace Window</span>
                        <span className="text-[10px] text-slate-400">Scan prior month during days 1-7 to catch late-arriving bills.</span>
                      </div>
                    </label>

                    <label className="flex items-start gap-2 p-2.5 bg-slate-950 border border-slate-800 rounded-xl cursor-pointer text-xs text-slate-300 hover:border-slate-700">
                      <input
                        type="checkbox"
                        checked={autoCreateMonthFolder}
                        onChange={(e) => setAutoCreateMonthFolder(e.target.checked)}
                        className="rounded border-slate-700 text-sky-500 mt-0.5"
                      />
                      <div>
                        <span className="font-semibold text-white block">Auto-Create Month Folder</span>
                        <span className="text-[10px] text-slate-400">Automatically create month folder in Drive (e.g. "September 2026") if missing.</span>
                      </div>
                    </label>

                    <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl space-y-2.5 sm:col-span-2">
                      <div>
                        <span className="font-semibold text-white text-xs block">File Archival & Move Policy</span>
                        <span className="text-[10px] text-slate-400">
                          Select where successfully extracted documents are moved in Google Drive after processing.
                        </span>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-0.5">
                        <label className={`flex flex-col p-2.5 rounded-lg border cursor-pointer transition-all ${
                          archiveLocation === 'immediate_parent'
                            ? 'bg-sky-500/10 border-sky-500 text-white'
                            : 'bg-slate-900/60 border-slate-800 text-slate-300 hover:border-slate-700'
                        }`}>
                          <div className="flex items-center gap-2 mb-1">
                            <input
                              type="radio"
                              name="archiveLocation"
                              value="immediate_parent"
                              checked={archiveLocation === 'immediate_parent'}
                              onChange={() => {
                                setArchiveLocation('immediate_parent');
                                setMoveProcessedFiles(true);
                              }}
                              className="text-sky-500 focus:ring-0"
                            />
                            <span className="font-semibold text-xs text-sky-400">Customer Subfolder</span>
                          </div>
                          <span className="text-[10px] text-slate-400 leading-tight">
                            Archives inside each customer folder (e.g. <code>September 2026 / The Lennox / Processed</code>). Recommended for customer isolation.
                          </span>
                        </label>

                        <label className={`flex flex-col p-2.5 rounded-lg border cursor-pointer transition-all ${
                          archiveLocation === 'month_folder'
                            ? 'bg-sky-500/10 border-sky-500 text-white'
                            : 'bg-slate-900/60 border-slate-800 text-slate-300 hover:border-slate-700'
                        }`}>
                          <div className="flex items-center gap-2 mb-1">
                            <input
                              type="radio"
                              name="archiveLocation"
                              value="month_folder"
                              checked={archiveLocation === 'month_folder'}
                              onChange={() => {
                                setArchiveLocation('month_folder');
                                setMoveProcessedFiles(true);
                              }}
                              className="text-sky-500 focus:ring-0"
                            />
                            <span className="font-semibold text-xs text-white">Month Aggregate</span>
                          </div>
                          <span className="text-[10px] text-slate-400 leading-tight">
                            Pools all customer slips into the month-level folder (e.g. <code>September 2026 / Processed</code>).
                          </span>
                        </label>

                        <label className={`flex flex-col p-2.5 rounded-lg border cursor-pointer transition-all ${
                          archiveLocation === 'disabled'
                            ? 'bg-sky-500/10 border-sky-500 text-white'
                            : 'bg-slate-900/60 border-slate-800 text-slate-300 hover:border-slate-700'
                        }`}>
                          <div className="flex items-center gap-2 mb-1">
                            <input
                              type="radio"
                              name="archiveLocation"
                              value="disabled"
                              checked={archiveLocation === 'disabled'}
                              onChange={() => {
                                setArchiveLocation('disabled');
                                setMoveProcessedFiles(false);
                              }}
                              className="text-sky-500 focus:ring-0"
                            />
                            <span className="font-semibold text-xs text-slate-300">Do Not Move</span>
                          </div>
                          <span className="text-[10px] text-slate-400 leading-tight">
                            Leaves files in place. Relies on cryptographic SHA-256 database deduplication to prevent double-billing.
                          </span>
                        </label>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {sourceType === 'onedrive' && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      SharePoint / OneDrive Folder URL or Drive ID <span className="text-red-400">*</span>
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. https://company.sharepoint.com/sites/.../Ingestion"
                      value={sourceIdentifier}
                      onChange={(e) => setSourceIdentifier(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-300 mb-1">Azure Tenant ID (Optional)</label>
                      <input
                        type="text"
                        placeholder="e.g. 3a5b8c9d-..."
                        value={oneDriveTenantId}
                        onChange={(e) => setOneDriveTenantId(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-300 mb-1">Azure Client ID (Optional)</label>
                      <input
                        type="text"
                        placeholder="e.g. 9f8e7d6c-..."
                        value={oneDriveClientId}
                        onChange={(e) => setOneDriveClientId(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono"
                      />
                    </div>
                  </div>
                </div>
              )}

              {section === 'AP' && (sourceType === 'google_drive' || sourceType === 'onedrive') && (
                <div className="bg-sky-950/30 border border-sky-500/30 rounded-xl p-3 text-xs text-slate-300 flex items-start gap-2.5">
                  <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />
                  <div>
                    <span className="font-semibold text-white block">Omnichannel Batch Folder Notice:</span>
                    <p className="text-[11px] text-slate-400 mt-0.5">
                      Cloud storage monitoring is an optional batch channel for scanning shared supplier folders. The agent's dedicated virtual email (<code className="text-sky-300 font-mono">{agentEmail || `${(clientId || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'client'}.f-ap@agents.service4gh.com`}</code>) and Telegram bot remain active simultaneously.
                    </p>
                  </div>
                </div>
              )}

              {sourceType === 'email' && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div className="bg-gradient-to-r from-sky-950/40 to-indigo-950/40 border border-sky-500/40 rounded-xl p-3.5 space-y-2 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-white flex items-center gap-1.5">
                        <Mail className="w-4 h-4 text-sky-400" />
                        <span>Dedicated Agent Virtual Inbound Mailbox</span>
                      </span>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-bold">
                        Active &amp; Monitored 24/7
                      </span>
                    </div>
                    <p className="text-slate-300 text-[11px] leading-relaxed">
                      Vendors, suppliers, and internal staff can forward invoices directly to this dedicated mailbox. Inbound attachments (PDF and image) are instantly parsed by Gemini OCR and checked against your anti-fraud vendor master.
                    </p>
                    <div className="p-2.5 bg-slate-950 border border-slate-700/80 rounded-lg font-mono text-xs text-sky-300 break-all flex items-center justify-between shadow-inner">
                      <span className="font-bold">
                        {agentEmail || `${(clientId || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'client'}.f-ap@agents.service4gh.com`}
                      </span>
                      <button
                        type="button"
                        onClick={() => copyToClipboard(agentEmail || `${(clientId || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'client'}.f-ap@agents.service4gh.com`, 'agent_email')}
                        className="flex items-center gap-1 bg-sky-900/60 hover:bg-sky-800 text-sky-200 text-[11px] font-semibold px-2.5 py-1 rounded cursor-pointer ml-2 border border-sky-600/40 shrink-0"
                      >
                        <Copy className="w-3 h-3" />
                        <span>{copiedKey === 'agent_email' ? 'Copied!' : 'Copy Address'}</span>
                      </button>
                    </div>
                  </div>

                  {/* Embedded Accountant Quick Start Guide Card */}
                  <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-3.5 space-y-2 text-xs">
                    <div className="flex items-center gap-1.5 text-emerald-400 font-semibold text-[11px]">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>Accountant Quick Start &amp; Inbound Forwarding Guide</span>
                    </div>
                    <div className="space-y-1.5 text-[11px] text-slate-300 leading-relaxed">
                      <p>
                        <strong>1. Direct Inbound:</strong> Give vendors your dedicated inbound address (above). PDF bills are parsed into draft bills within seconds.
                      </p>
                      <p>
                        <strong>2. Manual Forwarding:</strong> Forward any bill email from your personal or accounts inbox. F-AP automatically unpacks original attachments and vendor headers.
                      </p>
                      <p>
                        <strong>3. Automated Outlook / Gmail Rule (Optional):</strong> Set up an auto-forwarding rule for emails containing &quot;Invoice&quot; or from key supplier domains to route them directly.
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-300 mb-1">
                        Monitored Inbox Folder (Optional)
                      </label>
                      <input
                        type="text"
                        placeholder="INBOX or INBOX/VendorBills"
                        value={sourceIdentifier}
                        onChange={(e) => setSourceIdentifier(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-slate-300 mb-1">
                        Allowed Sender Whitelist (Optional)
                      </label>
                      <input
                        type="text"
                        placeholder="e.g. * (all suppliers) or @supplier.com"
                        value={allowedSenders}
                        onChange={(e) => setAllowedSenders(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                      />
                    </div>
                  </div>
                </div>
              )}

              {sourceType === 'webhook' && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div className="bg-slate-950 border border-slate-800 rounded-xl p-3 space-y-2 text-xs">
                    <span className="font-bold text-white block">Dedicated Stream Webhook Endpoint:</span>
                    <div className="p-2 bg-slate-900 border border-slate-700 rounded font-mono text-[11px] text-sky-300 break-all flex items-center justify-between">
                      <span>https://s4-api.service4gh.com/api/v1/webhooks/pipelines/{pipeId || 'pipe_id'}</span>
                      <button
                        type="button"
                        onClick={() => copyToClipboard(`https://s4-api.service4gh.com/api/v1/webhooks/pipelines/${pipeId || 'pipe_id'}`, 'wh_url')}
                        className="bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] px-2 py-0.5 rounded cursor-pointer ml-2"
                      >
                        {copiedKey === 'wh_url' ? 'Copied' : 'Copy'}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {sourceType === 'telegram' && (
                <div className="space-y-3 pt-2 border-t border-slate-800">
                  <div className="bg-sky-950/30 border border-sky-500/40 rounded-xl p-3.5 space-y-3 text-xs text-slate-300">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-white flex items-center gap-1.5">
                        <Send className="w-4 h-4 text-sky-400" />
                        <span>Telegram Bot Conversational Ingestion</span>
                      </span>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-300 border border-sky-500/30 font-bold">
                        {telegramBotUsername ? `Linked: ${telegramBotUsername}` : 'Live Telegram Bot'}
                      </span>
                    </div>
                    <p className="text-slate-300 text-[11px] leading-relaxed">
                      Suppliers, accountants, site managers, and controllers can forward vendor invoice PDFs, photo receipts, or Mobile Money payment alerts directly to this Telegram bot or group. Inbound documents are instantly processed by Gemini OCR and checked against your approved vendor master.
                    </p>

                    {/* Step-by-Step Telegram Setup Guide Card */}
                    <div className="bg-slate-950/90 border border-slate-800 rounded-xl p-3 space-y-2 text-xs">
                      <div className="flex items-center gap-1.5 text-sky-400 font-semibold text-[11px]">
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>Telegram Bot Setup Guide (3 Simple Steps)</span>
                      </div>
                      <div className="space-y-2 text-[11px] text-slate-300 leading-relaxed">
                        <div className="p-2 bg-slate-900/80 rounded-lg border border-slate-800">
                          <strong className="text-white block mb-0.5">Step 1: Create your Bot with @BotFather</strong>
                          <span>
                            Open Telegram and search for{' '}
                            <a
                              href="https://t.me/BotFather"
                              target="_blank"
                              rel="noreferrer"
                              className="text-sky-400 underline font-semibold"
                            >
                              @BotFather
                            </a>
                            . Send <code>/newbot</code>, choose a friendly display name and a username ending in <code>bot</code>, then copy the generated HTTP API Token.
                          </span>
                        </div>

                        <div className="p-2 bg-slate-900/80 rounded-lg border border-slate-800">
                          <strong className="text-white block mb-0.5">Step 2: Start Bot or Add to Finance Group</strong>
                          <span>
                            Open your newly created bot and click <strong>Start</strong> (or add it to your organization's finance group). To find your numeric Chat ID, message{' '}
                            <a
                              href="https://t.me/userinfobot"
                              target="_blank"
                              rel="noreferrer"
                              className="text-sky-400 underline font-semibold"
                            >
                              @userinfobot
                            </a>
                            {' '}on Telegram or forward any message from your group to it.
                          </span>
                        </div>

                        <div className="p-2 bg-slate-900/80 rounded-lg border border-slate-800">
                          <strong className="text-white block mb-0.5">Step 3: Test and Forward Bills</strong>
                          <span>
                            Enter your Bot Token and Chat ID below and click <strong>Test Telegram Channel Connection</strong>. Once verified, any team member or vendor can drop invoices into the chat.
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* Telegram Credentials Form Inputs */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                      <div>
                        <label className="block text-xs font-semibold text-slate-300 mb-1">
                          Telegram Bot API Token <span className="text-red-400">*</span>
                        </label>
                        <input
                          type="password"
                          placeholder="e.g. 123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ"
                          value={telegramBotToken}
                          onChange={(e) => setTelegramBotToken(e.target.value)}
                          className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                        />
                        <span className="text-[10px] text-slate-400 mt-0.5 block">
                          From Telegram @BotFather after creating your bot.
                        </span>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-300 mb-1">
                          Telegram Chat ID / Group ID (Optional)
                        </label>
                        <input
                          type="text"
                          placeholder="e.g. 123456789 or -1001234567890"
                          value={telegramChatId}
                          onChange={(e) => setTelegramChatId(e.target.value)}
                          className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                        />
                        <span className="text-[10px] text-slate-400 mt-0.5 block">
                          Direct chat ID or group ID for automated test verification and bill alerts.
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* Direct Test Channel Connection Button */}
              <div className="pt-2">
                <button
                  type="button"
                  onClick={handleTestChannel}
                  disabled={isProbing}
                  className="flex items-center gap-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-bold px-3 py-2 rounded-xl transition cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isProbing ? 'animate-spin' : ''}`} />
                  <span>{isProbing ? 'Testing Connection...' : `🔍 Test ${sourceType.replace(/_/g, ' ')} Channel Connection`}</span>
                </button>

                {probeResult && (
                  <div className={`mt-2 p-3 rounded-xl border text-xs space-y-2 ${
                    probeResult.success ? 'bg-emerald-950/40 border-emerald-500/40 text-emerald-300' : 'bg-red-950/40 border-red-500/40 text-red-300'
                  }`}>
                    <div className="flex items-center gap-2">
                      {probeResult.success ? <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" /> : <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />}
                      <span className="font-medium">{probeResult.message}</span>
                    </div>

                    {probeResult.detected_month_folders && probeResult.detected_month_folders.length > 0 && (
                      <div className="flex items-center gap-1.5 flex-wrap pt-1.5 border-t border-emerald-500/20 text-[11px]">
                        <span className="text-emerald-400 font-semibold">Active Month Folders in Root:</span>
                        {probeResult.detected_month_folders.map((mf, i) => (
                          <span key={i} className="px-2 py-0.5 rounded bg-emerald-900/60 border border-emerald-500/30 text-emerald-200 font-mono text-[10px]">
                            📁 {mf}
                          </span>
                        ))}
                      </div>
                    )}

                    {probeResult.suggested_hierarchy && probeResult.suggested_hierarchy !== 'auto_detect' && (
                      <div className="flex items-center gap-1.5 pt-1 text-[11px] text-sky-300">
                        <span className="font-semibold">Suggested Hierarchy:</span>
                        <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-sky-900/60 border border-sky-500/30">
                          {probeResult.suggested_hierarchy.replace(/_/g, ' ')}
                        </span>
                        {folderStructure !== probeResult.suggested_hierarchy && (
                          <button
                            type="button"
                            onClick={() => setFolderStructure(probeResult.suggested_hierarchy as FolderStructurePattern)}
                            className="text-sky-400 hover:text-sky-200 underline cursor-pointer text-[10px] ml-1"
                          >
                            Apply suggestion
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* STEP 3: Interactive AI Simulation Lab & Rules Studio */}
          {step === 3 && (
            <div className="space-y-4 animate-in fade-in">
              <div className="bg-sky-950/30 border border-sky-500/30 rounded-xl p-3.5 flex items-start gap-3">
                <Sparkles className="w-5 h-5 text-sky-400 shrink-0 mt-0.5" />
                <div className="text-xs space-y-1">
                  <span className="font-bold text-white block">Interactive AI Simulation & Transposition Studio</span>
                  <p className="text-slate-300">
                    Feed a test sample document (image, PDF, or text) and write plain-English rules to guide how the AI extracts and transposes raw data into the {ACCOUNTING_PLATFORMS.find((p) => p.id === targetAccountingSoftware)?.name || 'Accounting Platform'} <code className="text-sky-300 font-mono">{entityType}</code> API schema.
                  </p>
                </div>
              </div>

              {/* Natural Language Prompt Rules Box */}
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <Wand2 className="w-3.5 h-3.5 text-amber-400" />
                    <label className="text-xs font-semibold text-slate-300">
                      Human Transposition Instructions (Guided Prompt)
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    {humanInstructions.trim().length > 0 && (
                      <button
                        type="button"
                        onClick={() => setHumanInstructions('')}
                        className="flex items-center gap-1 text-[11px] font-semibold text-rose-300 hover:text-white bg-rose-950/60 hover:bg-rose-900 border border-rose-600/40 px-2 py-1 rounded-lg transition cursor-pointer"
                        title="Clear instructions to start with a blank template"
                      >
                        <RotateCcw className="w-3 h-3 text-rose-400" />
                        <span>Clear to Blank</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        const tailored = getTailoredTemplate(entityType);
                        setHumanInstructions(tailored);
                      }}
                      className="flex items-center gap-1 text-[11px] font-bold text-sky-400 hover:text-sky-300 bg-sky-950/80 hover:bg-sky-900 border border-sky-500/40 px-2.5 py-1 rounded-lg shadow transition cursor-pointer"
                      title="Insert structured questionnaire tailored to this entity type"
                    >
                      <Sparkles className="w-3 h-3 text-sky-400" />
                      <span>Auto-Fill for {entityType.replace(/_/g, ' ')}</span>
                    </button>
                  </div>
                </div>

                <textarea
                  rows={8}
                  value={humanInstructions}
                  onChange={(e) => setHumanInstructions(e.target.value)}
                  placeholder="Paste or fill in your transposition instructions here. You can also click any of the tailored templates below to get guided questions, or leave it blank to use default accounting schema."
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl p-3.5 text-xs text-slate-200 font-mono leading-relaxed placeholder-slate-600 focus:outline-none focus:border-sky-500"
                />

                {/* Preset Prompt Buttons */}
                <div className="space-y-1.5 pt-1">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] text-slate-400 font-semibold uppercase tracking-wider">
                      Tailored Pipeline Questionnaire Templates:
                    </span>
                    <span className="text-[10px] text-slate-500">
                      Click any card to load or start with a blank template
                    </span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-1.5">
                    {DOMAIN_TEMPLATES.map((tmpl) => {
                      const isRecommended = tmpl.entities.includes(entityType);
                      const isSelected = tmpl.id === 'blank_canvas'
                        ? humanInstructions.trim() === ''
                        : humanInstructions.trim() === tmpl.template.trim();
                      return (
                        <button
                          key={tmpl.id}
                          type="button"
                          onClick={() => setHumanInstructions(tmpl.template)}
                          className={`text-left p-2 rounded-xl border transition cursor-pointer flex flex-col justify-between ${
                            isSelected
                              ? 'bg-sky-950/80 border-sky-400 shadow-md ring-1 ring-sky-400/40'
                              : isRecommended
                              ? 'bg-sky-950/40 border-sky-500/50 hover:border-sky-400 shadow-sm'
                              : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-bold text-white truncate">{tmpl.title}</span>
                            {isSelected ? (
                              <span className="text-[9px] font-bold text-emerald-400 bg-emerald-950/90 px-1.5 py-0.2 rounded border border-emerald-500/40 shrink-0 ml-1">
                                Active
                              </span>
                            ) : isRecommended ? (
                              <span className="text-[9px] font-bold text-sky-400 bg-sky-900/60 px-1.5 py-0.2 rounded border border-sky-500/30 shrink-0 ml-1">
                                Recommended
                              </span>
                            ) : null}
                          </div>
                          <span className="text-[10px] text-slate-400 mt-0.5">{tmpl.badge}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Sample Document Ingestion Box */}
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-3.5 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSampleMode('file')}
                      className={`text-xs font-bold px-2.5 py-1 rounded-lg transition cursor-pointer ${
                        sampleMode === 'file' ? 'bg-sky-600 text-white shadow' : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      📁 Upload Sample File (Image / PDF)
                    </button>
                    <button
                      type="button"
                      onClick={() => setSampleMode('text')}
                      className={`text-xs font-bold px-2.5 py-1 rounded-lg transition cursor-pointer ${
                        sampleMode === 'text' ? 'bg-sky-600 text-white shadow' : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      📝 Paste Sample Document Text
                    </button>
                  </div>
                </div>

                {sampleMode === 'file' ? (
                  <div className="border-2 border-dashed border-slate-800 hover:border-sky-500/50 rounded-xl p-4 text-center transition bg-slate-900/40">
                    <input
                      type="file"
                      id="sample-upload"
                      accept="image/*,.pdf,.csv,.txt"
                      onChange={(e) => {
                        if (e.target.files && e.target.files[0]) {
                          setSampleFile(e.target.files[0]);
                        }
                      }}
                      className="hidden"
                    />
                    <label htmlFor="sample-upload" className="cursor-pointer block space-y-1.5">
                      <Upload className="w-6 h-6 text-sky-400 mx-auto" />
                      <div className="text-xs text-slate-300">
                        {sampleFile ? (
                          <span className="text-sky-300 font-bold font-mono">Selected: {sampleFile.name} ({(sampleFile.size / 1024).toFixed(1)} KB)</span>
                        ) : (
                          <span>Click to browse or drop sample slip, invoice photo, or PDF statement</span>
                        )}
                      </div>
                      <span className="text-[10px] text-slate-500 block">PNG, JPG, WebP, PDF, CSV up to 10MB</span>
                    </label>
                  </div>
                ) : (
                  <div>
                    <textarea
                      rows={4}
                      value={sampleText}
                      onChange={(e) => setSampleText(e.target.value)}
                      placeholder="Paste raw text extracted from invoice, delivery note, bank SMS, or Telegram message here..."
                      className="w-full bg-slate-900 border border-slate-800 rounded-xl p-3 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-sky-500"
                    />
                  </div>
                )}

                {/* Simulate Button */}
                <div className="flex items-center justify-between pt-1">
                  <button
                    type="button"
                    onClick={handleSimulate}
                    disabled={isSimulating}
                    className="flex items-center gap-1.5 bg-gradient-to-r from-sky-600 to-indigo-600 hover:from-sky-500 hover:to-indigo-500 text-white text-xs font-bold px-4 py-2 rounded-xl shadow-lg shadow-sky-500/20 transition cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isSimulating ? 'animate-spin' : ''}`} />
                    <span>{isSimulating ? 'Studying Sample & Simulating...' : '🧪 Run AI Extraction & Transposition'}</span>
                  </button>
                  <span className="text-[11px] text-slate-400">
                    {simulationResult ? 'Simulation ready below' : 'Click to preview live API draft'}
                  </span>
                </div>

                {simulationError && (
                  <div className="p-2.5 rounded-lg bg-red-950/40 border border-red-500/40 text-red-300 text-xs flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
                    <span>{simulationError}</span>
                  </div>
                )}
              </div>

              {/* Simulation Result Split View */}
              {simulationResult && (
                <div className="space-y-3 bg-slate-950 border border-slate-800 rounded-xl p-4 animate-in fade-in">
                  {/* Status Bar */}
                  <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
                    <div className="flex items-center gap-2">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold border flex items-center gap-1 ${
                        simulationResult.validation_status === 'VALID'
                          ? 'bg-emerald-950/80 text-emerald-300 border-emerald-500/50'
                          : 'bg-amber-950/80 text-amber-300 border-amber-500/50'
                      }`}>
                        {simulationResult.validation_status === 'VALID' ? <CheckCircle2 className="w-3 h-3 text-emerald-400" /> : <AlertTriangle className="w-3 h-3 text-amber-400" />}
                        <span>{simulationResult.validation_status === 'VALID' ? 'PASSED CONTRACT VALIDATION' : 'VALIDATION WARNINGS'}</span>
                      </span>
                      <span className="text-[11px] text-slate-400">
                        Confidence: <strong className="text-white">{Math.round(simulationResult.confidence_score * 100)}%</strong>
                      </span>
                    </div>
                    <span className="text-[10px] font-mono text-sky-400 bg-sky-950/60 px-2 py-0.5 rounded border border-sky-500/30">
                      Target: {simulationResult.accounting_software.toUpperCase()} ({simulationResult.entity_type})
                    </span>
                  </div>

                  {/* AI Reasoning Narrative */}
                  {simulationResult.ai_reasoning && (
                    <div className="bg-slate-900/80 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-300 space-y-1">
                      <span className="font-semibold text-sky-300 flex items-center gap-1 text-[11px]">
                        <Bot className="w-3.5 h-3.5" />
                        <span>AI Transposition Reasoning:</span>
                      </span>
                      <p className="text-[11px] text-slate-300 leading-relaxed">{simulationResult.ai_reasoning}</p>
                    </div>
                  )}

                  {/* Extracted Datapoints & Transposed JSON Split */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                    {/* Left: Raw Detected Datapoints */}
                    <div className="space-y-1.5">
                      <span className="text-[11px] font-bold text-slate-300 block">Extracted Data Points:</span>
                      <div className="bg-slate-900 border border-slate-800 rounded-lg p-2.5 max-h-48 overflow-y-auto space-y-1.5 text-xs">
                        {simulationResult.raw_datapoints.map((dp, i) => (
                          <div key={i} className="p-1.5 rounded bg-slate-950 border border-slate-800/80 text-[11px]">
                            <div className="flex items-center justify-between text-slate-400">
                              <span className="font-semibold text-sky-300">{dp.key}</span>
                              <span className="text-[9px] text-slate-500">{Math.round(dp.confidence * 100)}%</span>
                            </div>
                            <div className="text-white font-mono text-[10px] mt-0.5">{String(dp.value)}</div>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Right: Target API JSON Draft */}
                    <div className="space-y-1.5">
                      <span className="text-[11px] font-bold text-slate-300 flex items-center justify-between">
                        <span>Transposed Entity Payload:</span>
                        <button
                          type="button"
                          onClick={() => copyToClipboard(JSON.stringify(simulationResult.transposed_payload, null, 2), 'sim_json')}
                          className="text-[10px] text-sky-400 hover:underline cursor-pointer"
                        >
                          {copiedKey === 'sim_json' ? 'Copied!' : 'Copy JSON'}
                        </button>
                      </span>
                      <pre className="bg-slate-900 border border-slate-800 rounded-lg p-2.5 text-[10px] text-emerald-300 font-mono max-h-48 overflow-y-auto overflow-x-auto whitespace-pre-wrap">
                        {JSON.stringify(simulationResult.transposed_payload, null, 2)}
                      </pre>
                    </div>
                  </div>
                </div>
              )}

              {/* Accounts Payable Anti-Fraud & WHT Transposition Engine Preview */}
              {section === 'AP' && (
                <div className="bg-slate-950 border border-emerald-900/50 rounded-xl p-4 space-y-3.5 shadow-sm animate-in fade-in">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-800 pb-3">
                    <div className="flex items-start gap-2.5">
                      <div className="w-8 h-8 rounded-lg bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400 shrink-0 mt-0.5">
                        <ShieldCheck className="w-4 h-4" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-bold text-white">AP Bill Anti-Fraud &amp; Statutory Tax Pipeline Engine</span>
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-950 border border-emerald-500/30 text-emerald-300">
                            Verified Engine Ready
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                          Demonstrates how inbound bills forwarded via Email or Telegram are parsed, verified against master bank profiles, and calculated for Ghana GRA Withholding Tax before drafting in your accounting ERP.
                        </p>
                      </div>
                    </div>
                  </div>

                  {/* 3 Step Verification Cards */}
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    {/* 1. Master Vendor Bank Shield */}
                    <div className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-white flex items-center gap-1.5 text-[11px]">
                          <Building2 className="w-3.5 h-3.5 text-sky-400" />
                          <span>1. Bank Anti-Fraud Check</span>
                        </span>
                        <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-emerald-950 text-emerald-300 border border-emerald-600/40">
                          {apBankFraudStrictness === 'STRICT_BLOCK' ? 'Strict Block' : apBankFraudStrictness === 'FLAG_ANOMALY' ? 'Flag Anomaly' : 'Disabled'}
                        </span>
                      </div>
                      <div className="space-y-1 text-[11px] text-slate-300">
                        <div className="flex justify-between">
                          <span className="text-slate-400">Master Record:</span>
                          <span className="font-mono text-emerald-400 font-semibold">Verified Match</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Unregistered Policy:</span>
                          <span className="text-slate-300">{apUnregisteredVendorPolicy.replace(/_/g, ' ')}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Auto-Approve Cap:</span>
                          <span className="font-mono text-white">GHS {apAutoApproveMaxAmount.toLocaleString()}</span>
                        </div>
                      </div>
                    </div>

                    {/* 2. Ghana GRA Statutory WHT */}
                    <div className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-white flex items-center gap-1.5 text-[11px]">
                          <DollarSign className="w-3.5 h-3.5 text-emerald-400" />
                          <span>2. Statutory Taxes &amp; WHT</span>
                        </span>
                        <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-sky-950 text-sky-300 border border-sky-600/40">
                          {apWhtApplicable ? 'Act 896 Active' : 'WHT Disabled'}
                        </span>
                      </div>
                      <div className="space-y-1 text-[11px] text-slate-300">
                        <div className="flex justify-between">
                          <span className="text-slate-400">Goods Rate:</span>
                          <span className="font-mono text-white">{apWhtGoodsRate}%</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Services Rate:</span>
                          <span className="font-mono text-white">{apWhtServicesRate}%</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Standard Levies:</span>
                          <span className="text-slate-300">NHIL (2.5%) + GETFund (2.5%)</span>
                        </div>
                      </div>
                    </div>

                    {/* 3. Duplication & PO Guard */}
                    <div className="p-3 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-white flex items-center gap-1.5 text-[11px]">
                          <CheckCircle2 className="w-3.5 h-3.5 text-indigo-400" />
                          <span>3. Duplication &amp; PO Guard</span>
                        </span>
                        <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-indigo-950 text-indigo-300 border border-indigo-600/40">
                          {apDuplicateWindowDays === 0 ? 'No Lookback' : `${apDuplicateWindowDays}d Lookback`}
                        </span>
                      </div>
                      <div className="space-y-1 text-[11px] text-slate-300">
                        <div className="flex justify-between">
                          <span className="text-slate-400">File SHA-256 Check:</span>
                          <span className="font-mono text-emerald-400 font-semibold">Active</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Invoice No. Lookback:</span>
                          <span className="font-mono text-white">{apDuplicateWindowDays === 0 ? 'Disabled' : `${apDuplicateWindowDays} Days`}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">PO Matching:</span>
                          <span className="text-slate-300">{apPoMatchingStrictness.replace(/_/g, ' ')}</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* Universal Accounting Primitive Mapping Studio */}
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-3.5 shadow-sm">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-800/80 pb-3">
                  <div className="flex items-start gap-2.5">
                    <div className="w-8 h-8 rounded-lg bg-indigo-500/20 border border-indigo-500/30 flex items-center justify-center text-indigo-400 shrink-0 mt-0.5">
                      <SlidersHorizontal className="w-4 h-4" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-bold text-white">Universal Accounting Primitive Mapping</span>
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-950 border border-emerald-500/30 text-emerald-300">
                          ⚡ Saved for All Future Runs
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                        Map the raw extracted data points from sample documents into universal accounting primitives.
                        These mappings are permanently saved and automatically enforced whenever this pipeline processes documents.
                      </p>
                    </div>
                  </div>
                  {Object.keys(fieldMappings).length > 0 && (
                    <button
                      type="button"
                      onClick={() => setFieldMappings({})}
                      className="text-[10px] text-slate-400 hover:text-rose-400 underline transition cursor-pointer self-start sm:self-auto shrink-0"
                    >
                      Reset Mappings
                    </button>
                  )}
                </div>

                {detectedKeys.length > 0 ? (
                  <div className="flex items-center gap-2 text-[11px] text-sky-300 bg-sky-950/40 border border-sky-500/20 px-3 py-1.5 rounded-lg">
                    <Sparkles className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                    <span>
                      Auto-detected <strong>{detectedKeys.length} field keys</strong> from test document. Review or adjust assignments below.
                    </span>
                  </div>
                ) : (
                  <div className="flex items-center gap-2 text-[11px] text-slate-400 bg-slate-900/50 border border-slate-800 px-3 py-1.5 rounded-lg">
                    <Info className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                    <span>
                      Upload a sample document above to auto-detect field keys, or select default heuristics below.
                    </span>
                  </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {UNIVERSAL_ACCOUNTING_PRIMITIVES.map((prim) => {
                    const currentVal = fieldMappings[prim.key] || '';
                    return (
                      <div
                        key={prim.key}
                        className={`p-2.5 rounded-xl border transition ${
                          currentVal
                            ? 'bg-slate-900/90 border-sky-500/40 shadow-inner'
                            : 'bg-slate-900/40 border-slate-800/80 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1 mb-1">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="text-xs font-bold text-slate-200 truncate">
                              {prim.label}
                            </span>
                            {prim.required && (
                              <span className="text-rose-400 text-xs font-bold" title="Core universal accounting field">*</span>
                            )}
                          </div>
                          <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 shrink-0">
                            {prim.badge}
                          </span>
                        </div>

                        <p className="text-[10px] text-slate-400 mb-2 truncate" title={prim.description}>
                          {prim.description}
                        </p>

                        <div className="flex items-center gap-2">
                          <select
                            value={currentVal}
                            onChange={(e) => {
                              const val = e.target.value;
                              setFieldMappings((prev) => {
                                const next = { ...prev };
                                if (!val) {
                                  delete next[prim.key];
                                } else {
                                  next[prim.key] = val;
                                }
                                return next;
                              });
                            }}
                            className={`w-full text-xs rounded-lg px-2.5 py-1.5 font-mono focus:outline-none focus:border-sky-500 border transition cursor-pointer ${
                              currentVal
                                ? 'bg-sky-950/60 border-sky-500/50 text-sky-200 font-semibold'
                                : 'bg-slate-950 border-slate-800 text-slate-400'
                            }`}
                          >
                            <option value="">-- Auto-Infer by AI --</option>
                            {detectedKeys.length > 0 && (
                              <optgroup label="Detected in Sample Document">
                                {detectedKeys.map((dk) => (
                                  <option key={dk} value={dk}>
                                    📄 {dk}
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {currentVal && !detectedKeys.includes(currentVal) && (
                              <optgroup label="Configured / Custom Field">
                                <option value={currentVal}>⚙️ {currentVal}</option>
                              </optgroup>
                            )}
                          </select>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          {/* STEP 4: Trigger Schedule & Automation Rules */}
          {step === 4 && (
            <div className="space-y-4 animate-in fade-in">
              <div className="space-y-2">
                <label className="block text-xs font-semibold text-slate-300">
                  Trigger Modality for "{name || 'this stream'}"
                </label>
                <div className="grid grid-cols-3 gap-2">
                  <button
                    type="button"
                    onClick={() => setTriggerType('scheduled_cron')}
                    className={`p-3 rounded-xl border text-center transition cursor-pointer flex flex-col items-center gap-1 ${
                      triggerType === 'scheduled_cron'
                        ? 'bg-amber-500/20 border-amber-500/50 text-amber-300 shadow-md'
                        : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                    }`}
                  >
                    <Clock className="w-4 h-4" />
                    <span className="text-xs font-bold">⏰ Scheduled Cron</span>
                    <span className="text-[10px] opacity-75">Recurring Batch</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setTriggerType('realtime_webhook')}
                    className={`p-3 rounded-xl border text-center transition cursor-pointer flex flex-col items-center gap-1 ${
                      triggerType === 'realtime_webhook'
                        ? 'bg-sky-500/20 border-sky-500/50 text-sky-300 shadow-md'
                        : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                    }`}
                  >
                    <Zap className="w-4 h-4" />
                    <span className="text-xs font-bold">⚡ Real-Time Push</span>
                    <span className="text-[10px] opacity-75">Instant Webhook</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setTriggerType('manual_only')}
                    className={`p-3 rounded-xl border text-center transition cursor-pointer flex flex-col items-center gap-1 ${
                      triggerType === 'manual_only'
                        ? 'bg-purple-500/20 border-purple-500/50 text-purple-300 shadow-md'
                        : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                    }`}
                  >
                    <PlayCircle className="w-4 h-4" />
                    <span className="text-xs font-bold">🖱️ Manual Only</span>
                    <span className="text-[10px] opacity-75">On-Demand Trigger</span>
                  </button>
                </div>
              </div>

              {/* Scheduled Cron Presets */}
              {triggerType === 'scheduled_cron' && (
                <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-3">
                  <label className="block text-xs font-semibold text-slate-300">
                    Batch Frequency Preset
                  </label>
                  <select
                    value={cronScheduleHuman}
                    onChange={(e) => {
                      const val = e.target.value;
                      let expr = '0 20 * * *';
                      if (val === 'Hourly') expr = '0 * * * *';
                      else if (val === 'Every 6 Hours') expr = '0 */6 * * *';
                      else if (val === 'Weekdays at 6:00 PM') expr = '0 18 * * 1-5';
                      else if (val === '1st of Month at 9:00 AM') expr = '0 9 1 * *';
                      setCronScheduleHuman(val);
                      setCronExpression(expr);
                    }}
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500 cursor-pointer"
                  >
                    <option value="Daily at 8:00 PM">Daily at 8:00 PM (Default End-of-Day Sweep)</option>
                    <option value="Hourly">Hourly Continuous Ingestion</option>
                    <option value="Every 6 Hours">Every 6 Hours (Periodic Batch)</option>
                    <option value="Weekdays at 6:00 PM">Weekdays at 6:00 PM (Business Close)</option>
                    <option value="1st of Month at 9:00 AM">1st of Month at 9:00 AM (Monthly Closing)</option>
                  </select>
                  <p className="text-[10px] text-slate-400 font-mono">
                    Cron Expression: <code className="text-amber-300">{cronExpression}</code>
                  </p>
                </div>
              )}

              {/* Autonomy Policy & Proactive Watchdogs */}
              <div className="bg-slate-950/70 border border-sky-500/30 rounded-xl p-4 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h4 className="text-xs font-bold text-white flex items-center gap-1.5">
                      <span className="inline-block w-2 h-2 rounded-full bg-sky-400" />
                      <span>Autonomy Policy &amp; Proactive Watchdogs</span>
                    </h4>
                    <p className="text-[11px] text-slate-400 mt-0.5">
                      Define how independently this agent executes ReAct accounting tools on heartbeat schedules and email/Telegram commands.
                    </p>
                  </div>
                </div>

                {/* Autonomy Mode Selector */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                  {[
                    {
                      id: 'copilot' as AgentAutonomyLevel,
                      title: 'Copilot',
                      desc: 'Ingests files and proposes mappings only. Holds approvals and external posts for human review.',
                    },
                    {
                      id: 'semi_autonomous' as AgentAutonomyLevel,
                      title: 'Semi-Autonomous',
                      desc: 'Auto-applies taught rules, clears high-confidence entries, and chases anomalies within guardrails.',
                    },
                    {
                      id: 'full_autonomous' as AgentAutonomyLevel,
                      title: 'Full Autopilot',
                      desc: 'Runs end-to-end close autonomously, including Customer invoices, Vendor bills, and overdue follow-ups.',
                    },
                  ].map((mode) => (
                    <button
                      key={mode.id}
                      type="button"
                      onClick={() => setAutonomyLevel(mode.id)}
                      className={`text-left rounded-xl p-3 border transition cursor-pointer ${
                        autonomyLevel === mode.id
                          ? 'bg-sky-500/15 border-sky-400 text-white shadow'
                          : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:border-slate-700'
                      }`}
                    >
                      <div className="text-xs font-bold">{mode.title}</div>
                      <p className="text-[10px] leading-relaxed mt-1 opacity-85">{mode.desc}</p>
                    </button>
                  ))}
                </div>

                {/* Schedule Frequency + Confidence Threshold */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-bold text-slate-300 block">
                      Heartbeat Schedule Frequency
                    </label>
                    <select
                      value={scheduleFrequency === 'daily' ? 'daily_morning' : scheduleFrequency === 'monthly' ? 'monthly_cutoff' : scheduleFrequency}
                      onChange={(e) => setScheduleFrequency(e.target.value)}
                      className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                    >
                      <option value="hourly">Hourly (Continuous Sweep)</option>
                      <option value="every_6_hours">Every 6 Hours (Periodic Sweep)</option>
                      <option value="daily_morning">Daily Morning (24h Cycle)</option>
                      <option value="daily_evening">Daily Evening (EOD Sweep)</option>
                      <option value="weekly">Weekly (Close Review)</option>
                      <option value="monthly_cutoff">Monthly Cutoff (Period End)</option>
                      <option value="manual">Manual Only (No Scheduled Sweep)</option>
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] font-bold text-slate-300">
                      <span>Auto-Approve Confidence Threshold</span>
                      <span className="font-mono text-sky-300">
                        {Math.round(autoApproveThreshold * 100)}%
                      </span>
                    </div>
                    <input
                      type="range"
                      min="0.50"
                      max="1.00"
                      step="0.01"
                      value={autoApproveThreshold}
                      onChange={(e) => setAutoApproveThreshold(parseFloat(e.target.value))}
                      className="w-full accent-sky-500 cursor-pointer"
                    />
                    <p className="text-[10px] text-slate-500">
                      Minimum AI confidence required before Semi-Autonomous or Full Autopilot approves ledger entries.
                    </p>
                  </div>
                </div>

                {/* Proactive Watchdog Checkboxes */}
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 pt-1">
                  <label className="flex items-start gap-2 bg-slate-900/70 border border-slate-800 rounded-xl p-2.5 cursor-pointer hover:border-slate-700 transition">
                    <input
                      type="checkbox"
                      checked={autoApplyKnowledge}
                      onChange={(e) => setAutoApplyKnowledge(e.target.checked)}
                      className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                    />
                    <span className="text-[11px] text-slate-300">
                      <strong className="text-white block">Reactive Knowledge Heal</strong>
                      Retroactively fix matching UNMAPPED entries when taught a new rule.
                    </span>
                  </label>

                  <label className="flex items-start gap-2 bg-slate-900/70 border border-slate-800 rounded-xl p-2.5 cursor-pointer hover:border-slate-700 transition">
                    <input
                      type="checkbox"
                      checked={autoQueryAnomalies}
                      onChange={(e) => setAutoQueryAnomalies(e.target.checked)}
                      className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                    />
                    <span className="text-[11px] text-slate-300">
                      <strong className="text-white block">Proactive Anomaly Queries</strong>
                      Automatically raise clarification links for unresolved transactions.
                    </span>
                  </label>

                  <label className="flex items-start gap-2 bg-slate-900/70 border border-slate-800 rounded-xl p-2.5 cursor-pointer hover:border-slate-700 transition">
                    <input
                      type="checkbox"
                      checked={proactiveSlaReminders}
                      onChange={(e) => setProactiveSlaReminders(e.target.checked)}
                      className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                    />
                    <span className="text-[11px] text-slate-300">
                      <strong className="text-white block">72h SLA Follow-Ups</strong>
                      Send polite reminders when clarification requests exceed 72 hours.
                    </span>
                  </label>
                </div>
              </div>

              {/* Auto-Post & Active Toggles */}
              <div className="space-y-3 pt-3 border-t border-slate-800">
                <label className="flex items-start gap-3 bg-slate-950 border border-slate-800 rounded-xl p-3.5 cursor-pointer hover:border-slate-700 transition">
                  <input
                    type="checkbox"
                    checked={autoPostToZoho}
                    onChange={(e) => setAutoPostToZoho(e.target.checked)}
                    className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                  />
                  <div className="text-xs">
                    <span className="font-bold text-white block">
                      Auto-Post Live to {ACCOUNTING_PLATFORMS.find((p) => p.id === targetAccountingSoftware)?.name || 'Accounting Platform'}
                    </span>
                    <span className="text-slate-400">
                      When enabled, extracted documents that pass 100% strict contract validation will be created immediately in your accounting platform. If disabled, transactions are staged in the Review Ledger for CPA approval.
                    </span>
                  </div>
                </label>

                {/* Master Data Auto-Provisioning Toggles */}
                <div className="bg-slate-950/60 border border-slate-800/80 rounded-xl p-3.5 space-y-3">
                  <div className="flex items-center gap-2">
                    <Building2 className="w-4 h-4 text-sky-400 shrink-0" />
                    <div>
                      <h4 className="text-xs font-bold text-white">
                        Master Data Auto-Provisioning ({ACCOUNTING_PLATFORMS.find((p) => p.id === targetAccountingSoftware)?.name || 'Zoho Books'})
                      </h4>
                      <p className="text-[11px] text-slate-400">
                        Allow the ingestion pipeline to automatically create missing master records in Zoho Books when new customers, vendors, or items are detected.
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-2 pt-1">
                    <label className="flex items-start gap-3 bg-slate-900/80 border border-slate-800 rounded-lg p-2.5 cursor-pointer hover:border-slate-700 transition">
                      <input
                        type="checkbox"
                        checked={autoCreateMissingContacts}
                        onChange={(e) => setAutoCreateMissingContacts(e.target.checked)}
                        className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                      />
                      <div className="text-xs">
                        <span className="font-semibold text-white block">
                          Auto-provision Missing Customers &amp; Vendors (Opt-in Policy)
                        </span>
                        <span className="text-slate-400 block text-[11px] mt-0.5">
                          Default: Disabled. When enabled, unmapped customer names will auto-create new contacts in Zoho Books. When disabled, unmapped customers are safely flagged for mapping in the Customer Registry.
                        </span>
                      </div>
                    </label>

                    <label className="flex items-start gap-3 bg-slate-900/80 border border-slate-800 rounded-lg p-2.5 cursor-pointer hover:border-slate-700 transition">
                      <input
                        type="checkbox"
                        checked={autoCreateMissingItems}
                        onChange={(e) => setAutoCreateMissingItems(e.target.checked)}
                        className="mt-0.5 rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                      />
                      <div className="text-xs">
                        <span className="font-semibold text-white block">
                          Auto-Create Missing Items &amp; Services
                        </span>
                        <span className="text-slate-400 block text-[11px] mt-0.5">
                          If an invoice or bill item is not found in your Zoho Item Master, the pipeline will create the item in Zoho with the detected rate and link it.
                        </span>
                      </div>
                    </label>
                  </div>

                  {/* Missing Activity Gap Cadence */}
                  <div className="bg-slate-950 border border-slate-800 rounded-xl p-3.5 space-y-2.5">
                    <div>
                      <span className="font-bold text-white text-xs block">
                        Missing Activity Gap Reporting Cadence
                      </span>
                      <span className="text-slate-400 block text-[11px] mt-0.5">
                        Select how the review ledger should audit and alert for missing delivery slips or vendor bills in each cycle.
                      </span>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                      {[
                        { id: 'daily', label: 'By Dates', desc: 'Daily slips / receipts' },
                        { id: 'weekly', label: 'By Weeks', desc: 'Calendar weeks (W1-W5)' },
                        { id: 'fortnightly', label: 'By Fortnights', desc: '14-day billing cycles' },
                        { id: 'monthly', label: 'By Months', desc: 'Monthly statements / bills' },
                      ].map((opt) => (
                        <label
                          key={opt.id}
                          className={`flex flex-col p-2.5 rounded-lg border cursor-pointer transition ${
                            missingCadence === opt.id
                              ? 'bg-sky-500/10 border-sky-500 text-white'
                              : 'bg-slate-900/60 border-slate-800 text-slate-300 hover:border-slate-700'
                          }`}
                        >
                          <div className="flex items-center gap-1.5">
                            <input
                              type="radio"
                              name="missingCadence"
                              value={opt.id}
                              checked={missingCadence === opt.id}
                              onChange={() => setMissingCadence(opt.id as any)}
                              className="text-sky-500 focus:ring-0"
                            />
                            <span className="font-bold text-xs">{opt.label}</span>
                          </div>
                          <span className="text-[10px] text-slate-400 mt-1 leading-tight">{opt.desc}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                </div>

                <label className="flex items-center gap-3 bg-slate-950 border border-slate-800 rounded-xl p-3.5 cursor-pointer hover:border-slate-700 transition">
                  <input
                    type="checkbox"
                    checked={isActive}
                    onChange={(e) => setIsActive(e.target.checked)}
                    className="rounded border-slate-700 text-emerald-600 focus:ring-emerald-500"
                  />
                  <div className="text-xs">
                    <span className="font-bold text-white">Stream Active</span>
                    <span className="text-slate-400 block text-[11px]">Uncheck to pause document scanning without deleting this stream configuration.</span>
                  </div>
                </label>
              </div>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="px-6 py-4 bg-[#F8FAFC] border-t border-[#E2E8F0] flex items-center justify-between">
          <div>
            {step > 1 && (
              <button
                type="button"
                onClick={() => setStep((prev) => prev - 1)}
                className="flex items-center gap-1 text-xs font-semibold text-slate-700 hover:text-[#0F172A] px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 border border-[#E2E8F0] transition cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="text-xs font-semibold text-slate-500 hover:text-[#0F172A] px-3.5 py-2 rounded-xl transition cursor-pointer"
            >
              Cancel
            </button>

            {step < 4 ? (
              <button
                type="button"
                onClick={() => setStep((prev) => prev + 1)}
                disabled={!name.trim()}
                className="flex items-center gap-1.5 bg-[#0284C7] hover:bg-[#0EA5E9] disabled:opacity-50 text-white font-bold text-xs px-4 py-2 rounded-xl shadow-xs transition cursor-pointer"
              >
                <span>Continue</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSubmit}
                disabled={isSaving || !name.trim()}
                className="flex items-center gap-1.5 bg-[#059669] hover:bg-[#047857] disabled:opacity-50 text-white font-bold text-xs px-4 py-2 rounded-xl shadow-xs transition cursor-pointer"
              >
                {isSaving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                <span>{initialPipeline ? 'Save Agent Changes' : 'Create Accounting Agent'}</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
