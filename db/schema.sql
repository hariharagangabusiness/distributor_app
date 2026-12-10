-- =====================================================================
-- Distributor Operations Management - Database Schema (SQLite)
-- Mirrors the MS Access schema in access_package/Build_Database.bas
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- Master tables
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Suppliers (
    SupplierID      INTEGER PRIMARY KEY AUTOINCREMENT,
    SupplierName    TEXT NOT NULL,
    ContactPerson   TEXT,
    Phone           TEXT,
    Email           TEXT,
    Address         TEXT,
    GSTIN           TEXT,
    Active          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS Customers (
    CustomerID      INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerName    TEXT NOT NULL,
    ContactPerson   TEXT,
    Phone           TEXT,
    Email           TEXT,
    Address         TEXT,
    Latitude        REAL,     -- map location, saved once (Customer form's "Use my current location"
                               -- button, same best-effort capture as a Sale's) - lets this customer be
                               -- added to a Visit Plan and show as a pin on the Location Tracking map.
                               -- NULL until set; a customer can't be put on a Visit Plan without it.
    Longitude       REAL,
    Zone            TEXT,     -- free-text sales territory/route grouping, e.g. "North Zone"
    GSTIN           TEXT,
    State           TEXT,
    StateCode       TEXT,     -- 2-digit GST state code, e.g. '27' for Maharashtra
    CreditLimit     REAL NOT NULL DEFAULT 0,
    CreditDays      INTEGER NOT NULL DEFAULT 0,
    Active          INTEGER NOT NULL DEFAULT 1,
    IsUnassignedBucket INTEGER NOT NULL DEFAULT 0, -- 1 = the single system "Unassigned" customer that
                                                    -- reconciled Stock Issue sales land under until reassigned
    AccountNumber   TEXT UNIQUE, -- unique "HHGnnnn" account number, allocated once at creation via
                               -- next_customer_account_number() - never reassigned or reused
    ParentCustomerID INTEGER, -- groups this customer under a parent "head account" (e.g. one head
                               -- office with several shop locations) - NULL for a standalone/parent
                               -- account. Kept a flat 2-level hierarchy: a customer that already has
                               -- a ParentCustomerID can't itself be a parent, and a parent with
                               -- children can't be assigned a parent (enforced in app.py, not SQL).
    ArcActive             INTEGER DEFAULT 0,  -- 1 = CustomerArcRates apply on this customer's sales
    VolumeIncentiveActive INTEGER DEFAULT 0,  -- 1 = CustomerIncentiveSlabs are evaluated
    IncentivePeriodType   TEXT DEFAULT 'Monthly',  -- Monthly | Quarterly | Annual (April-March)
    IncentiveMetricType   TEXT DEFAULT 'Turnover', -- Turnover (pre-GST) | Quantity
    IncentiveIncludeBranches INTEGER DEFAULT 0,    -- 1 = sub-accounts' sales count too
    FOREIGN KEY (ParentCustomerID) REFERENCES Customers(CustomerID)
);

-- Customer-level Annual Rate Contract pricing and volume incentives (Admin-managed, Customer page).
CREATE TABLE IF NOT EXISTS CustomerArcRates (
    Id              INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID      INTEGER NOT NULL,
    ProductID       INTEGER NOT NULL,
    ContractRate    REAL NOT NULL,
    MinQty          REAL DEFAULT 0,
    ValidFrom       TEXT,               -- NULL = no start limit
    ValidTo         TEXT,               -- NULL = no end limit
    Status          TEXT DEFAULT 'Active',
    Notes           TEXT,
    CreatedBy       TEXT,
    CreatedAt       TEXT,
    UpdatedAt       TEXT,
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);
CREATE INDEX IF NOT EXISTS idx_customer_arc_rates ON CustomerArcRates(CustomerID, ProductID, Status);

CREATE TABLE IF NOT EXISTS CustomerIncentiveSlabs (
    Id              INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID      INTEGER NOT NULL,
    MinThreshold    REAL NOT NULL,
    MaxThreshold    REAL,               -- NULL = no upper limit
    RewardType      TEXT NOT NULL,      -- PercentRebate | PerUnitAmount | FlatBonus
    RewardValue     REAL NOT NULL,
    Status          TEXT DEFAULT 'Active',
    CreatedBy       TEXT,
    CreatedAt       TEXT,
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID)
);
CREATE INDEX IF NOT EXISTS idx_customer_incentive_slabs ON CustomerIncentiveSlabs(CustomerID, Status);

CREATE TABLE IF NOT EXISTS CustomerIncentivePayouts (
    Id              INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID      INTEGER NOT NULL,
    PeriodLabel     TEXT,
    PeriodStart     TEXT,
    PeriodEnd       TEXT,
    AchievedVolume  REAL,
    SlabID          INTEGER,
    EarnedAmount    REAL,
    Status          TEXT DEFAULT 'Pending',  -- Pending | Approved | Settled
    Notes           TEXT,
    CreatedBy       TEXT,
    CreatedAt       TEXT,
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID)
);

CREATE TABLE IF NOT EXISTS Products (
    ProductID       INTEGER PRIMARY KEY AUTOINCREMENT,
    SKU             TEXT UNIQUE,
    ProductName     TEXT NOT NULL,
    Category        TEXT,
    Unit            TEXT NOT NULL DEFAULT 'PCS',
    CostPrice       REAL NOT NULL DEFAULT 0,
    SellingPrice    REAL NOT NULL DEFAULT 0,
    MinStock        REAL NOT NULL DEFAULT 0,
    MaxStock        REAL NOT NULL DEFAULT 0,
    ReorderQty      REAL NOT NULL DEFAULT 0,
    DefaultSupplierID INTEGER,
    HSNCode         TEXT,               -- HSN/SAC code for GST invoices
    GSTRate         REAL NOT NULL DEFAULT 0,   -- combined GST % (e.g. 18 for 18%)
    Active          INTEGER NOT NULL DEFAULT 1,
    SchemeName      TEXT,               -- optional label for a running discount/promo scheme on this product
    SchemePercent   REAL NOT NULL DEFAULT 0,   -- % of Cost Price given as the scheme discount (0 = no scheme)
    IncentivePerUnit REAL NOT NULL DEFAULT 0,  -- flat ₹ incentive earned by the distributor per unit sold (adds to margin in P&L)
    FOREIGN KEY (DefaultSupplierID) REFERENCES Suppliers(SupplierID)
);

