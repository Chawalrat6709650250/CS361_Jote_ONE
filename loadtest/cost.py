"""
V6 cost analysis: ค่าใช้จ่ายของ "ค้นหารายวิชา" ก่อน/หลังแก้ ต่อ 1 ล้าน request
ใช้ราคาจริงจาก AWS Price List API (ap-southeast-2) + metric จริงจาก CloudWatch ช่วงที่รัน load test

รัน (ใน Ubuntu, ใช้ AWS key เดิม):
  python3 cost.py | tee loadtest/results/cost.txt
"""
import json
from datetime import datetime, timezone, timedelta
import boto3

REGION = "ap-southeast-2"
STACK = "cstu-v5"
FN = f"{STACK}-GetCurriculumApi"
TABLES = [f"{STACK}-CurriculumData", f"{STACK}-Courses"]   # 2 ตารางที่ค้นหารายวิชา scan

TH = timezone(timedelta(hours=7))
# ช่วงเวลา load test (เวลาไทย) และจำนวน request "2 ค้นหารายวิชา" จาก Locust
RUNS = {
    "before": dict(start=datetime(2026, 11, 29, 13, 3, tzinfo=TH), end=datetime(2026, 11, 29, 13, 16, tzinfo=TH),
                   searches=3083, bytes_per_search=137195),   # full, ไม่บีบอัด
    "after":  dict(start=datetime(2026, 12, 2, 20, 13, tzinfo=TH), end=datetime(2026, 12, 2, 20, 27, tzinfo=TH),
                   searches=2892, bytes_per_search=8826),      # summary + gzip (วัดด้วย curl)
}
GB = 1024 ** 3

# ---------------------------------------------------------------- ราคา
pricing = boto3.client("pricing", region_name="us-east-1")


def price(service, usagetype_contains, extra=None, region_field="regionCode"):
    """คืนราคาต่อหน่วยของ tier แรกที่มีราคา > 0 (USD) และคำอธิบาย"""
    filters = [{"Type": "TERM_MATCH", "Field": region_field, "Value": REGION}]
    for k, v in (extra or {}).items():
        filters.append({"Type": "TERM_MATCH", "Field": k, "Value": v})
    out = []
    for page in pricing.get_paginator("get_products").paginate(ServiceCode=service, Filters=filters):
        for raw in page["PriceList"]:
            p = json.loads(raw)
            ut = p["product"]["attributes"].get("usagetype", "")
            if usagetype_contains not in ut:
                continue
            for term in p["terms"].get("OnDemand", {}).values():
                for d in term["priceDimensions"].values():
                    usd = float(d["pricePerUnit"].get("USD", 0))
                    if usd > 0:
                        out.append((float(d.get("beginRange", 0)), usd, d["unit"], d["description"], ut))
    if not out:
        raise SystemExit(f"ไม่พบราคา {service} / {usagetype_contains}")
    out.sort()
    return out[0]


P = {
    "apigw": price("AmazonApiGateway", "ApiGatewayHttpRequest"),
    "lambda_req": price("AWSLambda", "Request", {"group": "AWS-Lambda-Requests"}),
    "lambda_gbs": price("AWSLambda", "Lambda-GB-Second", {"group": "AWS-Lambda-Duration"}),
    "ddb_read": price("AmazonDynamoDB", "ReadRequestUnits"),
    "transfer": price("AWSDataTransfer", "DataTransfer-Out-Bytes",
                      {"transferType": "AWS Outbound", "toLocation": "External"}, region_field="fromRegionCode"),
}
print("== ราคา AWS (ap-southeast-2, จาก Price List API) ==")
for k, (_, usd, unit, desc, ut) in P.items():
    print(f"{k:11} {usd:.10f} USD / {unit:<10} [{ut}] {desc}")
print()

# ---------------------------------------------------------------- metric จริง
cw = boto3.client("cloudwatch", region_name=REGION)
memory_gb = boto3.client("lambda", region_name=REGION).get_function_configuration(FunctionName=FN)["MemorySize"] / 1024


def metric(ns, name, dims, stat, start, end):
    r = cw.get_metric_statistics(Namespace=ns, MetricName=name, Dimensions=dims, StartTime=start, EndTime=end,
                                 Period=60, Statistics=[stat])
    pts = r["Datapoints"]
    if not pts:
        return 0.0
    if stat == "Average":   # ถ่วงด้วย SampleCount ไม่ได้จาก API นี้ → เฉลี่ยแบบง่าย
        return sum(p[stat] for p in pts) / len(pts)
    return sum(p[stat] for p in pts)


per_m = {}
print(f"== metric จาก CloudWatch (Lambda {FN}, memory {memory_gb:.2f} GB) ==")
for run, c in RUNS.items():
    s, e = c["start"], c["end"]
    inv = metric("AWS/Lambda", "Invocations", [{"Name": "FunctionName", "Value": FN}], "Sum", s, e)
    dur_ms = metric("AWS/Lambda", "Duration", [{"Name": "FunctionName", "Value": FN}], "Average", s, e)
    rcu = sum(metric("AWS/DynamoDB", "ConsumedReadCapacityUnits", [{"Name": "TableName", "Value": t}], "Sum", s, e)
              for t in TABLES)
    rcu_per_search = rcu / c["searches"] if c["searches"] else 0
    print(f"{run:6}: Lambda invocations {inv:,.0f} | avg duration {dur_ms:,.1f} ms "
          f"| read units (CurriculumData+Courses) {rcu:,.0f} = {rcu_per_search:,.1f} ต่อการค้นหา")

    n = 1_000_000
    cost = {
        "API Gateway (HTTP API)": n * P["apigw"][1],
        "Lambda requests": n * P["lambda_req"][1],
        "Lambda compute": n * (dur_ms / 1000) * memory_gb * P["lambda_gbs"][1],
        "DynamoDB reads": n * rcu_per_search * P["ddb_read"][1],
        "Data transfer out": n * c["bytes_per_search"] / GB * P["transfer"][1],
    }
    per_m[run] = (cost, dur_ms, rcu_per_search, c["bytes_per_search"])
print()

# ---------------------------------------------------------------- ตาราง
print("== ค่าใช้จ่ายต่อ 1,000,000 ครั้งของ 'ค้นหารายวิชา' (USD) ==")
print(f"{'รายการ':<24}{'Before':>12}{'After':>12}{'ต่าง':>12}")
tb = ta = 0
for k in per_m["before"][0]:
    b, a = per_m["before"][0][k], per_m["after"][0][k]
    tb += b; ta += a
    print(f"{k:<24}{b:>12.2f}{a:>12.2f}{a - b:>+12.2f}")
print(f"{'รวม':<24}{tb:>12.2f}{ta:>12.2f}{ta - tb:>+12.2f}  ({(ta - tb) / tb * 100:+.1f}%)")
print()
print("หมายเหตุ:")
print("- ราคาเป็น on-demand tier แรก ยังไม่หัก free tier / เครดิต $100 ของบัญชี Free Plan")
print("- avg duration เป็นค่าเฉลี่ยทั้ง function (รวม resource อื่นที่ยิงในรอบเดียวกัน)")
print("- read units หารด้วยจำนวนค้นหาจาก Locust; Before scan ทุกครั้ง, After มี cache 60 วิ")
print("- API Gateway HTTP API คิดทีละ 512 KB ต่อ request: ทั้ง 134 KB และ 8.6 KB นับเป็น 1 request เท่ากัน")
