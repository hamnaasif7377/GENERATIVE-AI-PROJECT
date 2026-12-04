"""Email a plan render and GLB file."""

from __future__ import annotations

import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from .render import render_plan_png
from .scene import build_glb


class EmailError(RuntimeError):
    pass


def _enabled(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _valid_email(value: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value))


def send_plan_by_email(plan: dict, to: str | None = None) -> dict:
    host = os.getenv("SMTP_HOST", "").strip()
    try:
        port = int(os.getenv("SMTP_PORT", "587") or "587")
    except ValueError as exc:
        raise EmailError("SMTP_PORT must be a number.") from exc
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", "").strip() or user
    recipient = (to or os.getenv("SHARE_EMAIL_TO", "")).strip()

    if not host:
        raise EmailError("SMTP_HOST is not set on the backend.")
    if not sender:
        raise EmailError("SMTP_FROM or SMTP_USER is not set on the backend.")
    if not recipient:
        raise EmailError("Recipient email is missing. Set SHARE_EMAIL_TO or provide an address.")
    if not _valid_email(recipient):
        raise EmailError("The recipient email address is invalid.")
    if user and not password:
        raise EmailError("SMTP_PASSWORD is not set on the backend.")

    png = render_plan_png(plan)
    glb = build_glb(plan)
    metrics = (plan.get("validation") or {}).get("metrics") or {}
    title = plan.get("title") or plan.get("plan_id") or "Plan2Walk"
    plan_id = plan.get("plan_id") or "plan"

    message = EmailMessage()
    message["Subject"] = f"Plan2Walk: {title}"
    message["From"] = formataddr(("Plan2Walk", sender))
    message["To"] = recipient
    message.set_content(
        f"{title}\n"
        f"{metrics.get('rooms', len(plan.get('rooms', [])))} rooms · {metrics.get('area_m2', 0):.0f} m²\n\n"
        "Attached are the 2D plan preview and the 3D GLB model."
    )
    message.add_attachment(png, maintype="image", subtype="png", filename="plan.png")
    message.add_attachment(glb, maintype="application", subtype="octet-stream", filename=f"{plan_id}.glb")

    context = ssl.create_default_context()
    server = None
    try:
        if _enabled("SMTP_USE_SSL", False):
            server = smtplib.SMTP_SSL(host, port, timeout=60, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=60)
            if _enabled("SMTP_USE_TLS", True):
                server.starttls(context=context)
        if user:
            server.login(user, password)
        server.send_message(message)
    except EmailError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise EmailError(f"Could not send email: {exc}") from exc
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:  # noqa: BLE001
                pass

    return {"ok": True, "to": recipient, "photo_bytes": len(png), "glb_bytes": len(glb)}