-- ---------------------------------------------------------------------
-- Scheme Claims (distributor-level, not tied to any one product/Stock
-- Issue) - e.g. an annual volume rebate or a company-wide promo claim
-- covering multiple products/months.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS SchemeClaims (
    ClaimID         INTEGER PRIMARY KEY AUTOINCREMENT,
    SchemeName      TEXT NOT NULL,
    ClaimDate       TEXT NOT NULL,      -- date the claim/scheme period was raised
    ApplicableProducts TEXT,            -- free text: product(s)/line this scheme covers
    Description     TEXT,               -- scheme terms / why this claim exists
    ClaimAmount     REAL NOT NULL DEFAULT 0,   -- amount being claimed from the company
    Status          TEXT NOT NULL DEFAULT 'Pending',  -- Pending / Claimed / Received / Completed
    ClaimedAt       TEXT,
    ReceivedAt      TEXT,
    ReceivedAmount  REAL,
    Notes           TEXT,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------
-- Company / distributor profile (single row, used on GST invoices)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS CompanySettings (
    SettingsID      INTEGER PRIMARY KEY CHECK (SettingsID = 1),
    CompanyName     TEXT NOT NULL DEFAULT 'Your Company Name',
    GSTIN           TEXT,
    PAN             TEXT,
    Address         TEXT,
    City            TEXT,
    State           TEXT,
    StateCode       TEXT,       -- 2-digit GST state code of the distributor's registered place of business
    Pincode         TEXT,
    Phone           TEXT,
    Email           TEXT,
    BankName        TEXT,
    BankAccountName TEXT,
    BankAccountNumber TEXT,
    BankIFSC        TEXT,
    BankBranch      TEXT,
    UpiId           TEXT,       -- e.g. 'yourname@axisbank' - shown as a scannable payment QR on invoices/receipts
    InvoicePrefix   TEXT NOT NULL DEFAULT 'INV',
    InvoiceTerms    TEXT DEFAULT 'Goods once sold will not be taken back. Interest @18% p.a. charged on overdue bills. Subject to local jurisdiction only.',
    NextInvoiceSeq  INTEGER NOT NULL DEFAULT 1,
    InvoiceSeqFY    TEXT,   -- financial year the NextInvoiceSeq counter applies to, e.g. '2026-27'
    StockIssuePrefix     TEXT NOT NULL DEFAULT 'SI',  -- Stock Issue numbers: PREFIX/FY/0001, same pattern as invoices
    NextStockIssueSeq    INTEGER NOT NULL DEFAULT 1,
    StockIssueSeqFY      TEXT,   -- financial year NextStockIssueSeq applies to
    NextCustomerAccountSeq INTEGER NOT NULL DEFAULT 1,  -- next "HHGnnnn" customer account number to allocate
    -- GST Filing: scheme + reminder/email settings (see GST Filing section below)
    GstFilingScheme       TEXT NOT NULL DEFAULT 'Monthly',  -- 'Monthly' or 'QRMP'
    GstRemindersEnabled   INTEGER NOT NULL DEFAULT 0,
    GstReminderEmails     TEXT,      -- comma-separated recipient list
    GstReminderDaysBefore INTEGER NOT NULL DEFAULT 3,
    SmtpHost              TEXT,
    SmtpPort              INTEGER NOT NULL DEFAULT 587,
    SmtpUsername          TEXT,
    SmtpPassword          TEXT,
    SmtpFromEmail         TEXT,
    SmtpUseTLS            INTEGER NOT NULL DEFAULT 1,
    -- Customer credit control (New/Edit Sale): the warning (red field +
    -- banner) always shows for any customer with a positive due, regardless
    -- of mode. CreditControlMode decides whether a non-Admin is also
    -- BLOCKED from saving a NEW sale for that customer - Admin accounts
    -- always bypass any block and can save regardless.
    --   'Informational' - never blocked, warning only (the default)
    --   'BlockAfterDays' - blocked once the oldest unpaid invoice has been
    --                      due longer than CreditBlockDays days
    --   'BlockImmediate' - blocked immediately on any positive due, no
    --                      grace period
    CreditControlMode     TEXT NOT NULL DEFAULT 'Informational',
    CreditBlockDays       INTEGER NOT NULL DEFAULT 0,  -- only used when CreditControlMode='BlockAfterDays'
    -- Location tracking (Staff/Supervisor/Manager only - see the Location
    -- Tracking section further down in this file/app.py). Comma-separated
    -- 3-letter day abbreviations (Mon/Tue/.../Sun) - default matches the
    -- app's original hardcoded behaviour (every day except Monday) so an
    -- existing install's behaviour doesn't silently change on migration.
    LocationTrackingWorkingDays TEXT NOT NULL DEFAULT 'Tue,Wed,Thu,Fri,Sat,Sun',
    -- Shown as a mandatory accept-to-continue screen at every login for a
    -- tracked role. NULL/blank falls back to a built-in placeholder - see
    -- DEFAULT_LOCATION_CONSENT_TEXT in app.py. Admin should replace this
    -- with their own legally reviewed wording from Company / GST Settings.
    LocationConsentText   TEXT,
    -- How often (minutes) a tracked-role login's open tab uploads its periodic location fix -
    -- see static/js/location-tracking.js. Admin-configurable from Company / GST Settings;
    -- used to be a hardcoded 30.
    LocationPingIntervalMinutes INTEGER NOT NULL DEFAULT 30,
    -- The geofence radius (meters) a rep must be within to mark their own Visit Plan stop
    -- visited - see visit_plan_stop_toggle(). Doesn't apply to an Admin/Manager marking a stop
    -- visited on someone else's behalf (that's an override, not a location claim).
    VisitGeofenceRadiusMeters INTEGER NOT NULL DEFAULT 200,
    -- Accounts Receivable: an invoice/customer is flagged "reminder due" once it's this many
    -- days overdue AND hasn't had a reminder logged (ARReminderLog) in that same window - see
    -- get_ar_reminder_flags() in app.py.
    ARReminderOverdueDays INTEGER NOT NULL DEFAULT 7,
    -- Accounts Receivable: once an invoice is overdue past this many days, "reminder due" is
    -- re-flagged daily instead of once every ARReminderOverdueDays - see
    -- get_ar_reminder_flags() in app.py.
    ARReminderDailyAfterDays INTEGER NOT NULL DEFAULT 14,
    -- Two customers closer than this (meters) with a partially matching name are queued for
    -- duplicate review (CustomerDuplicateReviews). Admin-configurable.
    CustomerDuplicateRadiusMeters REAL NOT NULL DEFAULT 1.0,
    -- Admin-editable WhatsApp message for invoice-level shares/reminders; NULL = built-in wording.
    WhatsAppMessageTemplate TEXT
);

INSERT OR IGNORE INTO CompanySettings (SettingsID) VALUES (1);

CREATE TABLE IF NOT EXISTS Vehicles (
    VehicleID           INTEGER PRIMARY KEY AUTOINCREMENT,
    RegistrationNumber  TEXT NOT NULL UNIQUE,
    VehicleType         TEXT,
    Make                TEXT,
    Model                TEXT,
    PurchaseDate         TEXT,
    PurchasePrice        REAL DEFAULT 0,
    InsuranceExpiry      TEXT,
    PermitExpiry         TEXT,
    PUCExpiry            TEXT,
    FitnessExpiry        TEXT,
    CurrentOdometer      REAL NOT NULL DEFAULT 0,
    Status               TEXT NOT NULL DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS Employees (
    EmployeeID      INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeName    TEXT NOT NULL,
    Designation     TEXT,
    Phone           TEXT,
    JoinDate        TEXT,
    StartDate       TEXT,    -- ISO YYYY-MM-DD; no pay before it (falls back to JoinDate)
    LastWorkingDate TEXT,    -- ISO YYYY-MM-DD; no pay after it
    MonthlySalary   REAL NOT NULL DEFAULT 0,
    BankAccount     TEXT,
    Status          TEXT NOT NULL DEFAULT 'Active'
);

-- (Login accounts are defined further down, in the "Login" section near
-- the end of this file, alongside the other later-phase additions.)

-- ---------------------------------------------------------------------
-- Purchases (Inbound)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Purchases (
    PurchaseID      INTEGER PRIMARY KEY AUTOINCREMENT,
    PONumber        TEXT NOT NULL UNIQUE,
    SupplierID      INTEGER NOT NULL,
    PurchaseDate    TEXT NOT NULL,
    InvoiceNumber   TEXT,
    Status          TEXT NOT NULL DEFAULT 'Received',  -- Draft/Ordered/Received/Cancelled
    PaymentStatus   TEXT NOT NULL DEFAULT 'Unpaid',     -- Unpaid/Partial/Paid
    TotalAmount     REAL NOT NULL DEFAULT 0,
    AmountPaid      REAL NOT NULL DEFAULT 0,
    Notes           TEXT,
    -- GST fields (added for GST Filing feature - snapshot at time of entry,
    -- same pattern as Sales below). Purchases recorded before this feature
    -- shipped keep TaxableAmount/tax columns at their 0 default - they
    -- simply aren't counted in the GSTR-3B "ITC per our records" figure.
    SupplierGSTIN   TEXT,
    SupplierStateCode TEXT,               -- derived from SupplierGSTIN's first 2 digits at entry time
    IsInterState    INTEGER NOT NULL DEFAULT 0,   -- 1 = IGST applies, 0 = CGST+SGST applies
    TaxableAmount   REAL NOT NULL DEFAULT 0,
    CGSTAmount      REAL NOT NULL DEFAULT 0,
    SGSTAmount      REAL NOT NULL DEFAULT 0,
    IGSTAmount      REAL NOT NULL DEFAULT 0,
    RoundOff        REAL NOT NULL DEFAULT 0,
    ReverseCharge   INTEGER NOT NULL DEFAULT 0,
    ITCEligible     INTEGER NOT NULL DEFAULT 1,   -- 0 = blocked/ineligible credit (Sec 17(5) etc.), excluded from ITC totals
    FOREIGN KEY (SupplierID) REFERENCES Suppliers(SupplierID)
);

CREATE TABLE IF NOT EXISTS PurchaseLines (
    LineID          INTEGER PRIMARY KEY AUTOINCREMENT,
    PurchaseID      INTEGER NOT NULL,
    ProductID       INTEGER NOT NULL,
    Qty             REAL NOT NULL,
    UnitCost        REAL NOT NULL,
    LineTotal       REAL NOT NULL,
    -- GST fields (snapshot at time of purchase, mirrors SalesLines)
    HSNCode         TEXT,
    GSTRate         REAL NOT NULL DEFAULT 0,
    TaxableValue    REAL NOT NULL DEFAULT 0,
    CGSTRate        REAL NOT NULL DEFAULT 0,
    CGSTAmount      REAL NOT NULL DEFAULT 0,
    SGSTRate        REAL NOT NULL DEFAULT 0,
    SGSTAmount      REAL NOT NULL DEFAULT 0,
    IGSTRate        REAL NOT NULL DEFAULT 0,
    IGSTAmount      REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (PurchaseID) REFERENCES Purchases(PurchaseID) ON DELETE CASCADE,
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);

-- ---------------------------------------------------------------------
-- Sales (Outbound)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Sales (
    SaleID          INTEGER PRIMARY KEY AUTOINCREMENT,
    InvoiceNumber   TEXT NOT NULL UNIQUE,
    CustomerID      INTEGER NOT NULL,
    SaleDate        TEXT NOT NULL,
    Status          TEXT NOT NULL DEFAULT 'Completed',  -- Draft/Completed/Cancelled
    PaymentStatus   TEXT NOT NULL DEFAULT 'Unpaid',      -- Unpaid/Partial/Paid
    PaymentDueDate  TEXT,
    TotalAmount     REAL NOT NULL DEFAULT 0,
    AmountReceived  REAL NOT NULL DEFAULT 0,
    Notes           TEXT,
    -- GST invoice fields
    PlaceOfSupplyState     TEXT,
    PlaceOfSupplyStateCode TEXT,
    IsInterState           INTEGER NOT NULL DEFAULT 0,   -- 1 = IGST applies, 0 = CGST+SGST applies
    TaxableAmount           REAL NOT NULL DEFAULT 0,
    CGSTAmount              REAL NOT NULL DEFAULT 0,
    SGSTAmount              REAL NOT NULL DEFAULT 0,
    IGSTAmount              REAL NOT NULL DEFAULT 0,
    RoundOff                REAL NOT NULL DEFAULT 0,
    ReverseCharge           INTEGER NOT NULL DEFAULT 0,
    EmployeeID              INTEGER,  -- optional: the salesperson this sale is against, when it's
                                       -- being sold from stock already issued to them that day (see
                                       -- SaleStockIssueLinks) rather than a plain counter/warehouse sale
    CashAmount              REAL NOT NULL DEFAULT 0,  -- portion of AmountReceived collected as cash
    BankAmount              REAL NOT NULL DEFAULT 0,  -- portion of AmountReceived collected via bank/UPI/card
                                                       -- (CashAmount + BankAmount should equal AmountReceived)
    -- Set once, automatically, the moment this Sale is first created (see
    -- create_sale() in app.py) - NEVER touched again on a later edit, unlike
    -- SaleDate which the salesperson can pick/backdate freely. Stored in IST
    -- (via _now_ist()), 'YYYY-MM-DD HH:MM:SS' - NULL for any Sale created
    -- before this column existed; that history genuinely isn't recorded
    -- anywhere and was never backfilled with a guessed value.
    CreatedAt               TEXT,
    Latitude                REAL,  -- device GPS captured when the sale was last saved with a fix (NULL = none);
    Longitude               REAL,  -- shown with a Google Maps link on the invoice. See log_sale_location().
    SignedBillPath          TEXT,  -- file name (under <DATA_DIR>/signed_bills/) of the customer-signed paper bill photo
    SignedBillUploadedAt    TEXT,  -- IST 'YYYY-MM-DD HH:MM:SS'
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID)
);

