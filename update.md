# Latest Update

Welcome to Webable. Release notes for each version are listed here before every push to **main**.

## Current release (1.2)

- **Security:** logins use secure random sessions (logging out really signs you out), passwords need at least 8 characters, and requests from other websites are blocked. Accounts that old versions created with a published default password are removed (or must set a new password).
- **Owner:** the first person to create an account on a computer is its owner and can update or restart Webable. Anyone can still create an account.
- **Docker:** Webable now only answers on this computer by default. To use it from your phone, add `WEBABLE_BIND=0.0.0.0` to a `.env` file and restart.
- **Change password** page.
- **Fixed:** yearly and weekly entries were counted every month at full price; now they count only when they're due. Budgets now include recurring expenses.
- Faster, more reliable pages (charts load from your own computer, not the internet).
- Everyone needs to log in again once after updating.

## Previous release (1.1)

- **Net worth:** new page to list what you own and what you owe, with your net worth, a breakdown of your assets and a history chart. Your **emergency fund** and **invested** amount count automatically.
- **Savings reserved** on the dashboard now shows your emergency fund (edit it right on the card), with how many months of expenses it covers. The budget vs spend card was removed.
- **Taxes:** create your taxes (a % and/or a fixed monthly amount) on the new Taxes page, then tick them on each income when you add or edit it. The database calculation shows income and savings **before and after tax**. Taxes can also be applied to investment gains.
- **Reports:** the time range box now has a live chart that updates as you pick dates or drag the range. Recurring income and expenses are counted month by month, and the date range covers your whole history.
- **Bank statements:** the month is read from the period printed in the PDF, so a statement issued in October is filed under September.
- **Market Watch** rebuilt around **VWCE** (Vanguard FTSE All-World) instead of the S&P 500, plus Bitcoin and Ethereum: one large chart, ranges from 24h to all time, range high/low, 52-week range and a compare mode. Prices refresh every 15 minutes.
- **Projection trend** in the database calculation shows the running total and the compounded value of your savings.
- The sidebar is always a single column, and the compound savings chart was removed from Analysis.
- Windows app: fixed market prices and exchange rates not loading on some PCs.

## Release (1.0)

- Edit any entry
- Members by username
- Notification bell
- Workspaces per currency
- Long-term projections
- Dashboard spending breakdown
- Clearer download names
- Fixes: read-only (viewer) members can no longer add or delete entries through the server. Dashboard insights no longer add up workspaces that use different currencies.

## Older

- Added import / export option
- Added multi-user workspace sharing
- Fixed balance after adding savings amount
