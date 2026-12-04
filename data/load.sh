#!/usr/bin/env bash
# Fill mock tables with ~200 rows each, generated inside BigQuery (no data passes through the client).
set -euo pipefail
P="${1:?usage: load.sh <edw-project-id>}"
bq query --project_id="$P" --location=us-central1 --use_legacy_sql=false <<SQL
INSERT INTO \`$P.dom_client.client_profile\` (client_token, segment_cd, full_name, tenure_years)
SELECT FORMAT('C%04d', n), ['RETAIL','PREMIER','SMALL_BIZ'][OFFSET(MOD(n,3))], FORMAT('Mock Person %d', n), MOD(n,30)
FROM UNNEST(GENERATE_ARRAY(1,200)) n;

INSERT INTO \`$P.dom_deposits.account_balance\` (client_token, product_cd, account_id, cash_bal)
SELECT FORMAT('C%04d', n), ['CHQ','SAV','GIC'][OFFSET(MOD(n,3))], FORMAT('A%06d', n*7), CAST(ROUND(RAND()*50000,2) AS NUMERIC)
FROM UNNEST(GENERATE_ARRAY(1,200)) n;

INSERT INTO \`$P.dom_payments.payment_txn\` (client_token, channel_cd, payer_acct, amount)
SELECT FORMAT('C%04d', n), ['EFT','ETRANSFER','WIRE'][OFFSET(MOD(n,3))], FORMAT('A%06d', n*7), CAST(ROUND(RAND()*5000,2) AS NUMERIC)
FROM UNNEST(GENERATE_ARRAY(1,200)) n;
SQL
