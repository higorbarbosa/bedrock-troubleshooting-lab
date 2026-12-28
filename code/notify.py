import boto3, json, os


def handler(event, ctx):
    d = event["detail"]
    note = dict(
        alarm=d["alarmName"],
        state=d["state"]["value"],
        time=event["time"],
        action="Query TraceLens for errorType and requestId. Check the diagnostic route before retrying.",
    )
    mid = boto3.client("sns").publish(
        TopicArn=os.environ["TOPIC"], Message=json.dumps(note)
    )["MessageId"]
    print(json.dumps(dict(note, messageId=mid)))