-- Tracks exactly how much of a Sale's line quantity was credited against a
-- specific StockIssueLines row's QtySold (rather than deducted fresh from
-- warehouse stock), so editing or re-crediting that Sale can precisely
-- reverse the earlier credit before reapplying. One Sale can span multiple
-- StockIssueLines rows (multiple products), and in principle multiple Sales
-- can credit the same StockIssueLines row over the course of a day.
CREATE TABLE IF NOT EXISTS SaleStockIssueLinks (
    LinkID            INTEGER PRIMARY KEY AUTOINCREMENT,
    SaleID            INTEGER NOT NULL,
    StockIssueLineID  INTEGER NOT NULL,
    QtyApplied        REAL NOT NULL,
    DiscountApplied   REAL NOT NULL DEFAULT 0,  -- proportional discount credited to StockIssueLines.DiscountAmount
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID),
    FOREIGN KEY (StockIssueLineID) REFERENCES StockIssueLines(LineID)
);

CREATE TABLE IF NOT EXISTS SalesLines (
    LineID          INTEGER PRIMARY KEY AUTOINCREMENT,
    SaleID          INTEGER NOT NULL,
    ProductID       INTEGER NOT NULL,
    Qty             REAL NOT NULL,
    UnitPrice       REAL NOT NULL,
    DiscountAmount  REAL NOT NULL DEFAULT 0,  -- flat Rs discount off this line's (Qty x UnitPrice), before GST
    LineTotal       REAL NOT NULL,
    -- GST invoice fields (snapshot at time of sale, product master may change later)
    HSNCode         TEXT,
    GSTRate         REAL NOT NULL DEFAULT 0,
    TaxableValue    REAL NOT NULL DEFAULT 0,
    CGSTRate        REAL NOT NULL DEFAULT 0,
    CGSTAmount      REAL NOT NULL DEFAULT 0,
    SGSTRate        REAL NOT NULL DEFAULT 0,
    SGSTAmount      REAL NOT NULL DEFAULT 0,
    IGSTRate        REAL NOT NULL DEFAULT 0,
    IGSTAmount      REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID) ON DELETE CASCADE,
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);

-- ---------------------------------------------------------------------
-- Inventory ledger (source of truth for current stock)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS InventoryTransactions (
    TransactionID   INTEGER PRIMARY KEY AUTOINCREMENT,
    ProductID       INTEGER NOT NULL,
    TransactionDate TEXT NOT NULL,
    TransactionType TEXT NOT NULL,   -- Purchase / Sale / Adjustment-In / Adjustment-Out / Return-In / Return-Out
    QtyChange       REAL NOT NULL,   -- positive = stock in, negative = stock out
    RefType         TEXT,            -- Purchase / Sale / Manual
    RefID           INTEGER,
    Notes           TEXT,
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);

-- ---------------------------------------------------------------------
-- Operating expenses
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Expenses (
    ExpenseID       INTEGER PRIMARY KEY AUTOINCREMENT,
    ExpenseDate     TEXT NOT NULL,
    Category        TEXT NOT NULL,   -- Rent/Utilities/Office/Fuel/Toll/Loading-Unloading/Misc/Other
    VehicleID       INTEGER,
    Amount          REAL NOT NULL,
    PaymentMode     TEXT,            -- Cash/Bank/UPI/Cheque
    PaidTo          TEXT,
    Description     TEXT,
    FOREIGN KEY (VehicleID) REFERENCES Vehicles(VehicleID)
);

-- ---------------------------------------------------------------------
-- Vehicle maintenance schedule
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS VehicleMaintenance (
    MaintenanceID   INTEGER PRIMARY KEY AUTOINCREMENT,
    VehicleID       INTEGER NOT NULL,
    ServiceType     TEXT NOT NULL,   -- Oil Change/Tyre/General Service/Repair/Insurance Renewal/Permit Renewal/PUC/Fitness
    ServiceDate     TEXT,
    Odometer        REAL,
    NextDueDate     TEXT,
    NextDueOdometer REAL,
    Cost            REAL NOT NULL DEFAULT 0,
    ServiceCenter   TEXT,
    Status          TEXT NOT NULL DEFAULT 'Completed',  -- Scheduled/Completed/Overdue
    Notes           TEXT,
    FOREIGN KEY (VehicleID) REFERENCES Vehicles(VehicleID)
);

-- ---------------------------------------------------------------------
-- Salary payments (monthly schedule)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS SalaryPayments (
    PaymentID       INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID      INTEGER NOT NULL,
    SalaryYear      INTEGER NOT NULL,
    SalaryMonth     INTEGER NOT NULL,   -- 1-12
    GrossSalary     REAL NOT NULL DEFAULT 0,  -- MonthlySalary snapshot, before LOP deduction
    LOPDays         REAL NOT NULL DEFAULT 0,  -- loss-of-pay days applied (0 if attendance not recorded that month)
    BasicAmount     REAL NOT NULL,             -- GrossSalary minus LOP-day deduction
    Bonus           REAL NOT NULL DEFAULT 0,
    Deductions      REAL NOT NULL DEFAULT 0,
    AdvanceDeducted REAL NOT NULL DEFAULT 0,
    NetPayable      REAL NOT NULL,
    Status          TEXT NOT NULL DEFAULT 'Pending',   -- Pending/Paid
    PaymentDate     TEXT,
    PaymentMode     TEXT,
    Notes           TEXT,
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID),
    UNIQUE (EmployeeID, SalaryYear, SalaryMonth)
);

