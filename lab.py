"""Run from the checkout root in CloudShell."""

import os, sys, time, json, secrets, urllib.request, urllib.error, statistics, math
from pathlib import Path
import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

sys.path.insert(0, "code")
from stack import build

s = boto3.Session(region_name="us-east-1")
cli = s.client
cf = cli("cloudformation")
run = Path(".run")
run.mkdir(exist_ok=True)


def save(k, v):
    (run / k).write_text(json.dumps(v, indent=2, default=str))


def load(k):
    return json.loads((run / k).read_text())


def stack():
    return cf.describe_stacks(StackName=load("id"))["Stacks"][0]


def wait(goal):
    for _ in range(100):
        st = stack()["StackStatus"]
        if st == goal:
            print(name, st)
            return
        if "FAILED" in st or "ROLLBACK" in st:
            for e in cf.describe_stack_events(StackName=load("id"))["StackEvents"]:
                if "FAILED" in e["ResourceStatus"]:
                    print(
                        e["LogicalResourceId"], e.get("ResourceStatusReason", "")[:200]
                    )
            raise SystemExit(st)
        time.sleep(5)
    raise SystemExit("Check CloudFormation")


def call(m, key):
    url = (
        f"https://{out['Api']}.execute-api.us-east-1.amazonaws.com/lab/"
        + ("denied" if m == "denied" else "support")
        + "?mode="
        + m
    )
    req = AWSRequest(
        method="POST", url=url, data=b"{}", headers={"Content-Type": "application/json"}
    )
    SigV4Auth(
        s.get_credentials().get_frozen_credentials(), "execute-api", "us-east-1"
    ).add_auth(req)
    start = time.time()
    try:
        res = urllib.request.urlopen(
            urllib.request.Request(url, data=b"{}", headers=dict(req.headers)),
            timeout=35,
        )
    except urllib.error.HTTPError as e:
        res = e
    data = json.loads(res.read())
    if "mode" not in data:
        print(res.code, data)
        if m != "timeout":
            raise SystemExit("Check API deployment")
        data = dict(
            mode=m,
            status=res.code,
            errorType="Unconfirmed",
            traceId="",
            stopReason="none",
            inputTokens=0,
            outputTokens=0,
            modelMs=0,
            preMs=0,
            simulation=True,
        )
    data.update(
        clientMs=round((time.time() - start) * 1000),
        apiId=res.headers.get("x-amzn-requestid"),
    )
    if m == "timeout":
        for _ in range(10):
            time.sleep(3)
            logs = cli("logs").filter_log_events(
                logGroupName="/aws/lambda/" + out["Support"],
                startTime=int(start * 1000),
            )["events"]
            lines = [e["message"] for e in logs]
            markers = [
                json.loads(l)
                for l in lines
                if l.startswith("{") and "before_timeout" in l
            ]
            if markers and any(
                markers[0]["requestId"] in l
                and "timeout" in l.lower()
                and not l.startswith("{")
                for l in lines
            ):
                data.update(markers[0])
                data["errorType"] = "LambdaTimeout"
                break
    save(key + ".json", data)
    show(data)


def show(d):
    print(
        "\n",
        d["mode"].upper(),
        " | HTTP",
        d["status"],
        " |",
        d["errorType"],
        " |",
        d["stopReason"],
    )
    print("Request   ", d.get("requestId", "pending"))
    print("Trace     ", d["traceId"], " sampled:", d.get("sampled"))
    print(
        "Client    ",
        d["clientMs"],
        "ms   Preparation",
        d["preMs"],
        "ms   Model round trip",
        d["modelMs"],
        "ms",
    )
    print("Tokens    ", d["inputTokens"], "in /", d["outputTokens"], "out")
    print(d.get("answer", "")[:370])


modes = "healthy short slow invalid denied blocked context retry timeout".split()


def report():
    return {p.stem: load(p.name) for p in run.glob("*.json")}


