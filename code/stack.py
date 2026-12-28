from pathlib import Path


def ref(k):
    return {"Ref": k}


def sub(k):
    return {"Fn::Sub": k}


def arn(k):
    return {"Fn::GetAtt": [k, "Arn"]}


def build():
    R = {}

    def add(key, kind, **p):
        R[key] = {"Type": "AWS::" + kind, "Properties": p}

    def permit(a, r):
        return dict(Effect="Allow", Action=a, Resource=r)

    def role(n, extra):
        policy = dict(
            Version="2012-10-17",
            Statement=[
                permit(
                    ["logs:CreateLogStream", "logs:PutLogEvents"],
                    sub(
                        "arn:aws:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/${AWS::StackName}-"
                        + n
                        + ":*"
                    ),
                ),
                permit(["xray:PutTraceSegments", "xray:PutTelemetryRecords"], "*"),
            ]
            + extra,
        )
        add(
            n + "Role",
            "IAM::Role",
            AssumeRolePolicyDocument=dict(
                Version="2012-10-17",
                Statement=[
                    dict(
                        Effect="Allow",
                        Principal=dict(Service="lambda.amazonaws.com"),
                        Action="sts:AssumeRole",
                    )
                ],
            ),
            Policies=[dict(PolicyName="Lab", PolicyDocument=policy)],
        )

    add(
        "Filter",
        "Bedrock::Guardrail",
        Name=ref("AWS::StackName"),
        BlockedInputMessaging="Synthetic product blocked for review.",
        BlockedOutputsMessaging="Output withheld.",
        WordPolicyConfig=dict(WordsConfig=[dict(Text="COBALTTEST")]),
    )
    add("Alerts", "SNS::Topic")
    add(
        "Api",
        "ApiGateway::RestApi",
        Name=ref("AWS::StackName"),
        EndpointConfiguration=dict(Types=["REGIONAL"]),
    )
    role(
        "Support",
        [
            permit(
                "bedrock:InvokeModel",
                sub(
                    "arn:aws:bedrock:${AWS::Region}::foundation-model/amazon.nova-micro-v1:0"
                ),
            ),
            permit(
                "bedrock:ApplyGuardrail",
                sub(
                    "arn:aws:bedrock:${AWS::Region}:${AWS::AccountId}:guardrail/${Filter.GuardrailId}"
                ),
            ),
        ],
    )
    role("Denied", [])
    role("Notify", [permit("sns:Publish", ref("Alerts"))])
    for n in ["Support", "Denied", "Notify"]:
        name = sub("${AWS::StackName}-" + n)
        add(
            n + "Logs",
            "Logs::LogGroup",
            LogGroupName=sub("/aws/lambda/${AWS::StackName}-" + n),
            RetentionInDays=1,
        )
        code = (
            Path(__file__)
            .with_name("notify.py" if n == "Notify" else "worker.py")
            .read_text()
        )
        add(
            n,
            "Lambda::Function",
            FunctionName=name,
            Runtime="python3.13",
            Handler="index.handler",
            Code=dict(ZipFile=code),
            MemorySize=256,
            Timeout=10,
            Role=arn(n + "Role"),
            TracingConfig=dict(Mode="Active"),
            Environment=dict(
                Variables=(
                    dict(TOPIC=ref("Alerts"))
                    if n == "Notify"
                    else dict(GUARD={"Fn::GetAtt": ["Filter", "GuardrailId"]})
                )
            ),
        )
        R[n]["DependsOn"] = n + "Logs"
        if n == "Notify":
            continue
        path = n.lower()
        add(
            n + "Path",
            "ApiGateway::Resource",
            RestApiId=ref("Api"),
            ParentId={"Fn::GetAtt": ["Api", "RootResourceId"]},
            PathPart=path,
        )
        add(
            n + "Method",
            "ApiGateway::Method",
            RestApiId=ref("Api"),
            ResourceId=ref(n + "Path"),
            AuthorizationType="AWS_IAM",
            HttpMethod="POST",
            Integration=dict(
                Type="AWS_PROXY",
                IntegrationHttpMethod="POST",
                Uri=sub(
                    "arn:aws:apigateway:${AWS::Region}:lambda:path/2015-03-31/functions/${"
                    + n
                    + ".Arn}/invocations"
                ),
            ),
        )
        add(
            n + "Permission",
            "Lambda::Permission",
            FunctionName=ref(n),
            Principal="apigateway.amazonaws.com",
            Action="lambda:InvokeFunction",
            SourceArn=sub(
                "arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Api}/*/POST/"
                + path
            ),
        )
    add("Deployment", "ApiGateway::Deployment", RestApiId=ref("Api"))
    R["Deployment"]["DependsOn"] = ["SupportMethod", "DeniedMethod"]
    add(
        "Stage",
        "ApiGateway::Stage",
        RestApiId=ref("Api"),
        DeploymentId=ref("Deployment"),
        StageName="lab",
        TracingEnabled=True,
    )
    dims = [dict(Name="FunctionName", Value=ref("Support"))]
    add(
        "Alarm",
        "CloudWatch::Alarm",
        AlarmName=ref("AWS::StackName"),
        Namespace="AWS/Lambda",
        MetricName="Errors",
        Dimensions=dims,
        Statistic="Sum",
        Period=60,
        EvaluationPeriods=1,
        Threshold=1,
        ComparisonOperator="GreaterThanOrEqualToThreshold",
        TreatMissingData="notBreaching",
    )
    add(
        "Rule",
        "Events::Rule",
        EventPattern={
            "source": ["aws.cloudwatch"],
            "detail-type": ["CloudWatch Alarm State Change"],
            "detail": {"alarmName": [ref("Alarm")], "state": {"value": ["ALARM"]}},
        },
        Targets=[dict(Id="diagnosis", Arn=arn("Notify"))],
    )
    add(
        "AllowEvents",
        "Lambda::Permission",
        FunctionName=ref("Notify"),
        Action="lambda:InvokeFunction",
        Principal="events.amazonaws.com",
        SourceArn=arn("Rule"),
    )
    import json

    add(
        "Board",
        "CloudWatch::Dashboard",
        DashboardName=ref("AWS::StackName"),
        DashboardBody=sub(
            json.dumps(
                dict(
                    widgets=[
                        dict(
                            type="metric",
                            x=i % 2 * 12,
                            y=i // 2 * 6,
                            width=12,
                            height=6,
                            properties=dict(
                                metrics=[
                                    ["AWS/Lambda", k, "FunctionName", "${Support}"]
                                ],
                                title=k,
                                region="us-east-1",
                                period=60,
                                stat="Average" if k == "Duration" else "Sum",
                            ),
                        )
                        for i, k in enumerate(
                            ["Invocations", "Errors", "Duration", "Throttles"]
                        )
                    ]
                )
            )
        ),
    )
    return dict(
        Resources=R,
        Outputs={
            k: dict(Value=ref(k))
            for k in ["Api", "Support", "Denied", "Notify", "Board"]
        },
    )
