"""Vertex AI pipeline probe. One component that, running as the job's SA, tests what it can read/write
and saves the result as JSON in the run owner's bucket. Submit with: probe.py <ds1|ds2|ds3> <as_sa|none> [submitter]
submitter = which stand-in person submits (default: the owner). All calls use impersonation, no keys."""
import sys, json, time
import google.auth
from google.auth import impersonated_credentials
from kfp import dsl, compiler
from google.cloud import aiplatform

AML, EDW, REGION = "tng-aml-tqa-mlt", "tng-edw-tqa-mlt", "us-central1"
PERSON = {"ds1": "user-alice", "ds2": "user-bob", "ds3": "user-alan"}
sa = lambda n: f"{n}@{AML}.iam.gserviceaccount.com"


@dsl.component(base_image="python:3.11", packages_to_install=["google-cloud-bigquery", "google-cloud-storage", "requests"])
def probe(owner: str, aml: str, edw: str, region: str, run_tag: str) -> str:
    import json, requests
    from google.cloud import bigquery, storage
    md = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/email"
    ident = requests.get(md, headers={"Metadata-Flavor": "Google"}, timeout=10).text
    out = {"identity": ident, "owner": owner, "bq": {}, "bucket_list": {}, "bucket_write": {}}
    bq = bigquery.Client(project=aml, location=region)
    cols = {"client": ("client_profile", "full_name"), "deposits": ("account_balance", "cash_bal"), "payments": ("payment_txn", "amount")}
    for dom, (t, c) in cols.items():
        try:
            rows = list(bq.query(f"SELECT {c} FROM `{edw}.dom_{dom}.{t}` LIMIT 1").result())
            out["bq"][dom] = "ALLOWED" if rows else "EMPTY"
        except Exception as e:
            out["bq"][dom] = "DENIED" if "ccess Denied" in str(e) or "403" in str(e) else "ERROR " + str(e)[:80]
    gs = storage.Client(project=aml)
    for who in ("ds1", "ds2", "ds3"):
        b = f"{aml}-pl-{who}"
        try:
            list(gs.bucket(b).list_blobs(max_results=1)); out["bucket_list"][who] = "ALLOWED"
        except Exception as e:
            out["bucket_list"][who] = "DENIED" if "403" in str(e) else "ERROR " + str(e)[:80]
        try:
            gs.bucket(b).blob(f"probe/{run_tag}-from-{owner}.txt").upload_from_string("x"); out["bucket_write"][who] = "ALLOWED"
        except Exception as e:
            out["bucket_write"][who] = "DENIED" if "403" in str(e) else "ERROR " + str(e)[:80]
    # own result file (best effort; the pipeline may legitimately lack access in the no-SA case)
    try:
        gs.bucket(f"{aml}-pl-{owner}").blob(f"results/{run_tag}.json").upload_from_string(json.dumps(out))
    except Exception:
        pass
    print("PROBE_RESULT " + json.dumps(out))
    return json.dumps(out)


@dsl.pipeline(name="access-probe")
def pipe(owner: str, aml: str, edw: str, region: str, run_tag: str):
    probe(owner=owner, aml=aml, edw=edw, region=region, run_tag=run_tag)


def creds_for(person_sa):
    src, _ = google.auth.default()
    return impersonated_credentials.Credentials(source_credentials=src, target_principal=sa(person_sa),
                                                target_scopes=["https://www.googleapis.com/auth/cloud-platform"], lifetime=3600)


def submit(owner, runtime, submitter=None):
    submitter = submitter or owner
    tag = f"{owner}-{runtime}-by-{submitter}-{int(time.time())}"
    compiler.Compiler().compile(pipe, f"/tmp/probe_{tag}.json")
    aiplatform.init(project=AML, location=REGION, credentials=creds_for(PERSON[submitter]))
    job = aiplatform.PipelineJob(display_name=f"probe-{tag}"[:60].lower().replace("_", "-"), template_path=f"/tmp/probe_{tag}.json",
                                 pipeline_root=f"gs://{AML}-pl-{owner}/root",
                                 parameter_values=dict(owner=owner, aml=AML, edw=EDW, region=REGION, run_tag=tag),
                                 job_id=f"probe-{owner}-{runtime.replace('sa-','')}-by-{submitter}-{int(time.time())}".replace("_","-").lower(), labels={"requester": PERSON[submitter].replace("user-", ""), "owner": owner})
    job.submit(service_account=None if runtime == "none" else sa(runtime))
    return job.resource_name, tag


if __name__ == "__main__":
    owner, runtime = sys.argv[1], sys.argv[2]
    submitter = sys.argv[3] if len(sys.argv) > 3 else None
    try:
        name, tag = submit(owner, "sa-" + owner if runtime == "as_sa" else ("sa-" + runtime if runtime.startswith("ds") else "none"), submitter)
        print(json.dumps({"status": "SUBMITTED", "job": name, "tag": tag}))
    except Exception as e:
        print(json.dumps({"status": "SUBMIT_DENIED", "error": str(e)[:300]}))
