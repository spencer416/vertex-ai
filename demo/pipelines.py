"""Vertex AI pipelines for the demo. A CI stand-in (sa-ci-launch) submits them; they run as a runtime SA.
  feature_pipeline: sa-feat reads tagged EDW tables and writes the TAGGED feature table.
  train_pipeline  : sa-dsN reads its feature table (tags apply), trains, logs an Experiment, uploads a Model version."""
import time, json
from kfp import dsl, compiler
from google.cloud import aiplatform
from common import AML, EDW, REGION, API, creds, sa, http

BASE = "python:3.11"


@dsl.component(base_image=BASE, packages_to_install=["google-cloud-bigquery", "db-dtypes", "pyarrow"])
def build_features(uc: str, edw: str, aml: str, region: str) -> str:
    from google.cloud import bigquery
    c = bigquery.Client(project=aml, location=region)
    t = f"`{edw}.feat_aml.{uc}_features`"
    q = {
        "uc1": f"""INSERT INTO {t} (client_token, segment_cd, feature_timestamp, tenure_years, cash_bal, avg_payment, churned)
          SELECT c.client_token, c.segment_cd, CURRENT_TIMESTAMP(), c.tenure_years, d.cash_bal, p.amount,
                 IF((c.tenure_years < 5 AND d.cash_bal < 15000) OR MOD(ABS(FARM_FINGERPRINT(c.client_token)), 10) = 0, 1, 0)
          FROM `{edw}.dom_client.client_profile` c
          JOIN `{edw}.dom_deposits.account_balance` d USING (client_token)
          JOIN `{edw}.dom_payments.payment_txn` p USING (client_token)""",
        "uc2": f"""INSERT INTO {t} (client_token, product_cd, feature_timestamp, cash_bal, next_bal)
          SELECT client_token, product_cd, CURRENT_TIMESTAMP(), cash_bal,
                 CAST(cash_bal * 1.03 + (MOD(ABS(FARM_FINGERPRINT(client_token)), 200) - 100) AS FLOAT64)
          FROM `{edw}.dom_deposits.account_balance`""",
        "uc3": f"""INSERT INTO {t} (client_token, channel_cd, feature_timestamp, amount, is_anomaly)
          SELECT client_token, channel_cd, CURRENT_TIMESTAMP(), amount, IF(amount > 4000, 1, 0)
          FROM `{edw}.dom_payments.payment_txn`""",
    }[uc]
    c.query(f"DELETE FROM {t} WHERE TRUE").result()
    c.query(q).result()
    n = list(c.query(f"SELECT COUNT(*) AS n FROM {t}").result())[0].n
    print(f"FEATURES_BUILT {uc} rows={n}")
    return str(n)


@dsl.component(base_image=BASE, packages_to_install=["scikit-learn==1.3.2", "numpy<2", "joblib",
                                                    "google-cloud-bigquery", "google-cloud-storage", "google-cloud-aiplatform"])
def train(uc: str, owner: str, tags: str, edw: str, aml: str, region: str, bucket: str, run_tag: str) -> str:
    import json, os, joblib
    from google.cloud import bigquery, storage, aiplatform
    from sklearn.linear_model import LogisticRegression, LinearRegression
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import accuracy_score, r2_score, mean_absolute_error
    feats, label, kind = {"uc1": (["tenure_years", "cash_bal", "avg_payment"], "churned", "clf"),
                          "uc2": (["cash_bal"], "next_bal", "reg"),
                          "uc3": (["amount"], "is_anomaly", "clf")}[uc]
    bq = bigquery.Client(project=aml, location=region)
    # Tagged columns: this read fails with Access Denied if the running SA lacks a tag.
    import numpy as np
    rows = list(bq.query(f"SELECT {', '.join(feats + [label])} FROM `{edw}.feat_aml.{uc}_features`").result())
    data = np.array([[float(r[c]) for c in feats + [label]] for r in rows])
    X, y = data[:, :-1], data[:, -1]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=0)
    if kind == "clf":
        m = LogisticRegression(max_iter=500).fit(Xtr, ytr)
        metrics = {"accuracy": float(accuracy_score(yte, m.predict(Xte)))}
    else:
        m = LinearRegression().fit(Xtr, ytr)
        p = m.predict(Xte)
        metrics = {"r2": float(r2_score(yte, p)), "mae": float(mean_absolute_error(yte, p))}
    metrics[f"mean_{feats[0]}"] = float(X[:, 0].mean())  # derived value from a tagged column (leak test EX5)
    os.makedirs("/tmp/model", exist_ok=True)
    joblib.dump(m, "/tmp/model/model.joblib")
    prefix = f"models/{uc}/{run_tag}"
    storage.Client(project=aml).bucket(bucket).blob(f"{prefix}/model.joblib").upload_from_filename("/tmp/model/model.joblib")
    aiplatform.init(project=aml, location=region, experiment=f"exp-{uc}")
    aiplatform.start_run(run_tag)
    aiplatform.log_params({"usecase": uc, "model": type(m).__name__, "n_rows": int(len(rows)), "features": ",".join(feats)})
    aiplatform.log_metrics(metrics)
    aiplatform.end_run()
    existing = aiplatform.Model.list(filter=f'display_name="{uc}-model"')
    extra = dict(parent_model=existing[0].resource_name) if existing else {}
    model = aiplatform.Model.upload(
        display_name=f"{uc}-model", artifact_uri=f"gs://{bucket}/{prefix}",
        serving_container_image_uri="us-docker.pkg.dev/vertex-ai/prediction/sklearn-cpu.1-3:latest",
        labels={"data_tags": tags, "owner": owner, "usecase": uc}, version_aliases=["candidate"], sync=True, **extra)
    out = {"model": model.resource_name, "version": model.version_id, "metrics": metrics}
    print("TRAIN_RESULT " + json.dumps(out))
    return json.dumps(out)


@dsl.pipeline(name="feature-pipeline")
def feature_pipeline(uc: str, edw: str, aml: str, region: str):
    build_features(uc=uc, edw=edw, aml=aml, region=region)


@dsl.pipeline(name="train-pipeline")
def train_pipeline(uc: str, owner: str, tags: str, edw: str, aml: str, region: str, bucket: str, run_tag: str):
    train(uc=uc, owner=owner, tags=tags, edw=edw, aml=aml, region=region, bucket=bucket, run_tag=run_tag)


def submit(pipe, params, runtime_sa, root_bucket, name, launcher="sa-ci-launch", labels=None):
    """Submit as the launcher; the run executes as runtime_sa. The launcher needs actAs on runtime_sa."""
    f = f"/tmp/{name}.json"
    compiler.Compiler().compile(pipe, f)
    aiplatform.init(project=AML, location=REGION, credentials=creds(launcher))
    job = aiplatform.PipelineJob(display_name=name, template_path=f, pipeline_root=f"gs://{root_bucket}/root",
                                 parameter_values=params, job_id=name, labels=labels or {})
    job.submit(service_account=sa(runtime_sa))
    return job.resource_name


def wait(names, launcher="sa-ci-launch", timeout=1800):
    s, end, last = http(launcher), time.time() + timeout, {}
    while time.time() < end:
        last = {}
        for n in names:
            d = s.get(f"{API}/{n}").json()
            last[n] = (d.get("state", "?").replace("PIPELINE_STATE_", ""), (d.get("error") or {}).get("message", ""))
        print(time.strftime("%H:%M:%S"), {k.split("/")[-1]: v[0] for k, v in last.items()}, flush=True)
        if all(v[0] in ("SUCCEEDED", "FAILED", "CANCELLED") for v in last.values()):
            break
        time.sleep(30)
    return last
