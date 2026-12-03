"""Read handlers: GET /aircraft/{id} and GET /aircraft."""
import base64
import json
import os
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

TABLE = os.environ["AIRCRAFT_TABLE"]
MAX_LIMIT = 50
DEFAULT_LIMIT = 20

ddb = boto3.client("dynamodb")
_deser = TypeDeserializer()
_ser = TypeSerializer()


def _plain(value):
    """Convert DynamoDB Decimals to int/float for JSON."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _item(raw: dict) -> dict:
    return _plain({k: _deser.deserialize(v) for k, v in raw.items()})


def _resp(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def get_handler(event, context):
    aircraft_id = (event.get("pathParameters") or {}).get("id")
    if not aircraft_id:
        return _resp(400, {"error": "missing id"})
    try:
        out = ddb.get_item(TableName=TABLE, Key={"id": {"S": aircraft_id}})
    except Exception as exc:
        print(f"read failed: {exc!r}")
        return _resp(500, {"error": "read failed"})

    raw = out.get("Item")
    # Private records hidden until the key check from PUT/DELETE is shared.
    if not raw or raw.get("visibility", {}).get("S") == "private":
        return _resp(404, {"error": "not found"})
    return _resp(200, _item(raw))


def list_handler(event, context):
    params = event.get("queryStringParameters") or {}
    try:
        limit = min(max(int(params.get("limit", DEFAULT_LIMIT)), 1), MAX_LIMIT)
    except ValueError:
        return _resp(400, {"error": "limit must be an integer"})

    kwargs = {
        "TableName": TABLE,
        "Limit": limit,
        "FilterExpression": "visibility <> :p",
        "ExpressionAttributeValues": {":p": _ser.serialize("private")},
    }
    token = params.get("next_token")
    if token:
        try:
            kwargs["ExclusiveStartKey"] = json.loads(base64.urlsafe_b64decode(token))
        except Exception:
            return _resp(400, {"error": "invalid next_token"})

    try:
        out = ddb.scan(**kwargs)
    except Exception as exc:
        print(f"read failed: {exc!r}")
        return _resp(500, {"error": "read failed"})

    body = {"items": [_item(i) for i in out.get("Items", [])]}
    last = out.get("LastEvaluatedKey")
    if last:
        body["next_token"] = base64.urlsafe_b64encode(json.dumps(last).encode()).decode()
    return _resp(200, body)
