"""Deeptalk - Razorpay SUBSCRIPTION webhook
Tables: razorpay_subscription, order, usersubscriptions
Handler: subscription_webhook.handler
Razorpay events: subscription.charged, subscription.cancelled, subscription.halted
(vera subscription.* events ku razorpay_subscription status mattum update aagum)"""
import base64
import hashlib
import hmac
import html
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import boto3
import pymysql

logger = logging.getLogger()
logger.setLevel(logging.INFO)

WEBHOOK_SECRET = os.environ["RAZORPAY_WEBHOOK_SECRET"]
EMAIL_FROM = os.environ.get("EMAIL_FROM", "")
SES_REGION = os.environ.get("SES_REGION", "ap-south-1")

# tinyint status values (order.status = 1 unga data la success)
ORDER_SUCCESS = 1
SUB_ACTIVE = 1
SUB_INACTIVE = 0  # ASSUMPTION - unga app inactive ku vera number use panna maathunga

IST = timedelta(hours=5, minutes=30)


def reply(code, message):
    return {"statusCode": code, "body": json.dumps({"message": message})}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_datetime(epoch):
    if not epoch:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).replace(tzinfo=None)


def to_ist_date(epoch):
    """usersubscriptions.start_date/end_date DATE column - IST date"""
    return (datetime.fromtimestamp(epoch, tz=timezone.utc) + IST).date()


def verify_and_parse(event):
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    expected = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    received = headers.get("x-razorpay-signature", "")
    if not hmac.compare_digest(expected.encode(), received.encode()):
        return None
    return json.loads(raw)


def connect():
    return pymysql.connect(
        host=os.environ["DB_HOST"], user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"], database=os.environ["DB_NAME"],
        cursorclass=pymysql.cursors.DictCursor, connect_timeout=5,
    )


def send_invoice_mail(to, title, rows):
    """Mail fail aanalum webhook fail aaga koodathu."""
    if not (to and EMAIL_FROM):
        return
    try:
        table = "".join(
            f"<tr><td><b>{html.escape(k)}</b></td><td>{html.escape(str(v))}</td></tr>"
            for k, v in rows
        )
        body = f"<h2>{html.escape(title)}</h2><table cellpadding='6'>{table}</table>"
        text = title + "\n" + "\n".join(f"{k}: {v}" for k, v in rows)
        boto3.client("ses", region_name=SES_REGION).send_email(
            Source=EMAIL_FROM,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": title},
                "Body": {"Html": {"Data": body}, "Text": {"Data": text}},
            },
        )
    except Exception:
        logger.exception("Mail failed")


def handler(event, context):
    data = verify_and_parse(event)
    if data is None:
        return reply(400, "Invalid signature")

    event_name = data.get("event", "")
    if not event_name.startswith("subscription."):
        return reply(200, "Ignored")

    sub = data["payload"]["subscription"]["entity"]
    payment = data["payload"].get("payment", {}).get("entity")
    connection, mail = None, None

    try:
        connection = connect()
        with connection.cursor() as cur:
            cur.execute(
                "SELECT * FROM `razorpay_subscription` "
                "WHERE razorpay_subscription_id=%s FOR UPDATE", (sub["id"],))
            record = cur.fetchone()
            if not record:
                connection.rollback()
                logger.error("Subscription not found: %s", sub["id"])
                return reply(500, "Subscription not found")  # Razorpay thirumba retry pannum

            now = utcnow()
            cur.execute(
                "UPDATE `razorpay_subscription` SET razorpay_status=%s, payload=%s, "
                "current_end=COALESCE(%s, current_end) WHERE id=%s",
                (sub.get("status"), json.dumps(data),
                 to_datetime(sub.get("current_end")), record["id"]))

            if event_name == "subscription.charged" and payment:
                mail = on_charged(cur, record, sub, payment, now)

            elif event_name == "subscription.cancelled":
                # end_date varaikum access irukum, cancelled flag mattum set
                cur.execute(
                    "UPDATE `usersubscriptions` SET cancelled=1, updated_date=%s "
                    "WHERE user_id=%s AND original_order_id=%s",
                    (now, record["user_id"], sub["id"]))

            elif event_name == "subscription.halted":
                cur.execute(
                    "UPDATE `usersubscriptions` SET status=%s, updated_date=%s "
                    "WHERE user_id=%s AND original_order_id=%s AND status=%s",
                    (SUB_INACTIVE, now, record["user_id"], sub["id"], SUB_ACTIVE))

        connection.commit()
        if mail:
            send_invoice_mail(**mail)
        return reply(200, "OK")

    except Exception:
        logger.exception("Subscription webhook failed")
        if connection and connection.open:
            connection.rollback()
        return reply(500, "Error")
    finally:
        if connection and connection.open:
            connection.close()


def on_charged(cur, record, sub, payment, now):
    user_id, plan_id, original = record["user_id"], record["plan_id"], sub["id"]
    # order.order_id and usersubscriptions.order_id rendume UNIQUE
    order_id = payment.get("order_id") or payment["id"]
    amount = payment["amount"] / 100  # paise -> rupees
    notes = sub.get("notes")
    promo_id = int((notes or {}).get("promo_code_id") or 0) if isinstance(notes, dict) else 0

    cur.execute("SELECT id FROM `order` WHERE order_id=%s", (order_id,))
    if cur.fetchone():
        logger.info("Already processed: %s", order_id)
        return None

    # invoice_id column INT, Razorpay invoice id string (inv_xxx) - so NULL
    cur.execute(
        "INSERT INTO `order` (user_id, order_id, plan_id, promo_code_id, amount, currency, "
        "payment_mode, status, created_date, updated_date, original_order_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (user_id, order_id, plan_id, promo_id, amount, payment["currency"],
         "razorpay", ORDER_SUCCESS, now, now, original))

    start = to_ist_date(sub["current_start"])
    end = to_ist_date(sub["current_end"])
    cur.execute(
        "INSERT INTO `usersubscriptions` (user_id, plan_id, order_id, start_date, end_date, "
        "status, created_date, updated_date, original_order_id, cancelled) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,0)",
        (user_id, plan_id, order_id, start, end, SUB_ACTIVE, now, now, original))

    return {
        "to": payment.get("email"),
        "title": "Your Deeptalk Subscription",
        "rows": [("Order no", order_id),
                 ("Amount paid", f"{payment['currency']} {amount:.2f}"),
                 ("Start date", start.strftime("%d-%b-%Y")),
                 ("End date", end.strftime("%d-%b-%Y")),
                 ("Renewal", "Auto-renews unless cancelled")],
    }
