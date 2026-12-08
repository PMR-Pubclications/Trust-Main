brew install plaid/plaid-cli/plaid
brew update && brew upgrade plaid
plaid --version

####register####

plaid register
plaid login
plaid trial
plaid agent setup

/###register####

####setting up docker####
plaid link
plaid link --products transactions,liabilities
plaid link --country-codes US,CA
plaid link --item <item-id-or-alias>
plaid item list
/###settingup up docker####

####setting up sandbox####
plaid config set --env sandbox
plaid sandbox link
plaid sandbox link --products balance
plaid sandbox link --products transactions,liabilities
plaid sandbox link --products investments
/###setting up sandbox####

####pfm####

.

