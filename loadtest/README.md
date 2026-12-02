# เตรียมระบบสำหรับ Load Test (V6)

## 1. สถาปัตยกรรม (แบบย่อ)

```
ผู้ใช้ (Browser / Locust)
   │  HTTPS
   ├──► AWS Amplify Hosting ............ หน้าเว็บ (HTML/JS) — ไม่ใช่ EC2 / container
   └──► Amazon API Gateway (HTTP API, stage prod, JWT จาก Cognito)
            │
            ▼
        AWS Lambda (Node.js 22, serverless — ไม่มี EC2 / container)
        GetCurriculumApi · GraduationApi · RegistrarApi · CurriculumAdminApi · ProfileApi · EnsureUser
            │
            ▼
        Amazon DynamoDB (on-demand, 16 ตาราง cstu-v5-*)   ← ฐานข้อมูลอยู่ที่นี่
            
ระบบภายนอก: TU REST API (ล็อกอิน), Google Apps Script (หลักสูตร + ทะเบียนจำลอง)
Region: ap-southeast-2 (Sydney) · สร้างทั้งหมดจาก infra/template.yaml (AWS SAM)
```

ภาพเต็มอยู่ที่ `docs/architecture-v5.drawio`

## 2. 4 การกระทำที่ผู้ใช้ทำบ่อยที่สุด (อ่าน ~80% / เขียน ~20%)

| # | ประเภท | การกระทำ | Endpoint | ล็อกอิน | สัดส่วนใน load test |
|---|---|---|---|---|---|
| 0 | — | เข้าสู่ระบบ (ครั้งเดียวตอนผู้ใช้จำลองเริ่ม) | `POST https://cognito-idp.ap-southeast-2.amazonaws.com/` (`InitiateAuth`, `USER_PASSWORD_AUTH`) → เก็บ `IdToken` | — | 1 ครั้ง/ผู้ใช้ (ไม่นับในสัดส่วน) |
| 1 | อ่าน | ดูเงื่อนไขการสำเร็จการศึกษาของแผน | `GET /prod/api?resource=graduation_requirements&curriculum_id=BSC-CS-2566&pathway_id=BSC-CS-2566-ACS` (สุ่มกับ `BSC-CNC-2568`/`BSC-CNC-2568-CNC`) | ไม่ต้อง | ~27% |
| 2 | อ่าน | ค้นหารายวิชา | `GET /prod/api?resource=courses&fields=summary` (ตั้งแต่ V6 — ผล baseline ใน `results/before/` ยิง `?resource=courses` แบบเต็ม) | ไม่ต้อง | ~27% |
| 3 | อ่าน | ดูผลการเรียน | เจ้าหน้าที่: `GET /prod/grad/students/lt.student.NNNN/records` (สุ่ม 1..`LT_STUDENTS`) · นักศึกษา: `GET /prod/grad/me/records` | Bearer IdToken | ~25% (เจ้าหน้าที่ ~14%, นักศึกษา ~11%) |
| 4 | เขียน | อัปโหลดผลการเรียน (CSV 2–3 วิชา ของนักศึกษา `LTNNNN` 1 คน 1 ภาค ระหว่าง 2566/1–2569/1) | `POST /prod/registrar/upload` body `{"filename":"lt-upload.csv","csv":"student_code,term,course_code,credits,grade
..."}` | Bearer IdToken (Staff) | ~20% |

วิธีได้สัดส่วนเขียน ~20%
- ผู้ใช้จำลองถูกแจกบทบาทแบบวนรอบ: 3 ใน 4 คนเป็นเจ้าหน้าที่ (`lt.staff1–3`), 1 ใน 4 เป็นนักศึกษา (`lt.student.0001–0005`)
- น้ำหนัก task 1:2:3:4 = 3:3:2:3 — นักศึกษาอัปโหลดไม่ได้ จึงทำ task 3 แทน task 4
- เขียนรวม = 0.75 × 3/11 ≈ **20.5%** (ถ้าใช้ 3:3:2:2 กับบัญชีสุ่มเท่ากัน 8 บัญชี จะได้แค่ ~7.5%)
- จำนวนผู้ใช้น้อยจะเพี้ยนเล็กน้อย เช่น 10 คน = เจ้าหน้าที่ 8 คน → เขียน ~21.8%
- ถ้าล็อกอินไม่ผ่าน ผู้ใช้นั้นจะข้าม task 3–4 (นับ failure ที่ "0 เข้าสู่ระบบ")
- รหัสวิชาที่อัปโหลดดึงจาก `GET /api?resource=test_courses&year=2566` (ตาราง Courses เดียวกับ seed) ครั้งเดียวตอนเริ่ม ถ้าดึงไม่ได้ใช้รายการสำรองในไฟล์