-- ---------------------------------------------------------------------
-- Advance payments to employees
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS AdvancePayments (
    AdvanceID           INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID          INTEGER NOT NULL,
    AdvanceDate         TEXT NOT NULL,
    Amount              REAL NOT NULL,
    Reason              TEXT,
    RepaymentMonths     INTEGER NOT NULL DEFAULT 1,
    MonthlyDeduction    REAL NOT NULL DEFAULT 0,
    BalanceRemaining    REAL NOT NULL,
    Status              TEXT NOT NULL DEFAULT 'Active',  -- Active/Closed
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID)
);

-- ---------------------------------------------------------------------
-- File attachments (generic, works for any module)
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Attachments (
    AttachmentID    INTEGER PRIMARY KEY AUTOINCREMENT,
    ModuleName      TEXT NOT NULL,     -- 'Employee' / 'Advance' / 'Vehicle' / 'Purchase' / 'Expense'
    RecordID        INTEGER NOT NULL,
    FileName        TEXT NOT NULL,     -- original filename shown to the user
    StoredPath      TEXT NOT NULL,     -- path on disk relative to the uploads folder
    FileSize        INTEGER NOT NULL DEFAULT 0,
    ContentType     TEXT,
    UploadedAt      TEXT NOT NULL,
    Notes           TEXT
);
CREATE INDEX IF NOT EXISTS idx_attachments_lookup ON Attachments(ModuleName, RecordID);

-- ---------------------------------------------------------------------
-- Customizable (admin-defined) custom fields, for any module
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS CustomFieldDefinitions (
    FieldID         INTEGER PRIMARY KEY AUTOINCREMENT,
    ModuleName      TEXT NOT NULL,
    FieldLabel      TEXT NOT NULL,
    FieldKey        TEXT NOT NULL,      -- slug used internally, unique per module
    FieldType       TEXT NOT NULL DEFAULT 'text',  -- text / number / date / dropdown / checkbox / attachment
    DropdownOptions TEXT,               -- comma-separated options, only used when FieldType='dropdown'
    DisplayOrder    INTEGER NOT NULL DEFAULT 0,
    Active          INTEGER NOT NULL DEFAULT 1,
    UNIQUE (ModuleName, FieldKey)
);

CREATE TABLE IF NOT EXISTS CustomFieldValues (
    ValueID         INTEGER PRIMARY KEY AUTOINCREMENT,
    FieldID         INTEGER NOT NULL,
    RecordID        INTEGER NOT NULL,
    ValueText       TEXT,
    FOREIGN KEY (FieldID) REFERENCES CustomFieldDefinitions(FieldID) ON DELETE CASCADE,
    UNIQUE (FieldID, RecordID)
);
CREATE INDEX IF NOT EXISTS idx_customvalues_record ON CustomFieldValues(FieldID, RecordID);

-- ---------------------------------------------------------------------
-- Dashboard widget show/hide + order preference
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS DashboardWidgets (
    WidgetKey       TEXT PRIMARY KEY,
    Visible         INTEGER NOT NULL DEFAULT 1,
    DisplayOrder    INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------------
-- Per-module list view column show/hide + order preference
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ListViewColumns (
    ModuleName      TEXT NOT NULL,
    ColumnKey       TEXT NOT NULL,      -- base field key, or 'custom:<FieldID>' for a custom field
    Visible         INTEGER NOT NULL DEFAULT 1,
    DisplayOrder    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ModuleName, ColumnKey)
);

-- Admin-customizable visibility/placement for form fields (as opposed to
-- ListViewColumns above, which is for list/report tables). Same shape,
-- separate table so the two customizations never collide on key names.
CREATE TABLE IF NOT EXISTS FormFieldLayout (
    ModuleName      TEXT NOT NULL,      -- e.g. 'SaleFormHeader', 'SaleFormLine'
    FieldKey        TEXT NOT NULL,
    Visible         INTEGER NOT NULL DEFAULT 1,
    DisplayOrder    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ModuleName, FieldKey)
);

-- ---------------------------------------------------------------------
-- Stock Issue change log - who created/edited each Stock Issue's product
-- lines and when, with the actual before/after value for each change.
-- Deliberately does NOT cover Reconcile/Approve/Delete - those already have
-- their own visible trail (Status/ReviewStatus badges, the Reconciled
-- fields themselves) and weren't asked for here.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS StockIssueAuditLog (
    LogID           INTEGER PRIMARY KEY AUTOINCREMENT,
    IssueID         INTEGER NOT NULL,
    UserID          INTEGER,
    Username        TEXT,               -- captured at log time so history reads correctly even if the login is later renamed/deleted
    Action          TEXT NOT NULL,      -- 'Created' / 'Line Added' / 'Line Updated'
    FieldName       TEXT,
    OldValue        TEXT,
    NewValue        TEXT,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (IssueID) REFERENCES StockIssues(IssueID)
);

-- ---------------------------------------------------------------------
-- Field Location Tracking
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS LocationLogs (
    LogID           INTEGER PRIMARY KEY AUTOINCREMENT,
    UserID          INTEGER NOT NULL,
    EmployeeID      INTEGER,               -- the salesperson this user is linked to, if any
    Role            TEXT NOT NULL,
    Latitude        REAL NOT NULL,
    Longitude       REAL NOT NULL,
    Accuracy        REAL,                  -- meters, as reported by the device's GPS/network location
    RecordedAt      TEXT NOT NULL,         -- server timestamp, 'YYYY-MM-DD HH:MM:SS'
    RecordedDate    TEXT NOT NULL,         -- 'YYYY-MM-DD', for fast per-day filtering
    -- NULL/NULL for an ordinary periodic ping. RefType='Sale'/RefID=<SaleID> for a location
    -- captured at the moment a Sale was saved (any role, best-effort - see log_sale_location()
    -- in app.py) - shown as its own marker style on the Location Tracking map, distinct from
    -- the routine trail, so a sale's location can be eyeballed against the rest of that day's
    -- movement.
    RefType         TEXT,
    RefID           INTEGER,
    FOREIGN KEY (UserID) REFERENCES Users(UserID),
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID)
);

-- Permanent audit trail of every time a tracked-role user accepted the
-- location-tracking consent screen (required at every login - see
-- require_login()/location_consent() in app.py). Never deleted or updated;
-- proof of "who agreed, and when" independent of the session flag that
-- actually gates navigation.
CREATE TABLE IF NOT EXISTS LocationConsentLog (
    ConsentID       INTEGER PRIMARY KEY AUTOINCREMENT,
    UserID          INTEGER NOT NULL,
    ConsentedAt     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (UserID) REFERENCES Users(UserID)
);

-- One Visit Plan per salesperson per day (Admin/Manager-built "who should
-- this rep visit today") - shown as guide pins on the Location Tracking map,
-- next to the routine ping trail and sale markers. See VisitPlanStops for
-- the actual places.
CREATE TABLE IF NOT EXISTS VisitPlans (
    VisitPlanID         INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID          INTEGER NOT NULL,
    VisitDate           TEXT NOT NULL,
    CreatedByUserID     INTEGER,
    CreatedByUsername   TEXT,
    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (EmployeeID, VisitDate),
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID)
);

-- One stop on a Visit Plan - either an existing Customer (CustomerID set;
-- its location/name always comes live from the Customers table, so a later
-- correction there is reflected automatically) or a one-off ad-hoc stop
-- (CustomerID NULL; its own StopName/Latitude/Longitude carry the place,
-- since there's no Customer record to join to).
CREATE TABLE IF NOT EXISTS VisitPlanStops (
    StopID              INTEGER PRIMARY KEY AUTOINCREMENT,
    VisitPlanID         INTEGER NOT NULL,
    CustomerID          INTEGER,              -- NULL for an ad-hoc stop
    StopName            TEXT,                 -- required (in app.py) only when CustomerID IS NULL
    Latitude            REAL,                 -- required (in app.py) only when CustomerID IS NULL
    Longitude           REAL,
    SortOrder           INTEGER NOT NULL DEFAULT 0,
    VisitedAt            TEXT,                -- NULL until marked visited
    VisitedByUserID      INTEGER,
    VisitedByUsername    TEXT,
    -- How far (meters) the rep's device was from this stop's location at the moment they marked
    -- it visited (the geofence check - see visit_plan_stop_toggle()). NULL when an Admin/Manager
    -- marked it on someone else's behalf (no location claim to check), or while pending.
    VisitedDistanceMeters REAL,
    Notes               TEXT,
    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (VisitPlanID) REFERENCES VisitPlans(VisitPlanID) ON DELETE CASCADE,
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID)
);

