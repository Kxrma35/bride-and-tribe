"""Email alerts for the staff, sent through Resend's web API.

Render's free plan blocks normal email (SMTP) ports, so this uses HTTPS instead.
"""
import logging
import os
from threading import Thread

import requests

log = logging.getLogger(__name__)


def _send(subject, text):
    try:
        res = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
            json={
                "from": os.environ.get("ALERT_FROM") or "Bride and Tribe <onboarding@resend.dev>",
                "to": [os.environ["ALERT_EMAIL"]],
                "subject": subject,
                "text": text,
            },
            timeout=15,
        )
        if not res.ok:
            log.error("Booking alert was refused (%s): %s", res.status_code, res.text[:300])
    except requests.RequestException:
        log.exception("Booking alert could not be sent")


def booking_alert(booking):
    """Email the staff about a new request, without making the bride wait for it."""
    if not os.environ.get("RESEND_API_KEY") or not os.environ.get("ALERT_EMAIL"):
        log.warning("Booking alert skipped: set RESEND_API_KEY and ALERT_EMAIL")
        return
    name = " ".join(booking["name"].split())
    lines = [
        "New appointment request from the website.",
        "",
        f"Name: {name}",
        f"Phone: {booking['phone']}",
        f"Email: {booking['email'] or 'Not given'}",
        f"Date: {booking['date'] or 'To be agreed'}",
        f"Time: {booking['time'] or 'To be agreed'}",
        f"Notes: {booking['notes'] or 'None'}",
    ]
    site = os.environ.get("RENDER_EXTERNAL_URL")
    if site:
        lines += ["", f"All bookings: {site}/admin.html"]
    Thread(target=_send, args=(f"New appointment request: {name}", "\n".join(lines))).start()
