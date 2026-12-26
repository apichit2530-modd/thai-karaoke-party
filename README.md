# Thai Karaoke Party

เว็บคาราโอเกะ YouTube ภาษาไทยสำหรับปาร์ตี้ แชร์คิวเพลงผ่าน QR Code แบบ real-time

## ฟีเจอร์
- สร้างห้องพร้อมรหัสห้องและลิงก์สาธารณะ
- แขกเข้าด้วย QR Code และตั้งชื่อเล่น ไม่ต้องล็อกอิน
- เพิ่มเพลงด้วย URL ของ YouTube (ไม่ใช้ YouTube Data API)
- จอหลักเล่นผ่าน YouTube IFrame Player และขยับคิวเมื่อจบเพลง
- คิวเพลงอัปเดตผ่าน Server-Sent Events
- เจ้าของห้องมี Host Key แบบสุ่มเก็บใน localStorage เพื่อควบคุม Skip / ลบ / ล้างคิว / ปิดห้อง
- SQLite เก็บข้อมูลห้องและคิวถาวร

## Deploy บน Render
1. เข้า https://render.com/ แล้วเลือก **New > Blueprint**
2. เชื่อมต่อ GitHub และเลือก repository นี้
3. Render จะอ่านค่าจาก `render.yaml` และสร้าง Web Service พร้อม Persistent Disk ที่ `/data`
4. หลัง Render สร้าง URL ให้แล้ว ตั้งค่า Environment Variable `PUBLIC_BASE_URL` เป็น URL ของบริการ เช่น `https://your-app.onrender.com`
5. รอ Health Check ที่ `/health` ผ่าน จากนั้นเปิดหน้าเว็บ สร้างห้อง และสแกน QR จากมือถือได้

Persistent Disk บน Render อาจมีค่าใช้จ่ายตามแพ็กเกจที่เลือก โปรเจกต์นี้ออกแบบให้รันเพียงหนึ่ง instance เพื่อให้ SQLite และ Server-Sent Events ใช้สถานะร่วมกัน

## รันในเครื่อง
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```
เปิด http://localhost:8080

## ข้อควรรู้
- ไม่เรียก YouTube Data API และไม่มีช่องกรอก API key; ผู้ใช้ต้องวางลิงก์ YouTube เอง
- บางคลิปอาจฝังเล่นไม่ได้/จำกัดอายุ/ถูกบล็อกในบางพื้นที่
- เบราว์เซอร์อาจบล็อก autoplay พร้อมเสียงจนกว่าจะมีการคลิกครั้งแรกบนจอหลัก ให้ Host กด “เริ่มเล่นเพลง”
- Host Key เป็นเพียงการป้องกันการกดควบคุมโดยไม่ตั้งใจ ไม่ใช่ระบบยืนยันตัวตนระดับองค์กร ควรใช้ห้องแบบสุ่มและปิดห้องหลังจบงาน

## เครดิต
แนวคิดและรูปแบบการทำงานได้รับแรงบันดาลใจจาก WaterMusic โดย Tonwalter888:
https://github.com/Tonwalter888/WaterMusic
