"""
สร้างข้อมูลทดสอบสำหรับ load test (ไม่ใช้ข้อมูลผู้ใช้จริง) — ทุกอย่างขึ้นต้นด้วย "lt." และมี source = "loadtest"
  TABLE_PREFIX=cstu-v5- python3 loadtest_seed.py [จำนวนนักศึกษา=300] [วิชาต่อคน=24]
ลบทั้งหมดด้วย loadtest_cleanup.py
"""
import os, sys, random
from datetime import datetime, timezone
import boto3

P = os.environ.get("TABLE_PREFIX", "")
if not P:
    sys.exit("ต้องตั้ง TABLE_PREFIX เช่น TABLE_PREFIX=cstu-v5-")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
PER = int(sys.argv[2]) if len(sys.argv) > 2 else 24
PLAN, YEAR = "BSC-CS-2566-CIS-PROJECT", "2566"
TERMS = ["2566/1", "2566/2", "2567/1", "2567/2", "2568/1", "2568/2", "2569/1", "2569/2"]
CURRENT = "2569/2"
GRADES = ["A"] * 4 + ["B+"] * 4 + ["B"] * 5 + ["C+"] * 4 + ["C"] * 4 + ["D+", "D", "F", "W"]

db = boto3.resource("dynamodb")
now = datetime.now(timezone.utc).isoformat()
random.seed(361)

courses = [c for c in db.Table(P + "Courses").query(
    KeyConditionExpression=boto3.dynamodb.conditions.Key("curriculum_year").eq(YEAR))["Items"] if c.get("active", True)]
if len(courses) < PER:
    sys.exit(f"ตาราง {P}Courses มีวิชาปี {YEAR} แค่ {len(courses)} — รัน bootstrap.sh ก่อน")
credit = lambda c: int(str(c.get("credits", "3")).split()[0] or 3)

students, records = [], []
for i in range(1, N + 1):
    sid = f"lt.student.{i:04d}"
    students.append({
        "student_id": sid, "student_code": f"LT{i:04d}", "name": f"Load Test Student {i:04d}",
        "curriculum_year": YEAR, "study_plan_id": PLAN, "advisor_username": "lt.professor" if i <= 20 else "lt.advisor.other",
        "source": "loadtest", "updated_at": now,
    })
    for j, c in enumerate(random.sample(courses, PER)):
        term = TERMS[j * len(TERMS) // PER]
        records.append({
            "student_id": sid, "record_key": f"{term}#{c['course_code']}", "term": term, "course_code": c["course_code"],
            "title_en": c.get("title_en", ""), "credits": credit(c),
            "grade": None if term == CURRENT else random.choice(GRADES),
            "source": "loadtest", "imported_at": now,
        })

with db.Table(P + "Students").batch_writer() as w:
    for s in students: w.put_item(Item=s)
with db.Table(P + "StudentRecords").batch_writer() as w:
    for r in records: w.put_item(Item=r)
print(f"สร้างนักศึกษาทดสอบ {len(students)} คน, ผลการเรียน {len(records)} แถว ใน {P}Students / {P}StudentRecords")
