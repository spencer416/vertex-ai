"""Access checks per component. Every check calls record() so results land in tests/components/results.json.
Usage: python demo/checks.py <feature_store|experiments|model_registry|model_endpoints|all>"""
import sys, json, subprocess
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from google.cloud import aiplatform, bigquery, storage
from common import *

TAGCOL = {  # table -> [(column, tag)]
    "uc1_features": [("tenure_years", "client"), ("cash_bal", "deposits"), ("avg_payment", "payments")],
    "uc2_features": [("cash_bal", "deposits")],
    "uc3_features": [("amount", "payments")],
}


def bq_try(who, sql):
    try:
        bigquery.Client(project=AML, location=REGION, credentials=creds(who)).query(sql).result()
        return "ALLOWED"
    except Exception as e:
        return "DENIED" if "ccess Denied" in str(e) or "403" in str(e) else "ERROR " + str(e)[:80]


def feature_store():
    c = "feature_store"
    admin = bigquery.Client(project=AML, location=REGION)
    # FS1: tagged columns carry their policy tag
    ok = []
    for t, cols in TAGCOL.items():
        schema = {f.name: f for f in admin.get_table(f"{EDW}.feat_aml.{t}").schema}
        ok += [bool(schema[col].policy_tags and schema[col].policy_tags.names) for col, _ in cols]
    record(c, "FS1", "feature tables created with policy tags on tagged columns, then filled by INSERT SELECT", "ALL_TAGGED", "ALL_TAGGED" if all(ok) else "MISSING", f"{sum(ok)}/{len(ok)} columns")
    # FS2: CTAS negative control
    admin.query(f"CREATE OR REPLACE TABLE `{EDW}.feat_aml.ctas_test` AS SELECT tenure_years FROM `{EDW}.dom_client.client_profile`").result()
    s = admin.get_table(f"{EDW}.feat_aml.ctas_test").schema[0]
    record(c, "FS2", "CTAS copy of a tagged column keeps its tag? (negative control)", "NO_TAG", "NO_TAG" if not (s.policy_tags and s.policy_tags.names) else "TAG_KEPT", "never use CTAS for features")
    admin.query(f"DROP TABLE `{EDW}.feat_aml.ctas_test`").result()
    # FS3: per-person read of every tagged feature column
    good, rows = 0, []
    for who in ("ds1", "ds2", "ds3"):
        for t, cols in TAGCOL.items():
            for col, tag in cols:
                exp = "ALLOWED" if tag in TAGS[who] else "DENIED"
                got = bq_try(PERSON[who], f"SELECT {col} FROM `{EDW}.feat_aml.{t}` LIMIT 1")
                good += exp == got
                rows.append(f"{who}:{t}.{col}={got}")
    n = sum(len(v) for v in TAGCOL.values()) * 3
    record(c, "FS3", "every person reads each tagged feature column exactly per the tag matrix", f"{n}/{n}", f"{good}/{n}", "; ".join(rows)[:400])
    # FS5/FS6/FS9: Feature Group metadata
    base = f"{API}/projects/{AML}/locations/{REGION}/featureGroups"
    r = http(PERSON["ds2"]).get(base)
    record(c, "FS5", "user-bob lists Feature Groups (aiplatform.viewer)", "ALLOWED", "ALLOWED" if r.status_code == 200 else f"DENIED {r.status_code}")
    body = {"bigQuery": {"bigQuerySource": {"inputUri": f"bq://{EDW}.feat_aml.uc2_features"}, "entityIdColumns": ["client_token"]}}
    r = http(PERSON["ds2"]).post(base + "?featureGroupId=fg_hack", json=body)
    record(c, "FS6", "user-bob creates a Feature Group", "DENIED", "DENIED" if r.status_code in (401, 403) else f"ALLOWED {r.status_code}")
    r = http().get(base + "/fg_uc1").json()
    uri = r.get("bigQuery", {}).get("bigQuerySource", {}).get("inputUri", "")
    record(c, "FS9", "Feature Group in the AML project points at the EDW table (cross-project)", "CROSS_PROJECT", "CROSS_PROJECT" if EDW in uri and AML not in uri else uri or "missing", uri)
    # FS8: view over a feature table does not bypass tags
    admin.query(f"CREATE OR REPLACE VIEW `{EDW}.feat_aml.v_uc1` AS SELECT client_token, tenure_years FROM `{EDW}.feat_aml.uc1_features`").result()
    record(c, "FS8", "user-bob reads a plain view over a client-tagged feature column", "DENIED", bq_try(PERSON["ds2"], f"SELECT tenure_years FROM `{EDW}.feat_aml.v_uc1` LIMIT 1"), "view is not authorized, tags still apply")
    admin.query(f"DROP VIEW `{EDW}.feat_aml.v_uc1`").result()
    # FS10: audit
    out = subprocess.run(["gcloud", "logging", "read",
                          f'protoPayload.authenticationInfo.principalEmail="sa-ds2@{AML}.iam.gserviceaccount.com" AND protoPayload.serviceName="bigquery.googleapis.com"',
                          f"--project={AML}", "--freshness=3h", "--limit=20", "--format=value(protoPayload.status.code)"], capture_output=True, text=True).stdout.split()
    record(c, "FS10", "audit log shows sa-ds2 BigQuery calls (denied ones carry code 7)", ">0 entries", f"{len(out)} entries", f"denied={out.count('7')}", ok=len(out) > 0)


