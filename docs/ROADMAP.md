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
| 1.8 | **The TimeBooks printer**: print a receipt to it and "Save this sale?" fills itself in, with the receipt printed on your receipt printer; **check a sales export** for sales that were missed; **Profit & loss** report by month, quarter or year; tables scroll sideways at large text; the Sales tab shows whether the receipt pop-up is on |
| 1.8.1 | Setting up the TimeBooks printer works for any folder name and always switches the receipt pop-up on |
| 1.9 | **Home tab** with this month's money in and out, what's waiting for review, bills and taxes coming due, and reminders; **Reports** menu with **spending** by category and vendor and **sales** by month, customer and how they paid; a **tax pack** for your tax professional (Schedule C lines, 1099 list, mileage, every report as PDF and Excel); **estimated tax** by quarter with the due dates, and a **1099 reference sheet**; **Equipment & assets** list with purchase records for depreciation and appraisals; the installer no longer starts PowerShell |

## Coming next

### 1.10 — Everything set up from one place
- A **Settings** button in the top bar, beside Save and the text size, that opens a menu of every setup step,
  so nothing has to be hunted for on a tab:
  - **Printers:** set up the TimeBooks receipt printer, receipt pop-up, check alignment test
  - **Backups:** back up now, backup folder and password, restore from a backup
  - **Year:** start the new year's workbook, year-end checklist
  - **Security:** change the PIN or security question, lock tabs now
  - **Phones:** clock-in QR code, phone photos for receipts
  - **This computer:** save automatically, check for updates at startup, open TimeBooks when Windows starts,
    output folder
  - **Company Settings…**
- The usual buttons stay where they are on the tabs too
- Setting up the TimeBooks printer no longer runs a PowerShell script, so Windows security doesn't mistake it for
  something harmful
- Uninstalling while TimeBooks is open asks you to close it first
- **Repeating expenses** you can add, change and delete: recorded for you, added to check, or just a reminder
- A **setup checklist**, and to-do items on Home that open the work itself and can be snoozed
- **"Save this sale?"** always shows, fills itself in from the printed receipt, and never holds up the rest of TimeBooks
- A warning before the drive fills up, and **going back** to the previous version after an update
- **Report a Problem**, with names and amounts taken out
- **Year to date** hours and pay on the check stub
- A **proof of employment letter** for anyone on the Employees tab, on your letterhead, ready to sign

### 2.0 — Polish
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
