Here is a cleaned-up, well-structured version of your GitHub prompt. It fixes typos, standardizes your section markers and triage priorities, and organizes the requirements so an AI coding agent or contributor can implement banker-bot clearly.
Banker Bot — Plaid Integration & Automated Bill Payment
Objective
Build an internal bot named banker-bot inside asset/PHP/accounting/banker-bot/ (creating the directory if it does not already exist). Use banker-bot to set up and test Plaid connections, keep those connections healthy, and automate operating-cost and bill payments as funds are available.
CLI Setup & Environment Commands
Install and update the Plaid CLI:
brew install plaid/plaid-cli/plaid
brew update && brew upgrade plaid
plaid --version

1. Registration
plaid register
plaid login
plaid pay-as-you-go
plaid agent setup

2. Docker & Link Setup
plaid link
plaid link --products transactions,liabilities
plaid link --country-codes US,CA
plaid link --item <item-id-or-alias>
plaid item list

3. Sandbox Setup
plaid config set --env sandbox
plaid sandbox link
plaid sandbox link --products balance
plaid sandbox link --products transactions,liabilities
plaid sandbox link --products investments

4. Personal Financial Management (PFM) & Liabilities Reference
plaid liabilities

Example liability output structure:
Credit
ACCOUNT                   CURRENT  LIMIT    MIN PAYMENT  NEXT DUE    LAST STATEMENT  OVERDUE
Plaid Credit Card (3333)  410.00   2000.00  20.00        2020-05-28  1708.77         no

Student
ACCOUNT                    CURRENT   MIN PAYMENT  NEXT DUE    RATE   EXPECTED PAYOFF
Plaid Student Loan (7777)  65262.00  25.00        2019-05-28  5.25%  2032-07-28

Mortgage
ACCOUNT                CURRENT   NEXT PAYMENT  NEXT DUE    RATE   TERM
Plaid Mortgage (8888)  56302.06  3141.54       2019-11-15  3.99%  30 year

Automation & Payment Rules
 * Schedule & Liquidity Guardrail: Automate payments toward liabilities and bills on the 1st of each month, executing only when sufficient funds are available.
 * Triage Priority Scale: Rank items from 1 (highest priority) to 10 (lowest priority).
Bill & Allocation Triage
 * Priority 1 — Tithing: 10% of all income paid to Revival Church.
 * Priority 1 — Housing / Rent: $2,000.00.
 * Priority 2 — Web & Accounting Services: $50.00 to maintain GitHub and Plaid services.
 * Priority 3 — Food Savings: $700.00 transferred into savings for food.