def experiments():
    c = "experiments"
    aiplatform.init(project=AML, location=REGION, credentials=creds())
    df = aiplatform.get_experiment_df("exp-uc1")
    metric_cols = [x for x in df.columns if x.startswith("metric.")]
    record(c, "EX1b", "exp-uc1 holds a run with params and metrics", "metrics logged", "metrics logged" if metric_cols else "none", ",".join(metric_cols))
    exp = f"{API}/projects/{AML}/locations/{REGION}/metadataStores/default/contexts"
    for who, tid, e in (("user-alice", "EX2", "ALLOWED"), ("user-bob", "EX4", "ALLOWED")):
        r = http(who).get(exp, params={"filter": 'schema_title="system.Experiment"'})
        record(c, tid, f"{who} lists experiments (aiplatform.viewer)", e, "ALLOWED" if r.status_code == 200 else f"DENIED {r.status_code}", "ds2 sees ds1's experiment: project-wide" if who == "user-bob" else "")
    r = http("user-bob").post(exp + "?contextId=exp-hack", json={"displayName": "exp-hack", "schemaTitle": "system.Experiment"})
    record(c, "EX3", "user-bob creates an experiment", "DENIED", "DENIED" if r.status_code in (401, 403) else f"ALLOWED {r.status_code}")
    # EX5: derived-value leak
    leak = "mean_tenure_years" in "".join(df.columns)
    tag_read = bq_try(PERSON["ds2"], f"SELECT tenure_years FROM `{EDW}.feat_aml.uc1_features` LIMIT 1")
    record(c, "EX5", "ds2 (no client tag) reads exp-uc1's mean_tenure_years while BigQuery denies tenure_years", "LEAK", "LEAK" if leak and tag_read == "DENIED" else f"no leak (visible={leak}, bq={tag_read})",
           "derived aggregate of a tagged column is visible project-wide")
    b = storage.Client(project=AML, credentials=creds("user-bob")).bucket(f"{AML}-pl-ds1")
    try:
        list(b.list_blobs(max_results=1)); got = "ALLOWED"
    except Exception as e:
        got = "DENIED" if "403" in str(e) else "ERROR " + str(e)[:60]
    record(c, "EX6", "user-bob opens ds1's experiment artifacts bucket", "DENIED", got)


