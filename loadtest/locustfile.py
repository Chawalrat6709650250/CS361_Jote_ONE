"""
Load test 4 การกระทำที่ผู้ใช้ทำบ่อยที่สุด (ใช้ข้อมูลทดสอบ lt.student.0001–0300 / LT0001–LT0300 ที่ seed ไว้)

  #  การกระทำ                       ประเภท  Endpoint                                                          token   สัดส่วน*
  0  เข้าสู่ระบบ (ครั้งเดียวตอนเริ่ม)    —      POST Cognito InitiateAuth (USER_PASSWORD_AUTH) บัญชี lt.*            —      1 ครั้ง/ผู้ใช้
  1  เงื่อนไขการสำเร็จการศึกษา          อ่าน    GET  /api?resource=graduation_requirements&curriculum_id=&pathway_id=  ไม่ต้อง  ~27%
  2  ค้นหารายวิชา                     อ่าน    GET  /api?resource=courses&fields=summary                                    ไม่ต้อง  ~27%
  3  ดูผลการเรียน                     อ่าน    เจ้าหน้าที่: GET /grad/students/lt.student.NNNN/records                ต้อง    ~25%
                                             นักศึกษา:  GET /grad/me/records
  4  อัปโหลดผลการเรียน (CSV)           เขียน   POST /registrar/upload  (เฉพาะเจ้าหน้าที่)                          ต้อง    ~20%
  * อ่าน ~80% / เขียน ~20% — ผู้ใช้จำลอง 3 ใน 4 คนเป็นเจ้าหน้าที่ (lt.staff1–3), 1 ใน 4 เป็นนักศึกษา (lt.student.0001–0005)
    น้ำหนัก task 3:3:2:3 → เจ้าหน้าที่เขียน 3/11 ของ request, นักศึกษาไม่เขียน (task 4 ทำ task 3 แทน)
    → เขียนรวม 0.75 × 3/11 ≈ 20.5%

ข้อห้าม: ไม่ยิง TU REST API, /auth/ensure-user, /profile/*, /registrar/sync, /admin/* — ใช้เฉพาะบัญชี/ข้อมูล lt. / LT
หมายเหตุ: upload จะ "แทนที่" ผลการเรียนของ (นักศึกษาทดสอบ, ภาค) ที่อยู่ในไฟล์ — ดู README หัวข้อคืนข้อมูลทดสอบ

ตั้งค่าก่อนรัน (ห้ามใส่รหัสผ่านในไฟล์):
  export API_URL=https://xxxx.execute-api.ap-southeast-2.amazonaws.com/prod
  export CLIENT_ID=<UserPoolClientId>   REGION=ap-southeast-2   LT_PASSWORD='...'   LT_STUDENTS=300
รัน:
  locust -f locustfile.py --host "$API_URL"                                            (เปิด http://localhost:8089)
  locust -f locustfile.py --host "$API_URL" --headless -u 50 -r 10 -t 3m --csv before   (เก็บผลเป็นไฟล์)
  locust -f locustfile.py,step_shape.py --host "$API_URL" --headless --csv step        (ไล่ 10→20→40→80 คน)
A/B test (V6) — รัน 2 รอบติดกันในช่วงเวลาและเน็ตเดียวกัน:
  LT_MODE=before locust -f locustfile.py,step_shape.py --host "$API_URL" --headless --csv results/ab/before
  LT_MODE=after  locust -f locustfile.py,step_shape.py --host "$API_URL" --headless --csv results/ab/after
"""
import itertools, os, random, re
from locust import HttpUser, task, between, events  # import locust ก่อน (gevent monkey-patch)
import requests

REGION = os.environ.get("REGION", "ap-southeast-2")
CLIENT_ID = os.environ.get("CLIENT_ID", "")
PASSWORD = os.environ.get("LT_PASSWORD", "")
LT_STUDENTS = int(os.environ.get("LT_STUDENTS", "300"))
MODE = os.environ.get("LT_MODE", "after")  # before = จำลองแบบเดิมเพื่อทำ A/B test, after = แบบปัจจุบัน
COGNITO = os.environ.get("COGNITO_ENDPOINT", f"https://cognito-idp.{REGION}.amazonaws.com/")

STAFF = ["lt.staff1", "lt.staff2", "lt.staff3"]
STUDENTS = ["lt.student.0001", "lt.student.0002", "lt.student.0003", "lt.student.0004", "lt.student.0005"]
PLANS = [("BSC-CS-2566", "BSC-CS-2566-ACS"), ("BSC-CNC-2568", "BSC-CNC-2568-CNC")]
TERMS = ["2566/1", "2566/2", "2567/1", "2567/2", "2568/1", "2568/2", "2569/1"]
GRADES = ["A", "B+", "B", "C+", "C", "D+", "D", "F", "W"]
RE_COURSE = re.compile(r"^[A-Z]{2,5}\d{3}$")

# รหัสวิชาหลักสูตร 2566 (code, credits) — โหลดจริงจากตาราง Courses ตอนเริ่ม ถ้าโหลดไม่ได้ใช้รายการสำรองนี้
COURSES = [("CS101", 3), ("CS102", 3), ("CS213", 3), ("CS234", 3), ("CS251", 3), ("CS265", 3),
           ("CS271", 3), ("CS281", 3), ("CS306", 3), ("CS361", 3), ("ST216", 3), ("TU101", 3)]

