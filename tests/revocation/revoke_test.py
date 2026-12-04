"""Revocation test: does removing a principal from the (simulated) group remove BigQuery access, how fast, and what stays readable?
The sandbox has no AD groups, so "remove from group" = remove the principal's direct binding (same IAM effect as a group membership change,
minus the AD -> Cloud Identity sync delay, which is added on top in the corporate system).
Principals: user-bob (person stand-in, ds2) and sa-ds2 (runtime SA). Tag: dom-deposits PII (column cash_bal).
Usage: python tests/revocation/revoke_test.py      (needs harness_impersonation=true)"""
import sys, time, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "demo"))
from common import AML, EDW, REGION, API, creds, sa, http, record
from google.cloud import bigquery, datacatalog_v1, bigquery_storage_v1
from google.cloud.bigquery_storage_v1 import types as bqs_types
import subprocess

C = "revocation"
TAG = "projects/tng-edw-tqa-mlt/locations/us-central1/taxonomies/4147777109049355481/policyTags/5509540329221234225"
BOB, SA2 = sa("user-bob"), sa("sa-ds2")
SRC = f"{EDW}.dom_deposits.account_balance"
POLL, MAXWAIT = 20, 25 * 60
Q_TAG = f"SELECT cash_bal FROM `{SRC}` LIMIT 5"
admin_bq = bigquery.Client(project=AML, location=REGION)
dc = datacatalog_v1.PolicyTagManagerClient()


def q(who, sql, cache=False):
    try:
        cfg = bigquery.QueryJobConfig(use_query_cache=cache)
        bigquery.Client(project=AML, location=REGION, credentials=creds(who)).query(sql, job_config=cfg).result()
        return "ALLOWED"
    except Exception as e:
        s = str(e)
        return "DENIED" if ("ccess Denied" in s or "403" in s or "ermission" in s) else "ERROR " + s[:100]


def tag_members(change):
    pol = dc.get_iam_policy(request={"resource": TAG})
    for b in pol.bindings:
        if b.role == "roles/datacatalog.categoryFineGrainedReader":
            for m in (f"serviceAccount:{BOB}", f"serviceAccount:{SA2}"):
                if change == "remove" and m in b.members:
                    b.members.remove(m)
                elif change == "add" and m not in b.members:
                    b.members.append(m)
    dc.set_iam_policy(request={"resource": TAG, "policy": pol})


def dataset_viewer(dataset, member_email, change):
    ds = admin_bq.get_dataset(f"{EDW}.{dataset}")
    entries = list(ds.access_entries)
    match = lambda e: e.role == "READER" and (e.entity_id or "") == member_email
    if change == "remove":
        entries = [e for e in entries if not match(e)]
    elif not any(match(e) for e in entries):
        entries.append(bigquery.AccessEntry("READER", "userByEmail", member_email))
    ds.access_entries = entries
    admin_bq.update_dataset(ds, ["access_entries"])


def project_role(role, member, change):
    verb = "remove-iam-policy-binding" if change == "remove" else "add-iam-policy-binding"
    subprocess.run(["gcloud", "projects", verb, AML, f"--member={member}", f"--role={role}", "--condition=None", "--quiet", "--format=none"],
                   check=True, capture_output=True)


def wait_until(fn, want, label):
    t0 = time.time()
    while time.time() - t0 < MAXWAIT:
        got = fn()
        if got == want:
            secs = int(time.time() - t0)
            print(f"  {label}: {want} after {secs}s", flush=True)
            return secs
        time.sleep(POLL)
    print(f"  {label}: still not {want} after {MAXWAIT}s", flush=True)
    return None


def experiments_visible(who):
    r = http(who).get(f"{API}/projects/{AML}/locations/{REGION}/metadataStores/default/contexts", params={"filter": 'schema_title="system.Experiment"'})
    return "ALLOWED" if r.status_code == 200 else "DENIED" if r.status_code in (401, 403) else f"ERR {r.status_code}"