def query(what):
    q = {
        "errors": 'filter errorType != "none" | stats count(*) as events by mode, errorType',
        "stops": 'filter phase = "complete" | stats count(*) as requests by mode, stopReason',
        "tokens": 'filter phase = "complete" | stats max(inputTokens) as maxInput, max(outputTokens) as maxOutput by mode',
        "latency": 'filter phase = "complete" | stats max(preMs) as prepMs, max(modelMs) as roundTripMs by mode',
    }[what]
    print(q)
    l = cli("logs")
    now = int(time.time())
    uid = l.start_query(
        logGroupNames=["/aws/lambda/" + out[n] for n in ["Support", "Denied"]],
        startTime=now - 7200,
        endTime=now,
        queryString=q,
    )["queryId"]
    for _ in range(30):
        a = l.get_query_results(queryId=uid)
        if a["status"] == "Complete":
            break
        time.sleep(1)
    print(a["status"], int(a["statistics"]["bytesScanned"]), "bytes scanned")
    for row in a["results"]:
        print(
            "   ".join(
                c["field"] + " = " + c["value"] for c in row if c["field"] != "@ptr"
            )
        )


def traces():
    ids = list(set(d["traceId"] for d in report().values() if d.get("sampled")))

    def walk(d, n=0):
        print(
            "  " * n,
            d["name"][:42],
            round(1000 * (d.get("end_time", 0) - d["start_time"])),
            "ms",
        )
        for a in d.get("subsegments", []):
            walk(a, n + 1)

    for i in range(0, len(ids), 5):
        for t in cli("xray").batch_get_traces(TraceIds=ids[i : i + 5])["Traces"]:
            print(t["Id"])
            for seg in t["Segments"]:
                walk(json.loads(seg["Document"]))


def main():
    global name, out
    action = sys.argv[1]
    if action == "deploy":
        if (run / "id").exists():
            raise SystemExit("Use status or cleanup first")
        name = "tracelens-" + secrets.token_hex(4)
        save(
            "id",
            cf.create_stack(
                StackName=name,
                TemplateBody=json.dumps(build()),
                Capabilities=["CAPABILITY_IAM"],
                Tags=[dict(Key="Lab", Value="TraceLens")],
            )["StackId"],
        )
        print(name, flush=True)
        wait("CREATE_COMPLETE")
    st = stack()
    name = st["StackName"]
    if (
        not name.startswith("tracelens-")
        or dict((i["Key"], i["Value"]) for i in st["Tags"]).get("Lab") != "TraceLens"
    ):
        raise SystemExit("Wrong stack")
    out = {o["OutputKey"]: o["OutputValue"] for o in st.get("Outputs", [])}
    if action in ("deploy", "status", "cleanup"):
        if action == "cleanup":
            cf.delete_stack(StackName=load("id"))
            wait("DELETE_COMPLETE")
        print(name, stack()["StackStatus"])
        for r in cf.list_stack_resources(StackName=load("id"))[
            "StackResourceSummaries"
        ]:
            print(
                r["LogicalResourceId"].ljust(21),
                r["ResourceType"].ljust(35),
                r["ResourceStatus"],
            )
        print(out)
    elif action == "baseline":
        for m in modes:
            call(m, m)
    elif action == "fixed":
        for m in modes:
            call("healthy", "fixed-" + m)
    elif action == "trace":
        traces()
    elif action == "query":
        for arg in sys.argv[2:]:
            query(arg)
    elif action == "alert":
        print(
            name,
            cli("cloudwatch").describe_alarms(AlarmNames=[name])["MetricAlarms"][0][
                "StateValue"
            ],
        )
        for e in cli("logs").filter_log_events(
            logGroupName="/aws/lambda/" + out["Notify"]
        )["events"]:
            if e["message"].startswith("{"):
                print(e["message"])
    elif action == "export":
        save("results.tmp", report())
        print((run / "results.tmp").resolve())
    elif action == "show":
        for k in sys.argv[2:]:
            show(load(k + ".json"))
    elif action in modes:
        call(action, action)
    else:
        raise SystemExit("Unknown action")


if __name__ == "__main__":
    main()
