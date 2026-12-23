"""E-Mail-Versand.

Mit SMTP_HOST (und SMTP_USER/SMTP_PASSWORD/SMTP_FROM) werden Mails wirklich verschickt.
Ohne SMTP landen sie nur im Postausgang (Admin → Postausgang) und im Server-Log – praktisch für Demo und Entwicklung.
Jede Mail wird in jedem Fall im Postausgang protokolliert.
"""
import os
import smtplib
import ssl
import threading
from datetime import datetime
from email.message import EmailMessage


def smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST"))


def _send_smtp(store, mid, to, subject, text):
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM") or user or "begleitkarte@localhost"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg.set_content(text)
    try:
        ctx = ssl.create_default_context()
        if port == 465:
            srv = smtplib.SMTP_SSL(host, port, context=ctx, timeout=20)
        else:
            srv = smtplib.SMTP(host, port, timeout=20)
            if os.environ.get("SMTP_TLS", "1") != "0":
                srv.starttls(context=ctx)
        with srv:
            if user:
                srv.login(user, pw or "")
            srv.send_message(msg)
        store.x("UPDATE outbox SET status='gesendet' WHERE id=?", (mid,))
    except Exception as exc:  # noqa: BLE001
        store.x("UPDATE outbox SET status=? WHERE id=?", (f"Fehler: {exc}"[:200], mid))
        print(f"[mail] Versand an {to} fehlgeschlagen: {exc}")


def send(store, to, subject, text):
    status = "wird gesendet" if smtp_configured() else "nur Postausgang (kein SMTP)"
    cur = store.x("INSERT INTO outbox(t,an,betreff,text,status) VALUES(?,?,?,?,?)",
                  (datetime.now().isoformat(timespec="seconds"), to, subject, text, status))
    if smtp_configured():
        threading.Thread(target=_send_smtp, args=(store, cur.lastrowid, to, subject, text), daemon=True).start()
    else:
        print(f"\n[mail] an {to}: {subject}\n{text}\n")
