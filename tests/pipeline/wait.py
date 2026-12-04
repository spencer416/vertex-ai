import sys, time, json, subprocess, urllib.request
tok = subprocess.check_output(["gcloud","auth","print-access-token"],text=True).strip()
def state(job):
    r = urllib.request.Request(f"https://us-central1-aiplatform.googleapis.com/v1/{job}", headers={"Authorization":"Bearer "+tok})
    return json.load(urllib.request.urlopen(r)).get("state","?").replace("PIPELINE_STATE_","")
jobs = sys.argv[1:]; end = time.time()+840
while time.time() < end:
    st = {j.split("/")[-1]: state(j) for j in jobs}
    print(time.strftime("%H:%M:%S"), st, flush=True)
    if all(v in ("SUCCEEDED","FAILED","CANCELLED") for v in st.values()): break
    time.sleep(30)
