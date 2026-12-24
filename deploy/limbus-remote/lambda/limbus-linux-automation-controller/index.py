"""Cloud-side EC2 lease. State Functions waits independently of the guest."""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

EC2 = boto3.client("ec2")
SSM = boto3.client("ssm")
FREE = boto3.client("freetier", region_name="us-east-1")
TABLE = boto3.resource("dynamodb").Table(os.environ["LEASE_TABLE"])
INSTANCE = os.environ["INSTANCE_ID"]
DOCUMENT = os.environ["GUEST_DOCUMENT"]
MAXIMUM = 3600
KST = timezone(timedelta(hours=9))  # Korea does not observe daylight saving time.


def host():
    vm = EC2.describe_instances(InstanceIds=[INSTANCE])["Reservations"][0]["Instances"][0]
    return vm["State"]["Name"], int(vm["LaunchTime"].timestamp())


def utcstamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def set_fields(job, **changes):
    names = {f"#k{i}": k for i, k in enumerate(changes)}
    values = {f":v{i}": v for i, v in enumerate(changes.values())}
    return TABLE.update_item(Key={"id": "instance"}, ConditionExpression="#owner = :owner",
                             UpdateExpression="SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(changes))),
                             ExpressionAttributeNames={**names, "#owner": "owner"},
                             ExpressionAttributeValues={**values, ":owner": job["owner"]})


def lease(job):
    row = TABLE.get_item(Key={"id": "instance"}, ConsistentRead=True).get("Item", {})
    return row if row.get("owner") == job["owner"] else None


def claim_item(item, now):
    try:
        TABLE.put_item(Item=item, ConditionExpression="attribute_not_exists(id) OR expires < :now",
                       ExpressionAttributeValues={":now": now})
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def arm(event):
    req = event["request"]
    mode = req.get("mode")
    if mode not in {"daily", "farm", "probe", "prepare", "power"}:
        return {"armed": False, "reason": "unknown mode"}
    now = int(time.time())
    key = None
    if req.get("scheduledAt") is not None:
        stamp = datetime.fromisoformat(req["scheduledAt"].replace("Z", "+00:00"))
        if mode != "daily" or stamp.tzinfo is None or not -10 <= now - stamp.timestamp() <= 180:
            return {"armed": False, "reason": "stale schedule event"}
        key = f"schedule:{int(stamp.timestamp())}"
    kst = datetime.fromtimestamp(now, KST)
    local_minute = kst.hour * 60 + kst.minute
    if mode == "daily" and (345 <= local_minute < 390 or kst.weekday() == 3 and 570 <= local_minute < 750):
        return {"armed": False, "reason": "refresh or maintenance window"}
    state, _ = host()
    if state == "stopped" and mode != "power":
        credit = FREE.get_account_plan_state()
        if (credit.get("accountPlanStatus") != "ACTIVE" or
                credit.get("accountPlanRemainingCredits", {}).get("amount", 0) < 20):
            return {"armed": False, "reason": "no verified AWS credit above reserve"}
    # A busy host can be a manual Mirror Dungeon run with no cloud lease.
    # Consume its scheduled slot before skipping so a scheduler retry cannot
    # start the same daily job after the player stops the instance.
    if key and not claim_item({"id": key, "expires": now + 172800}, now):
        return {"armed": False, "reason": "schedule already handled"}
    if state != "stopped":
        reason = ("scheduled daily skipped: preserve the active host session" if key else
                  "host already active or changing state")
        return {"armed": False, "reason": reason}
    # Only probe and preparation have shorter deadlines. Standard is always one hour.
    seconds = {"daily": MAXIMUM, "farm": MAXIMUM, "probe": 150, "prepare": 270, "power": 270}[mode]
    owner = event["execution"]
    job = {"armed": True, "owner": owner, "mode": mode, "deadline": utcstamp(now + seconds),
           "expiresAt": now + seconds, "timeoutSeconds": seconds}
    if not claim_item({"id": "instance", "owner": owner, "expires": now + seconds + 120,
                       "phase": "armed"}, now):
        return {"armed": False, "reason": "another launch holds the lease"}
    return job


def boot_types(preferred):
    if preferred == "c8a.xlarge":
        return preferred, "m8a.xlarge", "m7a.xlarge"
    return (preferred, "m7a.xlarge") if preferred == "m8a.xlarge" else (preferred,)


def start_stopped(ec2, instance_id, preferred, record):
    def read():
        return ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]

    def skipped(reason):
        record(phase="unowned", expires=int(time.time()) - 1)
        return {"owned": False, "reason": reason}

    types = boot_types(preferred)
    for index, target in enumerate(types):
        vm = read()
        if vm["State"]["Name"] != "stopped":
            return skipped("instance no longer stopped")
        if vm["InstanceType"] not in types:
            return skipped("unexpected instance type")
        try:
            if vm["InstanceType"] != target:
                ec2.modify_instance_attribute(InstanceId=instance_id, InstanceType={"Value": target})
                # Wait briefly for the new shape and never start over a racing console boot.
                for _ in range(6):
                    vm = read()
                    if vm["State"]["Name"] != "stopped":
                        return skipped("instance no longer stopped")
                    if vm["InstanceType"] == target:
                        break
                    time.sleep(0.4)
                else:
                    return skipped("new instance type not visible before start")
            record(phase="starting", requestedAt=int(time.time()), bootType=target)
            boot = ec2.start_instances(InstanceIds=[instance_id])["StartingInstances"][0]
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code == "InsufficientInstanceCapacity":
                if index + 1 < len(types):
                    # Keep the lease held but relinquish ownership of this rejected start.
                    record(phase="armed")
                    continue
                return skipped("insufficient capacity for configured instance types")
            if code == "IncorrectInstanceState":
                return skipped("instance no longer stopped")
            skipped("EC2 rejected start or instance type update")
            raise
        if boot["PreviousState"]["Name"] != "stopped":
            return skipped("instance was started by a different request")
        record(phase="owned")
        return {"owned": True, "instanceType": target, "fallback": index > 0}
    raise AssertionError("empty boot order")


