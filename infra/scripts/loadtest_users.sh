#!/usr/bin/env bash
# สร้างบัญชีทดสอบ 10 บัญชีสำหรับ load test (ขึ้นต้นด้วย lt. ทั้งหมด)
#   LT_PASSWORD='...' bash scripts/loadtest_users.sh cstu-v5
set -euo pipefail
STACK=${1:?ระบุชื่อ stack เช่น cstu-v5}
: "${LT_PASSWORD:?ตั้ง LT_PASSWORD ก่อน (อย่างน้อย 8 ตัวอักษร)}"
POOL=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)

mk() { # username group
  aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$1" --message-action SUPPRESS \
    --user-attributes Name=name,Value="$1" >/dev/null 2>&1 && echo "สร้าง  $1 ($2)" || echo "มีแล้ว $1 ($2)"
  aws cognito-idp admin-set-user-password --user-pool-id "$POOL" --username "$1" --password "$LT_PASSWORD" --permanent
  aws cognito-idp admin-add-user-to-group --user-pool-id "$POOL" --username "$1" --group-name "$2"
}
mk lt.admin Admin
for i in 1 2 3; do mk "lt.staff$i" Staff; done
mk lt.professor Professor
for i in 0001 0002 0003 0004 0005; do mk "lt.student.$i" Student; done
echo "รวม 10 บัญชี รหัสผ่านเดียวกันคือ LT_PASSWORD"
