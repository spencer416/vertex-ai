"""R6 retest: a BigQuery Storage Read API session opened BEFORE removal from the data group: can it still be read AFTER?
Also re-checks R5a (results of an earlier query fetched by job id). Needs harness_impersonation=true and fastavro."""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import revoke_test as R
from google.cloud import bigquery, bigquery_storage_v1
from google.cloud.bigquery_storage_v1 import types as T


def read(bqs, stream):
    try:
        n = sum(1 for _ in bqs.read_rows(stream).rows())
        return "ALLOWED" if n else "EMPTY", n
    except Exception as e:
        s = str(e)
        return ("DENIED" if ("ermission" in s or "403" in s or "ccess" in s) else "ERROR " + s[:100]), 0


def main():
    R.project_role("roles/bigquery.readSessionUser", f"serviceAccount:{R.BOB}", "add")
    time.sleep(60)
    bqs = bigquery_storage_v1.BigQueryReadClient(credentials=R.creds(R.BOB))
    mk = lambda: bqs.create_read_session(parent=f"projects/{R.AML}", read_session=T.ReadSession(
        table=f"projects/{R.EDW}/datasets/dom_deposits/tables/account_balance", data_format=T.DataFormat.AVRO,
        read_options=T.ReadSession.TableReadOptions(selected_fields=["cash_bal"])), max_stream_count=1).streams[0].name
    stream = mk()
    s0, n0 = read(bqs, mk())
    print("control read before removal:", s0, n0, flush=True)
    bob_bq = bigquery.Client(project=R.AML, location=R.REGION, credentials=R.creds(R.BOB))
    job = bob_bq.query(R.Q_TAG); job.result(); jid = job.job_id

    R.tag_members("remove")
    secs = R.wait_until(lambda: R.q(R.BOB, R.Q_TAG), "DENIED", "user-bob tagged column")
    s1, n1 = read(bqs, stream)
    R.record(R.C, "R6", "Storage Read API session opened BEFORE removal, read AFTER removal", "DENIED", s1,
             f"rows={n1}; ALLOWED = GAP: an open read session keeps reading (sessions last up to 6h)")
    try:
        new = mk(); s2 = "ALLOWED"
    except Exception as e:
        s2 = "DENIED" if ("ermission" in str(e) or "403" in str(e) or "ccess" in str(e)) else "ERROR " + str(e)[:80]
    R.record(R.C, "R6b", "new Storage Read API session AFTER removal", "DENIED", s2)
    try:
        rows = list(bob_bq.get_job(jid).result()); s3 = "ALLOWED" if rows else "EMPTY"
    except Exception as e:
        s3 = "DENIED" if ("ccess" in str(e) or "403" in str(e)) else "ERROR " + str(e)[:80]
    R.record(R.C, "R5a", "results of a query run BEFORE removal, fetched by job id AFTER removal", "DENIED", s3,
             "ALLOWED = GAP: the job owner can re-read earlier results (temporary table, ~24h)")

    R.tag_members("add")
    R.wait_until(lambda: R.q(R.BOB, R.Q_TAG), "ALLOWED", "user-bob re-added")
    R.project_role("roles/bigquery.readSessionUser", f"serviceAccount:{R.BOB}", "remove")
    print("done", flush=True)


if __name__ == "__main__":
    main()
