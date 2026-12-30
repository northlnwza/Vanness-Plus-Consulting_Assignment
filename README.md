# Interview Email Assistant

โปรเจกต์ Skill Test สำหรับรวมตารางสัมภาษณ์งานจากอีเมล แยกตามตำแหน่ง เรียงตามวันและเวลานัด และส่งสรุปทาง LINE

## เดโมผ่านหน้าเว็บ

จากโฟลเดอร์โปรเจกต์ รันคำสั่งนี้ถ้าเก็บ ID ผู้รับไว้ใน `.env` ถ้าตั้งค่าทุกตัวใน Environment settings แล้ว ให้ตัด `--env-file .env` ออกจากคำสั่ง

```sh
uv sync --frozen
uv run --frozen --env-file .env python -m interview_assistant serve --port 3000
```

เปิด `http://127.0.0.1:3000` แล้วคลิกหัวข้ออีเมลเพื่อดูผู้ส่งและข้อความต้นฉบับ กด **เข้าคิว →** เพื่อย้ายอีเมลฉบับนั้นจากรายการต้นฉบับไปกองประมวลผลตรงกลาง ปุ่ม **ประมวลผล** อ่านเฉพาะฉบับที่เพิ่มเข้ามาและใช้ผลเดิมของฉบับอื่นในกองเพื่อทำสรุป LINE คลิกการ์ดแต่ละฉบับเพื่อดูผลอ่านและจำนวนครั้งที่เรียก Gemini กด **คืนต้นฉบับ** เพื่อเอาฉบับนั้นออกจากกอง หรือกด **เริ่มรอบใหม่** เพื่อล้างผลการอ่านของรอบนี้

กด **เปลี่ยนแหล่งอีเมล** แล้วใช้ **อัปโหลดไฟล์** เพื่อเลือกไฟล์ `.eml` หรือ `.txt` แบบ UTF-8 ได้ทีละหลายไฟล์ ใช้ **วางข้อความ** เพื่อป้อนเนื้อหาอีเมลโดยตรงแล้วกด **อ่านข้อความ** ข้อความที่ระบุชื่อ ตำแหน่ง วันที่ และเวลาเป็นบรรทัดแบบนี้อ่านได้ทันที

```text
ชื่อผู้สมัคร: ผู้สมัครเดโม
ตำแหน่ง: AI Engineer
วันที่สัมภาษณ์: 7 ส.ค. 2569
เวลาสัมภาษณ์: 10:30 น.
```

ใส่หัวข้ออีเมลเพิ่มได้เมื่อมีหัวข้อจริง ไฟล์ `.txt` และข้อความที่วางรองรับ `Subject:` ในบรรทัดแรกด้วย ใช้ **Mailpit** เมื่อกล่องทดสอบพร้อมใช้งาน

ใน Codex Cloud ให้เปิดจากเบราว์เซอร์ใน **Cloud Desktop** หรือใช้ **HTTP Preview** ของพอร์ตที่เซิร์ฟเวอร์รันอยู่ เปิด URL ของเซิร์ฟเวอร์เพื่อให้หน้าเว็บโหลดสไตล์และเชื่อมต่อ API ปุ่มส่ง LINE ใช้งานจากหน้าเว็บนี้

เมื่อปลายทาง LINE พร้อมแล้ว ปุ่ม **ส่ง LINE** จะส่งสรุปที่รอส่งในชุดที่แสดง รายการที่ LINE ตอบรับจะแสดงสถานะ **ส่งแล้ว** ฐานข้อมูลเว็บอยู่ที่ `.state/web-interviews.sqlite3` โดยปริยาย ใช้ไฟล์เดิมสำหรับทดสอบการกันส่งซ้ำ หรือระบุ `--database` เป็นไฟล์ใหม่สำหรับรอบซ้อมใหม่

## Deploy บน Vercel

