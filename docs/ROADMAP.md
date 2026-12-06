# TimeBooks Roadmap

TimeBooks is a Windows desktop app for small businesses: time cards, paying people, printing
checks, and keeping track of what the business spends and takes in, all in one workbook you own.

> **A clean, simple business app for a small business owner who isn't an accountant.**
> Track the people you pay, the money you spend and the money you take in, and print every check you write,
> all in one workbook on your own computer.

## Principles

1. **Your data stays yours.** One `.xlsx` workbook per business per year, readable in Excel or GridCraft. Nothing is
   sent anywhere; receipt reading happens on your computer.
2. **Only show what the business uses.** Each major area can be turned off and its tab hidden.
3. **Sensitive things sit behind a PIN.** You choose which tabs are locked; Company Settings always is.
4. **One checkbook.** Payroll checks and vendor checks share one check-number sequence and one register.
5. **Automate the boring part, confirm the important part.** Scans fill in the details; a person approves them.
6. **Small, useful releases.** Each release stands on its own and updates in place through Help → Check for Updates.

## Released

| Version | Highlights |
|---|---|
| 1.1 | Time cards, year log, payroll for contractors (hourly or salary), voucher / 3-up / handwritten checks, annual statements, backups, portable USB copy, themes, company branding, Check for Updates |
| 1.2 | Time off (PTO / Holiday / Sick / Closed), lock any tab with the PIN, turn features on or off, salary per year or per pay period |
| 1.3 | **Expenses** with receipts: scan from a scanner, photo, PDF, scanner folder or your phone over Wi-Fi; bank statement import and matching; recurring expenses; mileage log; owners as a pay group |
| 1.3.2 | **Clock in / out from a phone** (QR code + personal PIN), a third In/Out pair, W-9 on file, duplicate expense check, exact reading of emailed PDF receipts, installer fits small screens |
| 1.4 | **Vendors**: vendor list, assign unknown vendors (receipts move to the vendor's folder), vendor checks in Pay & Checks on the same checkbook as payroll, vendor 1099 totals; **Accounts**: record which bank account or card paid |
| 1.5 | **Accounts tab**: balances from an opening balance, money in and out (deposits, owner draws and contributions, loans, transfers; owner and loan money kept out of profit and loss), monthly reconcile against the bank statement; **close a month or year**; **change history** for every money edit; split one expense across categories; **cash advances** to employees, paid back a set amount per check; **restore from backup**, encrypted backups for cloud folders, and a check between the PC and USB copies of a workbook; a faded picture on blank check stock; add a vendor while writing a vendor check |
| 1.6 | **Year end**: a checklist for reconciling December, closing the books, annual statements and 1099 totals, the new year's workbook and a backup; reconcile from the bank's statement file; a notice when the last backup is getting old; **Repair orders** with each job's cost and what it brought in, **flat-rate workers** paid for book hours, a sales tax percent on each repair order; **PTO balances** for the people who get PTO; **Pay & Checks**: pay one person at a time, checks calculated when the tab opens, leave out or reprint someone already paid; W-9 and contact details with tax ID numbers stored encrypted; **Sales** from customer receipts and a **sales tax report** by month, quarter or year |
| 1.6.1 | One PIN entry opens every locked tab for 20 minutes, whichever tab you're on |
| 1.7 | **Dashboard**: revenue, expenses, payroll and profit by day, week, month or year, and hours worked, missed days and full weeks per person; **"Save this sale?"** when a receipt prints, filled in from the invoice PDF, with the credit card total; **Unpaid leave** and **No call no show** day types (unpaid days come off a salaried check); everything reachable at the largest text size |

## Coming next

### 1.8 — Sales that record themselves (built, being tried in the shop)
- **The TimeBooks printer**: print a receipt to "Receipts (TimeBooks)" and TimeBooks prints it on your receipt
  printer and asks "Save this sale?" with the figures already filled in, with no PDF to save first. Set up once per
  PC with an administrator's OK; TimeBooks offers it the first time it opens
- **Check a sales export**: compare your billing software's sales export with the Sales tab, and add any sale
  that was missed, one at a time after you say yes
- The log notes whether the receipt pop-up is on, so it's easy to see why one didn't appear

### 1.9 — Reports and taxes
- Profit & loss by month, quarter or year; spending by category and vendor; sales by month and customer
- A tax-professional pack (P&L, expenses by Schedule C category, 1099 totals, annual statements) as PDF and Excel
- Quarterly estimated tax helper and a 1099 reference sheet for your tax preparer
- Equipment and assets list with purchase records, for depreciation and appraisals

### 2.0 — Polish
- Home tab with this month's money in and out, items waiting for review, bills coming due, and reminders
- Search everywhere
- Several businesses in one app, each with its own workbook
- First-run setup wizard, in-app help, and a code-signed installer
- Monthly budgets by category

## Not planned

- **W-2 payroll** (tax withholding tables and payroll tax forms). Businesses at that stage are better served by a
  full payroll service; TimeBooks pays contractors and salaried people with no withholding by default.

## How releases are made

Each release is planned here first, built in small reviewed steps with automated tests, checked on screen with
sample data, reviewed for money, data-safety and security issues, and then published as a GitHub Release with a
single `TimeBooks-Setup.exe`. Installed copies update through Help → Check for Updates. The technical details of
the workbook and the rules behind each feature are in [DESIGN.md](../DESIGN.md).
