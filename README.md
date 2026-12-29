# Hands-on | Troubleshooting Amazon Bedrock with CloudWatch, AWS X-Ray and Amazon Q Developer

[Português (Brasil)](README.pt-BR.md) · **TraceLens AI** · AIP-C01 · Task 2.5 · Skill 2.5.6

Support teams rely on an order assistant to explain what happens after a customer reports a damaged delivery. The application looks up the return policy and drafts a short reply. An engineer on call needs to work out what happened between the customer clicking Send and seeing that reply.

In this exercise, the customer is asking about **order 417**. One answer ends at “Please notify our customer service”. Another request takes ten seconds and fails. Three different incidents produce the same HTTP 502. Where would you start if all you had was the request ID?

We'll send the same synthetic case through an IAM-protected API, follow it into Lambda and Amazon Nova Micro, and compare the model's stop reason with the API status and the X-Ray timeline. By the end you'll be able to separate a policy decision, an inference error, and a timeout that happened before inference even started.

**Plan for 35–50 minutes in us-east-1.** This lab stands on its own. The policy is embedded in a synthetic prompt. No order database, customer records or earlier lab is needed. To explore the [recorded requests](sample.json) without an AWS account, download this repository, run `python3 dashboard.py --sample` with Python 3.10+ and open `tracelens.html`. The viewer makes no AWS calls.

![Three of nine requests returned 502. Find the two HTTP 200 responses that stopped for different reasons.](images/panel-0-healthy.png)

*Three of nine requests returned 502. Find the two HTTP 200 responses that stopped for different reasons.*

## Architecture · Tracing REST requests and routing Lambda alarms

![AWS request and alarm paths](architecture/flow-en.png)

*Follow the request across the top. The lower half shows trace collection and a separate incident notification path.*

1. **Sign.** The CloudShell client signs POST /support or /denied using SigV4 and temporary credentials. Each request uses a predefined scenario.
2. **Authorize.** API Gateway REST checks the caller's execute-api:Invoke permission. Each route invokes its own Lambda with a separate role. A signed request can still fail downstream.
3. **Infer.** Support calls Bedrock Converse with Nova Micro. Only blocked attaches a word filter. Denied deliberately lacks bedrock:InvokeModel. Both functions run the [same handler](code/worker.py).
4. **Trace.** API Gateway and Lambda use active tracing. For sampled requests, the handler emits Preparation and Bedrock.Converse subsegments to the X-Ray daemon. These measure local preparation and the SDK round trip.
5. **Observe.** CloudWatch stores structured events and Lambda metrics. An alarm watches the sum of Support Errors over one minute. One unhandled failure is enough. Missing data counts as nonbreaching.
6. **Route.** An EventBridge rule matches this alarm's transition into ALARM. A repeated failure while already in ALARM may produce no new transition.
7. **Summarize.** The [Notify function](code/notify.py) receives the state change and adds a diagnostic instruction. It doesn't change permissions or retry an order.
8. **Publish.** Amazon SNS accepts the message and returns a MessageId. The topic has no subscribers. This verifies publication without sending email or SMS.

<details><summary>Mermaid</summary>

```mermaid
flowchart LR
  C[CloudShell] -->|SigV4| A[API Gateway REST]
  A --> L[Support / Denied]
  L --> B[Bedrock Converse]
  A -.-> X[X-Ray]
  L -.-> X
  L --> W[CloudWatch]
  W -->|ALARM| E[EventBridge]
  E --> N[Notify]
  N --> S[SNS]
```
</details>

## Prerequisites

