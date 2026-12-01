"""
ลบข้อมูลทดสอบของ load test ทั้งหมด (เฉพาะที่ขึ้นต้นด้วย "lt.") — ข้อมูลจริงและบัญชี mock ไม่โดน
  TABLE_PREFIX=cstu-v5- USER_POOL_ID=... python3 loadtest_cleanup.py          ดูจำนวนที่จะลบ
  TABLE_PREFIX=cstu-v5- USER_POOL_ID=... python3 loadtest_cleanup.py --yes    ลบจริง
"""
import os, sys
import boto3
from boto3.dynamodb.conditions import Attr, Key

P = os.environ.get("TABLE_PREFIX", "")
POOL = os.environ.get("USER_POOL_ID", "")
YES = "--yes" in sys.argv
if not P:
    sys.exit("ต้องตั้ง TABLE_PREFIX เช่น TABLE_PREFIX=cstu-v5-")
db = boto3.resource("dynamodb")


def scan(table, **kw):
    out, t = [], db.Table(table)
    while True:
        r = t.scan(**kw); out += r["Items"]
        if "LastEvaluatedKey" not in r: return out
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


students = [s["student_id"] for s in scan(P + "Students", ProjectionExpression="student_id",
                                           FilterExpression=Attr("student_id").begins_with("lt."))]
rec_keys = []
for sid in students:
    kw = {"KeyConditionExpression": Key("student_id").eq(sid), "ProjectionExpression": "student_id, record_key"}
    while True:
        r = db.Table(P + "StudentRecords").query(**kw); rec_keys += r["Items"]
        if "LastEvaluatedKey" not in r: break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
# กันตกหล่น: ผลการเรียน lt.* ที่ไม่มีแถวใน Students แล้ว (เช่น cleanup รอบก่อนหยุดกลางทาง)
known = {(k["student_id"], k["record_key"]) for k in rec_keys}
rec_keys += [k for k in scan(P + "StudentRecords", ProjectionExpression="student_id, record_key",
                             FilterExpression=Attr("student_id").begins_with("lt."))
             if (k["student_id"], k["record_key"]) not in known]
syncs =scan(P + "RegistrarSync", ProjectionExpression="#s, #a", ExpressionAttributeNames={"#s": "source", "#a": "at"},
             FilterExpression=Attr("trigger").begins_with("upload:lt.") | Attr("trigger").begins_with("manual:lt."))
users = []
if POOL:
    cog = boto3.client("cognito-idp")
    for page in cog.get_paginator("list_users").paginate(UserPoolId=POOL):
        users += [u["Username"] for u in page["Users"] if u["Username"].startswith("lt.")]

print(f"นักศึกษาทดสอบ {len(students)} คน | ผลการเรียน {len(rec_keys)} แถว | ประวัติ upload {len(syncs)} รายการ | "
      f"บัญชี Cognito {len(users) if POOL else '(ไม่ได้ตั้ง USER_POOL_ID)'}")
if not YES:
    sys.exit("ยังไม่ลบ — ใส่ --yes เพื่อลบจริง")

with db.Table(P + "StudentRecords").batch_writer() as w:
    for k in rec_keys: w.delete_item(Key=k)
with db.Table(P + "Students").batch_writer() as w:
    for sid in students: w.delete_item(Key={"student_id": sid})
with db.Table(P + "RegistrarSync").batch_writer() as w:
    for k in syncs: w.delete_item(Key=k)
for u in users:
    cog.admin_delete_user(UserPoolId=POOL, Username=u)
print("ลบข้อมูลทดสอบเรียบร้อย")