> ⚠️ **upload แทนที่ข้อมูลทดสอบบางส่วน**: `/registrar/upload` จะลบผลการเรียนเดิมของ (นักศึกษาทดสอบ, ภาค) ที่อยู่ในไฟล์แล้วเขียนใหม่ และบันทึกประวัติใน `RegistrarSync` (trigger `upload:lt.staffN`) ซึ่งหน้าสถานะทะเบียนจะแสดงเป็นรายการล่าสุดระหว่างทดสอบ
> ถ้าต้องการกลับเป็นข้อมูลเดิม: `loadtest_cleanup.py --yes` → `loadtest_seed.py 300 24` → `loadtest_users.sh cstu-v5` (ต้องสร้างบัญชี `lt.*` ใหม่ เพราะ cleanup ลบบัญชีด้วย)

หมายเหตุเรื่องเข้าสู่ระบบ
- ผู้ใช้จริงล็อกอินด้วยบัญชี TU: หน้าเว็บเรียก `POST /prod/auth/ensure-user` แล้วล็อกอิน Cognito แบบ `CUSTOM_AUTH` ซึ่งตรวจรหัสผ่านกับ **TU REST API**
- load test ใช้บัญชีทดสอบ `lt.*` แบบ `USER_PASSWORD_AUTH` ล็อกอินกับ Cognito โดยตรง **ไม่ส่ง request ไปที่ TU REST API** (ห้าม load test ระบบของมหาวิทยาลัย และบัญชีทดสอบจะโดนล็อกหลังผิด 5 ครั้ง)
- Cognito มีโควตาการล็อกอินต่อวินาทีของบัญชี AWS ถ้ายิงถี่เกินจะได้ `TooManyRequestsException` (ดูกราฟ Cognito ใน dashboard)

## 3. ข้อมูลและบัญชีทดสอบ (ไม่ใช้ข้อมูลจริง)

ทุกอย่างขึ้นต้นด้วย `lt.` (บัญชี/นักศึกษา) หรือรหัส `LT0001`… และมี `source = "loadtest"`

```bash
cd infra
export TABLE_PREFIX=cstu-v5-
export USER_POOL_ID=$(aws cloudformation describe-stacks --stack-name cstu-v5 --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)

# บัญชีทดสอบ 10 บัญชี: lt.admin, lt.staff1-3, lt.professor, lt.student.0001-0005
LT_PASSWORD='...' bash scripts/loadtest_users.sh cstu-v5

# ข้อมูลทดสอบในตารางหลัก: นักศึกษา 300 คน × 24 วิชา = 7,200 แถวใน StudentRecords
python3 scripts/loadtest_seed.py 300 24
```

### ลบข้อมูลทดสอบหลังเสร็จ
```bash
python3 scripts/loadtest_cleanup.py          # ดูจำนวนที่จะลบ
python3 scripts/loadtest_cleanup.py --yes    # ลบจริง (นักศึกษา, ผลการเรียน, ประวัติ upload ของ lt.*, บัญชี lt.*)
```

## 4. รัน Locust

```bash
cd loadtest
export API_URL=$(aws cloudformation describe-stacks --stack-name cstu-v5 --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
export CLIENT_ID=$(aws cloudformation describe-stacks --stack-name cstu-v5 --query "Stacks[0].Outputs[?OutputKey=='UserPoolClientId'].OutputValue" --output text)
export REGION=ap-southeast-2 LT_PASSWORD='...' LT_STUDENTS=300

locust -f locustfile.py --host "$API_URL"                                         # หน้าเว็บที่ http://localhost:8089
locust -f locustfile.py --host "$API_URL" --headless -u 50 -r 10 -t 3m --csv before   # เก็บผลเป็นไฟล์ before_*.csv
locust -f locustfile.py,step_shape.py --host "$API_URL" --headless --csv step         # ไล่ 10→20→40→80 คน ขั้นละ 3 นาที
```

## 5. CloudWatch และเครดิต
- Dashboard: Outputs `DashboardUrl` ของ stack (`cstu-v5-performance`) — request, latency p50/p95, Lambda duration/errors/throttles/concurrency, DynamoDB read/write units, Cognito sign-in / throttles
- Log ของ Lambda: CloudWatch → Log groups → `/aws/lambda/cstu-v5-*`
- เครดิตที่เหลือ: Billing and Cost Management → Credits (หรือเมนูชื่อบัญชีมุมขวาบน → Free plan status)

## 6. ⚠️ เช็คก่อนวันทดสอบ: Lambda concurrency
บัญชีใหม่มักได้โควตา Lambda รันพร้อมกันต่ำ (อาจแค่ 10) ถ้าส่ง request พร้อมกันเยอะจะโดน throttle (HTTP 429/503)
```bash
aws lambda get-account-settings --query "AccountLimit.ConcurrentExecutions"
```
ถ้าได้น้อยกว่า 100 ให้ขอเพิ่ม (ใช้เวลาอนุมัติ อาจหลายวัน — ขอให้เร็วที่สุด):
```bash
aws service-quotas request-service-quota-increase --service-code lambda --quota-code L-B99A9384 --desired-value 1000
```
หรือที่ Console: Service Quotas → AWS Lambda → Concurrent executions → Request increase
