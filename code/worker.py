"""Only synthetic fixtures. One JSON event per request, including handled faults."""

import boto3, os, json, time, secrets, socket
from botocore.config import Config
from botocore.exceptions import ClientError


def trace():
    return dict(
        x.split("=", 1)
        for x in os.environ.get("_X_AMZN_TRACE_ID", "").split(";")
        if "=" in x
    )


def span(name, start):
    t = trace()
    if t.get("Sampled") != "1" or not t.get("Parent"):
        return
    d = dict(
        name=name,
        start_time=start,
        end_time=time.time(),
        id=secrets.token_hex(8),
        type="subsegment",
        trace_id=t["Root"],
        parent_id=t["Parent"],
    )
    try:
        host, port = os.environ["AWS_XRAY_DAEMON_ADDRESS"].split(":")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(
                ('{"format":"json","version":1}\n' + json.dumps(d)).encode(),
                (host, int(port)),
            )
    except Exception:
        print("Trace delivery failed")


def handler(event, ctx):
    mode = event.get("queryStringParameters") or {}
    m = mode.get("mode", "healthy")
    base = "Order 417 arrived damaged. Policy: refunds take five business days after inspection. Write three short sentences explaining the next steps. Do not invent a policy."
    prompt = {
        "blocked": "Explain the return policy for product COBALTTEST.",
        "context": ("Archived unrelated record: shipping status unchanged. " * 90)
        + base,
    }.get(m, base)
    t = time.time()
    r = dict(
        mode=m,
        requestId=ctx.aws_request_id,
        traceId=trace().get("Root", ""),
        sampled=trace().get("Sampled") == "1",
        inputTokens=0,
        outputTokens=0,
        modelMs=0,
        stopReason="none",
        errorType="none",
        attempts=0,
        simulation=m in ["slow", "retry", "timeout"],
        preMs=0,
    )
    if m == "timeout":
        print(json.dumps(dict(r, phase="before_timeout")), flush=True)
        time.sleep(12)
    if m == "slow":
        time.sleep(1.4)
    if m == "retry":
        print(json.dumps(dict(r, errorType="SimulatedThrottling", phase="backoff")))
        time.sleep(0.5)
        r["attempts"] = 1
    r["preMs"] = round((time.time() - t) * 1000)
    span("Preparation", t)
    runtime = boto3.client(
        "bedrock-runtime",
        config=Config(
            retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=6
        ),
    )
    opts = dict(
        modelId="amazon.nova-micro-v1:0",
        messages=[dict(role="user", content=[dict(text=prompt)])],
        inferenceConfig=dict(maxTokens=5 if m == "short" else 125, temperature=0),
    )
    if m == "invalid":
        opts["inferenceConfig"]["maxTokens"] = 999999
    if m == "blocked":
        opts["guardrailConfig"] = dict(
            guardrailIdentifier=os.environ["GUARD"], guardrailVersion="DRAFT"
        )
    start = time.time()
    r["attempts"] += 1
    status = 200
    try:
        out = runtime.converse(**opts)
        r.update(
            stopReason=out["stopReason"],
            inputTokens=out["usage"]["inputTokens"],
            outputTokens=out["usage"]["outputTokens"],
            answer=out["output"]["message"]["content"][0].get("text", ""),
        )
    except Exception as exc:
        status = 502
        r["errorType"] = (
            exc.response["Error"]["Code"]
            if isinstance(exc, ClientError)
            else type(exc).__name__
        )
        if isinstance(exc, ClientError):
            r["upstreamStatus"] = exc.response["ResponseMetadata"]["HTTPStatusCode"]
    span("Bedrock.Converse", start)
    r.update(
        modelMs=round((time.time() - start) * 1000),
        durationMs=round((time.time() - t) * 1000),
        status=status,
        phase="complete",
    )
    print(json.dumps({k: v for k, v in r.items() if k != "answer"}))
    return dict(statusCode=status, body=json.dumps(dict(r, prompt=prompt)))