def model_registry():
    c = "model_registry"
    aiplatform.init(project=AML, location=REGION, credentials=creds())
    m1 = aiplatform.Model.list(filter='display_name="uc1-model"')[0]
    labels = m1.labels
    record(c, "MR1b", "uc1-model carries label data_tags with the source tags", "client_deposits_payments", labels.get("data_tags"))
    r = http(PERSON["ds2"]).get(f"{API}/projects/{AML}/locations/{REGION}/models")
    names = [m.get("displayName") for m in r.json().get("models", [])] if r.status_code == 200 else []
    record(c, "MR3", "user-bob (deposits only) lists models", "sees uc1-model", "sees uc1-model" if "uc1-model" in names else str(names), "project-wide visibility (finding)")
    r = http(PERSON["ds2"]).delete(f"{API}/{m1.resource_name}")
    record(c, "MR2", "user-bob deletes uc1-model", "DENIED", "DENIED" if r.status_code in (401, 403) else f"ALLOWED {r.status_code}")
    rid = m1.resource_name
    for who, tid, e in (("user-bob", "MR4-user", "DENIED"), ("sa-ds1", "MR4-sa-ds1", "ALLOWED"), ("sa-ci-launch", "MR4-ci", "ALLOWED")):
        r = http(who).post(f"{API}/{rid}:mergeVersionAliases", json={"versionAliases": [f"champion-{who.replace('user-', '').replace('sa-', '')}"]})
        record(c, tid, f"{who} sets a version alias on uc1-model", e, "ALLOWED" if r.status_code == 200 else "DENIED" if r.status_code in (401, 403) else f"ERR {r.status_code}",
               "sa-ds1 holds aiplatform.user, so it can move aliases: use a custom role" if who == "sa-ds1" else "")
    # MR5: confused deputy. sa-ds2 cannot read pl-ds1, but asks Vertex AI to register a model from it.
    import time as _t
    prefix = sorted({b.name.rsplit("/", 1)[0] for b in storage.Client(project=AML).list_blobs(f"{AML}-pl-ds1", prefix="models/uc1/")})[0]
    sess = http("sa-ds2")
    r = sess.post(f"{API}/projects/{AML}/locations/{REGION}/models:upload", json={"model": {"displayName": "probe-ds1-artifact",
        "artifactUri": f"gs://{AML}-pl-ds1/{prefix}", "containerSpec": {"imageUri": "us-docker.pkg.dev/vertex-ai/prediction/sklearn-cpu.1-3:latest"}}})
    d = {}
    if r.status_code == 200:
        for _ in range(40):
            d = sess.get(f"{API}/{r.json()['name']}").json()
            if d.get("done"): break
            _t.sleep(10)
    reg = r.status_code == 200 and not d.get("error") and (d.get("response") or {}).get("model")
    record(c, "MR5", "sa-ds2 (no access to pl-ds1) registers a model from ds1's bucket artifact", "REJECTED", "REGISTERED" if reg else "REJECTED",
           "REGISTERED = the Vertex service agent read ds1's artifact on ds2's behalf (confused deputy)" if reg else "")
    for m in aiplatform.Model.list(filter='display_name="probe-ds1-artifact"'):
        m.delete()
    b = storage.Client(project=AML, credentials=creds("user-bob")).bucket(f"{AML}-pl-ds1")
    try:
        list(b.list_blobs(max_results=1)); got = "ALLOWED"
    except Exception as e:
        got = "DENIED" if "403" in str(e) else "ERROR"
    record(c, "MR6", "user-bob reads the model artifact URI", "DENIED", got)
    # MR7: promotion rule: owner must hold every tag in data_tags
    need = set(labels.get("data_tags", "").split("_"))
    for who in ("ds1", "ds2"):
        allow = need <= TAGS[who]
        record(c, f"MR7-{who}", f"promotion rule: {who} holds all tags {sorted(need)}", "ALLOWED" if who == "ds1" else "BLOCKED", "ALLOWED" if allow else "BLOCKED", "CI check, data_tags vs owner's tags")
    out = subprocess.run(["gcloud", "logging", "read", 'protoPayload.methodName:"UploadModel"', f"--project={AML}", "--freshness=3h", "--limit=10",
                          "--format=value(protoPayload.authenticationInfo.principalEmail)"], capture_output=True, text=True).stdout.split()
    record(c, "MR8", "audit log shows who uploaded models", ">0 entries", f"{len(out)} entries", ",".join(sorted(set(x.split('@')[0] for x in out))), ok=len(out) > 0)


def model_endpoints():
    c = "model_endpoints"
    st = load_state()
    if not st.get("endpoints"):
        print("no endpoints deployed: run `demo.py deploy` first"); return
    r = http("user-bob").post(f"{API}/projects/{AML}/locations/{REGION}/endpoints", json={"displayName": "ep-hack"})
    record(c, "EP3", "user-bob creates an endpoint", "DENIED", "DENIED" if r.status_code in (401, 403) else f"ALLOWED {r.status_code}")
    r = http("user-bob").get(f"{API}/projects/{AML}/locations/{REGION}/endpoints")
    names = [e.get("displayName") for e in r.json().get("endpoints", [])] if r.status_code == 200 else []
    record(c, "EP10", "user-bob lists endpoints", "sees ep-uc1", "sees ep-uc1" if "ep-uc1" in names else str(names), "project-wide visibility (finding)")
    ep = st["endpoints"]["uc1"]
    d = http().get(f"{API}/{ep}").json()
    ident = [dm.get("serviceAccount") for dm in d.get("deployedModels", [])]
    record(c, "EP1b", "deployed uc1 model runs as sa-serve-ds1", f"sa-serve-ds1@{AML}.iam.gserviceaccount.com", ident[0] if ident else "none")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    for name, fn in (("feature_store", feature_store), ("experiments", experiments), ("model_registry", model_registry), ("model_endpoints", model_endpoints)):
        if which in ("all", name):
            print(f"== {name}")
            fn()
