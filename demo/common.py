"""Shared config, impersonated credentials and a results recorder for the demo.
Everything runs by impersonation (no keys). The admin drives sa-ci-launch (the CI stand-in) and the stand-in people."""
import json, os, time
import google.auth
from google.auth import impersonated_credentials
from google.auth.transport.requests import AuthorizedSession

AML, EDW, REGION = "tng-aml-tqa-mlt", "tng-edw-tqa-mlt", "us-central1"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
RESULTS = os.path.join(HERE, "..", "tests", "components", "results.json")
API = f"https://{REGION}-aiplatform.googleapis.com/v1"
PERSON = {"ds1": "user-alice", "ds2": "user-bob", "ds3": "user-alan"}
TAGS = {"ds1": {"client", "deposits", "payments"}, "ds2": {"deposits"}, "ds3": {"payments"}}
UC = {
    "uc1": dict(owner="ds1", tags="client_deposits_payments", need={"client", "deposits", "payments"}),
    "uc2": dict(owner="ds2", tags="deposits", need={"deposits"}),
    "uc3": dict(owner="ds3", tags="payments", need={"payments"}),
}


def sa(name):
    return name if "@" in name else f"{name}@{AML}.iam.gserviceaccount.com"


def creds(name=None):
    """None = the admin's own login (project Owner). Otherwise impersonate that service account."""
    src, _ = google.auth.default()
    if name is None:
        return src
    return impersonated_credentials.Credentials(source_credentials=src, target_principal=sa(name),
                                                target_scopes=["https://www.googleapis.com/auth/cloud-platform"], lifetime=3600)


def http(name=None):
    return AuthorizedSession(creds(name))


def code_of(resp):
    return resp.status_code


def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {}


def save_state(s):
    json.dump(s, open(STATE, "w"), indent=2)


def record(component, tid, test, expected, actual, note="", ok=None):
    """Upsert one test result. ok defaults to expected == actual."""
    os.makedirs(os.path.dirname(RESULTS), exist_ok=True)
    data = json.load(open(RESULTS)) if os.path.exists(RESULTS) else {}
    passed = (expected == actual) if ok is None else ok
    data[f"{component}:{tid}"] = dict(component=component, id=tid, test=test, expected=expected, actual=actual,
                                      note=note, passed=bool(passed), at=time.strftime("%Y-%m-%d %H:%M:%S"))
    json.dump(data, open(RESULTS, "w"), indent=2)
    print(("PASS " if passed else "FAIL ") + f"{component} {tid} {test}: expected={expected} actual={actual} {note}")
    return passed
