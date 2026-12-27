"""Sends emails for UniMate (Gmail). In demo mode it only prints them."""
import html as _html
import smtplib
import threading
from email.message import EmailMessage

import mail_config


def is_demo():
    """True when no Gmail details are set. Emails are then only printed."""
    return not (mail_config.EMAIL_ADDRESS and mail_config.EMAIL_APP_PASSWORD)


def _smtp_deliver(msg):
    """Tries Gmail on port 587 (STARTTLS) first, then on port 465 (SSL)."""
    last_error = None
    for mode in ("starttls", "ssl"):
        try:
            if mode == "starttls":
                server = smtplib.SMTP("smtp.gmail.com", 587, timeout=15)
            else:
                server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15)
            with server:
                if mode == "starttls":
                    server.starttls()
                server.login(mail_config.EMAIL_ADDRESS, mail_config.EMAIL_APP_PASSWORD)
                server.send_message(msg)
            return
        except smtplib.SMTPAuthenticationError:
            raise  # wrong App Password: trying the other port will not help
        except Exception as error:
            last_error = error
    raise last_error


def _send(to, subject, body, html=None):
    """Sends one email. Returns True when it worked."""
    if is_demo():
        print("\n" + "=" * 56)
        print("EMAIL (demo mode, not really sent)")
        print("To:     ", to)
        print("Subject:", subject)
        print("-" * 56)
        print(body)
        print("=" * 56 + "\n")
        return True
    try:
        msg = EmailMessage()
        msg["From"] = mail_config.EMAIL_ADDRESS
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype="html")
        _smtp_deliver(msg)
        print("Email sent to", to)
        return True
    except Exception as error:
        print("Email failed:", error)
        return False


def send_email(to, subject, body, html=None):
    """Sends in the background so the website does not wait."""
    threading.Thread(target=_send, args=(to, subject, body, html), daemon=True).start()


def send_now(to, subject, body, html=None):
    """Sends and waits. Returns True or False. Used for the signup code."""
    return _send(to, subject, body, html)


def email_html(heading, intro, rows=None, code=None):
    """A small, nice looking HTML email."""
    e = _html.escape
    table = ""
    for label, value in rows or []:
        table += (
            '<tr><td style="padding:8px 0;color:#6b6a8f;width:130px">%s</td>'
            '<td style="padding:8px 0;font-weight:700;color:#1e1b4b">%s</td></tr>' % (e(label), e(value))
        )
    if table:
        table = '<table style="width:100%%;border-collapse:collapse;margin-top:10px">%s</table>' % table
    code_box = ""
    if code:
        code_box = (
            '<div style="margin:24px 0;text-align:center"><span style="display:inline-block;'
            "font-size:38px;letter-spacing:10px;font-weight:700;color:#fff;"
            'background:linear-gradient(135deg,#6d5dfc,#c13fe8);padding:16px 26px;border-radius:16px">%s</span></div>'
            % e(code)
        )
    return (
        '<div style="background:#f3f0ff;padding:24px;font-family:Arial,sans-serif">'
        '<div style="max-width:520px;margin:auto;background:#fff;border-radius:18px;overflow:hidden">'
        '<div style="background:linear-gradient(120deg,#5b4bff,#c13fe8,#ff5f9e);padding:20px 26px;'
        'color:#fff;font-size:22px;font-weight:700">UniMate</div>'
        '<div style="padding:26px;color:#1e1b4b"><h2 style="margin:0 0 10px">%s</h2>'
        '<p style="margin:0;color:#4a4880;line-height:1.5">%s</p>%s%s</div>'
        '<div style="padding:14px 26px;background:#faf9ff;color:#8a89ad;font-size:12px">'
        "You got this email because you use UniMate.</div></div></div>"
        % (e(heading), e(intro), code_box, table)
    )
