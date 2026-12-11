# DataSentry Accountant & Firm Administrator Setup Guide

## 1. Registering Your Accounting Firm Workspace
1. Open `/auth` and select **Register Firm**.
2. Enter your full name, accounting firm name, email address, and password.
3. Self-registration creates an isolated **Firm** tenant workspace and assigns your account as **Firm Administrator**. No client records, runs, or files are shared with any other firm.

## 2. Assigning User Roles & Segregation of Duties
Navigate to **Settings -> Team & Role Management** (visible to **Firm Administrator**):
- **Associate / Preparer:** Creates clients, uploads bank statements/cashbooks, maps columns, executes reconciliation, triggers AI discrepancy investigation, exports reports.
- **Approver:** Reviews evidence, **confirms accounting treatment & GL account heads**, approves/rejects/manually resolves discrepancies, and revokes unapplied approvals when needed.
- **Correction Applier:** Posts approved `LedgerAdjustment` and balanced `JournalEntry` records (`Pending Verification`).
- **Verifier:** Independently inspects and verifies applied corrections to close exceptions (`Verified`).
- **Firm Administrator:** Manages team accounts, firm tolerances (`date_drift_window_days`, materiality), Segregation of Duties toggles, and the firm Chart of Accounts.

**Segregation of Duties (SoD) Defaults:** When enabled (default), the user who prepares a reconciliation run cannot approve its exceptions, and the user who applies an adjustment cannot verify that adjustment. Single-practitioner firms can configure SoD toggles under **Settings**, and all changes are audit-logged.

## 3. Configuring the Chart of Accounts (Account Heads)
Newly registered firms receive **8 starter template accounts** (`is_demo_default=True`, e.g., `1010 Operating Bank Account`, `6410 Bank Service Charges & Wire Fees`) purely for reference.
- **Important:** Do **not** assume template codes match your client's or jurisdiction's chart of accounts (e.g., GST/VAT input tax heads, TDS clearing, client-specific bank sub-ledgers, or multi-bank operating accounts).
- Have your **Firm Administrator** review, deactivate, or add entity-appropriate account heads via **Settings** or `POST /api/accounts` before approving GL entries.

## 4. Creating Clients & Currencies
1. Navigate to **Clients -> Add Client** (requires **Associate / Preparer** or **Firm Administrator**).
2. Set the client's exact ISO 4217 **Currency** (`USD`, `INR`, `GBP`, `EUR`, `JPY`, `KWD`, `AED`, `SGD`, etc.) and Financial Year.
3. Uploaded files must match the client's currency; DataSentry rejects cross-currency files (`HTTP 400`) rather than applying unverified exchange rates.

## 5. Executing Bank vs. Cashbook Reconciliation
1. Open **Reconciliation -> New Run**, choose client and period.
2. Upload one `.csv` or `.xlsx` **Bank Statement** and one **Cashbook** file.
3. Verify suggested column mappings (`Transaction Date`, `Description`, `Debit`/`Credit` or signed `Amount`, `Reference`, `Balance`, optional `Currency`).
4. Run reconciliation to review deterministic exact matches, date-drift matches, duplicates, bank charges, amount discrepancies, and unmatched items.

## 6. Understanding `Pending Accountant Input` & AI Investigation
- **Gemini / Deterministic Investigation:** Suggests a **possible explanation**, cited row evidence, confidence score, and recommended action. AI outputs are clearly labeled (`llm_gemini:...`, `deterministic_demo`, or `deterministic_fallback`) and **never calculate monetary amounts or authorize postings**.
- **`Pending Accountant Input` Safeguard:** Every detected exception starts with `Pending Accountant Input`. Approval is blocked (`HTTP 409`) until an **Approver** explicitly reviews the verified cash-movement direction and assumptions and confirms either:
  - **Balanced GL Journal Entry:** Select active Debit and Credit Account Heads (Total Debits = Total Credits = verified variance) and check the assumption acknowledgment box; or
  - **Timing / Reconciling (No GL Posting):** For valid cheques in transit or clearing timing differences requiring zero general-ledger journal entry.

## 7. Approval, Application, Verification & Run Completion
1. **Approve (`Approver`):** Transitions `Open -> Approved`. If approval was premature before application, an authorized **Approver** may revoke (`Approved -> Open`) with a mandatory audit reason.
2. **Apply (`Correction Applier`):** Atomically creates one `LedgerAdjustment` and (if GL confirmed) one balanced `JournalEntry`, transitioning to `Pending Verification`. Original bank/cashbook `TransactionRecord` rows remain strictly unaltered.
3. **Verify (`Verifier`):** Confirms posting accuracy, moving the item to `Verified`.
4. **Run Completion:** A run reaches `Completed` **only when zero unresolved or unverified exceptions remain**. Items still awaiting verification keep the run in `Pending Verification`.

## 8. Reports & Audit Trail
- Export CSV, Excel (`.xlsx` preserving currency precision), and formatted PDF reconciliation schedules from **Reports** or Step 6.
- Inspect every login, upload, download, mapping, investigation, treatment confirmation, approval, revocation, application, verification, and export under **Audit Trail**.

For security controls and known operational boundaries, see [`../SECURITY.md`](../SECURITY.md) and [`SYSTEM_LIMITATIONS.md`](./SYSTEM_LIMITATIONS.md).