def main():
    # ---------- setup ----------
    print("setup", flush=True)
    admin_bq.query(f"CREATE SCHEMA IF NOT EXISTS `{EDW}.revoke_test` OPTIONS(location='{REGION}')").result()
    admin_bq.query(f"CREATE OR REPLACE TABLE `{EDW}.revoke_test.untagged_copy` AS SELECT client_token, cash_bal FROM `{SRC}`").result()
    for m in (BOB, SA2):
        dataset_viewer("revoke_test", m, "add")
    project_role("roles/bigquery.readSessionUser", f"serviceAccount:{BOB}", "add")  # so bob can use the Storage Read API (fixture)
    time.sleep(60)

    # ---------- before ----------
    print("before revocation", flush=True)
    for who, name in ((BOB, "user-bob"), (SA2, "sa-ds2")):
        record(C, f"R0-{name}", f"{name} reads tagged cash_bal before removal", "ALLOWED", q(who, Q_TAG))
    record(C, "R0-derived", "user-bob reads tagged derived feature column uc2_features.cash_bal", "ALLOWED", q(BOB, f"SELECT cash_bal FROM `{EDW}.feat_aml.uc2_features` LIMIT 5"))
    record(C, "R0-untagged", "user-bob reads untagged copy (CTAS) of cash_bal", "ALLOWED", q(BOB, f"SELECT cash_bal FROM `{EDW}.revoke_test.untagged_copy` LIMIT 5"))
    bob_bq = bigquery.Client(project=AML, location=REGION, credentials=creds(BOB))
    job = bob_bq.query(Q_TAG, job_config=bigquery.QueryJobConfig(use_query_cache=True))
    job.result()
    job_id = job.job_id
    bqs = bigquery_storage_v1.BigQueryReadClient(credentials=creds(BOB))
    sess = bqs.create_read_session(parent=f"projects/{AML}", read_session=bqs_types.ReadSession(
        table=f"projects/{EDW}/datasets/dom_deposits/tables/account_balance", data_format=bqs_types.DataFormat.AVRO,
        read_options=bqs_types.ReadSession.TableReadOptions(selected_fields=["cash_bal"])), max_stream_count=1)
    stream = sess.streams[0].name
    print("  open read session", sess.name.split("/")[-1], flush=True)
    record(C, "R0-exp", "user-bob lists experiments (tenant role) before removal", "ALLOWED", experiments_visible(BOB))

    # ---------- phase 1: remove from DATA group (policy tag) ----------
    print("phase 1: remove user-bob and sa-ds2 from the deposits PII tag", flush=True)
    tag_members("remove")
    t_bob = wait_until(lambda: q(BOB, Q_TAG), "DENIED", "user-bob tagged column")
    t_sa = wait_until(lambda: q(SA2, Q_TAG), "DENIED", "sa-ds2 tagged column")
    record(C, "R1", "user-bob removed from tag: tagged column denied", "DENIED", q(BOB, Q_TAG), f"took {t_bob}s after removal (+ AD sync in corporate)")
    record(C, "R2", "sa-ds2 removed from tag: tagged column denied (pipelines too)", "DENIED", q(SA2, Q_TAG), f"took {t_sa}s after removal")
    record(C, "R3", "derived feature table created WITH tags: denied too", "DENIED", q(BOB, f"SELECT cash_bal FROM `{EDW}.feat_aml.uc2_features` LIMIT 5"),
           "tags on derived tables make revocation cover derived data")
    record(C, "R4", "untagged CTAS copy still readable after removal", "DENIED", q(BOB, f"SELECT cash_bal FROM `{EDW}.revoke_test.untagged_copy` LIMIT 5"),
           "ALLOWED = GAP: untagged copies escape revocation; forbid untagged derived data")
    try:
        rows = list(bob_bq.get_job(job_id).result())
        r5a = "ALLOWED" if rows else "EMPTY"
    except Exception as e:
        r5a = "DENIED" if ("ccess" in str(e) or "403" in str(e)) else "ERROR " + str(e)[:80]
    record(C, "R5a", "results of a query run BEFORE removal, fetched by job id AFTER removal", "DENIED", r5a,
           "ALLOWED = GAP: temporary results stay readable by the job owner (~24h)")
    record(C, "R5b", "identical query re-run with cache allowed", "DENIED", q(BOB, Q_TAG, cache=True), "ALLOWED = cached results bypass the tag")
    try:
        n = sum(1 for _ in bqs.read_rows(stream).rows())
        r6 = "ALLOWED" if n else "EMPTY"
    except Exception as e:
        r6 = "DENIED" if ("ermission" in str(e) or "403" in str(e) or "ccess" in str(e)) else "ERROR " + str(e)[:80]
    record(C, "R6", "Storage Read API session opened BEFORE removal, read AFTER removal", "DENIED", r6,
           "ALLOWED = GAP: open read sessions keep reading (up to 6h)")
    record(C, "R7", "untagged column of the same table after tag removal only", "ALLOWED", q(BOB, f"SELECT client_token FROM `{SRC}` LIMIT 5"),
           "tag removal hides tagged columns only; the data group must also carry dataViewer")

    # ---------- phase 2: remove from DATA group fully (dataset viewer too) ----------
    print("phase 2: remove user-bob dataViewer on dom_deposits", flush=True)
    dataset_viewer("dom_deposits", BOB, "remove")
    t_ds = wait_until(lambda: q(BOB, f"SELECT client_token FROM `{SRC}` LIMIT 5"), "DENIED", "user-bob whole table")
    record(C, "R8", "data group carries dataViewer + FGR: removal denies the whole table", "DENIED", q(BOB, f"SELECT client_token FROM `{SRC}` LIMIT 5"), f"took {t_ds}s")

    # ---------- phase 3: remove from TENANT group (aiplatform.viewer) ----------
    print("phase 3: remove user-bob aiplatform.viewer (tenant group)", flush=True)
    project_role("roles/aiplatform.viewer", f"serviceAccount:{BOB}", "remove")
    t_ex = wait_until(lambda: experiments_visible(BOB), "DENIED", "user-bob experiments")
    record(C, "R9", "removed from tenant group: experiments, models, derived metrics no longer visible", "DENIED", experiments_visible(BOB), f"took {t_ex}s")

    # ---------- restore (re-add to groups) ----------
    print("restore", flush=True)
    tag_members("add")
    dataset_viewer("dom_deposits", BOB, "add")
    project_role("roles/aiplatform.viewer", f"serviceAccount:{BOB}", "add")
    t_back = wait_until(lambda: q(BOB, Q_TAG), "ALLOWED", "user-bob re-added")
    t_back_sa = wait_until(lambda: q(SA2, Q_TAG), "ALLOWED", "sa-ds2 re-added")
    record(C, "R10", "re-added to the groups: access returns", "ALLOWED", q(BOB, Q_TAG), f"user {t_back}s, SA {t_back_sa}s")

    # ---------- cleanup ----------
    project_role("roles/bigquery.readSessionUser", f"serviceAccount:{BOB}", "remove")
    admin_bq.query(f"DROP SCHEMA `{EDW}.revoke_test` CASCADE").result()
    print("done", flush=True)


if __name__ == "__main__":
    main()