_slot = itertools.count()  # แจกบทบาทแบบวนรอบ: ช่อง 0,1,2 = เจ้าหน้าที่, ช่อง 3 = นักศึกษา


def _credits(v):
    try:
        return max(0, min(12, int(str(v).split()[0])))
    except (ValueError, IndexError):
        return 3


@events.test_start.add_listener
def setup(environment, **_):
    global COURSES
    if not CLIENT_ID or not PASSWORD:
        raise SystemExit("ตั้ง CLIENT_ID และ LT_PASSWORD ก่อน")
    try:  # endpoint สาธารณะ (ไม่ต้อง token) อ่านตาราง Courses เดียวกับที่ loadtest_seed.py ใช้ — ไม่นับใน stats
        r = requests.get(environment.host.rstrip("/") + "/api", params={"resource": "test_courses", "year": "2566"}, timeout=15)
        items = r.json()["data"]["courses"]
        got = sorted({(str(c["course_code"]), _credits(c.get("credits", 3))) for c in items
                      if c.get("active", True) and RE_COURSE.match(str(c.get("course_code", "")))})
        if len(got) >= 3:
            COURSES = got
        print(f"[loadtest] ใช้รหัสวิชาหลักสูตร 2566 จากตาราง Courses {len(COURSES)} วิชา")
    except Exception as e:
        print(f"[loadtest] โหลดรายวิชาไม่ได้ ({e}) — ใช้รายการสำรอง {len(COURSES)} วิชา")


class Visitor(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        i = next(_slot)
        self.is_staff = i % 4 != 3
        self.username = STAFF[i % 4] if self.is_staff else STUDENTS[(i // 4) % len(STUDENTS)]
        self.auth = None
        with self.client.post(
            COGNITO, name="0 เข้าสู่ระบบ (ครั้งเดียวตอนเริ่ม)", catch_response=True,
            headers={"Content-Type": "application/x-amz-json-1.1",
                     "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth"},
            json={"AuthFlow": "USER_PASSWORD_AUTH", "ClientId": CLIENT_ID,
                  "AuthParameters": {"USERNAME": self.username, "PASSWORD": PASSWORD}},
        ) as r:
            try:
                token = r.json()["AuthenticationResult"]["IdToken"] if r.status_code == 200 else None
            except (ValueError, KeyError, TypeError):
                token = None
            if token:
                self.auth = {"Authorization": f"Bearer {token}"}
                r.success()
            else:
                r.failure(f"{self.username}: {r.status_code} {r.text[:120]}")

    @task(3)
    def graduation_requirements(self):
        cid, pid = random.choice(PLANS)
        self.client.get("/api", params={"resource": "graduation_requirements", "curriculum_id": cid, "pathway_id": pid},
                        name="1 เงื่อนไขการสำเร็จการศึกษา")

    @task(3)
    def search_courses(self):
        if MODE == "before":
            # จำลองแบบก่อน V6: ขอข้อมูลเต็ม และไม่รับ gzip (~134 KB เท่า baseline)
            self.client.get("/api?resource=courses", headers={"Accept-Encoding": "identity"},
                            name="2 ค้นหารายวิชา")
        else:
            # หลัง V6: ขอเฉพาะฟิลด์ที่หน้าค้นหาใช้ และรับ gzip (requests ส่ง Accept-Encoding: gzip ให้เอง)
            self.client.get("/api?resource=courses&fields=summary", name="2 ค้นหารายวิชา")

    @task(2)
    def view_records(self):
        if not self.auth:
            return  # ล็อกอินไม่ผ่าน — ข้าม task ที่ต้องใช้ token
        if self.is_staff:
            sid = f"lt.student.{random.randint(1, LT_STUDENTS):04d}"
            self.client.get(f"/grad/students/{sid}/records", headers=self.auth, name="3 ดูผลการเรียน (เจ้าหน้าที่)")
        else:
            self.client.get("/grad/me/records", headers=self.auth, name="3 ดูผลการเรียน (นักศึกษา)")

    @task(3)
    def upload_records(self):
        if not self.is_staff:
            return self.view_records()  # นักศึกษาอัปโหลดไม่ได้ → ดูผลการเรียนแทน
        if not self.auth:
            return
        code = f"LT{random.randint(1, LT_STUDENTS):04d}"
        term = random.choice(TERMS)
        rows = [f"{code},{term},{c},{cr},{random.choice(GRADES)}"
                for c, cr in random.sample(COURSES, random.choice((2, 3)))]  # sample = ไม่ซ้ำ course_code
        csv = "student_code,term,course_code,credits,grade\n" + "\n".join(rows) + "\n"
        with self.client.post("/registrar/upload", headers=self.auth, name="4 อัปโหลดผลการเรียน",
                              json={"filename": "lt-upload.csv", "csv": csv}, catch_response=True) as r:
            try:
                imported = r.json()["data"]["imported_rows"] if r.status_code == 200 else 0
            except (ValueError, KeyError, TypeError):
                imported = 0
            if imported > 0:
                r.success()
            else:
                r.failure(f"{r.status_code} {r.text[:120]}")