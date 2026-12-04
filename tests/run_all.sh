#!/usr/bin/env bash
# Access tests. Everything is done by impersonating the SAs (no keys). Prints PASS/FAIL per check.
# usage: tests/run_all.sh   (needs `gcloud auth login` as the admin with tokenCreator on user-* SAs)
set -u
EDW=tng-edw-tqa-mlt; AML=tng-aml-tqa-mlt; LOC=us-central1
sa() { echo "$1@$AML.iam.gserviceaccount.com"; }
PASS=0; FAIL=0
res() { # name expected actual
  if [ "$2" = "$3" ]; then echo "PASS  $1 (expected $2)"; PASS=$((PASS+1)); else echo "FAIL  $1 expected=$2 actual=$3"; FAIL=$((FAIL+1)); fi
}
imp_ok() { gcloud auth print-access-token --impersonate-service-account="$(sa "$1")" >/dev/null 2>&1; }
bqq() { # sa-name sql -> ALLOWED|DENIED|NOIMP|ERROR:<first line>
  imp_ok "$1" || { echo NOIMP; return; }
  out=$(CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT="$(sa "$1")" bq --project_id=$AML --location=$LOC query --use_legacy_sql=false --format=csv "$2" 2>&1); rc=$?
  if [ $rc -eq 0 ]; then echo ALLOWED; elif echo "$out" | grep -qi "access denied"; then echo DENIED; else echo "ERROR:$(echo "$out" | tail -1 | cut -c1-120)"; fi
}

echo "== T1 policy-tag column access (person SA and runtime SA must match the tag matrix)"
# table|tagged column|allowed owners
MATRIX=(
 "dom_client.client_profile|full_name|ds1"
 "dom_deposits.account_balance|cash_bal|ds1 ds2"
 "dom_payments.payment_txn|amount|ds1 ds3"
)
person() { case $1 in ds1) echo user-alice;; ds2) echo user-bob;; ds3) echo user-alan;; esac; }
runtime() { echo "sa-$1"; }
for row in "${MATRIX[@]}"; do
  IFS='|' read -r tbl col owners <<<"$row"
  for ds in ds1 ds2 ds3; do
    exp=DENIED; case " $owners " in *" $ds "*) exp=ALLOWED;; esac
    for kind in PERSON RUNTIME; do
      if [ $kind = PERSON ]; then who=$(person $ds); else who=$(runtime $ds); fi
      res "$who reads $tbl.$col" $exp "$(bqq "$who" "SELECT $col FROM \`$EDW.$tbl\` LIMIT 1")"
    done
  done
done
echo "== T1b untagged column is readable by everyone with dataViewer"
for ds in ds1 ds2 ds3; do res "$(person $ds) reads client_profile.segment_cd" ALLOWED "$(bqq "$(person $ds)" "SELECT segment_cd FROM \`$EDW.dom_client.client_profile\` LIMIT 1")"; done
echo "== T1c SELECT * on a table with a tag the caller lacks"
res "user-bob SELECT * client_profile" DENIED "$(bqq user-bob "SELECT * FROM \`$EDW.dom_client.client_profile\` LIMIT 1")"
res "user-alice SELECT * client_profile" ALLOWED "$(bqq user-alice "SELECT * FROM \`$EDW.dom_client.client_profile\` LIMIT 1")"

echo "== T2 actAs: who may act as which runtime SA (IAM testIamPermissions as the person)"
actas() { # person-sa runtime-sa -> YES|NO
  tok=$(gcloud auth print-access-token --impersonate-service-account="$(sa "$1")" 2>/dev/null)
  r=$(curl -s -X POST -H "Authorization: Bearer $tok" -H "Content-Type: application/json" \
     "https://iam.googleapis.com/v1/projects/$AML/serviceAccounts/$(sa "$2"):testIamPermissions" -d '{"permissions":["iam.serviceAccounts.actAs"]}')
  echo "$r" | grep -q actAs && echo YES || echo NO
}
for p in ds1 ds2 ds3; do for r in ds1 ds2 ds3; do
  exp=NO; [ $p = $r ] && exp=YES
  res "$(person $p) actAs $(runtime $r)" $exp "$(actas "$(person $p)" "$(runtime $r)")"
done; done

echo "== T3 buckets (list as the SA)"
bucket() { # sa-name ds -> ALLOWED|DENIED|NOIMP
  imp_ok "$1" || { echo NOIMP; return; }
  if gcloud storage ls "gs://$AML-pl-$2" --impersonate-service-account="$(sa "$1")" >/dev/null 2>&1; then echo ALLOWED; else echo DENIED; fi
}
for r in ds1 ds2 ds3; do for b in ds1 ds2 ds3; do
  exp=DENIED; [ $r = $b ] && exp=ALLOWED
  res "$(runtime $r) lists bucket pl-$b" $exp "$(bucket "$(runtime $r)" $b)"
done; done
for p in ds1 ds2 ds3; do res "$(person $p) lists bucket pl-$p (person has no storage role)" DENIED "$(bucket "$(person $p)" $p)"; done
echo "-- write isolation"
echo mock > /tmp/_t3.txt 2>/dev/null || true
w() { imp_ok "$1" || { echo NOIMP; return; }; gcloud storage cp /tmp/_t3.txt "gs://$AML-pl-$2/_t3.txt" --impersonate-service-account="$(sa "$1")" >/dev/null 2>&1 && echo ALLOWED || echo DENIED; }
res "sa-ds1 writes pl-ds1" ALLOWED "$(w sa-ds1 ds1)"
res "sa-ds2 writes pl-ds1" DENIED "$(w sa-ds2 ds1)"
res "sa-ds3 writes pl-ds1" DENIED "$(w sa-ds3 ds1)"

echo; echo "SUMMARY: PASS=$PASS FAIL=$FAIL"
