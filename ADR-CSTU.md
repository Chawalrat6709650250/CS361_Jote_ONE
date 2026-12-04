# ADR: สถาปัตยกรรมระบบตรวจสอบการสำเร็จการศึกษา CS-TU (V7)

- **วันที่:** 4 ธันวาคม 2569
- **สถานะ:** ยอมรับแล้ว

## 1. บริบท

ระบบต้องตรวจสอบว่านักศึกษา CS-TU เรียนครบตามหลักสูตรหรือไม่ ใช้งานโดย 4 บทบาท: Student, Professor, Staff, Admin

ข้อจำกัดหลัก:

- งบประมาณจำกัด ต้องอยู่ใน **AWS Free Plan**
- ทีมเล็ก ไม่มีคนดูแลเซิร์ฟเวอร์ตลอดเวลา
- ต้องยืนยันตัวตนด้วยรหัสของมหาวิทยาลัยผ่าน **TU REST API**
- ข้อมูลหลักสูตรและทะเบียน (จำลอง) อยู่ใน **Google Sheet** ผ่าน Google Apps Script
- ต้องสร้างระบบซ้ำได้หลายชุด (เช่น dev / prod) และทดสอบโหลดได้โดยไม่กระทบระบบจริง

## 2. การตัดสินใจ

ใช้สถาปัตยกรรม **serverless บน AWS (ap-southeast-2, Sydney)** โดยนิยามทรัพยากรทั้งหมดใน `infra/template.yaml` เป็น CloudFormation stack เดียว (`cstu-v5`)

| ด้าน | เลือกใช้ | เหตุผล |
| --- | --- | --- |
| หน้าเว็บ | AWS Amplify Hosting | deploy อัตโนมัติจาก GitHub, มี HTTPS ในตัว |
| ยืนยันตัวตน | Cognito User Pool + Lambda custom auth (Define / Create / VerifyAuth) | ใช้รหัส TU ผ่าน TU REST API ได้ ไม่ต้องเก็บรหัสผ่านเอง, ได้ JWT มาตรฐาน |
| API | API Gateway (HTTP API) 20 routes + JWT + CORS | ถูกกว่า REST API, ตรวจ token ก่อนถึง Lambda |
| ตรรกะ | Lambda 6 ตัว (Curriculum, Graduation, Registrar, Admin, Profile, EnsureUser) | จ่ายตามใช้งาน, แยกหน้าที่ชัด |
| ฐานข้อมูล | DynamoDB 16 ตาราง (`cstu-v5-*`) | serverless, อยู่ใน free tier |
| สิทธิ์ | IAM role เฉพาะตารางของ stack | least privilege |
| ค่าลับ | SSM Parameter Store (`/cstu/*`) | ไม่มีค่าลับใน repo, CloudFormation resolve ตอน deploy |
| ซิงก์ข้อมูล | EventBridge ทุกวัน 08:00 (ทะเบียน) + Lambda SyncCurriculumData (หลักสูตร) | ข้อมูลจาก Google Sheet สดใหม่โดยไม่ต้องทำมือ |
| CI/CD | GitHub Actions: cfn-lint → sam build → sam deploy (push เข้า main) | ตรวจ template ก่อน deploy, ทำซ้ำได้ |
| ประสิทธิภาพ (V6) | gzip (>1 KB), `fields=summary`, cache 60 วิ ฝั่งเซิร์ฟเวอร์, cache 5 นาทีฝั่งเบราว์เซอร์ | ลดขนาด response และจำนวนครั้งที่เรียก Lambda |
| สังเกตการณ์ | CloudWatch Logs + Dashboard `cstu-v5-performance` | dashboard สร้างจาก template เดียวกัน |
| ทดสอบโหลด | Locust ใช้บัญชี `lt.*`, ล็อกอินด้วย USER_PASSWORD_AUTH | ไม่ยิง TU REST API, ลบข้อมูลทดสอบได้ด้วย `loadtest_cleanup.py` |

**Trust boundary:** เบราว์เซอร์ → API Gateway ตรวจ JWT ของ Cognito → Lambda ตรวจ role / เจ้าของข้อมูล → ระบบภายนอก (TU API, Google Apps Script) ถูกเรียกจาก Lambda เท่านั้น

## 3. ทางเลือกที่ไม่เลือก

- **EC2 / container (ECS)** — ต้องดูแลเซิร์ฟเวอร์และมีค่าใช้จ่ายแม้ไม่มีคนใช้
- **RDS (SQL)** — free tier จำกัดและต้องรันตลอด; ข้อมูลของระบบเข้ากับ key-value ได้ดีพอ
- **เก็บรหัสผ่านใน Cognito เอง** — ผู้ใช้ต้องจำรหัสใหม่ และข้อมูลไม่ตรงกับมหาวิทยาลัย
- **ให้เบราว์เซอร์เรียก TU API / Google Apps Script ตรง** — เปิดเผย key และข้ามการตรวจสิทธิ์
- **ตั้งค่า AWS ผ่าน Console ด้วยมือ** — สร้างซ้ำไม่ได้และตรวจย้อนหลังยาก

## 4. ผลที่ตามมา

**ข้อดี**

- ค่าใช้จ่ายต่ำ จ่ายตามการใช้งาน อยู่ใน Free Plan ได้
- ทั้งระบบสร้างซ้ำได้จาก template เดียว (เช่น `cstu-v5-dev`)
- ไม่มีค่าลับใน repo; ระบบภายนอกถูกเรียกจาก Lambda เท่านั้น
- deploy อัตโนมัติและตรวจ template ก่อนทุกครั้ง

**ข้อเสีย / ความเสี่ยง**

- ล็อกอินขึ้นกับ TU REST API: ถ้า TU ล่ม ผู้ใช้เข้าระบบไม่ได้
- Lambda อาจมี cold start ทำให้คำขอแรกช้า
- DynamoDB query ซับซ้อนยาก ต้องออกแบบ key ให้ตรงกับรูปแบบการอ่าน
- ข้อมูลทะเบียนช้าได้สูงสุด ~1 วัน (sync 08:00) และ cache ทำให้เห็นข้อมูลเก่าได้ถึง 5 นาที
- Google Sheet ไม่ใช่แหล่งข้อมูลจริงระดับ production
- AWS key ใน GitHub Secrets เป็น credential ระยะยาว ควรเปลี่ยนเป็น OIDC ในอนาคต