-- A named, reusable list of stops an Admin/Manager can save from one day's
-- Visit Plan and apply again to any employee/date later (e.g. a recurring
-- weekly route) - not tied to the employee/date it was saved from. See
-- VisitPlanTemplateStops for the actual places.
CREATE TABLE IF NOT EXISTS VisitPlanTemplates (
    TemplateID          INTEGER PRIMARY KEY AUTOINCREMENT,
    Name                TEXT NOT NULL,
    CreatedByUserID     INTEGER,
    CreatedByUsername   TEXT,
    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One stop on a template - same CustomerID-vs-ad-hoc shape as
-- VisitPlanStops, minus the per-plan visited-state columns, which don't
-- make sense on a reusable template.
CREATE TABLE IF NOT EXISTS VisitPlanTemplateStops (
    TemplateStopID      INTEGER PRIMARY KEY AUTOINCREMENT,
    TemplateID          INTEGER NOT NULL,
    CustomerID          INTEGER,              -- NULL for an ad-hoc stop
    StopName            TEXT,
    Latitude            REAL,
    Longitude           REAL,
    SortOrder           INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (TemplateID) REFERENCES VisitPlanTemplates(TemplateID) ON DELETE CASCADE,
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID)
);

-- One row per payment reminder sent from Accounts Receivable, whether aimed at a single
-- invoice (SaleID set) or a customer's whole outstanding balance (SaleID NULL) - see
-- ar_remind() and get_ar_reminder_flags() in app.py. Channel is 'Call' or 'WhatsApp' today
-- (both just open the device's own dialer/WhatsApp - nothing is sent automatically); an
-- automated SMS/voice-call channel would slot in here as another Channel value once a
-- provider is chosen, without a schema change.
CREATE TABLE IF NOT EXISTS ARReminderLog (
    ReminderLogID       INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID          INTEGER NOT NULL,
    SaleID              INTEGER,              -- NULL = reminder was for the whole account, not one invoice
    Channel             TEXT NOT NULL,        -- 'Call' or 'WhatsApp'
    SentByUserID        INTEGER,
    SentByUsername       TEXT,
    SentAt              TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID)
);

-- Free-text follow-up notes a collector leaves against an AR invoice/customer.
CREATE TABLE IF NOT EXISTS CustomerDuplicateReviews (
    ReviewID            INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID          INTEGER NOT NULL,     -- the customer whose sale location triggered the match
    MatchedCustomerID   INTEGER NOT NULL,
    SaleID              INTEGER,
    DistanceMeters      REAL,
    MatchedTerm         TEXT,
    MatchReason         TEXT,                 -- location_name / phone / phone+location_name
    Status              TEXT NOT NULL DEFAULT 'pending',   -- pending / merged / dismissed
    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
    FOREIGN KEY (MatchedCustomerID) REFERENCES Customers(CustomerID)
);
CREATE INDEX IF NOT EXISTS idx_custdupreview_status ON CustomerDuplicateReviews(Status);

CREATE TABLE IF NOT EXISTS ARReminderNotes (
    NoteID              INTEGER PRIMARY KEY AUTOINCREMENT,
    CustomerID          INTEGER NOT NULL,
    SaleID              INTEGER,              -- NULL = note on the whole account
    Note                TEXT NOT NULL,
    CreatedByUserID     INTEGER,
    CreatedByUsername   TEXT,
    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID)
);
CREATE INDEX IF NOT EXISTS idx_arremindernotes_customer ON ARReminderNotes(CustomerID);
CREATE INDEX IF NOT EXISTS idx_arremindernotes_sale ON ARReminderNotes(SaleID);

-- ---------------------------------------------------------------------
-- Employee Leave & Attendance
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS LeaveTypes (
    LeaveTypeID     INTEGER PRIMARY KEY AUTOINCREMENT,
    LeaveTypeName   TEXT NOT NULL,
    LeaveCode       TEXT NOT NULL,
    Active          INTEGER NOT NULL DEFAULT 1,
    DisplayOrder    INTEGER NOT NULL DEFAULT 0,
    -- Shared annual quota (days/year) for this leave type, applied to
    -- every employee alike. Set once here (Leave Types page) rather than
    -- per employee - as of the "shared quota" amendment, this column is
    -- the single source of truth for how many days of this leave type
    -- anyone gets per year.
    AnnualQuota     REAL NOT NULL DEFAULT 0
);

-- LEGACY / preserved for history only - this table is no longer read or
-- written by the app now that leave quotas are shared across all
-- employees (see LeaveTypes.AnnualQuota above). It is kept, not dropped,
-- so that anyone who had configured per-employee quotas before this
-- amendment doesn't lose that historical data; migrate_shared_leave_quota.py
-- reads from it once, to seed a sensible starting AnnualQuota per leave
-- type, and never touches it again.
CREATE TABLE IF NOT EXISTS EmployeeLeaveQuotas (
    QuotaID         INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID      INTEGER NOT NULL,
    LeaveTypeID     INTEGER NOT NULL,
    AnnualQuota     REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID) ON DELETE CASCADE,
    FOREIGN KEY (LeaveTypeID) REFERENCES LeaveTypes(LeaveTypeID) ON DELETE CASCADE,
    UNIQUE (EmployeeID, LeaveTypeID)
);

-- One row per employee per calendar month: a monthly attendance summary
-- (not a daily log) - present days, weekly-off/holiday days, and the
-- resulting Loss-of-Pay days, computed and locked in at save time from
-- the leave days entered below vs. that employee's remaining quota for
-- the year so far.
CREATE TABLE IF NOT EXISTS AttendanceMonthly (
    AttendanceID    INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID      INTEGER NOT NULL,
    AttYear         INTEGER NOT NULL,
    AttMonth        INTEGER NOT NULL,   -- 1-12
    DaysInMonth     REAL NOT NULL,
    PresentDays     REAL NOT NULL DEFAULT 0,
    WeeklyOffDays   REAL NOT NULL DEFAULT 0,
    LOPDays         REAL NOT NULL DEFAULT 0,   -- computed: unpaid days (absence beyond leave balance)
    Notes           TEXT,
    UpdatedAt       TEXT,
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID) ON DELETE CASCADE,
    UNIQUE (EmployeeID, AttYear, AttMonth)
);

