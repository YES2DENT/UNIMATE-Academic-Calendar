"""UniMate - Academic Calendar Management System (Flask + SQLite)."""
from flask import (Flask, render_template, request, redirect, url_for, flash, jsonify,
                   send_from_directory, make_response, session, abort)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (LoginManager, UserMixin, login_user,
                         logout_user, login_required, current_user)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import inspect, text, or_, and_, func
from datetime import datetime, date, timedelta, timezone
from functools import wraps
import os
import re
import secrets
import socket
import sys
import threading
import time
import zlib

from mailer import send_email, send_now, is_demo, email_html
import mail_config
import settings
import push

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
ASSET_VERSION = "8"  # change this number to force browsers to reload style.css and app.js

app = Flask(__name__)
def load_secret_key():
    """Uses UNIMATE_SECRET if set. Otherwise makes a random key once and keeps it in secret_key.txt."""
    given = os.environ.get("UNIMATE_SECRET")
    if given:
        return given
    path = os.path.join(os.environ.get("UNIMATE_KEY_DIR", BASE_DIR), "secret_key.txt")
    try:
        with open(path) as f:
            key = f.read().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        with open(path, "w") as f:
            f.write(key)
    except OSError:
        pass  # cannot save: the key then lasts until the next restart
    return key


app.config["SECRET_KEY"] = load_secret_key()
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.environ.get("UNIMATE_DB", os.path.join(BASE_DIR, "unimate.db"))
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024  # biggest upload: 3 MB

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

CODE_MINUTES = 10      # how long an email code works
MAX_ATTEMPTS = 5       # wrong tries allowed per code
RESEND_SECONDS = 30    # wait before asking for a new code
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DELETE_DAYS = 30           # waiting time before a deleted account is really removed
ONLINE_SECONDS = 90        # seen in the last 90 seconds = "online"
TOUCH_SECONDS = 20         # how often we save "last seen" (keeps the server light)
MAX_MESSAGE_CHARS = 1000
MAX_MESSAGES_PER_MINUTE = 30
AVATAR_MAX_BYTES = 1500 * 1024
_last_purge = [0.0]


# ---------------------------------------------------------------- helpers
def phrase_days(d):
    """'3 days left', '1 day left', 'Due today', '2 days overdue'."""
    if d < 0:
        n = -d
        return "%d day%s overdue" % (n, "" if n == 1 else "s")
    if d == 0:
        return "Due today"
    if d == 1:
        return "1 day left"
    return "%d days left" % d


def subject_color(name):
    """The same subject always gets the same color."""
    hue = zlib.crc32((name or "").lower().encode("utf-8")) % 360
    return "hsl(%d, 72%%, 50%%)" % hue


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def safe_next(default):
    """Only allow going back to a page of our own website."""
    target = request.form.get("next") or request.args.get("next") or ""
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default


def utcnow():
    """Current time in UTC (no time zone object). Browsers show it in the local time."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_utc(dt):
    return dt.replace(microsecond=0).isoformat() + "Z" if dt else None


# ---------------------------------------------------------------- models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(10), default="student")
    notify_email = db.Column(db.String(120))          # where alerts go (empty = the account email)
    email_alerts = db.Column(db.Boolean, default=True)  # switch for instant email alerts
    last_seen = db.Column(db.DateTime)                # UTC, used for the online dot in chat
    avatar_v = db.Column(db.Integer)                  # set when the user has a profile picture
    delete_after = db.Column(db.DateTime)             # UTC, set when the user asked to delete the account
    tasks = db.relationship("Task", backref="owner", lazy=True)

    @property
    def initials(self):
        parts = [p for p in (self.name or "?").split() if p]
        return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()

    @property
    def is_online(self):
        return bool(self.last_seen) and (utcnow() - self.last_seen).total_seconds() < ONLINE_SECONDS

    @property
    def alert_address(self):
        return self.notify_email or self.email

    @property
    def wants_email(self):
        return self.email_alerts is None or bool(self.email_alerts)


class PendingSignup(db.Model):
    """A person who has not typed the email code yet. No account exists until they do."""
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(10), default="student")
    code_hash = db.Column(db.String(200), nullable=False)
    expires = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    last_sent = db.Column(db.DateTime, default=datetime.now)


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    subject = db.Column(db.String(80), default="Personal")
    due_date = db.Column(db.Date, nullable=False)
    done = db.Column(db.Boolean, default=False)
    notes = db.Column(db.Text)
    source = db.Column(db.String(20), default="personal")  # personal, lms, teacher, demo
    created = db.Column(db.DateTime, default=datetime.now)
    reminded_on = db.Column(db.Date)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    @property
    def days_left(self):
        return (self.due_date - date.today()).days

    @property
    def days_text(self):
        return phrase_days(self.days_left)

    @property
    def priority(self):
        d = self.days_left
        if d < 0:
            return "Overdue"
        if d <= 2:
            return "Urgent"
        if d <= 4:
            return "High Priority"
        if d <= 7:
            return "Upcoming"
        return "Low Priority"

    @property
    def pclass(self):
        return {"Overdue": "overdue", "Urgent": "urgent", "High Priority": "high",
                "Upcoming": "upcoming", "Low Priority": "low"}[self.priority]

    @property
    def group(self):
        return "done" if self.done else self.pclass


class Event(db.Model):
    """Quizzes, exams, seminars, workshops and guest lectures."""
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    subject = db.Column(db.String(80), default="General")
    event_date = db.Column(db.Date, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    @property
    def days_left(self):
        return (self.event_date - date.today()).days

    @property
    def when_text(self):
        d = self.days_left
        if d == 0:
            return "Today"
        if d == 1:
            return "Tomorrow"
        if d > 1:
            return "In %d days" % d
        if d == -1:
            return "Yesterday"
        return "%d days ago" % (-d)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    message = db.Column(db.String(300), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    subject = db.Column(db.String(80))
    ref_kind = db.Column(db.String(20))   # "task" or "event": what this notification is about
    ref_id = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.now)
    is_read = db.Column(db.Boolean, default=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    was_new = False  # set while rendering, not stored


class TeacherPost(db.Model):
    """What a teacher posted. It is copied to every student."""
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    subject = db.Column(db.String(80), nullable=False)
    due_on = db.Column(db.Date)
    sent_to = db.Column(db.Integer, default=0)
    created = db.Column(db.DateTime, default=datetime.now)


class PushSub(db.Model):
    """One phone or browser that agreed to get push alerts."""
    id = db.Column(db.Integer, primary_key=True)
    endpoint = db.Column(db.String(600), unique=True, nullable=False)
    p256dh = db.Column(db.String(200), nullable=False)
    auth = db.Column(db.String(100), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


class Avatar(db.Model):
    """A profile picture. Kept in its own table so normal pages stay light."""
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    mime = db.Column(db.String(30), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)


class PendingEmail(db.Model):
    """A user who asked to change the email and has not typed the code yet."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True, nullable=False)
    email = db.Column(db.String(120), nullable=False)
    code_hash = db.Column(db.String(200), nullable=False)
    expires = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    last_sent = db.Column(db.DateTime, default=datetime.now)
    name = ""  # not stored, only so shared code can read it

class PendingReset(db.Model):
    """Someone who forgot the password and has not typed the email code yet."""
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    code_hash = db.Column(db.String(200), nullable=False)
    expires = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    last_sent = db.Column(db.DateTime, default=datetime.now)
    name = ""  # not stored, only so shared code can read it
    
class Message(db.Model):
    """One chat message. delivered_at empty = single tick, filled = double tick."""
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    body = db.Column(db.String(1000), nullable=False)
    created = db.Column(db.DateTime, default=utcnow)
    delivered_at = db.Column(db.DateTime)
    read_at = db.Column(db.DateTime)


# group:  "task" -> becomes a task, "event" -> goes to Events, "info" -> notification only
KINDS = {
    "assignment": {"label": "Assignment", "icon": "📝", "needs_date": True, "group": "task"},
    "lecture": {"label": "Lecture / slides", "icon": "📚", "needs_date": False, "group": "info"},
    "result": {"label": "Result / grade", "icon": "🏆", "needs_date": False, "group": "info"},
    "quiz": {"label": "Quiz", "icon": "❓", "needs_date": True, "group": "event"},
    "midterm": {"label": "Midterm exam", "icon": "🧠", "needs_date": True, "group": "event"},
    "final": {"label": "Final exam", "icon": "🎓", "needs_date": True, "group": "event"},
    "seminar": {"label": "Seminar / workshop", "icon": "🎤", "needs_date": True, "group": "event"},
    "reminder": {"label": "Deadline reminder", "icon": "⏰", "needs_date": False, "group": "info", "hidden": True},
}

