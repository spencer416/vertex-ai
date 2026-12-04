#!/usr/bin/env bash
# Shows what happens if a person gets tokenCreator or actAs on someone else's runtime SA (temporary grants, always reverted).
# Needs: admin login (Owner on AML project + tokenCreator on user-bob). Uses user-bob vs sa-ds1 (bob is NOT entitled to client data or pl-ds1).
set -u
EDW=tng-edw-tqa-mlt; AML=tng-aml-tqa-mlt; LOC=us-central1
BOB=user-bob@$AML.iam.gserviceaccount.com; DS1=sa-ds1@$AML.iam.gserviceaccount.com
cd "$(dirname "$0")/.."
say() { echo "$*"; }
mint() { gcloud auth print-access-token --impersonate-service-account="$BOB,$DS1" >/dev/null 2>&1 && echo YES || echo NO; }
wait_for() { # expected fn  (poll up to 150s for propagation)
  for i in $(seq 1 15); do [ "$($2)" = "$1" ] && return 0; sleep 10; done; return 1; }
bq_as() { CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT="$1" bq --project_id=$AML --location=$LOC query --use_legacy_sql=false --format=csv "$2" >/dev/null 2>&1 && echo ALLOWED || echo DENIED; }
grant()  { gcloud iam service-accounts add-iam-policy-binding $DS1 --project=$AML --member="serviceAccount:$BOB" --role="$1" --quiet >/dev/null 2>&1; }
revoke() { gcloud iam service-accounts remove-iam-policy-binding $DS1 --project=$AML --member="serviceAccount:$BOB" --role="$1" --quiet >/dev/null 2>&1; }
trap 'revoke roles/iam.serviceAccountTokenCreator; revoke roles/iam.serviceAccountUser' EXIT

say "== A. tokenCreator on a runtime SA"
say "A0 bob mints a token for sa-ds1 (no grant)                      : $(mint)   (expect NO)"
grant roles/iam.serviceAccountTokenCreator
wait_for YES mint; say "A1 bob mints a token for sa-ds1 (tokenCreator granted)          : $(mint)   (expect YES)"
say "A2 bob-as-sa-ds1 reads client full_name (bob is NOT entitled)  : $(bq_as "$BOB,$DS1" "SELECT full_name FROM \`$EDW.dom_client.client_profile\` LIMIT 1")   (bypass if ALLOWED)"
say "A3 bob-as-sa-ds1 lists bucket pl-ds1                            : $(CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT="$BOB,$DS1" gcloud storage ls gs://$AML-pl-ds1 >/dev/null 2>&1 && echo ALLOWED || echo DENIED)   (bypass if ALLOWED)"
tok=$(gcloud auth print-access-token --impersonate-service-account="$BOB,$DS1" 2>/dev/null)
r=$(curl -s -X POST -H "Authorization: Bearer $tok" -H "Content-Type: application/json" "https://iam.googleapis.com/v1/projects/$AML/serviceAccounts/$DS1:testIamPermissions" -d '{"permissions":["iam.serviceAccounts.actAs"]}')
say "A4 sa-ds1 itself holds actAs on sa-ds1                          : $(echo "$r" | grep -q actAs && echo YES || echo NO)"
revoke roles/iam.serviceAccountTokenCreator
wait_for NO mint; say "A5 after revoke, bob mints a token for sa-ds1                  : $(mint)   (expect NO)"

say; say "== B. actAs (serviceAccountUser) on a runtime SA, no tokenCreator"
grant roles/iam.serviceAccountUser
sleep 60
out=$(.venv/bin/python tests/pipeline/probe.py ds1 ds1 ds2 2>/dev/null | tail -1)
say "B1 bob launches a pipeline as sa-ds1                            : $(echo "$out" | python3 -I -c 'import sys,json; print(json.load(sys.stdin)["status"])')   (bypass if SUBMITTED)"
job=$(echo "$out" | python3 -I -c 'import sys,json; print(json.load(sys.stdin).get("job",""))'); tag=$(echo "$out" | python3 -I -c 'import sys,json; print(json.load(sys.stdin).get("tag",""))')
if [ -n "$job" ]; then
  python3 -I tests/pipeline/wait.py "$job" 2>&1 | tail -1 | cut -c1-120
  f=$(gcloud storage ls "gs://$AML-pl-ds1/results/" 2>/dev/null | grep "$tag" | tail -1)
  say "B2 that run (submitted by bob) read: $(gcloud storage cat "$f" 2>/dev/null | python3 -I -c 'import sys,json; o=json.load(sys.stdin); print("identity="+o["identity"].split("@")[0], "bq="+str(o["bq"]))')"
fi
revoke roles/iam.serviceAccountUser; sleep 60
out2=$(.venv/bin/python tests/pipeline/probe.py ds1 ds1 ds2 2>/dev/null | tail -1)
say "B3 after revoke, bob launches as sa-ds1                         : $(echo "$out2" | python3 -I -c 'import sys,json; print(json.load(sys.stdin)["status"])')   (expect SUBMIT_DENIED)"

say; say "== C. Basic roles: do Owner/Editor carry the same power?"
for role in roles/editor roles/owner; do
  p=$(gcloud iam roles describe $role --format="value(includedPermissions)" 2>/dev/null | tr ';' '\n' | grep -E '^iam.serviceAccounts.(actAs|getAccessToken|implicitDelegation|signBlob)$' | tr '\n' ' ')
  say "C $role includes: ${p:-none of actAs/getAccessToken/signBlob}"
done