-- Leave days taken per leave type within one AttendanceMonthly entry,
-- split into the portion covered by remaining quota (Paid) vs. the
-- portion beyond it (Unpaid, folded into the parent row's LOPDays).
CREATE TABLE IF NOT EXISTS AttendanceLeaveDetail (
    DetailID        INTEGER PRIMARY KEY AUTOINCREMENT,
    AttendanceID    INTEGER NOT NULL,
    LeaveTypeID     INTEGER NOT NULL,
    DaysTaken       REAL NOT NULL DEFAULT 0,
    PaidDays        REAL NOT NULL DEFAULT 0,
    UnpaidDays      REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (AttendanceID) REFERENCES AttendanceMonthly(AttendanceID) ON DELETE CASCADE,
    FOREIGN KEY (LeaveTypeID) REFERENCES LeaveTypes(LeaveTypeID) ON DELETE CASCADE,
    UNIQUE (AttendanceID, LeaveTypeID)
);
CREATE INDEX IF NOT EXISTS idx_attendance_emp ON AttendanceMonthly(EmployeeID, AttYear, AttMonth);
CREATE INDEX IF NOT EXISTS idx_attleave_att ON AttendanceLeaveDetail(AttendanceID);

-- =====================================================================
-- GST Filing (GSTR-1 / GSTR-2B / GSTR-3B reference reports + reminders)
-- =====================================================================
-- GSTR-1 and GSTR-3B outward-supply figures are COMPUTED on the fly from
-- Sales/SalesLines (and Purchases/PurchaseLines for the ITC side) - there
-- is no stored table for them, so there's nothing to migrate/lose for
-- those. The tables below exist only for the two things that must be
-- captured or remembered: an uploaded GSTR-2B Excel file and its parsed
-- totals, and a log of reminder emails already sent (so the same due
-- date doesn't get emailed twice).

-- One row per GSTR-2B Excel file uploaded for a return period. Re-uploading
-- for the same period adds another row rather than overwriting - the most
-- recent successfully-parsed upload for a period is what the app uses for
-- reconciliation, and older uploads stay available for reference.
CREATE TABLE IF NOT EXISTS Gstr2bUploads (
    UploadID        INTEGER PRIMARY KEY AUTOINCREMENT,
    Period          TEXT NOT NULL,             -- 'YYYY-MM' - the return period this GSTR-2B statement covers
    FileName        TEXT NOT NULL,
    StoredPath      TEXT NOT NULL,             -- relative path under uploads/, same convention as Attachments
    UploadedAt      TEXT NOT NULL,
    ParseStatus     TEXT NOT NULL DEFAULT 'Pending',  -- Pending/Parsed/Failed
    ParseMessage    TEXT,                      -- human-readable detail, especially on Failed
    ITCIntegrated   REAL NOT NULL DEFAULT 0,   -- IGST available as per this GSTR-2B
    ITCCentral      REAL NOT NULL DEFAULT 0,   -- CGST available
    ITCState        REAL NOT NULL DEFAULT 0,   -- SGST/UTGST available
    ITCCess         REAL NOT NULL DEFAULT 0,
    RecordCount     INTEGER NOT NULL DEFAULT 0 -- number of B2B/CDNR/etc. line records the parser found
);
CREATE INDEX IF NOT EXISTS idx_gstr2b_period ON Gstr2bUploads(Period);

-- One row per reminder actually sent (email or in-app acknowledgement),
-- so the background reminder check never sends the same due date twice.
CREATE TABLE IF NOT EXISTS GstReminderLog (
    LogID           INTEGER PRIMARY KEY AUTOINCREMENT,
    ReturnType      TEXT NOT NULL,   -- 'GSTR-1' / 'GSTR-3B' / 'GSTR-2B' / 'PMT-06'
    Period          TEXT NOT NULL,   -- 'YYYY-MM'
    DueDate         TEXT NOT NULL,   -- ISO date the reminder was for
    SentAt          TEXT NOT NULL,
    Recipients      TEXT,
    UNIQUE (ReturnType, Period, DueDate)
);

-- =====================================================================
-- Purchase import from vendor files (e.g. an SO/Delivery Details export
-- from a supplier's own system) - remembers which of a supplier's
-- material codes maps to which of our Products, so re-uploading a file
-- from the same supplier auto-matches next time.
-- =====================================================================
CREATE TABLE IF NOT EXISTS SupplierProductMap (
    MapID           INTEGER PRIMARY KEY AUTOINCREMENT,
    SupplierID      INTEGER NOT NULL,
    VendorCode      TEXT NOT NULL,   -- the supplier's own material/item code for this product
    VendorName      TEXT,            -- the supplier's own material description, for reference
    ProductID       INTEGER NOT NULL,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (SupplierID) REFERENCES Suppliers(SupplierID),
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID),
    UNIQUE (SupplierID, VendorCode)
);

-- =====================================================================
-- Stock Issues (van/route sales) - issue a batch of stock to a
-- salesperson (an existing Employee) in the morning, then reconcile at
-- day's end: how much of each product actually sold, how much came
-- back, and how much cash was collected. Deliberately kept separate
-- from Sales/SalesLines/GST - this is a same-day custody/cash-tally
-- tool for route/van salespeople, not itself a GST-invoiced sale.
-- =====================================================================
CREATE TABLE IF NOT EXISTS StockIssues (
    IssueID         INTEGER PRIMARY KEY AUTOINCREMENT,
    IssueNumber     TEXT UNIQUE,   -- e.g. 'SI/2026-27/0001' - allocated once at creation (next_stock_issue_number()),
                                   -- NULL only for rows that predate this column (backfilled by migration)
    EmployeeID      INTEGER NOT NULL,           -- the salesperson stock was issued to
    IssueDate       TEXT NOT NULL,
    Status          TEXT NOT NULL DEFAULT 'Issued',  -- Issued (out with salesperson) / Reconciled (day closed out)
    CashCollected   REAL,                        -- filled in at reconciliation (cumulative, incl. later due collections) = CashAmount + BankAmount
    CashAmount      REAL NOT NULL DEFAULT 0,      -- breakdown of CashCollected: physical cash portion
    BankAmount      REAL NOT NULL DEFAULT 0,      -- breakdown of CashCollected: bank/UPI/transfer portion
    ExpectedAmount  REAL,                         -- SUM(QtySold*UnitPrice - DiscountAmount) across lines, filled in at reconciliation
    Discrepancy     REAL,                         -- CashCollected - ExpectedAmount (negative = short)
    AmountDue       REAL NOT NULL DEFAULT 0,      -- outstanding balance still owed by the salesperson/customer
    PaymentStatus   TEXT NOT NULL DEFAULT 'Paid', -- Paid / Partial / Unpaid — derived from AmountDue at reconcile/collect-due time
    SchemeAmount    REAL NOT NULL DEFAULT 0,      -- SUM(DiscountAmount + QtyFree*UnitPrice) - value given away, claimable back from the company
    ClaimStatus     TEXT NOT NULL DEFAULT 'Not Claimed', -- Not Claimed / Claimed / Received - status of the scheme-claim-back-from-company
    ClaimedAt       TEXT,
    ClaimedAmount   REAL,
    ReceivedAt      TEXT,
    ReceivedAmount  REAL,
    ClaimNotes      TEXT,
    ReconciledAt    TEXT,
    Notes           TEXT,
    SaleID          INTEGER,   -- the GST Sale auto-created from this issue's sold units at reconciliation,
                               -- billed to the system "Unassigned" customer until reassigned (NULL until
                               -- reconciled, and can become NULL again if that Sale is later fully split
                               -- across other customers via Reassign)
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    ReviewStatus    TEXT NOT NULL DEFAULT 'Reviewed', -- 'Reviewed' (normal) / 'Pending' (auto-created behind a
                                                       -- salesperson's Sales-tab entry; must be approved by a
                                                       -- Manager/Admin before this issue can be reconciled)
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID),
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID)
);