GROUPS = [
    {"key": "overdue", "label": "Overdue", "icon": "⏰", "hint": "Past the due date"},
    {"key": "urgent", "label": "Urgent", "icon": "🔥", "hint": "Due in 0 to 2 days"},
    {"key": "high", "label": "High priority", "icon": "⚡", "hint": "Due in 3 to 4 days"},
    {"key": "upcoming", "label": "Upcoming", "icon": "📅", "hint": "Due in 5 to 7 days"},
    {"key": "low", "label": "Low priority", "icon": "🌱", "hint": "Due in more than 7 days"},
    {"key": "done", "label": "Completed", "icon": "✅", "hint": "Finished tasks"},
]


def ensure_columns():
    """Adds new columns to an older unimate.db, so old data is not lost."""
    wanted = {
        "user": [("role", "VARCHAR(10) DEFAULT 'student'"), ("notify_email", "VARCHAR(120)"),
                 ("email_alerts", "BOOLEAN DEFAULT 1"),
                 ("last_seen", "DATETIME"), ("avatar_v", "INTEGER"), ("delete_after", "DATETIME")],
        "task": [("notes", "TEXT"), ("source", "VARCHAR(20) DEFAULT 'personal'"),
                 ("created", "DATETIME"), ("reminded_on", "DATE")],
        "notification": [("subject", "VARCHAR(80)"), ("ref_kind", "VARCHAR(20)"), ("ref_id", "INTEGER")],
    }
    inspector = inspect(db.engine)
    for table, columns in wanted.items():
        if not inspector.has_table(table):
            continue
        have = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl in columns:
            if name not in have:
                db.session.execute(text('ALTER TABLE "%s" ADD COLUMN %s %s' % (table, name, ddl)))
    db.session.commit()


with app.app_context():
    db.create_all()
    ensure_columns()


# ---------------------------------------------------------------- login, roles, CSRF
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def student_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role == "teacher":
            return redirect(url_for("teacher_panel"))
        return view(*args, **kwargs)
    return wrapper


def teacher_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role != "teacher":
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapper


@app.before_request
def check_csrf():
    """Every form must carry the secret token of this browser session."""
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("csrf", "")
        if not expected or not secrets.compare_digest(sent.encode("utf-8"), expected.encode("utf-8")):
            abort(400)


@app.errorhandler(400)
def bad_request(error):
    return render_template(
        "error.html", code=400, title="This page expired",
        message="Your form was old or the session ended. Go back, refresh the page and try again."), 400


@app.errorhandler(404)
def not_found(error):
    return render_template(
        "error.html", code=404, title="Page not found",
        message="We could not find what you were looking for. It may have been deleted."), 404


@app.errorhandler(413)
def too_big(error):
    flash("That file is too big. Please choose a smaller picture.")
    return redirect(url_for("settings_page")), 303


@app.before_request
def touch_presence():
    """Saves 'last seen', marks waiting chat messages as delivered, and cleans old accounts."""
    if request.endpoint in (None, "static", "service_worker", "manifest", "offline", "avatar"):
        return
    if not current_user.is_authenticated:
        return
    now = utcnow()
    me = current_user
    if me.last_seen is None or (now - me.last_seen).total_seconds() >= TOUCH_SECONDS:
        me.last_seen = now
        Message.query.filter(Message.recipient_id == me.id, Message.delivered_at.is_(None)).update(
            {"delivered_at": now}, synchronize_session=False)
        db.session.commit()
        if time.time() - _last_purge[0] > 3600:
            _last_purge[0] = time.time()
            purge_expired_accounts()


@app.context_processor
def inject_globals():
    unread = 0
    chat_unread = 0
    if current_user.is_authenticated:
        if current_user.role != "teacher":
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        chat_unread = Message.query.filter_by(recipient_id=current_user.id, read_at=None).count()
    return {
        "unread_count": unread, "chat_unread": chat_unread, "kinds": KINDS, "groups": GROUPS,
        "csrf_token": csrf_token, "scolor": subject_color,
        "celebrate": session.pop("celebrate", None), "demo_mode": is_demo(),
        "asset_v": ASSET_VERSION, "all_subjects": subject_names,
    }


# ---------------------------------------------------------------- data helpers
def user_tasks():
    return Task.query.filter_by(user_id=current_user.id).order_by(Task.due_date, Task.id).all()


def user_events():
    return Event.query.filter_by(user_id=current_user.id).order_by(Event.event_date, Event.id).all()


def owned_or_404(model, obj_id):
    obj = db.session.get(model, obj_id)
    if obj is None or obj.user_id != current_user.id:
        abort(404)
    return obj


def group_tasks(tasks):
    buckets = {g["key"]: [] for g in GROUPS}
    for t in tasks:
        buckets[t.group].append(t)
    buckets["done"].sort(key=lambda t: t.id, reverse=True)
    return buckets


def subject_summaries():
    data = {}

    def get(name):
        return data.setdefault(name, {"name": name, "pending": 0, "done": 0, "events": 0, "next_due": None})

    for t in user_tasks():
        s = get(t.subject or "Personal")
        if t.done:
            s["done"] += 1
        else:
            s["pending"] += 1
            if s["next_due"] is None or t.due_date < s["next_due"]:
                s["next_due"] = t.due_date
    for e in user_events():
        get(e.subject or "General")["events"] += 1
    for s in data.values():
        total = s["pending"] + s["done"]
        s["percent"] = int(round(s["done"] * 100 / total)) if total else 0
    return sorted(data.values(), key=lambda s: (-s["pending"], s["name"].lower()))


def subject_names():
    if not current_user.is_authenticated:
        return []
    return sorted({s["name"] for s in subject_summaries()}, key=str.lower)


def urgency_percent(days, window=14):
    """How close a deadline is: 100 means today or late."""
    if days <= 0:
        return 100
    return min(100, max(6, int((window - days) * 100 / window)))


def parse_date(text_value):
    try:
        return datetime.strptime(text_value or "", "%Y-%m-%d").date()
    except ValueError:
        return None


def send_alert(user, subject, body, html=None):
    """Instant email alert. Goes to the student's alert address, only if the switch is on."""
    if user.wants_email:
        send_email(user.alert_address, subject, body, html)


# ---------------------------------------------------------------- phone alerts
def notify_phone(user_id, title, body, url="/notifications"):
    """Sends a push alert to every phone of this student, in the background."""
    subs = [
        {"id": s.id, "endpoint": s.endpoint, "p256dh": s.p256dh, "auth": s.auth}
        for s in PushSub.query.filter_by(user_id=user_id).all()
    ]
    if not subs:
        return

    def work():
        dead = push.send_all(subs, title, body, url)
        if dead:
            with app.app_context():
                PushSub.query.filter(PushSub.id.in_(dead)).delete(synchronize_session=False)
                db.session.commit()

    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- LMS updates (used by students and teachers)
def add_update(user, kind, title, subject, when, send_mail=True, by=None, commit=True):
    """Saves one update for a student: task or event, notification, email and phone alert."""
    info = KINDS[kind]
    when_text = when.strftime("%d %b %Y") if when else ""
    ref_kind = ref_id = None
    source = "teacher" if by else "lms"

    if info["group"] == "task":
        obj = Task(title=title, subject=subject, due_date=when, user_id=user.id, source=source,
                   notes=("Posted by %s." % by) if by else None)
        db.session.add(obj)
        db.session.flush()
        ref_kind, ref_id = "task", obj.id
        message = "New assignment in %s: %s. Due %s (%s)." % (subject, title, when_text, phrase_days((when - date.today()).days).lower())
    elif info["group"] == "event":
        obj = Event(title=title, kind=kind, subject=subject, event_date=when, user_id=user.id)
        db.session.add(obj)
        db.session.flush()
        ref_kind, ref_id = "event", obj.id
        message = "%s in %s: %s on %s." % (info["label"], subject, title, when_text)
    else:
        message = "New %s in %s: %s." % (info["label"].lower(), subject, title)
    if by:
        message += " From %s." % by

    db.session.add(Notification(message=message, kind=kind, subject=subject,
                                ref_kind=ref_kind, ref_id=ref_id, user_id=user.id))
    if commit:
        db.session.commit()

    if send_mail:
        rows = [("Type", info["label"]), ("Subject", subject), ("Title", title)]
        lines = ["Type: " + info["label"], "Subject: " + subject, "Title: " + title]
        if when:
            days = phrase_days((when - date.today()).days)
            rows += [("Date", when_text), ("Days left", days)]
            lines += ["Date: " + when_text, "Days left: " + days]
        if by:
            rows.append(("From", by))
            lines.append("From: " + by)
        body = ("Hello " + user.name + ",\n\nA new update came from your LMS.\n\n"
                + "\n".join(lines) + "\n\nOpen UniMate to see all your updates.\n")
        html = email_html("New " + info["label"].lower(), "Hello %s, a new update came from your LMS." % user.name, rows)
        send_alert(user, "UniMate: " + info["label"] + " - " + title, body, html)
    notify_phone(user.id, "UniMate: " + info["label"], message, "/notifications")
    return message