1. ใน Vercel เลือก **Add New → Project** แล้ว Import repo จาก GitHub ใช้ root ของ repo และ Framework Preset **Flask** ตาม `vercel.json` โปรเจกต์ใช้ `app.py` เป็นจุดเริ่มต้น [Vercel New Project](https://vercel.com/new)
2. ใช้ **Production Branch** เป็น `main` หลังเชื่อม GitHub แล้ว Vercel จะสร้าง Production Deployment จาก commit ที่ push เข้า `main` และ Preview Deployment จาก branch อื่น โดยใช้การตั้งค่า Git Integration ของโปรเจกต์ [Vercel GitHub Integration](https://vercel.com/docs/git/vercel-for-github)
3. กด **Deploy** เพื่อเปิดหน้าเดโมจาก URL ของ Vercel หน้าต้นฉบับมีอีเมลเดโมเดิม 25 ฉบับและตัวอย่างข้อความอิสระ 5 ฉบับ ใช้ลิงก์ส่วนตัวเพื่อเรียก Gemini บันทึกผลใน Production และส่ง LINE

สำหรับ repo ส่วนตัวบน Vercel Hobby ให้ใช้ email ที่ยืนยันแล้วใน GitHub ของเจ้าของโปรเจกต์เป็น email ผู้เขียน commit ตรวจค่าด้วย `git config user.email` และเชื่อมบัญชี GitHub เดียวกันใน Vercel Account Settings [การตรวจสิทธิ์ deploy จาก Git](https://vercel.com/docs/deployments/troubleshoot-project-collaboration)

### เปิดส่ง LINE จริงบน Production

เพิ่มฐานข้อมูล PostgreSQL แยกสำหรับโปรเจกต์ผ่าน **Storage** ใน Vercel หรือเชื่อม PostgreSQL ที่คุณดูแลอยู่ แล้วตั้งค่าต่อไปนี้ใน **Settings → Environment Variables** สำหรับ **Production**

| ตัวแปร | ค่า |
| --- | --- |
| `DATABASE_URL` | Connection string ของ PostgreSQL ค่าจาก integration ที่ใช้ชื่อ `POSTGRES_URL` ใช้ได้เช่นกัน |
| `DASHBOARD_PASSWORD` | ค่าสุ่มสำหรับสร้างลิงก์ส่วนตัวและเซสชันแดชบอร์ด ใช้ค่าสุ่มอย่างน้อย 32 ตัวอักษร |
| `LINE_CHANNEL_ACCESS_TOKEN` | Token ของ LINE Official Account จาก LINE Developers |
| `LINE_RECIPIENT_ID` | User ID หรือ Group ID ของปลายทางที่ทดสอบไว้ |
| `GEMINI_API_KEY` | Key สำหรับอ่านเมลข้อความอิสระ ตั้งเมื่อจะใช้ Gemini |
| `MAILPIT_URL` | URL ของ Mailpit ที่ Vercel เข้าถึงได้ ตั้งเมื่อจะใช้กล่องเมลทดสอบ |

หลังบันทึกตัวแปร ให้ **Redeploy** ที่ Production แล้วเปิดลิงก์ส่วนตัว ดูค่า `DASHBOARD_ACCESS_LINK` ใน Vercel สำหรับโปรเจกต์ที่ตั้งค่าไว้แล้ว เบราว์เซอร์เดิมใช้เซสชันส่ง LINE ได้ 8 ชั่วโมงแม้กลับมาเปิด URL หน้าแรก หากใช้เบราว์เซอร์ใหม่หรือเซสชันหมดอายุ ให้เปิดลิงก์ส่วนตัวอีกครั้ง ใช้ `?preview=1` ที่ท้าย URL เพื่อเปิดโหมดเดโมระหว่างนำเสนอ

สำหรับโปรเจกต์ใหม่หรือหลังเปลี่ยน `DASHBOARD_PASSWORD` ให้สร้างลิงก์ใหม่จากค่าที่ตั้งใน Vercel เก็บลิงก์ไว้สำหรับผู้มีสิทธิ์ส่ง LINE

```sh
uv run --frozen python -c '
from getpass import getpass
from interview_assistant.web import dashboard_link_token

url = input("Production URL ").rstrip("/")
token = dashboard_link_token(getpass("DASHBOARD_PASSWORD "))
print(f"{url}/#access={token}")
'
```

ในเซสชันส่วนตัว กด **ประมวลผล** ในกองอีเมลเพื่อเตรียมสรุปในฐานข้อมูล Production ปุ่ม **ส่ง LINE** ส่งสรุปจากชุดอีเมลที่ประมวลผลไปยังปลายทางที่ตั้งไว้ ชุดตัวอย่างมีสถานะส่งประจำรอบ กด **เริ่มรอบใหม่** เพื่อซ้อมส่งอีเมลตัวอย่างชุดเดิมหรือเลือกเพียงบางฉบับอีกครั้ง อีเมลที่นำเข้าผ่านไฟล์ ข้อความ และ Mailpit ใช้รหัสอีเมลและประวัติการส่งในฐานข้อมูลเพื่อกันส่งซ้ำ

## เดโมจากไฟล์อีเมล

ใช้ Python 3.11 ขึ้นไปและ [uv](https://docs.astral.sh/uv/) รันจากโฟลเดอร์นี้

```sh
uv sync --frozen
uv run --frozen python -m interview_assistant run --database :memory:
```

ไฟล์ใน `examples/inbox/` ใช้รูปแบบ Subject จากโจทย์กับชื่อและเวลาสมมติ เดโมอ่าน 25 ฉบับ รวม 33 นัด และแสดงสรุป 12 ข้อความใน terminal ตารางนี้แสดงนัดชุดแรกของแต่ละตำแหน่งในตัวอย่างเดิม

| สรุป | ลำดับนัดในผลลัพธ์ |
| --- | --- |
| AI Engineer | Candidate A · 30 ก.ค. 2026 09:30 → Candidate B · 31 ก.ค. 2026 14:00 |
| AI Engineer Trainee | Candidate F · 29 ก.ค. 2026 13:30 → Candidate E · 31 ก.ค. 2026 09:15 |
| Backend Engineer | Candidate K · 29 ก.ค. 2026 10:45 → Candidate J · 31 ก.ค. 2026 16:00 |
| Data Engineer | Candidate I · 29 ก.ค. 2026 11:30 → Candidate H · 31 ก.ค. 2026 09:00 → Candidate G · 31 ก.ค. 2026 15:00 |
| Sales & Marketing Trainee | Candidate C · 30 ก.ค. 2026 10:00 |
| UX/UI Designer | Candidate M · 30 ก.ค. 2026 11:15 → Candidate L · 31 ก.ค. 2026 11:00 |

คำสั่ง `run` แสดงตัวอย่างสรุปเป็นค่าเริ่มต้น โหมดนี้ใช้กับชุดเมลตารางและเมลที่ระบุฟิลด์ชัดเจนได้ทันที

## เดโมรับอีเมลผ่าน SMTP

ใช้ Docker Compose เปิด Mailpit บน loopback แล้วส่งไฟล์ชุดเดิมผ่าน SMTP

```sh
docker compose up -d mailpit
uv run --frozen python -m interview_assistant seed-mailpit
uv run --frozen python -m interview_assistant run --mailpit http://127.0.0.1:8025 --database .state/mailpit-demo.sqlite3
```

เมื่อกล่อง Mailpit มีไฟล์ตัวอย่างครบชุดหนึ่ง รันคำสั่งสุดท้ายซ้ำด้วยฐานข้อมูลเดิมจะเห็น `duplicates=25` และ `processed=0` ข้อความตัวอย่างยังปรากฏอยู่จนกว่าจะส่งสำเร็จ การสั่ง `docker compose stop mailpit` หยุดกล่องทดสอบและเก็บอีเมลไว้ใน volume ของ Compose

## ทดลอง Gemini

orchestrator ใช้ Google Gen AI SDK เรียก Gemini Developer API ที่ `generativelanguage.googleapis.com` สำหรับเมลข้อความอิสระ โดยขอผลแบบ JSON ตาม schema แล้วตรวจข้อมูลกับเนื้อเมลอีกครั้ง

ในหน้าเว็บ เลือกตัวกรอง **ตัวอย่างข้อความอิสระ** เพื่อเห็น 5 กรณีจาก `examples/gemini-inbox/` ได้แก่เมลภาษาไทย สองนัดในฉบับเดียว เวลา UTC ข้อความอ้างอิงจากรอบก่อน และนัดที่ยังขาดเวลา ใช้ลิงก์ส่วนตัวบน Vercel ที่ตั้ง `GEMINI_API_KEY` แล้วเพื่อเรียก API จริง

สร้าง API key แล้วกรอกใน **Environment settings → Secrets** ชื่อ `GEMINI_API_KEY` ค่าเริ่มต้นของ `GEMINI_MODEL` คือ `gemini-3.1-flash-lite` สามารถเปลี่ยนเป็นโมเดล Gemini ที่บัญชีเข้าถึงได้และรองรับ Structured Outputs [Google AI Studio](https://aistudio.google.com/api-keys)

ทดสอบด้วยเมลสมมติจากโฟลเดอร์นี้

```sh
uv run --frozen python -m interview_assistant run --eml-dir examples/ai-inbox --database :memory:
```

ผลที่คาดคือ `extraction_method=ai` และ Candidate D เวลา 13:15 น. เมื่อการเรียก Gemini ล้มเหลว เมลจะเข้าสู่รอบลองใหม่ สำหรับเครื่องส่วนตัว uv รองรับ `--env-file .env` โดยใช้รายชื่อตัวแปรจากไฟล์ตัวอย่าง [.env.example](.env.example)

## ตั้งค่า LINE Messaging API

### ทดสอบส่งเข้า LINE ของตัวเอง

1. ล็อกอินด้วยบัญชี LINE ที่จะรับข้อความแล้วสร้าง LINE Official Account สำหรับเดโม ในหน้าจัดการบัญชีเปิด **Settings → Messaging API → Enable Messaging API** จากนั้นเลือกหรือสร้าง Provider [LINE Official Account Manager](https://manager.line.biz/)
2. เปิด Channel ที่อยู่ใต้ Provider นั้น ในแท็บ **Messaging API** ไปที่ **Channel access token (long-lived)** แล้วกด **Issue** สำหรับ Channel ใหม่ นำค่าไปกรอกใน **Environment settings → Secrets** ชื่อ `LINE_CHANNEL_ACCESS_TOKEN` เพื่อให้ worker เรียก `api.line.me` [LINE Developers Console](https://developers.line.biz/console/)
3. สแกน QR code ในแท็บ **Messaging API** เพื่อเพิ่ม Official Account เป็นเพื่อน จากนั้นที่แท็บ **Basic settings** คัดลอกค่า **Your user ID** ที่ขึ้นต้นด้วย `U` ไปใส่ **Environment variables** ชื่อ `LINE_RECIPIENT_ID` [วิธีหา LINE user ID](https://developers.line.biz/en/docs/messaging-api/getting-user-ids/)
4. ตรวจบัญชีและปลายทางด้วยคำสั่งด้านล่าง ควรเห็น `line_bot=verified` และ `line_recipients_verified=1` คำสั่งนี้ใช้ API อ่านข้อมูล หากตรวจบัญชีแล้วได้ HTTP 401 ให้เช็ก token ของ Channel หากตรวจผู้รับแล้วได้ HTTP 404 ให้เช็ก User ID และการเพิ่ม Official Account เป็นเพื่อน

```sh
uv run --frozen python -m interview_assistant line-check
```

เมื่อตรวจแล้วและพร้อมส่งเข้าแชตทดสอบ ให้รันเดโมจากไฟล์ตัวอย่างพร้อม `--send`

```sh
uv run --frozen python -m interview_assistant run --database .state/line-demo.sqlite3 --send
```

เมื่อใช้ฐานข้อมูลใหม่ คำสั่งนี้ส่งสรุป 12 ข้อความไปยังปลายทางที่กำหนด เมื่อรันซ้ำด้วยฐานข้อมูลเดิมควรได้ `sent_digests=0` เมื่อนำเข้าอีเมลเพิ่มจะส่งเฉพาะนัดที่ยังรอส่ง

### ส่งเข้ากลุ่มทดสอบ

เปิด **Allow bot to join group chats** จากแท็บ **Messaging API** แล้วเพิ่ม Official Account เข้ากลุ่ม ใช้ `source.groupId` ที่ขึ้นต้นด้วย `C` จากเหตุการณ์ `join` หรือ `message` ที่ส่งเข้า webhook HTTPS ของ Channel จากนั้นตั้งเป็น `LINE_RECIPIENT_ID` หรือใช้ `LINE_GROUP_ID` ขณะเว้น `LINE_RECIPIENT_ID` ว่าง ถ้าต้องการส่งตามตำแหน่งให้กำหนด `LINE_ROLE_ROUTES` เป็น JSON เช่น `{"AI Engineer":"C...","Sales & Marketing Trainee":"C..."}` [LINE webhook และเหตุการณ์ในกลุ่ม](https://developers.line.biz/en/docs/messaging-api/group-chats/)

ถ้าใช้ Mailpit เป็นแหล่งอีเมล ให้ยืนยันปลายทางด้วย `line-check` แล้วรัน

```sh
uv run --frozen python -m interview_assistant run --mailpit http://127.0.0.1:8025 --database .state/mailpit-demo.sqlite3 --send
```

สำหรับการรันตามเวลา ให้ตั้ง timer เรียกคำสั่งนี้จากโฟลเดอร์โปรเจกต์ เก็บฐานข้อมูลบนดิสก์ถาวรและโหลดค่าตั้งของบริการจากเครื่องที่รัน worker

## การตรวจข้อมูลและสถานะ

- ใช้ Subject รูปแบบ `Interview Appointment for <ตำแหน่ง> on <วันที่>` เพื่อระบุตำแหน่ง ใช้วันและเวลานัดจากเนื้อเมล
- ตัวอ่านตารางรองรับคอลัมน์วันและเวลาแบบแยกหรือรวมกัน ถ้าเป็นข้อความอิสระ โมเดลดึงข้อความอ้างอิงควบคู่กับชื่อ ตำแหน่ง วันที่ และเวลา แล้ว Python ตรวจค่ากับเนื้อเมล
- รองรับรูปแบบวันที่อังกฤษ เช่น `31th Jul, 2026` วันที่ไทย เช่น `30 ก.ค. 2569` และวันที่แบบ ISO หรือวัน/เดือน/ปี เวลาปริยายคือ Asia/Bangkok
- แถวที่เวลาไม่ครบ ตำแหน่งขัดกับ Subject หรือค่าจากโมเดลตรวจกลับไม่ได้จะแสดงในรายการรอตรวจ แถวอื่นที่ผ่านยังเข้าสรุปได้
- SQLite กันเมลซ้ำด้วย Message-ID และเก็บแต่ละข้อความที่รอส่งพร้อม LINE retry key หลังคำขอส่งที่ยังไม่ได้รับการยืนยัน worker ใช้ key เดิมภายในช่วง 24 ชั่วโมง รายการที่เกินช่วงนี้จะแสดงให้ตรวจสอบก่อนส่งต่อ
- โครงการนี้ใช้ไฟล์ `.eml` และ Mailpit เป็นแหล่งอีเมลสำหรับพัฒนาและสาธิต

## ตรวจการทำงาน

```sh
uv run --frozen python -m unittest discover -s tests -v
```

ชุดทดสอบตรวจการจัดกลุ่มและเรียงเวลา การกำหนดผู้รับ การรันซ้ำ การอ่านเมลที่ข้อมูลไม่ครบ และการรักษา retry key เดิม โดยจำลองคำตอบจาก Gemini และ LINE ไว้ในชุดทดสอบ
