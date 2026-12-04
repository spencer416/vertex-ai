"""Demo driver. Usage (from repo root, with the venv):
  python demo/demo.py features        # sa-feat builds the three tagged feature tables (CI stand-in launches)
  python demo/demo.py train           # sa-ds1/2/3 train UC1/2/3, log Experiments, upload Models
  python demo/demo.py cross           # ds2 tries to build UC1 (needs tags it lacks): expected to fail
  python demo/demo.py deploy          # CI stand-in deploys each model to an endpoint as sa-serve-dsN
  python demo/demo.py predict         # who may call the endpoints
  python demo/demo.py checks          # feature store, experiments, registry, endpoint access checks
  python demo/demo.py undeploy        # delete endpoints (stops cost)
"""
import sys, json, time, subprocess
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from google.cloud import aiplatform, bigquery
from common import *
import pipelines as P

UCS = ["uc1", "uc2", "uc3"]
NOW = lambda: time.strftime("%m%d%H%M%S")


def cmd_features():
    st = load_state()
    jobs = {}
    for uc in UCS:
        name = f"feat-{uc}-{NOW()}"
        jobs[uc] = P.submit(P.feature_pipeline, dict(uc=uc, edw=EDW, aml=AML, region=REGION), "sa-feat", f"{AML}-pl-feat", name,
                            labels={"usecase": uc, "stage": "features"})
    res = P.wait(list(jobs.values()))
    for uc, j in jobs.items():
        state, err = res[j]
        record("feature_store", f"FS-run-{uc}", f"feature pipeline {uc} as sa-feat", "SUCCEEDED", state, err[:120])
    st["feature_jobs"] = jobs
    save_state(st)


def cmd_train(only=None, runtime=None, tag="train"):
    st = load_state()
    jobs = {}
    for uc in (only or UCS):
        owner = UC[uc]["owner"]
        rt = runtime or f"sa-{owner}"
        name = f"{tag}-{uc}-{rt.replace('sa-', '')}-{NOW()}"
        jobs[uc] = P.submit(P.train_pipeline, dict(uc=uc, owner=owner, tags=UC[uc]["tags"], edw=EDW, aml=AML, region=REGION,
                                                   bucket=f"{AML}-pl-{rt.replace('sa-', '')}", run_tag=name),
                            rt, f"{AML}-pl-{rt.replace('sa-', '')}", name, labels={"usecase": uc, "stage": tag})
    res = P.wait(list(jobs.values()))
    st.setdefault("train_jobs", {}).update({f"{tag}-{uc}": j for uc, j in jobs.items()})
    save_state(st)
    return {uc: res[j] for uc, j in jobs.items()}


def cmd_train_all():
    r = cmd_train()
    for uc, (state, err) in r.items():
        record("model_registry", f"MR1-{uc}", f"training pipeline {uc} as sa-{UC[uc]['owner']} uploads a model version", "SUCCEEDED", state, err[:120])
        record("experiments", f"EX1-{uc}", f"pipeline logs params and metrics to exp-{uc}", "SUCCEEDED", state, err[:120])
        record("feature_store", f"FS4-{uc}", f"point-in-time read of {uc}_features as sa-{UC[uc]['owner']} (its own tags)", "SUCCEEDED", state, err[:120])


def cmd_cross():
    """ds2's runtime SA tries to build UC1 (needs client + payments tags it lacks). Launched by CI, so only the data decides."""
    r = cmd_train(only=["uc1"], runtime="sa-ds2", tag="cross")
    state, err = r["uc1"]
    record("feature_store", "FS4x", "sa-ds2 trains on uc1_features (lacks client and payments tags)", "FAILED", state, ("Access Denied" if "ccess" in err else err)[:120])
    record("model_registry", "MR-x", "UC1 model version created by a run that lacked the tags", "no new version", "no new version" if state == "FAILED" else "created", "")


def models():
    aiplatform.init(project=AML, location=REGION, credentials=creds())
    return {uc: aiplatform.Model.list(filter=f'display_name="{uc}-model"') for uc in UCS}


def cmd_deploy():
    st = load_state()
    ms = models()
    for uc in UCS:
        owner = UC[uc]["owner"]
        aiplatform.init(project=AML, location=REGION, credentials=creds("sa-ci-launch"))
        model = aiplatform.Model(ms[uc][0].resource_name)
        ep = aiplatform.Endpoint.create(display_name=f"ep-{uc}", sync=True)
        t0 = time.time()
        model.deploy(endpoint=ep, machine_type="n1-standard-2", min_replica_count=1, max_replica_count=1,
                     service_account=sa(f"sa-serve-{owner}"), traffic_percentage=100, sync=True)
        st.setdefault("endpoints", {})[uc] = ep.resource_name
        save_state(st)
        record("model_endpoints", f"EP1-{uc}", f"CI deploys {uc} as sa-serve-{owner}", "DEPLOYED", "DEPLOYED", f"{int(time.time() - t0)}s")


SAMPLE = {"uc1": [[3, 8000, 200]], "uc2": [[12000]], "uc3": [[4500]]}


def predict_as(who, uc):
    ep = load_state()["endpoints"][uc]
    r = http(who).post(f"{API}/{ep}:predict", json={"instances": SAMPLE[uc]})
    return ("ALLOWED" if r.status_code == 200 else "DENIED" if r.status_code in (401, 403) else f"ERR{r.status_code}"), r.status_code


def cmd_predict():
    exp = {"user-alice": "ALLOWED", "user-bob": "ALLOWED", "user-alan": "DENIED"}  # alice, bob hold the invoker role; alan does not
    for who, e in exp.items():
        a, code = predict_as(who, "uc1")
        record("model_endpoints", f"EP4-6-{who}", f"{who} calls ep-uc1 predict", e, a, f"http {code}")
    a, _ = predict_as("user-bob", "uc3")
    record("model_endpoints", "EP5", "bob (invoker of ep-uc1) also calls ep-uc3, a different person's endpoint", "DENIED", a,
           "ALLOWED means endpoint IAM is project-wide: finding")


def cmd_undeploy():
    st = load_state()
    aiplatform.init(project=AML, location=REGION, credentials=creds("sa-ci-launch"))
    for uc, name in st.get("endpoints", {}).items():
        ep = aiplatform.Endpoint(name)
        ep.undeploy_all()
        ep.delete()
        print("deleted", name)
    st["endpoints"] = {}
    save_state(st)


if __name__ == "__main__":
    c = sys.argv[1]
    {"features": cmd_features, "train": cmd_train_all, "cross": cmd_cross, "deploy": cmd_deploy, "predict": cmd_predict, "undeploy": cmd_undeploy}[c]()