- [ ] Sign in to an AWS sandbox and select **US East (N. Virginia)**. Verify access to Amazon Nova Micro in the Bedrock model catalog. This lab uses the regional ID `amazon.nova-micro-v1:0`.
- [ ] Review [stack.py](code/stack.py) with your administrator. Your lab identity needs CloudFormation deployment and deletion rights for the listed services, permission to create and pass the three scoped IAM roles, invoke the lab API, and read logs, traces, alarms and dashboard data. Do not change an existing role to reproduce an error.
- [ ] Open **CloudShell** from the console toolbar. Use the standard environment with internet access and room in your home directory. Git, AWS CLI, Python and Boto3 are already installed. Keep the directory until deletion.
- [ ] Optional for step 8 only. Use VS Code with [Amazon Q Developer](https://docs.aws.amazon.com/amazonq/latest/qdeveloper-ug/q-in-IDE-setup.html) and a supported sign-in. You can also review the evidence manually.

**Cost planning · December 2026, us-east-1.** Allow US$0–1 for one short run using these fixtures and immediate cleanup. This is an estimate, not a spending cap. The alarm, dashboard, log storage and queries, X-Ray, API calls, Lambda, EventBridge, SNS and Bedrock can incur charges. Avoid leaving the stack deployed. Review [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/), [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) and [X-Ray pricing](https://aws.amazon.com/xray/pricing/).

### 1. Deploy an isolated support API

#### Explore the project

📂 **bedrock-troubleshooting-lab/**<br>
├─ 📄 [`code/stack.py`](code/stack.py) — defines the incident scenarios<br>
├─ 📄 [`code/worker.py`](code/worker.py) — handles API requests<br>
└─ 📄 [`code/notify.py`](code/notify.py) — adds diagnostic guidance

☁️ **What gets created** · `lab.py deploy` — API Gateway exposes Lambda routes. CloudWatch alarms flag failures, EventBridge routes state changes and SNS accepts alerts on a topic without subscribers.

Run the following in CloudShell. The seven local tests use mocks and a loopback server. They make no AWS calls. The last command creates a uniquely named stack and saves its ID in `.run/id`.

```bash
git clone https://github.com/higorbarbosa/bedrock-troubleshooting-lab.git trace56
cd trace56
ls -1
```

Check that the listing includes `code`. If it’s missing, check your directory with `pwd` before continuing.

```bash
python3 -m unittest discover tests
python3 lab.py deploy
```

Wait for CREATE_COMPLETE. Open **CloudFormation → Stacks → your tracelens stack → Resources**. Compare the resources with `python3 lab.py status`. If creation rolls back, check the first failed event before proceeding.

![The deployment includes both API methods, three roles and the logging resources.](images/stack.png)

*The deployment includes both API methods, three roles and the logging resources.*

Copy Api and Support from the status output into these variables. The IDs in the screenshots belonged to a temporary stack.

```bash
read -p "Api: " API
read -p "Support: " SUPPORT
aws apigateway get-resources --rest-api-id "$API" --query 'items[].{Path:path,Methods:resourceMethods}'
aws lambda get-function-configuration --function-name "$SUPPORT" --query '{Function:FunctionName,Tracing:TracingConfig,Timeout:Timeout,Runtime:Runtime,Memory:MemorySize,State:State}'
```

![Both paths expose POST. Inspect Method request in API Gateway to confirm AWS_IAM.](images/routes.png)

*Both paths expose POST. Inspect Method request in API Gateway to confirm AWS_IAM.*

![Active tracing and the ten-second Lambda timeout will explain two later observations.](images/config.png)

*Active tracing and the ten-second Lambda timeout will explain two later observations.*

### 2. Reproduce the incidents

Run baseline once. The [client](lab.py) signs nine requests in sequence and saves one file per scenario. Expect three HTTP 502 responses and a deliberate ten-second wait. Give CloudWatch a few minutes to ingest events. Repeating a mode replaces its local file and adds another log entry.

```bash
python3 lab.py baseline
python3 lab.py show healthy short
```

![Both calls returned HTTP 200. Only short stopped at max_tokens.](images/short.png)

*Both calls returned HTTP 200. Only short stopped at max_tokens.*

To inspect your own run alongside the screenshots, generate the [offline viewer](dashboard.py) now. In CloudShell choose **Actions → Download file**, paste the printed path, and open the downloaded HTML. Select a row to open Scenario replay. Rebuild the report after the control run. It contains synthetic prompts and responses. Never upload real customer data.

```bash
python3 dashboard.py
```

![Read the policy before accepting the reference answer. The five days apply to the refund after inspection.](images/panel-1-healthy.png)

*Read the policy before accepting the reference answer. The five days apply to the refund after inspection.*

![“Please notify our customer service” consumed the entire five-token budget.](images/panel-1-short.png)

*“Please notify our customer service” consumed the entire five-token budget.*

![Request inspector exposes the Lambda request ID, X-Ray trace ID and stop reason.](images/panel-2-short.png)

*Request inspector exposes the Lambda request ID, X-Ray trace ID and stop reason.*

**An important distinction.** Our reference reply moved the deadline from the refund to the inspection. It ended normally but changed the policy. Restoring maxTokens to 125 addresses the truncation. Separately, test whether the response preserves which event starts the deadline.

### 3. Investigate three different 502 responses

Start with the Lambda request ID. The client also captures the API Gateway ID. Use the trace ID to connect services. These identifiers serve different purposes.

```bash
python3 lab.py show invalid denied timeout
```

![The handler maps two distinct Bedrock exceptions to the same application status.](images/errors.png)

*The handler maps two distinct Bedrock exceptions to the same application status.*

![The upstream 400 identifies a validation failure. The injected maxTokens value was 999999.](images/panel-2-invalid.png)

*The upstream 400 identifies a validation failure. The injected maxTokens value was 999999.*

![The upstream 403 came from Bedrock after the caller had passed API authorization.](images/panel-2-denied.png)

*The upstream 403 came from Bedrock after the caller had passed API authorization.*

Compare **Lambda → Functions → Denied → Configuration → Permissions** with Support. Follow each execution role to its inline policy. Only Support is allowed to invoke this model. For invalid, fix the parameter. For denied, verify the exact principal, action and model ARN. Use the permitted Support route for the control. Leave the deliberately restricted role intact.

![The third 502 arrived after 10,029 ms. The client correlated the pre-timeout marker with the Lambda REPORT line.](images/timeout.png)

*The third 502 arrived after 10,029 ms. The client correlated the pre-timeout marker with the Lambda REPORT line.*

![Lambda stopped before Converse. A missing response has no meaningful model token count.](images/panel-2-timeout.png)

*Lambda stopped before Converse. A missing response has no meaningful model token count.*

If the client says Unconfirmed, inspect the Support log stream after ingestion. Filter for before_timeout and look for the same request ID in REPORT with status timeout. A 502 alone cannot establish that cause. Keep other callers out of the lab during this correlation.

### 4. Find policy interventions and excess context with Logs Insights

Open **CloudWatch → Logs Insights**. Select the two log groups starting with /aws/lambda/ followed by your Support and Denied names. Set the last two hours, select Logs Insights QL and run this query. Expand a result and compare requestId with Request inspector.

```sql
fields @timestamp, mode, requestId, traceId, stopReason, inputTokens, outputTokens
| filter phase = "complete" and stopReason in ["max_tokens", "guardrail_intervened"]
| sort @timestamp desc
```

Run the same investigation from CloudShell with four saved aggregations. These commands query the actual log groups. The errors query counts events, including the simulated retry marker. The timeout never emitted a completion record.

```bash
python3 lab.py query errors stops
python3 lab.py query tokens latency
python3 lab.py show blocked context
```

![Compare exception counts with the successful HTTP responses that stopped early.](images/stops.png)

*Compare exception counts with the successful HTTP responses that stopped early.*

![Compare maximum input tokens per scenario. An input spike can occur without an HTTP error.](images/tokens.png)

*Compare maximum input tokens per scenario. An input spike can occur without an HTTP error.*

![The blocked request returned a policy message. Context completed with 753 input tokens.](images/guard.png)

*The blocked request returned a policy message. Context completed with 753 input tokens.*

![COBALTTEST deliberately matches the lab's custom word filter.](images/panel-1-blocked.png)

*COBALTTEST deliberately matches the lab's custom word filter.*

![The application can route guardrail_intervened for review without retrying the same text.](images/panel-2-blocked.png)

*The application can route guardrail_intervened for review without retrying the same text.*

Open **Amazon Bedrock → Guardrails** and find your stack name. Check the word filter. Only the blocked fixture attaches this guardrail. This is a known match, so it cannot measure false positives. Before changing a production policy, evaluate labeled examples with the policy owner. [Guardrails with Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-use-converse-api.html)

![The prompt repeats one shipping update 90 times. Compare the 753 input tokens with the original 33.](images/panel-1-context.png)

*The prompt repeats one shipping update 90 times. Compare the 753 input tokens with the original 33.*

Remove duplicates before assembling the prompt. Keep facts that affect the answer. This sample tests wasted context, not a context window overflow. The app logs metadata without the raw prompt. The downloadable fixture includes the synthetic text for inspection.

### 5. Locate latency in AWS X-Ray

Open **CloudWatch → Traces**, choose 15 minutes or a wider interval covering the run, and click **Run query**. Open the trace matching slow. If sampled is false or the trace hasn't arrived yet, wait for ingestion or run `python3 lab.py slow` once more. Sampling varies. [API Gateway tracing](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-xray.html)

```bash
python3 lab.py show slow retry
python3 lab.py trace
```

![The application added 1,400 ms in slow and 500 ms in retry.](images/delay.png)

*The application added 1,400 ms in slow and 500 ms in retry.*

![Follow the signed request from the REST stage into the function.](images/map.png)

*Follow the signed request from the REST stage into the function.*

![Preparation accounts for 1.40 seconds. Bedrock.Converse accounts for 495 ms on this trace.](images/timeline.png)

*Preparation accounts for 1.40 seconds. Bedrock.Converse accounts for 495 ms on this trace.*

![The command reads sampled segments through BatchGetTraces. Match the trace ID before comparing durations.](images/span.png)

*The command reads sampled segments through BatchGetTraces. Match the trace ID before comparing durations.*

![The first client request included work outside Converse. The gap alone cannot prove a cold start.](images/panel-3-healthy.png)

*The first client request included work outside Converse. The gap alone cannot prove a cold start.*

![The handler measured 496 ms around the SDK call. A millisecond of rounding separates it from X-Ray.](images/panel-3-slow.png)

*The handler measured 496 ms around the SDK call. A millisecond of rounding separates it from X-Ray.*

Do not sum nested spans. The Lambda duration includes the child operations. The client includes additional overhead. The SDK timer measures a complete round trip, including network time. This lab uses nonstreaming Converse and does not measure time to first token.

![Open the timeout trace next. The API stage reports a fault after about ten seconds.](images/fault.png)

*Open the timeout trace next. The API stage reports a fault after about ten seconds.*

![No SDK duration was recorded. The handler slept for 12 seconds with a 10-second deadline.](images/panel-3-timeout.png)

*No SDK duration was recorded. The handler slept for 12 seconds with a 10-second deadline.*

### 6. Distinguish simulated throttling from service errors

Read the retry branch in [worker.py](code/worker.py). It writes a SimulatedThrottling event and sleeps 500 ms. It makes one real Converse call. The attempts field counts the synthetic attempt as well. We never saturated a Bedrock quota.

![The final request succeeded. Use the event log to see the earlier simulated fault.](images/panel-2-retry.png)

*The final request succeeded. Use the event log to see the earlier simulated fault.*

![The extra delay occurs before the 390 ms SDK call.](images/panel-3-retry.png)

*The extra delay occurs before the 390 ms SDK call.*

For a real [ThrottlingException](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html), check HTTP 429 and the model's InvocationThrottles metric. Bound retry attempts, add backoff with jitter, and check the remaining Lambda time budget. Do not retry an invalid parameter or missing authorization unchanged.

### 7. Follow the alarm through EventBridge and SNS

In **CloudWatch → Dashboards**, select your stack and choose 1h. The four widgets describe the Support Lambda. Lambda Throttles and Bedrock InvocationThrottles refer to different limits. A handled 502 response can count as a successful Lambda execution. A timeout increments Lambda Errors.

![Inspect invocations, errors, duration and throttles for Support over the same interval.](images/dashboard.png)

*Inspect invocations, errors, duration and throttles for Support over the same interval.*

```bash
aws cloudwatch describe-alarm-history --alarm-name "${SUPPORT%-Support}" --history-item-type StateUpdate --query 'AlarmHistoryItems[].[Timestamp,HistorySummary]' --output table
python3 lab.py alert
```

![Alarm history retains the transition even after the one-minute window passes.](images/history.png)

*Alarm history retains the transition even after the one-minute window passes.*

![The alarm returned to OK. The notification log still shows the earlier ALARM and the SNS MessageId.](images/notify.png)

*The alarm returned to OK. The notification log still shows the earlier ALARM and the SNS MessageId.*

If the log is empty, wait a few minutes. Look at the alarm's state history, the rule's matched events, then the Notify log group. Check the exact alarm name. The event contains an alarm transition, not the individual customer request. Relate the time window to the application logs before assigning a cause.

### 8. Check a diagnosis from Amazon Q Developer

Open an empty VS Code window and choose **Amazon Q → Chat**. Confirm that only the synthetic example is in context. Never paste credentials, account details, or real support conversations. Try this prompt.

```text
Compare these synthetic cases. Give one likely cause and one verification
per case. No tools or edits.
POST /support   HTTP 200  stopReason=max_tokens  outputTokens=5
POST /support   HTTP 502  ValidationException    upstreamStatus=400
POST /denied    HTTP 502  AccessDeniedException  upstreamStatus=403
POST /support   HTTP 502  Lambda REPORT timeout  10000 ms
Nova Micro via Converse. Invalid sets maxTokens=999999.
Denied lacks bedrock:InvokeModel. Timeout precedes the SDK call.
```

![The editor contains sanitized evidence. The first question deliberately omits the sleep statement.](images/q2.png)

*The editor contains sanitized evidence. The first question deliberately omits the sleep statement.*

Our first response suggested investigating initialization or a pre-inference bottleneck. Both were hypotheses. Add the missing line and ask whether the evidence proves a cold start.

```text
Additional evidence: worker.py deliberately calls time.sleep(12) before
Converse. Lambda timeout is 10 s. Does this prove a cold start?
Give the root cause and one regression test in 45 words. No tools or edits.
```

![The diagnosis improved. The proposed test called worker.handle, a function that does not exist.](images/q3.png)

*The diagnosis improved. The proposed test called worker.handle, a function that does not exist.*

The real entry point is worker.handler. A test that accepts any exception could pass after an AttributeError. Read [test_deadline](tests/test_worker.py). It uses the template timeout, raises a specific test exception at the simulated deadline, and verifies that the SDK client was never created. Compare that with the real REPORT record from step 3.

### 9. Run healthy controls and compare outcomes

Keep the incident files. The fixed command submits nine new requests with the normal prompt, authorized route and 125-token limit. It saves fixed-* files alongside the baseline. This controlled comparison changes multiple variables. It does not redeploy a fix, measure a real retry policy, or prove the answers are accurate.

```bash
python3 lab.py fixed
python3 lab.py show fixed-short fixed-invalid fixed-timeout
python3 dashboard.py
```

![Read the actual wording of each control. Successful completions still require a policy check.](images/controls.png)

*Read the actual wording of each control. Successful completions still require a policy check.*

![Download the HTML again and open Control comparison. With nine observations the nearest-rank p95 is the maximum.](images/panel-4-healthy.png)

*Download the HTML again and open Control comparison. With nine observations the nearest-rank p95 is the maximum.*

| Metric | Incident mix | Healthy controls |
| --- | ---: | ---: |
| Requests | 9 | 9 |
| HTTP errors | 3 | 0 |
| max_tokens / guardrail_intervened | 1 / 1 | 0 / 0 |
| Client p50 | 929 ms | 500 ms |
| Client p95 | 10,029 ms | 1,299 ms |
| Input / output tokens reported | 885 / 201 | 297 / 470 |
| Illustrative inference cost | $0.000059 | $0.000076 |

Using illustrative Nova Micro rates of $0.035 per million input tokens and $0.14 per million output tokens, multiply each reported total by its rate and divide by one million. The healthy calls produced more output. Missing usage is recorded as zero for display. This estimate excludes infrastructure, guardrails and any unreported usage. Check [current rates](https://aws.amazon.com/bedrock/pricing/) and your bill separately.

#### Optional · Run a scenario from your computer

For a live browser simulator, start from a **separate local clone instead of CloudShell**. Use [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), Python 3.10+, Git and a configured [IAM Identity Center profile](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html). Follow the same access requirements. Do not duplicate a running deployment. The extra calls cost money.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install boto3
export AWS_PROFILE=your-lab-profile
aws sso login
python3 lab.py deploy
python3 simulate.py
```

Open http://127.0.0.1:8773 in a local browser. Select a scenario and choose **Run one request**. Return to the root address for another case. Signatures stay in the local Python process. Stop the server with Ctrl+C before cleanup. We tested the live AWS workflow from CloudShell and the [browser adapter](simulate.py) locally with a mocked subprocess.

### 10. Remove the resources

Save your export first. Use the same account, directory and credentials. The cleanup command checks the recorded stack ID, name prefix and Lab tag before deleting the stack. If your session expired, sign back in and return to the same directory.

```bash
python3 lab.py cleanup
```

![Check each resource for DELETE_COMPLETE, including the log groups and execution roles.](images/deleted.png)

*Check each resource for DELETE_COMPLETE, including the log groups and execution roles.*

```bash
STACK=$(python3 -c 'import json; print(json.load(open(".run/id")))')
aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].[StackName,StackStatus]' --output table
aws cloudformation list-stack-resources --stack-name "$STACK" --query 'length(StackResourceSummaries[?ResourceStatus==`DELETE_COMPLETE`])'
NAME=$(echo "$STACK" | cut -d/ -f2)
aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$NAME" --query 'length(logGroups)'
```

![Our run ended with DELETE_COMPLETE, 24 deleted resources and zero matching log groups.](images/verified.png)

*Our run ended with DELETE_COMPLETE, 24 deleted resources and zero matching log groups.*

If you lose .run/id, open CloudFormation, match your exact stack name, region and Lab tag, then delete only that stack. For DELETE_FAILED, inspect Events and resolve the reported dependency before retrying. CloudWatch metrics and X-Ray traces age out according to service retention. Remove the disposable clone after verifying deletion.

## Exam tips

- **HTTP 200 with a partial answer.** Check stopReason before changing a timeout.
- **A slow request.** Correlate IDs and compare child durations. SDK duration can include more than model execution.
- **Different failures with the same status.** Compare the API response with the upstream exception, Lambda REPORT and the execution role.
- **An unexpected block.** Check the applied guardrail and its version before attributing the refusal to the model.
- **A proposed fix.** Verify it against the actual handler and a test that can fail for the right reason.

## Summary

For order 417, the five-token limit explained the unfinished sentence. The ten-second failure occurred before inference. The most subtle issue was a fluent reply that changed when the refund clock starts. Keep the original policy beside the trace. You need both to decide whether the customer received a useful answer.
