import os
import requests
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

token = os.environ["TELEGRAM_TOKEN"]
chat_id = os.environ["TELEGRAM_TO"]

pdf_path = "test.pdf"
c = canvas.Canvas(pdf_path, pagesize=A4)
c.drawString(100, 750, "Berlin Job Bot - Test OK")
c.save()

url = f"https://api.telegram.org/bot{token}/sendDocument"
with open(pdf_path, "rb") as f:
    r = requests.post(url, data={"chat_id": chat_id}, files={"document": f})
print(r.status_code, r.text)