# ---------------------------------------------------------------- signup with email code
def make_code():
    return "%06d" % secrets.randbelow(1000000)


def send_code_email(email, name, code, purpose="sign up"):
    body = ("Hello %s,\n\nYour UniMate verification code is: %s\n\n"
            "It works for %d minutes. If you did not try to %s, ignore this email.\n"
            % (name, code, CODE_MINUTES, purpose))
    html = email_html("Verify your email", "Hello %s, type this code on the UniMate page to %s. "
                      "It works for %d minutes." % (name, {"sign up": "finish your sign up", "reset your password": "reset your password"}.get(purpose, "confirm your new email"), CODE_MINUTES),
                      code=code)
    return send_now(email, "UniMate: your verification code is " + code, body, html)


def save_new_code(pending):
    code = make_code()
    pending.code_hash = generate_password_hash(code)
    pending.expires = datetime.now() + timedelta(minutes=CODE_MINUTES)
    pending.attempts = 0
    pending.last_sent = datetime.now()
    db.session.add(pending)
    db.session.commit()
    return code


def remember_demo_code(code):
    if is_demo() and getattr(mail_config, "SHOW_CODE_IN_DEMO_MODE", True):
        session["demo_code"] = code
    else:
        session.pop("demo_code", None)


def current_pending():
    email = session.get("pending_email")
    if not email:
        return None
    return PendingSignup.query.filter_by(email=email).first()