def start(job):
    row = lease(job)
    if not row or row["phase"] != "armed":
        return {"owned": False}
    return start_stopped(EC2, INSTANCE, os.environ["PREFERRED_INSTANCE_TYPE"],
                         lambda **changes: set_fields(job, **changes))


def verify_boot_policy():
    preferred = os.environ["PREFERRED_INSTANCE_TYPE"]
    def probe(**args):
        try:
            EC2.modify_instance_attribute(InstanceId=INSTANCE, DryRun=True, **args)
        except ClientError as exc:
            return exc.response["Error"]["Code"]
        return "unexpected-success"
    return {"bootOrder": boot_types(preferred),
            "resizeDryRun": {t: probe(InstanceType={"Value": t}) for t in boot_types(preferred)},
            "unrelatedAttributeDryRun": probe(DisableApiTermination={"Value": True})}


def matching_boot(job):
    row = lease(job)
    if not row or row.get("phase") not in {"starting", "owned"}:
        return False
    state, launched = host()
    if state not in {"running", "pending"}:
        return False
    start_at = row["requestedAt"]
    return launched == row["launchTime"] if "launchTime" in row else start_at - 2 <= launched <= start_at + 120


def ready(job):
    if not matching_boot(job):
        return {"ready": False, "retry": int(time.time()) + 10 < job["expiresAt"]}
    state, launched = host()
    if state != "running":
        return {"ready": False, "retry": int(time.time()) + 10 < job["expiresAt"]}
    if job["mode"] == "power":
        set_fields(job, launchTime=launched, phase="finished", expires=int(time.time()) - 1)
        return {"ready": True, "retry": False}
    set_fields(job, launchTime=launched)
    rows = SSM.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [INSTANCE]}])
    online = any(x["PingStatus"] == "Online" for x in rows["InstanceInformationList"])
    return {"ready": online, "retry": int(time.time()) + 10 < job["expiresAt"]}


def send(job):
    if job["mode"] == "power" or not matching_boot(job):
        return {"sent": False}
    host_lifecycle = job["mode"] == "daily" and os.environ.get("HOST_DAILY_LIFECYCLE") == "enabled"
    parameters = {"Mode": [job["mode"]]}
    if host_lifecycle:
        parameters["HostLifecycle"] = ["enabled"]
    res = SSM.send_command(InstanceIds=[INSTANCE], DocumentName=DOCUMENT, TimeoutSeconds=60,
                           Parameters=parameters, Comment="Limbus managed launch")
    return {"sent": True, "commandId": res["Command"]["CommandId"], "hostLifecycle": host_lifecycle}


def status(job, command):
    if not matching_boot(job):
        return {"status": "host-changed"}
    try:
        res = SSM.get_command_invocation(CommandId=command, InstanceId=INSTANCE)
        result = {"status": res["Status"]}
        wallet = wallet_output(res.get("StandardOutputContent", ""))
        if wallet is not None:
            result["wallet"] = wallet
        return result  # Never forward raw guest logs or screenshots.
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "InvocationDoesNotExist":
            return {"status": "Pending"}
        raise


def wallet_output(stdout):
    prefix = "LIMBUS_WALLET_V1 "
    for line in reversed(stdout.splitlines()):
        if not line.startswith(prefix) or len(line) > 1024:
            continue
        try:
            record = json.loads(line[len(prefix):])
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        result = {}
        for phase in ("before", "after"):
            values = record.get(phase, {})
            if not isinstance(values, dict):
                values = {}
            result[phase] = {key: value for key, value in values.items()
                             if key in {"boxes", "modules", "lunacy", "enkephalin", "enkephalin_cap"}
                             and type(value) is int and 0 <= value <= 99_999_999
                             and (key != "enkephalin_cap" or value > 0)}
        before, after = result["before"], result["after"]
        if "lunacy" in before and "lunacy" in after and before["lunacy"] >= after["lunacy"]:
            result["lunacy_spent"] = before["lunacy"] - after["lunacy"]
        if "modules" in before and "modules" in after:
            result["module_change"] = after["modules"] - before["modules"]
        unknown = "???"
        energy = after.get("enkephalin", unknown)
        cap = after.get("enkephalin_cap")
        if cap is not None:
            energy = f"{energy}/{cap}"
        result["summary"] = (f"???? {after.get('modules', unknown)} ? ?? {after.get('boxes', unknown)}"
                             f" ? ???? {after.get('lunacy', unknown)}"
                             f" ? ?????? {result.get('lunacy_spent', unknown)} ? ???? {energy}")
        return result
    return None


def stop(job):
    if not matching_boot(job):
        return {"stopping": False, "reason": "not the boot owned by this execution"}
    status = EC2.stop_instances(InstanceIds=[INSTANCE], Force=False)["StoppingInstances"][0]
    set_fields(job, phase="finished", expires=int(time.time()) - 1)
    return {"stopping": True, "state": status["CurrentState"]["Name"]}


def handler(event, _context):
    name = event["action"]
    if name == "verify-boot-policy":
        return verify_boot_policy()
    if name == "arm":
        return arm(event)
    job = event["job"]
    if name == "status":
        return status(job, event["commandId"])
    return {"start": start, "ready": ready, "send": send, "stop": stop}[name](job)