-- StockIssueLines.SchemeClaimAmount: the actual Rs amount claimable back from
-- the company for this line's scheme (entered directly, not derived from
-- Qty Free x Unit Price - a company's scheme reimbursement rate need not
-- match the line's retail price). This is what StockIssues.SchemeAmount
-- (and the Claimed/Received claim workflow) is now built from. Qty Free
-- and Discount Rs remain separate: Qty Free still reduces stock as a
-- giveaway, and Discount Rs is a real margin reduction (already reflected
-- in Expected Amount / the linked Sale's revenue) - neither is
-- company-claimable on its own.
CREATE TABLE IF NOT EXISTS StockIssueLines (
    LineID          INTEGER PRIMARY KEY AUTOINCREMENT,
    IssueID         INTEGER NOT NULL,
    ProductID       INTEGER NOT NULL,
    QtyIssued       REAL NOT NULL,
    UnitPrice       REAL NOT NULL,               -- selling price snapshot at issue time, used for expected cash
    QtySold         REAL,                         -- filled in at reconciliation (units sold, at full or discounted price)
    QtyReturned     REAL,                         -- filled in at reconciliation
    QtyFree         REAL NOT NULL DEFAULT 0,      -- filled in at reconciliation - units given away free under a scheme (zero revenue)
    DiscountAmount  REAL NOT NULL DEFAULT 0,      -- filled in at reconciliation - total discount given on this line's QtySold (real margin reduction, NOT claimable)
    SchemeClaimAmount REAL NOT NULL DEFAULT 0,    -- filled in at reconciliation - Rs amount actually claimable from the company for this line's scheme
    LineComments    TEXT,                         -- filled in at reconciliation - free text (why discounted/free, scheme name, etc.)
    FOREIGN KEY (IssueID) REFERENCES StockIssues(IssueID) ON DELETE CASCADE,
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);

-- One row per cash collection against a Stock Issue's outstanding AmountDue,
-- so a due balance can be settled over several days rather than only at the
-- moment of reconciliation - keeps a full audit trail of when/how much came in.
CREATE TABLE IF NOT EXISTS StockIssueDuePayments (
    PaymentID       INTEGER PRIMARY KEY AUTOINCREMENT,
    IssueID         INTEGER NOT NULL,
    PaymentDate     TEXT NOT NULL,
    Amount          REAL NOT NULL,
    Notes           TEXT,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (IssueID) REFERENCES StockIssues(IssueID) ON DELETE CASCADE
);

-- One row per cash/bank collection recorded against a direct office Sale's
-- outstanding balance (Accounts Receivable "Record Payment") - mirrors
-- StockIssueDuePayments above but for Sales, so a partial/late payment on
-- an invoice can be logged with its own date/method/notes and built up into
-- a full audit trail (and a customer ledger/statement of account), instead
-- of only ever overwriting Sales.AmountReceived with one lump figure.
CREATE TABLE IF NOT EXISTS SalePayments (
    PaymentID       INTEGER PRIMARY KEY AUTOINCREMENT,
    SaleID          INTEGER NOT NULL,
    PaymentDate     TEXT NOT NULL,
    Amount          REAL NOT NULL,
    PaymentMethod   TEXT,
    Notes           TEXT,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_salepayments_sale ON SalePayments(SaleID);

-- =====================================================================
-- Login (individual staff accounts)
-- =====================================================================
-- One row per person who can log in. Passwords are never stored in
-- plain text - PasswordHash holds a salted hash (werkzeug's
-- generate_password_hash). Role is one of 'Staff', 'Supervisor', 'Manager'
-- or 'Admin' (increasing seniority). Only "Admin" can manage other users,
-- reset passwords, and configure Access Control; what the other three
-- roles can see is governed by RoleTabPermissions below, which an Admin
-- sets from Settings > Access Control. Active=0 blocks login without
-- deleting the account or its history.
CREATE TABLE IF NOT EXISTS Users (
    UserID          INTEGER PRIMARY KEY AUTOINCREMENT,
    Username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    PasswordHash    TEXT NOT NULL,
    FullName        TEXT,
    Role            TEXT NOT NULL DEFAULT 'Staff',   -- 'Staff', 'Supervisor', 'Manager', or 'Admin'
    Active          INTEGER NOT NULL DEFAULT 1,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    LastLoginAt     TEXT,
    EmployeeID      INTEGER,   -- links this login to an Employee record so the Sales form can
                               -- auto-pick/lock the Salesperson to whoever is logged in
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID)
);

-- Access Control: which sidebar tabs each non-Admin role can see/use.
-- 'Admin' is intentionally never stored here - it always has access to
-- everything and isn't configurable away. One row per (Role, TabKey) that
-- IS granted; a missing row means "not allowed". TabKey values are the
-- app's own internal tab identifiers (see ACCESS_TABS in app.py), not
-- table/route names, so this survives routes being renamed.
CREATE TABLE IF NOT EXISTS RoleTabPermissions (
    Role            TEXT NOT NULL,
    TabKey          TEXT NOT NULL,
    Allowed         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (Role, TabKey)
);

-- Sales targets to drive the distributor's business: set per Employee
-- (required) x Product (optional - NULL means the target applies across
-- all products for that employee) x calendar Month. Week/day/MTD/WTD
-- analysis is derived from these month-level targets by pro-rating
-- across the days in that month, rather than storing a separate row per
-- week/day - one Target row per Employee+Product+Month is the unit of
-- data entry; the Targets tab breaks it down for viewing.
CREATE TABLE IF NOT EXISTS Targets (
    TargetID            INTEGER PRIMARY KEY AUTOINCREMENT,
    EmployeeID           INTEGER NOT NULL,
    ProductID             INTEGER,                  -- NULL = applies across all products for this employee/month
    TargetYear           INTEGER NOT NULL,
    TargetMonth           INTEGER NOT NULL,          -- 1-12
    QtySoldTarget          REAL NOT NULL DEFAULT 0,
    SalesValueTarget        REAL NOT NULL DEFAULT 0,  -- Rs; compared against both Expected Amount and Cash Collected actuals
    DiscountCapAmount        REAL NOT NULL DEFAULT 0, -- Rs; fixed ceiling for the month regardless of qty sold
    DiscountCapRatePerUnit    REAL NOT NULL DEFAULT 0, -- Rs/unit; effective allowed = rate x actual qty sold, shown alongside the fixed cap
    BaseIncentiveAmount       REAL NOT NULL DEFAULT 0,  -- Rs; multiplied by the matching over-achievement bucket's multiplier (see TargetIncentiveBuckets)
    Notes                TEXT,
    CreatedAt            TEXT NOT NULL DEFAULT (datetime('now')),
    UpdatedAt            TEXT,
    FOREIGN KEY (EmployeeID) REFERENCES Employees(EmployeeID),
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID)
);

-- Over-achievement incentive buckets for one Target: if Qty Sold achievement
-- (actual / QtySoldTarget x 100) reaches a bucket's AchievementPct threshold,
-- that bucket's Multiplier applies to BaseIncentiveAmount - the highest
-- threshold met wins (buckets are evaluated sorted descending by
-- AchievementPct). No bucket met at all means no incentive (multiplier 0),
-- so a 100%->1.0x bucket is normally the baseline row. Fully editable per
-- Target, e.g. 100%->1.0x, 110%->1.1x, 125%->1.25x.
CREATE TABLE IF NOT EXISTS TargetIncentiveBuckets (
    BucketID          INTEGER PRIMARY KEY AUTOINCREMENT,
    TargetID          INTEGER NOT NULL,
    AchievementPct    REAL NOT NULL,
    Multiplier        REAL NOT NULL,
    FOREIGN KEY (TargetID) REFERENCES Targets(TargetID) ON DELETE CASCADE
);

-- A snapshot taken right before an Admin permanently deletes a Sale (sale_delete()) - the
-- Sale/SalesLines rows themselves are gone after that, so this is the only record left of
-- what existed, who deleted it, and when. Deliberately NOT a foreign key to Sales (the whole
-- point is this row outlives the Sale it describes).
CREATE TABLE IF NOT EXISTS SaleEditLog (
    LogID               INTEGER PRIMARY KEY AUTOINCREMENT,
    SaleID              INTEGER NOT NULL,        -- no FK: history must survive a later sale deletion
    EditedByUserID      INTEGER,
    EditedByUsername    TEXT,
    EditedAt            TEXT NOT NULL,           -- IST
    EditReason          TEXT NOT NULL,
    IsReconciledOverride INTEGER NOT NULL DEFAULT 0,
    StockIssueID        INTEGER,
    ChangesJSON         TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS DeletedSalesLog (
    LogID           INTEGER PRIMARY KEY AUTOINCREMENT,
    SaleID          INTEGER NOT NULL,        -- the deleted Sale's original ID, for reference only
    InvoiceNumber   TEXT NOT NULL,
    CustomerName    TEXT,
    SaleDate        TEXT,
    EmployeeName    TEXT,                    -- salesperson on the sale, if any
    TotalAmount     REAL NOT NULL DEFAULT 0,
    LineCount       INTEGER NOT NULL DEFAULT 0,
    DeletedByUserID   INTEGER,
    DeletedByUsername TEXT,
    Reason          TEXT,                    -- why it was deleted, typed by whoever deleted it
    DeletedAt       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS Zones (
    ZoneID          INTEGER PRIMARY KEY AUTOINCREMENT,
    ZoneName        TEXT NOT NULL UNIQUE,
    Active          INTEGER NOT NULL DEFAULT 1,
    DisplayOrder    INTEGER NOT NULL DEFAULT 0
);

-- One row per "Sale"-type InventoryTransactions row (a Direct Sale - stock deducted straight
-- from the warehouse, beyond what was issued to a salesperson) so an Admin can review each one
-- and confirm it isn't a duplicate deduction. The stock deduction itself already happened when
-- the Sale was saved (this table is review-only, it never blocks or delays that) - see
-- migrate_direct_sale_reviews.py.
CREATE TABLE IF NOT EXISTS DirectSaleReviews (
    ReviewID        INTEGER PRIMARY KEY AUTOINCREMENT,
    TransactionID   INTEGER NOT NULL UNIQUE,
    ProductID       INTEGER NOT NULL,
    Status          TEXT NOT NULL DEFAULT 'Pending',   -- Pending / Confirmed / Flagged
    ReviewedByUserID INTEGER,
    ReviewedByUsername TEXT,
    ReviewedAt      TEXT,
    Notes           TEXT,
    CreatedAt       TEXT NOT NULL DEFAULT (datetime('now')),
    -- Which Stock Issue this direct-deducted quantity should be reconciled against, set
    -- (optionally) when an Admin confirms this row - see product_qty_sold_for_issue() in
    -- app.py for why this matters whenever a salesperson has more than one Stock Issue open
    -- on the same date: without an explicit choice, the system can't tell which issue's
    -- Qty Sold this sale's stock should count toward. NULL = not from any Stock Issue (a
    -- deliberate choice, or not yet decided).
    StockIssueID    INTEGER,
    FOREIGN KEY (TransactionID) REFERENCES InventoryTransactions(TransactionID),
    FOREIGN KEY (ProductID) REFERENCES Products(ProductID),
    FOREIGN KEY (StockIssueID) REFERENCES StockIssues(IssueID)
);

-- Inventory Recon: monthly audit cycles. Sign-off snapshots into inventory_recon_lines and
-- NEVER touches InventoryTransactions (staff still fix stock via inventory_adjust()).
-- period_end is NULL while a cycle is open (chosen at sign-off).
CREATE TABLE IF NOT EXISTS inventory_recon_cycles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    period_start  TEXT NOT NULL,
    period_end    TEXT,
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','signed_off')),
    signed_off_by INTEGER,
    signed_off_at TEXT,
    notes         TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (signed_off_by) REFERENCES Users(UserID)
);