@app.route("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("teacher_panel" if current_user.role == "teacher" else "dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", password)
        role = request.form.get("role", "student")
        teacher_code = request.form.get("teacher_code", "").strip()

        problem = None
        if len(name) < 2:
            problem = "Please enter your full name."
        elif not EMAIL_RE.match(email):
            problem = "Please enter a valid email address."
        elif len(password) < 6:
            problem = "Your password must have at least 6 characters."
        elif password != confirm:
            problem = "The two passwords are not the same."
        elif role not in ("student", "teacher"):
            problem = "Please choose Student or Teacher."
        elif role == "teacher" and not secrets.compare_digest(teacher_code.encode("utf-8"), settings.TEACHER_ACCESS_CODE.encode("utf-8")):
            problem = "The teacher access code is not correct."
        elif User.query.filter_by(email=email).first():
            problem = "This email is already registered. Please log in."
        if problem:
            flash(problem)
            return render_template("register.html", form=request.form)

        # clean up old unfinished signups
        PendingSignup.query.filter(PendingSignup.expires < datetime.now() - timedelta(days=1)).delete()
        pending = PendingSignup.query.filter_by(email=email).first() or PendingSignup(email=email)
        pending.name, pending.role = name[:80], role
        pending.password_hash = generate_password_hash(password)
        code = save_new_code(pending)
        if not send_code_email(email, name, code):
            flash("We could not send the email. Check the Gmail details in mail_config.py, then try again.")
            return render_template("register.html", form=request.form)
        session["pending_email"] = email
        remember_demo_code(code)
        flash("We sent a 6-digit code to " + email)
        return redirect(url_for("verify"))
    return render_template("register.html", form={})


@app.route("/verify", methods=["GET", "POST"])
def verify():
    pending = current_pending()
    if not pending:
        flash("Please create your account first.")
        return redirect(url_for("register"))
    error = False
    if request.method == "POST":
        code = re.sub(r"\D", "", request.form.get("code", ""))
        now = datetime.now()
        if now > pending.expires:
            flash("This code has expired. Press 'Send a new code'.")
            error = True
        elif pending.attempts >= MAX_ATTEMPTS:
            flash("Too many wrong tries. Press 'Send a new code'.")
            error = True
        elif len(code) != 6:
            flash("Please type all 6 digits.")
            error = True
        elif not check_password_hash(pending.code_hash, code):
            pending.attempts += 1
            db.session.commit()
            left = MAX_ATTEMPTS - pending.attempts
            flash("That code is not correct. %d tries left." % left if left > 0
                  else "Too many wrong tries. Press 'Send a new code'.")
            error = True
        else:
            if User.query.filter_by(email=pending.email).first():
                db.session.delete(pending)
                db.session.commit()
                session.pop("pending_email", None)
                flash("This email is already registered. Please log in.")
                return redirect(url_for("login"))
            user = User(name=pending.name, email=pending.email, password=pending.password_hash, role=pending.role)
            db.session.add(user)
            db.session.delete(pending)
            db.session.commit()
            session.pop("pending_email", None)
            session.pop("demo_code", None)
            login_user(user)
            session["celebrate"] = True
            flash("Email verified. Welcome to UniMate, %s!" % user.name.split()[0])
            return redirect(url_for("home"))
    now = datetime.now()
    wait = max(0, RESEND_SECONDS - int((now - pending.last_sent).total_seconds()))
    seconds_left = max(0, int((pending.expires - now).total_seconds()))
    return render_template("verify.html", pending=pending, wait=wait, seconds_left=seconds_left,
                           error=error, demo_code=session.get("demo_code"))


@app.route("/verify/resend", methods=["POST"])
def verify_resend():
    pending = current_pending()
    if not pending:
        return redirect(url_for("register"))
    elapsed = (datetime.now() - pending.last_sent).total_seconds()
    if elapsed < RESEND_SECONDS:
        flash("Please wait %d more seconds before asking for a new code." % int(RESEND_SECONDS - elapsed + 1))
        return redirect(url_for("verify"))
    code = save_new_code(pending)
    if send_code_email(pending.email, pending.name, code):
        remember_demo_code(code)
        flash("A new code was sent to " + pending.email)
    else:
        flash("We could not send the email. Check the Gmail details in mail_config.py.")
    return redirect(url_for("verify"))


@app.route("/verify/cancel", methods=["POST"])
def verify_cancel():
    pending = current_pending()
    if pending:
        db.session.delete(pending)
        db.session.commit()
    session.pop("pending_email", None)
    session.pop("demo_code", None)
    return redirect(url_for("register"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and user.delete_after and user.delete_after <= utcnow():
            purge_expired_accounts()
            user = None
        if user and check_password_hash(user.password, request.form.get("password", "")):
            login_user(user)
            return redirect(safe_next(url_for("home")))
        flash("Wrong email or password.")
    return render_template("login.html")

# ---------------------------------------------------------------- forgot password
@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Step 1: type the email. A code is sent only if an account exists."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not EMAIL_RE.match(email):
            flash("Please enter a valid email address.")
            return render_template("forgot.html", step="email")
        user = User.query.filter_by(email=email).first()
        if user:
            PendingReset.query.filter(PendingReset.expires < datetime.now() - timedelta(days=1)).delete()
            pending = PendingReset.query.filter_by(email=email).first() or PendingReset(email=email)
            if pending.id and (datetime.now() - pending.last_sent).total_seconds() < RESEND_SECONDS:
                flash("Please wait a little before asking for a new code.")
                return redirect(url_for("forgot_code"))
            code = save_new_code(pending)
            if not send_code_email(email, user.name.split()[0], code, "reset your password"):
                flash("We could not send the email. Please try again later.")
                return render_template("forgot.html", step="email")
        # same answer if the email is not registered, so nobody can test which emails exist
        session["reset_email"] = email
        session.pop("reset_ok", None)
        flash("If this email has an account, we sent a 6-digit code to it.")
        return redirect(url_for("forgot_code"))
    return render_template("forgot.html", step="email")


@app.route("/forgot/code", methods=["GET", "POST"])
def forgot_code():
    """Step 2: type the 6-digit code from the email."""
    email = session.get("reset_email")
    if not email:
        return redirect(url_for("forgot"))
    pending = PendingReset.query.filter_by(email=email).first()
    error = False
    if request.method == "POST":
        code = re.sub(r"\D", "", request.form.get("code", ""))
        if not pending or datetime.now() > pending.expires:
            flash("This code has expired. Please ask for a new one.")
            error = True
        elif pending.attempts >= MAX_ATTEMPTS:
            flash("Too many wrong tries. Please ask for a new code.")
            error = True
        elif len(code) != 6:
            flash("Please type all 6 digits.")
            error = True
        elif not check_password_hash(pending.code_hash, code):
            pending.attempts += 1
            db.session.commit()
            left = MAX_ATTEMPTS - pending.attempts
            flash("That code is not correct. %d tries left." % left if left > 0
                  else "Too many wrong tries. Please ask for a new code.")
            error = True
        else:
            db.session.delete(pending)
            db.session.commit()
            session["reset_ok"] = email
            return redirect(url_for("forgot_new"))
    now = datetime.now()
    wait = max(0, RESEND_SECONDS - int((now - pending.last_sent).total_seconds())) if pending else 0
    seconds_left = max(0, int((pending.expires - now).total_seconds())) if pending else 0
    return render_template("forgot.html", step="code", email=email, wait=wait,
                           seconds_left=seconds_left, error=error)


@app.route("/forgot/new", methods=["GET", "POST"])
def forgot_new():
    """Step 3: choose a new password (only after the right code)."""
    email = session.get("reset_ok")
    if not email:
        return redirect(url_for("forgot"))
    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if len(password) < 6:
            flash("Your password must have at least 6 characters.")
        elif password != confirm:
            flash("The two passwords are not the same.")
        else:
            user = User.query.filter_by(email=email).first()
            if user:
                user.password = generate_password_hash(password)
                db.session.commit()
            session.pop("reset_ok", None)
            session.pop("reset_email", None)
            flash("Your password was changed. Please log in.")
            return redirect(url_for("login"))
    return render_template("forgot.html", step="new", email=email)


@app.route("/forgot/cancel", methods=["POST"])
def forgot_cancel():
    session.pop("reset_email", None)
    session.pop("reset_ok", None)
    return redirect(url_for("login"))

@app.route("/logout")
@login_required
def logout():
    current_user.last_seen = utcnow() - timedelta(seconds=ONLINE_SECONDS * 2)
    db.session.commit()
    logout_user()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- dashboard
@app.route("/dashboard")
@student_required
def dashboard():
    today = date.today()
    tasks = user_tasks()
    buckets = group_tasks(tasks)
    pending = [t for t in tasks if not t.done]
    completed = buckets["done"]
    today_tasks = [t for t in pending if t.due_date == today]
    week_tasks = [t for t in pending if today <= t.due_date <= today + timedelta(days=7)]
    counts = {k: len(v) for k, v in buckets.items()}
    max_count = max([counts[k] for k in counts if k != "done"] + [1])
    percent = int(round(len(completed) * 100 / len(tasks))) if tasks else 0
    next_events = [e for e in user_events() if e.event_date >= today][:3]
    recent_notes = (Notification.query.filter_by(user_id=current_user.id)
                    .order_by(Notification.created.desc()).limit(3).all())
    return render_template(
        "dashboard.html", today=today, pending=pending, completed=completed,
        today_tasks=today_tasks, week_tasks=week_tasks, counts=counts, max_count=max_count,
        percent=percent, total=len(tasks), next_tasks=pending[:5], next_events=next_events,
        recent_notes=recent_notes, subjects=subject_summaries()[:8],
    )


# ---------------------------------------------------------------- tasks
@app.route("/tasks")
@student_required
def tasks_page():
    today = date.today()
    group = request.args.get("group", "pending")
    subject = request.args.get("subject", "").strip()
    due = request.args.get("due", "")
    tasks = user_tasks()
    if subject:
        tasks = [t for t in tasks if t.subject == subject]
    if due == "today":
        tasks = [t for t in tasks if not t.done and t.due_date == today]
    elif due == "week":
        tasks = [t for t in tasks if not t.done and today <= t.due_date <= today + timedelta(days=7)]
    buckets = group_tasks(tasks)

    keys = [g["key"] for g in GROUPS]
    if group not in keys + ["pending", "all"]:
        group = "pending"
    if due:
        group = "pending"
    if group == "all":
        shown = keys
    elif group == "pending":
        shown = [k for k in keys if k != "done"]
    else:
        shown = [group]
    sections = [{"group": g, "tasks": buckets[g["key"]]} for g in GROUPS if g["key"] in shown and buckets[g["key"]]]

    counts = {k: len(v) for k, v in buckets.items()}
    chips = [
        {"key": "pending", "label": "All pending", "icon": "📋", "count": len(tasks) - counts["done"]},
        {"key": "all", "label": "Everything", "icon": "🗂️", "count": len(tasks)},
    ] + [{"key": g["key"], "label": g["label"], "icon": g["icon"], "count": counts[g["key"]]} for g in GROUPS]
    return render_template("tasks.html", sections=sections, chips=chips, group=group,
                           subject=subject, due=due, total_shown=sum(len(s["tasks"]) for s in sections))


@app.route("/add", methods=["POST"])
@student_required
def add_task():
    title = request.form.get("title", "").strip()[:150]
    subject = request.form.get("subject", "").strip()[:80] or "Personal"
    due = parse_date(request.form.get("due_date"))
    notes = request.form.get("notes", "").strip()[:1000]
    back = safe_next(url_for("tasks_page"))
    if not title or due is None:
        flash("Please write a task name and choose a valid date.")
        return redirect(back)
    task = Task(title=title, subject=subject, due_date=due, notes=notes or None,
                source="personal", user_id=current_user.id)
    db.session.add(task)
    db.session.commit()

    days = phrase_days(task.days_left)
    rows = [("Task", task.title), ("Subject", task.subject), ("Due date", due.strftime("%d %b %Y")),
            ("Days left", days), ("Priority", task.priority)]
    body = ("Hello " + current_user.name + ",\n\nA new task was added to your UniMate.\n\n"
            + "\n".join("%s: %s" % r for r in rows) + "\n\nOpen UniMate to see all your tasks.\n")
    send_alert(current_user, "UniMate: new task added - " + task.title, body,
               email_html("New task added", "Hello %s, a new task is now in your list." % current_user.name, rows))
    notify_phone(current_user.id, "UniMate: new task", "%s (%s), %s" % (task.title, task.priority, days.lower()),
                 url_for("task_detail", task_id=task.id))
    flash("Task added.")
    return redirect(url_for("task_detail", task_id=task.id) if back == url_for("tasks_page") else back)


@app.route("/task/<int:task_id>")
@student_required
def task_detail(task_id):
    t = owned_or_404(Task, task_id)
    related_tasks = [x for x in user_tasks() if x.subject == t.subject and x.id != t.id][:4]
    related_events = [e for e in user_events() if e.subject == t.subject][:3]
    return render_template("task_detail.html", t=t, ring_percent=100 if t.done else urgency_percent(t.days_left),
                           related_tasks=related_tasks, related_events=related_events)


@app.route("/task/<int:task_id>/edit", methods=["POST"])
@student_required
def task_edit(task_id):
    t = owned_or_404(Task, task_id)
    title = request.form.get("title", "").strip()[:150]
    due = parse_date(request.form.get("due_date"))
    if not title or due is None:
        flash("Please write a task name and choose a valid date.")
        return redirect(url_for("task_detail", task_id=t.id))
    t.title = title
    t.subject = request.form.get("subject", "").strip()[:80] or "Personal"
    t.due_date = due
    t.notes = request.form.get("notes", "").strip()[:1000] or None
    t.reminded_on = None
    db.session.commit()
    flash("Task saved.")
    return redirect(url_for("task_detail", task_id=t.id))


@app.route("/task/<int:task_id>/done", methods=["POST"])
@student_required
def task_done(task_id):
    t = owned_or_404(Task, task_id)
    t.done = True
    db.session.commit()
    session["celebrate"] = True
    flash("Great job! \"%s\" is completed." % t.title)
    return redirect(safe_next(url_for("tasks_page")))


@app.route("/task/<int:task_id>/reopen", methods=["POST"])
@student_required
def task_reopen(task_id):
    t = owned_or_404(Task, task_id)
    t.done = False
    db.session.commit()
    flash("Task moved back to your pending list.")
    return redirect(safe_next(url_for("tasks_page")))


@app.route("/task/<int:task_id>/delete", methods=["POST"])
@student_required
def task_delete(task_id):
    t = owned_or_404(Task, task_id)
    back = safe_next(url_for("tasks_page"))
    if ("/task/%d" % t.id) in back:
        back = url_for("tasks_page")
    db.session.delete(t)
    db.session.commit()
    flash("Task deleted.")
    return redirect(back)


@app.route("/remind", methods=["POST"])
@student_required
def remind():
    """Emails the student a list of tasks that are urgent or overdue."""
    tasks = Task.query.filter_by(user_id=current_user.id, done=False).order_by(Task.due_date).all()
    urgent = [t for t in tasks if t.priority in ("Overdue", "Urgent")]
    if not urgent:
        flash("No urgent or overdue tasks right now. No email sent.")
        return redirect(safe_next(url_for("dashboard")))
    lines = ["- %s (%s) due %s, %s" % (t.title, t.subject, t.due_date.strftime("%d %b %Y"), t.days_text.lower())
             for t in urgent]
    send_email(
        current_user.alert_address, "UniMate: you have %d urgent task(s)" % len(urgent),
        "Hello " + current_user.name + ",\n\nThese tasks need you:\n\n" + "\n".join(lines) + "\n\nPlease finish them on time.\n",
        email_html("You have %d urgent task(s)" % len(urgent), "Hello %s, these tasks need you now." % current_user.name,
                   [(t.title, "%s, %s" % (t.subject, t.days_text)) for t in urgent]),
    )
    if is_demo():
        flash("Demo mode: the email was printed in the terminal. Add Gmail details in mail_config.py to send real emails.")
    else:
        flash("Reminder email sent to " + current_user.alert_address)
    return redirect(safe_next(url_for("dashboard")))


# ---------------------------------------------------------------- LMS update form
@app.route("/update", methods=["GET", "POST"])
@student_required
def update():
    """The student adds news from the university LMS (demo version of the LMS link)."""
    if request.method == "POST":
        kind = request.form.get("kind", "")
        title = request.form.get("title", "").strip()[:150]
        subject = request.form.get("subject", "").strip()[:80] or "General"
        when = parse_date(request.form.get("when", "").strip())

        if kind not in KINDS or KINDS[kind].get("hidden"):
            flash("Please choose what type of update this is.")
            return render_template("update.html", form=request.form)
        if not title:
            flash("Please write a title.")
            return render_template("update.html", form=request.form)
        if request.form.get("when", "").strip() and when is None:
            flash("That date is not valid.")
            return render_template("update.html", form=request.form)
        if KINDS[kind]["needs_date"] and when is None:
            flash("Please choose a date for this update.")
            return render_template("update.html", form=request.form)

        add_update(current_user, kind, title, subject, when)
        flash("Update added. A notification was created and an email was sent.")
        return redirect(url_for("notifications"))
    return render_template("update.html", form={})


# ---------------------------------------------------------------- events
@app.route("/events")
@student_required
def events():
    today = date.today()
    kind = request.args.get("kind", "")
    all_events = user_events()
    chips = [{"key": "", "label": "All", "icon": "🗓️", "count": len(all_events)}]
    for key, info in KINDS.items():
        if info["group"] == "event":
            chips.append({"key": key, "label": info["label"], "icon": info["icon"],
                          "count": len([e for e in all_events if e.kind == key])})
    if kind in KINDS:
        all_events = [e for e in all_events if e.kind == kind]
    else:
        kind = ""
    upcoming = [e for e in all_events if e.event_date >= today]
    past = [e for e in reversed(all_events) if e.event_date < today]
    return render_template("events.html", upcoming=upcoming, past=past, chips=chips, kind=kind)


@app.route("/event/<int:event_id>")
@student_required
def event_detail(event_id):
    e = owned_or_404(Event, event_id)
    related_tasks = [t for t in user_tasks() if t.subject == e.subject][:4]
    related_events = [x for x in user_events() if x.subject == e.subject and x.id != e.id][:3]
    return render_template("event_detail.html", e=e, ring_percent=urgency_percent(e.days_left, 30) if e.days_left >= 0 else 100,
                           related_tasks=related_tasks, related_events=related_events)


@app.route("/event/<int:event_id>/delete", methods=["POST"])
@student_required
def delete_event(event_id):
    e = owned_or_404(Event, event_id)
    db.session.delete(e)
    db.session.commit()
    flash("Event deleted.")
    back = safe_next(url_for("events"))
    return redirect(url_for("events") if ("/event/%d" % event_id) in back else back)


@app.route("/event/<int:event_id>/prep", methods=["POST"])
@student_required
def event_prep(event_id):
    """Makes a study task that is due the day before the event."""
    e = owned_or_404(Event, event_id)
    if e.days_left < 0:
        flash("This event is already over.")
        return redirect(url_for("event_detail", event_id=e.id))
    title = "Prepare for " + e.title
    existing = Task.query.filter_by(user_id=current_user.id, title=title, subject=e.subject, done=False).first()
    if existing:
        flash("You already have a study task for this event.")
        return redirect(url_for("task_detail", task_id=existing.id))
    due = max(date.today(), e.event_date - timedelta(days=1))
    t = Task(title=title[:150], subject=e.subject, due_date=due, source="personal", user_id=current_user.id,
             notes="Study plan for the %s on %s." % (KINDS[e.kind]["label"].lower(), e.event_date.strftime("%d %b %Y")))
    db.session.add(t)
    db.session.commit()
    flash("Study task added. It is due the day before the event.")
    return redirect(url_for("task_detail", task_id=t.id))


# ---------------------------------------------------------------- settings
def render_settings(**extra):
    return render_template("settings.html", form=extra.pop("form", {}), **extra)


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings_page():
    """GET shows every setting. POST saves the email alert choice (students only)."""
    if request.method == "POST":
        if current_user.role == "teacher":
            return redirect(url_for("settings_page"))
        action = request.form.get("action", "save")
        email = request.form.get("notify_email", "").strip().lower()
        if email and (not EMAIL_RE.match(email) or len(email) > 120):
            flash("That email address is not valid.")
            return render_settings(form=request.form)
        current_user.notify_email = email if email and email != current_user.email else None
        current_user.email_alerts = request.form.get("email_alerts") == "on"
        db.session.commit()
        if action == "test" or (current_user.wants_email and current_user.notify_email):
            if current_user.wants_email or action == "test":
                send_email(current_user.alert_address, "UniMate: email alerts test",
                           "Hello %s,\n\nThis address will get your UniMate alerts.\n" % current_user.name,
                           email_html("Email alerts are set", "Hello %s, this address will get your UniMate alerts." % current_user.name))
        if is_demo():
            flash("Saved. Demo mode: emails are printed in the terminal until Gmail is set in mail_config.py.")
        elif not current_user.wants_email:
            flash("Saved. Email alerts are OFF.")
        else:
            flash("Saved. Alerts will go to " + current_user.alert_address)
        return redirect(url_for("settings_page"))
    return render_settings()


@app.route("/settings/profile", methods=["POST"])
@login_required
def settings_profile():
    name = " ".join(request.form.get("name", "").split())
    if len(name) < 2 or len(name) > 80:
        flash("Please enter a name between 2 and 80 letters.")
    else:
        current_user.name = name
        db.session.commit()
        flash("Your name is now " + name + ".")
    return redirect(url_for("settings_page"))


def sniff_image(data):
    """Returns the image type from the first bytes, or None. SVG and other types are refused."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.route("/settings/avatar", methods=["POST"])
@login_required
def settings_avatar():
    if request.form.get("action") == "remove":
        Avatar.query.filter_by(user_id=current_user.id).delete()
        current_user.avatar_v = None
        db.session.commit()
        flash("Your profile picture was removed.")
        return redirect(url_for("settings_page"))
    photo = request.files.get("photo")
    data = photo.read(AVATAR_MAX_BYTES + 1) if photo else b""
    if not data:
        flash("Please choose a picture first.")
    elif len(data) > AVATAR_MAX_BYTES:
        flash("That picture is too big. Please choose one under 1.5 MB.")
    elif sniff_image(data) is None:
        flash("Please choose a PNG, JPG, GIF or WEBP picture.")
    else:
        row = db.session.get(Avatar, current_user.id) or Avatar(user_id=current_user.id)
        row.mime, row.data = sniff_image(data), data
        db.session.add(row)
        current_user.avatar_v = int(time.time())
        db.session.commit()
        flash("Your profile picture is saved.")
    return redirect(url_for("settings_page"))


@app.route("/avatar/<int:user_id>")
@login_required
def avatar(user_id):
    row = db.session.get(Avatar, user_id)
    if row is None:
        abort(404)
    response = make_response(row.data)
    response.headers["Content-Type"] = row.mime
    response.headers["Cache-Control"] = "private, max-age=86400"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@app.route("/settings/password", methods=["POST"])
@login_required
def settings_password():
    old = request.form.get("current", "")
    new = request.form.get("password", "")
    confirm = request.form.get("confirm", "")
    if not check_password_hash(current_user.password, old):
        flash("Your current password is not correct.")
    elif len(new) < 6:
        flash("Your new password must have at least 6 characters.")
    elif new != confirm:
        flash("The two new passwords are not the same.")
    elif new == old:
        flash("Please choose a password that is different from the old one.")
    else:
        current_user.password = generate_password_hash(new)
        db.session.commit()
        send_email(current_user.email, "UniMate: your password was changed",
                   "Hello %s,\n\nYour UniMate password was just changed. If this was not you, "
                   "contact your project team at once.\n" % current_user.name,
                   email_html("Password changed", "Hello %s, your UniMate password was just changed. "
                              "If this was not you, contact your project team at once." % current_user.name))
        flash("Your password was changed.")
    return redirect(url_for("settings_page"))


def current_pending_email():
    return PendingEmail.query.filter_by(user_id=current_user.id).first()


@app.route("/settings/email", methods=["POST"])
@login_required
def settings_email():
    new = request.form.get("email", "").strip().lower()
    problem = None
    if not check_password_hash(current_user.password, request.form.get("password", "")):
        problem = "Your password is not correct."
    elif not EMAIL_RE.match(new) or len(new) > 120:
        problem = "Please enter a valid email address."
    elif new == current_user.email:
        problem = "That is already your email."
    elif User.query.filter_by(email=new).first():
        problem = "That email is already used by another account."
    if problem:
        flash(problem)
        return redirect(url_for("settings_page"))
    pending = current_pending_email() or PendingEmail(user_id=current_user.id)
    pending.email = new
    code = save_new_code(pending)
    if not send_code_email(new, current_user.name, code, purpose="change your email"):
        flash("We could not send the email. Check the Gmail details in mail_config.py, then try again.")
        return redirect(url_for("settings_page"))
    remember_demo_code(code)
    flash("We sent a 6-digit code to " + new)
    return redirect(url_for("settings_email_verify"))


@app.route("/settings/email/verify", methods=["GET", "POST"])
@login_required
def settings_email_verify():
    pending = current_pending_email()
    if not pending:
        flash("Start by typing your new email.")
        return redirect(url_for("settings_page"))
    error = False
    if request.method == "POST":
        code = re.sub(r"\D", "", request.form.get("code", ""))
        now = datetime.now()
        if now > pending.expires:
            flash("This code has expired. Press 'Send a new code'.")
            error = True
        elif pending.attempts >= MAX_ATTEMPTS:
            flash("Too many wrong tries. Press 'Send a new code'.")
            error = True
        elif len(code) != 6:
            flash("Please type all 6 digits.")
            error = True
        elif not check_password_hash(pending.code_hash, code):
            pending.attempts += 1
            db.session.commit()
            left = MAX_ATTEMPTS - pending.attempts
            flash("That code is not correct. %d tries left." % left if left > 0
                  else "Too many wrong tries. Press 'Send a new code'.")
            error = True
        elif User.query.filter(User.email == pending.email, User.id != current_user.id).first():
            db.session.delete(pending)
            db.session.commit()
            flash("That email was taken by another account in the meantime.")
            return redirect(url_for("settings_page"))
        else:
            old = current_user.email
            current_user.email = pending.email
            db.session.delete(pending)
            db.session.commit()
            session.pop("demo_code", None)
            send_email(old, "UniMate: your email was changed",
                       "Hello %s,\n\nThe email of your UniMate account was changed to %s. "
                       "If this was not you, contact your project team at once.\n" % (current_user.name, current_user.email),
                       email_html("Email changed", "Hello %s, your UniMate email is now %s." % (current_user.name, current_user.email)))
            flash("Your email is now " + current_user.email)
            return redirect(url_for("settings_page"))
    now = datetime.now()
    wait = max(0, RESEND_SECONDS - int((now - pending.last_sent).total_seconds()))
    seconds_left = max(0, int((pending.expires - now).total_seconds()))
    return render_template("verify_email.html", pending=pending, wait=wait, seconds_left=seconds_left,
                           error=error, demo_code=session.get("demo_code"))


@app.route("/settings/email/resend", methods=["POST"])
@login_required
def settings_email_resend():
    pending = current_pending_email()
    if not pending:
        return redirect(url_for("settings_page"))
    elapsed = (datetime.now() - pending.last_sent).total_seconds()
    if elapsed < RESEND_SECONDS:
        flash("Please wait %d more seconds before asking for a new code." % int(RESEND_SECONDS - elapsed + 1))
        return redirect(url_for("settings_email_verify"))
    code = save_new_code(pending)
    if send_code_email(pending.email, current_user.name, code, purpose="change your email"):
        remember_demo_code(code)
        flash("A new code was sent to " + pending.email)
    else:
        flash("We could not send the email. Check the Gmail details in mail_config.py.")
    return redirect(url_for("settings_email_verify"))


@app.route("/settings/email/cancel", methods=["POST"])
@login_required
def settings_email_cancel():
    pending = current_pending_email()
    if pending:
        db.session.delete(pending)
        db.session.commit()
    session.pop("demo_code", None)
    return redirect(url_for("settings_page"))


# ---- delete account (30 days to change your mind)
def delete_user_data(user):
    """Removes a user and everything that belongs to them."""
    uid = user.id
    Message.query.filter(or_(Message.sender_id == uid, Message.recipient_id == uid)).delete(synchronize_session=False)
    for model in (Task, Event, Notification, PushSub, PendingEmail, Avatar):
        model.query.filter_by(user_id=uid).delete(synchronize_session=False)
    TeacherPost.query.filter_by(teacher_id=uid).delete(synchronize_session=False)
    User.query.filter_by(id=uid).delete(synchronize_session=False)
    db.session.commit()


def purge_expired_accounts():
    """Really deletes the accounts whose 30 days are over. Returns how many."""
    due = User.query.filter(User.delete_after.isnot(None), User.delete_after <= utcnow()).all()
    for user in due:
        delete_user_data(user)
    return len(due)


@app.route("/settings/delete", methods=["POST"])
@login_required
def settings_delete():
    """Deletes the account at once, with everything that belongs to it."""
    if not check_password_hash(current_user.password, request.form.get("password", "")):
        flash("Your password is not correct. Nothing was deleted.")
        return redirect(url_for("settings_page"))
    if request.form.get("sure") != "yes":
        flash("Please tick the box to confirm.")
        return redirect(url_for("settings_page"))
    user = current_user._get_current_object()
    send_email(user.email, "UniMate: your account was deleted",
               "Hello %s,\n\nYour UniMate account and all its data were deleted.\n" % user.name,
               email_html("Account deleted", "Hello %s, your UniMate account and all its data were deleted." % user.name))
    logout_user()
    delete_user_data(user)
    flash("Your account and all your data were deleted.")
    return redirect(url_for("login"))


@app.route("/settings/delete/cancel", methods=["POST"])
@login_required
def settings_delete_cancel():
    if current_user.delete_after:
        current_user.delete_after = None
        db.session.commit()
        flash("Good! Your account will stay. The deletion was cancelled.")
    return redirect(safe_next(url_for("settings_page")))


# ---------------------------------------------------------------- people and chat
def partner_or_404(user_id):
    if user_id == current_user.id:
        abort(404)
    other = db.session.get(User, user_id)
    if other is None:
        abort(404)
    return other


def message_json(m):
    return {"id": m.id, "mine": m.sender_id == current_user.id, "body": m.body,
            "ts": iso_utc(m.created), "delivered": m.delivered_at is not None}


def conversation_filter(other_id):
    me = current_user.id
    return or_(and_(Message.sender_id == me, Message.recipient_id == other_id),
               and_(Message.sender_id == other_id, Message.recipient_id == me))


def mark_incoming_read(other_id):
    now = utcnow()
    rows = Message.query.filter(Message.sender_id == other_id, Message.recipient_id == current_user.id,
                                Message.read_at.is_(None)).all()
    for m in rows:
        m.read_at = now
        if m.delivered_at is None:
            m.delivered_at = now
    if rows:
        db.session.commit()


@app.route("/people")
@login_required
def people():
    me = current_user.id
    users = User.query.filter(User.id != me).order_by(func.lower(User.name)).all()
    unread = dict(db.session.query(Message.sender_id, func.count(Message.id))
                  .filter(Message.recipient_id == me, Message.read_at.is_(None))
                  .group_by(Message.sender_id).all())
    last = {}
    recent = (Message.query.filter(or_(Message.sender_id == me, Message.recipient_id == me))
              .order_by(Message.id.desc()).limit(600).all())
    for m in recent:
        partner = m.recipient_id if m.sender_id == me else m.sender_id
        if partner not in last:
            last[partner] = m
    rows = [{"user": u, "unread": unread.get(u.id, 0), "last": last.get(u.id)} for u in users]
    rows.sort(key=lambda r: (-r["unread"], 0 if r["last"] else 1,
                             -(r["last"].id if r["last"] else 0),
                             0 if r["user"].is_online else 1, r["user"].name.lower()))
    return render_template("people.html", rows=rows, online_count=sum(1 for u in users if u.is_online))


@app.route("/api/people/status")
@login_required
def people_status():
    me = current_user.id
    unread = dict(db.session.query(Message.sender_id, func.count(Message.id))
                  .filter(Message.recipient_id == me, Message.read_at.is_(None))
                  .group_by(Message.sender_id).all())
    out = {}
    for u in User.query.filter(User.id != me).all():
        out[str(u.id)] = {"online": u.is_online, "unread": unread.get(u.id, 0)}
    return jsonify({"users": out})


@app.route("/chat/<int:user_id>")
@login_required
def chat(user_id):
    other = partner_or_404(user_id)
    mark_incoming_read(other.id)
    messages = (Message.query.filter(conversation_filter(other.id))
                .order_by(Message.id.desc()).limit(200).all())
    messages.reverse()
    return render_template("chat.html", peer=other, messages=messages,
                           last_id=messages[-1].id if messages else 0,
                           peer_seen=iso_utc(other.last_seen))


@app.route("/chat/<int:user_id>/send", methods=["POST"])
@login_required
def chat_send(user_id):
    other = partner_or_404(user_id)
    wants_json = request.headers.get("X-Requested-With") == "fetch"
    body = request.form.get("body", "").replace("\r\n", "\n").strip()
    problem = None
    if not body:
        problem = "Type a message first."
    elif len(body) > MAX_MESSAGE_CHARS:
        problem = "That message is too long (the limit is %d letters)." % MAX_MESSAGE_CHARS
    elif Message.query.filter(Message.sender_id == current_user.id,
                              Message.created > utcnow() - timedelta(seconds=60)).count() >= MAX_MESSAGES_PER_MINUTE:
        problem = "You are sending too fast. Please wait a moment."
    if problem:
        if wants_json:
            return jsonify({"error": problem}), 400
        flash(problem)
        return redirect(url_for("chat", user_id=other.id))
    now = utcnow()
    m = Message(sender_id=current_user.id, recipient_id=other.id, body=body, created=now,
                delivered_at=now if other.is_online else None)
    db.session.add(m)
    db.session.commit()
    if wants_json:
        return jsonify({"message": message_json(m)})
    return redirect(url_for("chat", user_id=other.id))


@app.route("/api/chat/<int:user_id>/poll")
@login_required
def chat_poll(user_id):
    other = partner_or_404(user_id)
    after = request.args.get("after", 0, type=int)
    single = []
    for part in request.args.get("single", "").split(",")[:60]:
        if part.strip().isdigit():
            single.append(int(part))
    new = (Message.query.filter(conversation_filter(other.id), Message.id > after)
           .order_by(Message.id).limit(100).all())
    delivered = []
    if single:
        delivered = [r[0] for r in db.session.query(Message.id).filter(
            Message.id.in_(single), Message.sender_id == current_user.id, Message.recipient_id == other.id,
            Message.delivered_at.isnot(None)).all()]
    mark_incoming_read(other.id)
    return jsonify({"messages": [message_json(m) for m in new], "delivered": delivered,
                    "online": other.is_online, "last_seen": iso_utc(other.last_seen)})


# ---------------------------------------------------------------- notifications
@app.route("/notifications")
@student_required
def notifications():
    notes = (Notification.query.filter_by(user_id=current_user.id)
             .order_by(Notification.created.desc(), Notification.id.desc()).all())
    unread = [n for n in notes if not n.is_read]
    for n in notes:
        n.was_new = not n.is_read
    for n in unread:
        n.is_read = True
    if unread:
        db.session.commit()
    return render_template("notifications.html", notes=notes)


@app.route("/notification/<int:note_id>")
@student_required
def notification_detail(note_id):
    n = owned_or_404(Notification, note_id)
    was_new = not n.is_read
    if was_new:
        n.is_read = True
        db.session.commit()
    ref = None
    if n.ref_kind == "task":
        ref = db.session.get(Task, n.ref_id)
    elif n.ref_kind == "event":
        ref = db.session.get(Event, n.ref_id)
    if ref is not None and ref.user_id != current_user.id:
        ref = None
    return render_template("notification_detail.html", n=n, ref=ref, was_new=was_new)


@app.route("/notifications/clear", methods=["POST"])
@student_required
def clear_notifications():
    Notification.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()
    flash("All notifications cleared.")
    return redirect(url_for("notifications"))


@app.route("/api/pulse")
@login_required
def pulse():
    """The page asks this every 30 seconds, so new updates and messages show up live."""
    me = current_user.id
    latest = (Notification.query.filter_by(user_id=me).order_by(Notification.id.desc()).first()
              if current_user.role != "teacher" else None)
    last_msg = Message.query.filter_by(recipient_id=me).order_by(Message.id.desc()).first()
    sender = db.session.get(User, last_msg.sender_id) if last_msg else None
    return jsonify({
        "unread": (Notification.query.filter_by(user_id=me, is_read=False).count()
                   if current_user.role != "teacher" else 0),
        "latest": latest.id if latest else 0,
        "message": latest.message if latest else "",
        "chat_unread": Message.query.filter_by(recipient_id=me, read_at=None).count(),
        "chat_latest": last_msg.id if last_msg else 0,
        "chat_from_id": sender.id if sender else 0,
        "chat_from": sender.name if sender else "",
        "chat_text": last_msg.body[:80] if last_msg else "",
    })


# ---------------------------------------------------------------- subjects
@app.route("/subjects")
@student_required
def subjects():
    return render_template("subjects.html", subjects=subject_summaries())


@app.route("/subject")
@student_required
def subject_detail():
    name = request.args.get("name", "").strip()
    if not name:
        return redirect(url_for("subjects"))
    tasks = [t for t in user_tasks() if t.subject == name]
    events_ = [e for e in user_events() if e.subject == name]
    notes = (Notification.query.filter_by(user_id=current_user.id, subject=name)
             .order_by(Notification.created.desc()).limit(8).all())
    if not (tasks or events_ or notes):
        abort(404)
    buckets = group_tasks(tasks)
    sections = [{"group": g, "tasks": buckets[g["key"]]} for g in GROUPS if buckets[g["key"]]]
    summary = next((s for s in subject_summaries() if s["name"] == name),
                   {"name": name, "pending": 0, "done": 0, "events": len(events_), "percent": 0, "next_due": None})
    return render_template("subject_detail.html", name=name, s=summary, sections=sections,
                           events=events_, notes=notes, task_count=len(tasks))


# ---------------------------------------------------------------- teacher panel
@app.route("/teacher")
@teacher_required
def teacher_panel():
    posts = (TeacherPost.query.filter_by(teacher_id=current_user.id)
             .order_by(TeacherPost.created.desc()).limit(20).all())
    return render_template("teacher.html", posts=posts,
                           student_count=User.query.filter_by(role="student").count(),
                           post_count=TeacherPost.query.filter_by(teacher_id=current_user.id).count(), form={})


@app.route("/teacher/post", methods=["POST"])
@teacher_required
def teacher_post():
    kind = request.form.get("kind", "")
    title = request.form.get("title", "").strip()[:150]
    subject = request.form.get("subject", "").strip()[:80]
    when = parse_date(request.form.get("when", "").strip())
    problem = None
    if kind not in KINDS or KINDS[kind].get("hidden"):
        problem = "Please choose what you are posting."
    elif not title or not subject:
        problem = "Please write a title and a subject."
    elif request.form.get("when", "").strip() and when is None:
        problem = "That date is not valid."
    elif KINDS[kind]["needs_date"] and when is None:
        problem = "Please choose a date for this post."
    if problem:
        flash(problem)
        return render_template(
            "teacher.html", posts=TeacherPost.query.filter_by(teacher_id=current_user.id).order_by(TeacherPost.created.desc()).limit(20).all(),
            student_count=User.query.filter_by(role="student").count(),
            post_count=TeacherPost.query.filter_by(teacher_id=current_user.id).count(), form=request.form)

    students = User.query.filter_by(role="student").all()
    if not students:
        flash("No students have registered yet, so nobody received this post.")
    for s in students:
        add_update(s, kind, title, subject, when, by=current_user.name, commit=False)
    db.session.add(TeacherPost(teacher_id=current_user.id, kind=kind, title=title, subject=subject,
                               due_on=when, sent_to=len(students)))
    db.session.commit()
    flash("Posted to %d student%s. Their dashboards, emails and phones are updated." % (len(students), "" if len(students) == 1 else "s"))
    return redirect(url_for("teacher_panel"))


# ---------------------------------------------------------------- deadline reminders
def run_reminders():
    """Reminds students about tasks due today or tomorrow. Returns how many were sent."""
    sent = 0
    with app.app_context():
        purge_expired_accounts()
        today = date.today()
        tasks = Task.query.filter(Task.done == False, Task.due_date >= today,  # noqa: E712
                                  Task.due_date <= today + timedelta(days=1)).all()
        for t in tasks:
            if t.reminded_on == today:
                continue
            user = db.session.get(User, t.user_id)
            if user is None:
                continue
            t.reminded_on = today
            message = "Reminder: \"%s\" (%s) is %s." % (t.title, t.subject, "due today" if t.days_left == 0 else "due tomorrow")
            db.session.add(Notification(message=message, kind="reminder", subject=t.subject,
                                        ref_kind="task", ref_id=t.id, user_id=user.id))
            db.session.commit()
            rows = [("Task", t.title), ("Subject", t.subject), ("Due date", t.due_date.strftime("%d %b %Y")),
                    ("Days left", t.days_text)]
            send_alert(user, "UniMate reminder: " + t.title,
                       "Hello %s,\n\n%s\n\n%s\n" % (user.name, message, "\n".join("%s: %s" % r for r in rows)),
                       email_html("Deadline reminder", message, rows))
            notify_phone(user.id, "UniMate reminder", message, "/task/%d" % t.id)
            sent += 1
    return sent


def start_reminder_thread(every_seconds=600):
    def loop():
        time.sleep(20)
        while True:
            try:
                run_reminders()
            except Exception as error:
                print("Reminder error:", error)
            time.sleep(every_seconds)

    threading.Thread(target=loop, daemon=True).start()


if os.environ.get("UNIMATE_BACKGROUND") == "1":
    start_reminder_thread()


# ---------------------------------------------------------------- phone app (PWA) and push
@app.route("/manifest.json")
def manifest():
    data = {
        "name": "UniMate",
        "short_name": "UniMate",
        "description": "Your assignments, exams and LMS news in one place.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#5b4bff",
        "theme_color": "#5b4bff",
        "icons": [
            {"src": "/static/img/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/img/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/img/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    response = make_response(jsonify(data))
    response.headers["Content-Type"] = "application/manifest+json"
    return response


@app.route("/sw.js")
def service_worker():
    response = send_from_directory(os.path.join(BASE_DIR, "static"), "sw.js", mimetype="application/javascript")
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/offline")
def offline():
    return render_template("offline.html")


@app.route("/push/key")
def push_key():
    if not push.is_available():
        return jsonify({"available": False, "key": ""})
    return jsonify({"available": True, "key": push.public_key()})


@app.route("/push/subscribe", methods=["POST"])
@login_required
def push_subscribe():
    data = request.get_json(silent=True) or {}
    keys = data.get("keys") or {}
    endpoint, p256dh, auth = data.get("endpoint"), keys.get("p256dh"), keys.get("auth")
    if not (endpoint and p256dh and auth):
        return jsonify({"ok": False, "error": "bad subscription"}), 400
    sub = PushSub.query.filter_by(endpoint=endpoint).first()
    if sub:
        sub.p256dh, sub.auth, sub.user_id = p256dh, auth, current_user.id
    else:
        db.session.add(PushSub(endpoint=endpoint, p256dh=p256dh, auth=auth, user_id=current_user.id))
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/push/unsubscribe", methods=["POST"])
@login_required
def push_unsubscribe():
    data = request.get_json(silent=True) or {}
    PushSub.query.filter_by(endpoint=data.get("endpoint", ""), user_id=current_user.id).delete()
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/push/test", methods=["POST"])
@login_required
def push_test():
    if PushSub.query.filter_by(user_id=current_user.id).count() == 0:
        flash("Phone alerts are not turned on yet. Press 'Turn on phone alerts' first.")
    else:
        notify_phone(current_user.id, "UniMate test", "This is a test alert. It works!", "/")
        flash("Test alert sent. Look at your phone or computer notifications.")
    return redirect(safe_next(url_for("home")))


# ---------------------------------------------------------------- demo data
@app.route("/sample", methods=["POST"])
@student_required
def sample_data():
    """Adds demo tasks, events and notifications so every page has something to show."""
    uid = current_user.id
    if Task.query.filter_by(user_id=uid, source="demo").first():
        flash("Demo data is already loaded.")
        return redirect(safe_next(url_for("dashboard")))
    today = date.today()
    tasks = {}
    for title, subject, days, notes, done in [
        ("Chemistry lab report", "Chemistry", -2, "Print it and give it to the lab assistant.", False),
        ("Physics assignment 3", "Physics", 1, "Chapter 4, problems 1 to 10.", False),
        ("Math problem set 5", "Math", 3, "Show every step of the working.", False),
        ("CORE-111 mini project report", "CORE-111", 6, "Add the new member and the final features.", False),
        ("Earth Science field notes", "Earth Science", 20, "Notes from the river trip.", False),
        ("English essay draft", "English", -5, "Already sent to the teacher.", True),
    ]:
        t = Task(title=title, subject=subject, due_date=today + timedelta(days=days), notes=notes,
                 done=done, source="demo", user_id=uid)
        db.session.add(t)
        tasks[title] = t
    events_ = {}
    for title, kind, subject, days in [
        ("Physics quiz 1", "quiz", "Physics", -3),
        ("Physics quiz 2", "quiz", "Physics", 3),
        ("Guest lecture: AI in Nepal", "seminar", "CORE-111", 5),
        ("Midterm exam", "midterm", "Math", 12),
        ("Final exam", "final", "Earth Science", 45),
    ]:
        e = Event(title=title, kind=kind, subject=subject, event_date=today + timedelta(days=days), user_id=uid)
        db.session.add(e)
        events_[title] = e
    db.session.flush()
    for message, kind, subject, ref_kind, ref in [
        ("New assignment in Physics: Physics assignment 3. Due tomorrow.", "assignment", "Physics", "task", tasks["Physics assignment 3"]),
        ("New lecture / slides in CORE-111: Week 5 slides uploaded.", "lecture", "CORE-111", None, None),
        ("New result / grade in Chemistry: Test 1 has been graded.", "result", "Chemistry", None, None),
        ("Midterm exam in Math: Midterm exam is coming.", "midterm", "Math", "event", events_["Midterm exam"]),
    ]:
        db.session.add(Notification(message=message, kind=kind, subject=subject, ref_kind=ref_kind,
                                    ref_id=ref.id if ref else None, user_id=uid))
    db.session.commit()
    flash("Demo data loaded. Look around every page!")
    return redirect(safe_next(url_for("dashboard")))


def lan_addresses():
    """The addresses of this computer on the Wi-Fi, for example 192.168.1.5."""
    found = set()
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        found.add(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in found if not ip.startswith("127.") and not ip.startswith("169.254."))


def run_shared(port):
    """Class mode: other devices on the same Wi-Fi can open the site. Debug is OFF."""
    start_reminder_thread()
    addresses = lan_addresses()
    print("\n" + "=" * 60)
    print(" UniMate is running for the class.")
    print(" Tell classmates to open one of these in their browser:\n")
    for ip in addresses or ["(no Wi-Fi address found - are you connected?)"]:
        print("     http://%s:%d" % (ip, port))
    print("\n Everyone must be on the same Wi-Fi. Keep this window open.")
    print(" To stop: press Ctrl+C.")
    print("=" * 60 + "\n")
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "reminders":
        # For a scheduled task on a host:  python app.py reminders
        print("Reminders sent:", run_reminders())
    elif len(sys.argv) > 1 and sys.argv[1] == "share":
        # For the class on the same Wi-Fi:  python app.py share
        run_shared(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 5000)
    else:
        if os.environ.get("WERKZEUG_RUN_MAIN") == "true":  # the real server process, not the reloader parent
            start_reminder_thread()
        app.run(debug=True)