CREATE TABLE IF NOT EXISTS inventory_recon_lines (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id      INTEGER NOT NULL,
    product_id    INTEGER NOT NULL,
    unit_cost     REAL NOT NULL DEFAULT 0,
    opening_qty   REAL NOT NULL DEFAULT 0, opening_val   REAL NOT NULL DEFAULT 0,
    purchased_qty REAL NOT NULL DEFAULT 0, purchased_val REAL NOT NULL DEFAULT 0,
    sold_qty      REAL NOT NULL DEFAULT 0, sold_val      REAL NOT NULL DEFAULT 0,
    adjusted_qty  REAL NOT NULL DEFAULT 0, adjusted_val  REAL NOT NULL DEFAULT 0,
    expected_qty  REAL NOT NULL DEFAULT 0, expected_val  REAL NOT NULL DEFAULT 0,
    physical_qty  REAL, physical_val  REAL,        -- NULL = not counted
    variance_qty  REAL, variance_val  REAL,
    remarks       TEXT,
    UNIQUE (cycle_id, product_id),
    FOREIGN KEY (cycle_id) REFERENCES inventory_recon_cycles(id) ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES Products(ProductID)
);

-- Immutability of signed-off cycles, enforced in the database itself.
CREATE TRIGGER IF NOT EXISTS trg_recon_cycle_locked BEFORE UPDATE ON inventory_recon_cycles
WHEN OLD.status = 'signed_off'
BEGIN SELECT RAISE(ABORT, 'signed-off recon cycle is immutable'); END;

CREATE TRIGGER IF NOT EXISTS trg_recon_cycle_nodelete BEFORE DELETE ON inventory_recon_cycles
WHEN OLD.status = 'signed_off'
BEGIN SELECT RAISE(ABORT, 'signed-off recon cycle is immutable'); END;

CREATE TRIGGER IF NOT EXISTS trg_recon_lines_locked_upd BEFORE UPDATE ON inventory_recon_lines
WHEN (SELECT status FROM inventory_recon_cycles WHERE id = OLD.cycle_id) = 'signed_off'
BEGIN SELECT RAISE(ABORT, 'signed-off recon cycle is immutable'); END;

CREATE TRIGGER IF NOT EXISTS trg_recon_lines_locked_del BEFORE DELETE ON inventory_recon_lines
WHEN (SELECT status FROM inventory_recon_cycles WHERE id = OLD.cycle_id) = 'signed_off'
BEGIN SELECT RAISE(ABORT, 'signed-off recon cycle is immutable'); END;

CREATE TRIGGER IF NOT EXISTS trg_recon_lines_locked_ins BEFORE INSERT ON inventory_recon_lines
WHEN (SELECT status FROM inventory_recon_cycles WHERE id = NEW.cycle_id) = 'signed_off'
BEGIN SELECT RAISE(ABORT, 'signed-off recon cycle is immutable'); END;

-- Tracks which migrate_*.py scripts (see run_migrations.py) have already
-- been applied to this database, so it's safe to run the migration runner
-- any time - already-applied ones (including everything that predates this
-- table, bootstrapped once by db.init_db()) are skipped automatically.
CREATE TABLE IF NOT EXISTS SchemaMigrations (
    Name        TEXT PRIMARY KEY,   -- script filename, e.g. 'migrate_zones.py'
    AppliedAt   TEXT NOT NULL DEFAULT (datetime('now')),
    Bootstrapped INTEGER NOT NULL DEFAULT 0  -- 1 = assumed already applied when this table was introduced, not actually executed by run_migrations.py
);

-- =====================================================================
-- Indexes
-- =====================================================================
-- NOTE: idx_customers_account_number/idx_customers_parent are NOT defined
-- here. This whole file is re-run (via executescript) on every db.init_db()
-- call, including against an already-existing production database where
-- CREATE TABLE IF NOT EXISTS is a no-op and a migration-introduced column
-- doesn't exist yet until its migrate_*.py script's ALTER TABLE actually
-- runs - an index statement here referencing that column would crash
-- init_db() itself on every deploy/startup until the migration catches up.
-- (The AccountNumber UNIQUE constraint above only applies on a genuinely
-- fresh install, where CREATE TABLE executes for real; migrate_customer_
-- accounts.py creates the equivalent index for every upgraded database.)
CREATE INDEX IF NOT EXISTS idx_invtx_product ON InventoryTransactions(ProductID);
CREATE INDEX IF NOT EXISTS idx_purchlines_purchase ON PurchaseLines(PurchaseID);
CREATE INDEX IF NOT EXISTS idx_saleslines_sale ON SalesLines(SaleID);
CREATE INDEX IF NOT EXISTS idx_maint_vehicle ON VehicleMaintenance(VehicleID);
CREATE INDEX IF NOT EXISTS idx_salary_emp ON SalaryPayments(EmployeeID);
CREATE INDEX IF NOT EXISTS idx_stockissuelines_issue ON StockIssueLines(IssueID);
CREATE INDEX IF NOT EXISTS idx_stockissues_emp ON StockIssues(EmployeeID, IssueDate);
CREATE INDEX IF NOT EXISTS idx_stockissueduepayments_issue ON StockIssueDuePayments(IssueID);
CREATE INDEX IF NOT EXISTS idx_advance_emp ON AdvancePayments(EmployeeID);
CREATE INDEX IF NOT EXISTS idx_targets_emp_month ON Targets(EmployeeID, TargetYear, TargetMonth);
CREATE INDEX IF NOT EXISTS idx_target_incentive_buckets_target ON TargetIncentiveBuckets(TargetID);
CREATE INDEX IF NOT EXISTS idx_saleeditlog_sale ON SaleEditLog(SaleID, EditedAt);
CREATE INDEX IF NOT EXISTS idx_deletedsaleslog_deletedat ON DeletedSalesLog(DeletedAt);
CREATE INDEX IF NOT EXISTS idx_locationlogs_user_date ON LocationLogs(UserID, RecordedDate);
CREATE INDEX IF NOT EXISTS idx_locationlogs_date ON LocationLogs(RecordedDate);
CREATE INDEX IF NOT EXISTS idx_stockissueauditlog_issue ON StockIssueAuditLog(IssueID, CreatedAt);
CREATE INDEX IF NOT EXISTS idx_directsalereviews_status ON DirectSaleReviews(Status);
CREATE INDEX IF NOT EXISTS idx_directsalereviews_product ON DirectSaleReviews(ProductID);
CREATE INDEX IF NOT EXISTS idx_visitplanstops_plan ON VisitPlanStops(VisitPlanID);
CREATE INDEX IF NOT EXISTS idx_visitplanstops_customer ON VisitPlanStops(CustomerID);
CREATE INDEX IF NOT EXISTS idx_visitplantemplatestops_template ON VisitPlanTemplateStops(TemplateID);
CREATE INDEX IF NOT EXISTS idx_visitplantemplatestops_customer ON VisitPlanTemplateStops(CustomerID);
CREATE INDEX IF NOT EXISTS idx_arreminderlog_customer ON ARReminderLog(CustomerID);
CREATE INDEX IF NOT EXISTS idx_arreminderlog_sale ON ARReminderLog(SaleID);
