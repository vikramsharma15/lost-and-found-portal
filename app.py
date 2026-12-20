"""
Campus Lost & Found Management Portal
Flask + Flask-SQLAlchemy (SQLite) + Jinja2 + Bootstrap 5

Run:  python app.py        ->  http://127.0.0.1:5000
"""
import os
import secrets
import uuid
from datetime import datetime
from functools import wraps

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
# On Render set DATA_DIR to the persistent disk mount (e.g. /var/data).
# Locally it is unset, so the app keeps using ./instance and ./static/uploads.
DATA_DIR = os.environ.get("DATA_DIR")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads") if DATA_DIR else os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}

CATEGORIES = ["Electronics", "ID Cards", "Books", "Accessories",
              "Wallets & Keys", "Bags", "Clothing", "Stationery", "Other"]
LOCATIONS = ["Library", "Lecture Hall", "Computer Lab", "Canteen", "Hostel",
             "Sports Ground", "Parking Area", "Admin Block", "Corridor / Staircase", "Other"]
STATUSES = ["Lost", "Found", "Claim Pending", "Returned"]

app = Flask(__name__)
app.config.update(
    SQLALCHEMY_DATABASE_URI=("sqlite:///" + os.path.join(DATA_DIR, "lostfound.db")
                             if DATA_DIR else "sqlite:///lostfound.db"),   # default: ./instance/
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,                 # 5 MB upload limit
)
os.makedirs(app.instance_path, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)
if DATA_DIR:
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_secret_key():
    """Use SECRET_KEY env var, else generate one once and keep it in instance/."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(app.instance_path, "secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app.secret_key = _load_secret_key()
db = SQLAlchemy(app)


def now():
    return datetime.now().replace(microsecond=0)


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    student_id = db.Column(db.String(30))
    course = db.Column(db.String(60))
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    is_active_user = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=now)

    items = db.relationship("Item", backref="reporter", lazy=True)
    claims = db.relationship("Claim", backref="claimant", lazy=True)


class Item(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(10), nullable=False)            # Lost / Found
    category = db.Column(db.String(40), nullable=False)
    location = db.Column(db.String(60), nullable=False)
    description = db.Column(db.Text, nullable=False)
    event_date = db.Column(db.Date)                            # date lost / found
    photo = db.Column(db.String(200))
    status = db.Column(db.String(20), nullable=False)          # Lost/Found/Claim Pending/Returned
    reporter_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=now)

    claims = db.relationship("Claim", backref="item", lazy=True,
                             cascade="all, delete-orphan")

    @property
    def pending_claims(self):
        return [c for c in self.claims if c.status == "Pending"]


class Claim(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("item.id"), nullable=False)
    claimant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    note = db.Column(db.Text, nullable=False)                  # verification details
    status = db.Column(db.String(10), default="Pending", nullable=False)
    created_at = db.Column(db.DateTime, default=now)
    decided_at = db.Column(db.DateTime)


class Notification(db.Model):
    """One row per recipient, so every user has their own read/unread state."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    item_id = db.Column(db.Integer)                            # optional link to an item
    kind = db.Column(db.String(20), default="info")            # lost/found/claim/returned/info
    message = db.Column(db.String(300), nullable=False)
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=now, index=True)


# --------------------------------------------------------------------------
# Notification helpers
# --------------------------------------------------------------------------
def notify(user_ids, message, kind="info", item_id=None):
    """Create one notification for each user id."""
    rows = [Notification(user_id=uid, message=message[:300], kind=kind, item_id=item_id)
            for uid in set(user_ids)]
    db.session.add_all(rows)


def notify_everyone(message, kind="info", item_id=None, exclude=()):
    """Broadcast to every active user on the app (except `exclude`)."""
    ids = [u.id for u in User.query.filter_by(is_active_user=True).all()
           if u.id not in exclude]
    notify(ids, message, kind, item_id)


def admin_ids():
    return [u.id for u in User.query.filter_by(is_admin=True, is_active_user=True).all()]


# --------------------------------------------------------------------------
# Auth helpers, CSRF, template context
# --------------------------------------------------------------------------
def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    user = db.session.get(User, uid)
    if user is None or not user.is_active_user:
        session.clear()
        return None
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not current_user():
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        user = current_user()
        if not user:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        if not user.is_admin:
            abort(403)
        return view(*a, **kw)
    return wrapped


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("_csrf")
        if not token or token != request.form.get("_csrf"):
            abort(400, "Invalid or missing CSRF token. Please go back and retry.")


@app.context_processor
def inject_globals():
    user = current_user()
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    unread = 0
    if user:
        unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
    return dict(me=user, csrf_token=session["_csrf"], unread_count=unread,
                now_date=datetime.now().date().isoformat(),
                CATEGORIES=CATEGORIES, LOCATIONS=LOCATIONS, STATUSES=STATUSES)


@app.template_filter("ago")
def ago(dt):
    if not dt:
        return ""
    s = int((now() - dt).total_seconds())
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} hr ago"
    if s < 86400 * 7:
        return f"{s // 86400} d ago"
    return dt.strftime("%d %b %Y")


@app.template_filter("dt")
def fmt_dt(dt):
    return dt.strftime("%d %b %Y, %I:%M %p") if dt else ""


@app.template_filter("d")
def fmt_d(d):
    return d.strftime("%d %b %Y") if d else ""


# --------------------------------------------------------------------------
# File helpers
# --------------------------------------------------------------------------
def save_photo(file_storage):
    """Validate + save an uploaded image. Returns filename or None."""
    if not file_storage or not file_storage.filename:
        return None
    name = secure_filename(file_storage.filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        raise ValueError("Photo must be a PNG, JPG, GIF or WEBP image.")
    filename = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(os.path.join(UPLOAD_DIR, filename))
    return filename


def remove_photo(filename):
    if filename:
        try:
            os.remove(os.path.join(UPLOAD_DIR, filename))
        except OSError:
            pass


def delete_item(item):
    remove_photo(item.photo)
    Notification.query.filter_by(item_id=item.id).update({"item_id": None})
    db.session.delete(item)


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


# --------------------------------------------------------------------------
# Public pages + auth
# --------------------------------------------------------------------------
@app.route("/")
def index():
    q = request.args.get("q", "").strip()
    kind = request.args.get("kind", "")
    category = request.args.get("category", "")
    location = request.args.get("location", "")
    status = request.args.get("status", "")
    page = request.args.get("page", 1, type=int)

    query = Item.query
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Item.title.ilike(like), Item.description.ilike(like)))
    if kind in ("Lost", "Found"):
        query = query.filter_by(kind=kind)
    if category in CATEGORIES:
        query = query.filter_by(category=category)
    if location in LOCATIONS:
        query = query.filter_by(location=location)
    if status in STATUSES:
        query = query.filter_by(status=status)

    pagination = query.order_by(Item.created_at.desc(), Item.id.desc()).paginate(
        page=page, per_page=9, error_out=False)

    stats = dict(
        lost=Item.query.filter_by(status="Lost").count(),
        found=Item.query.filter_by(status="Found").count(),
        pending=Item.query.filter_by(status="Claim Pending").count(),
        returned=Item.query.filter_by(status="Returned").count(),
    )
    filters = dict(q=q, kind=kind, category=category, location=location, status=status)
    return render_template("index.html", pagination=pagination, stats=stats, filters=filters)


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        student_id = request.form.get("student_id", "").strip()
        course = request.form.get("course", "").strip()
        pw = request.form.get("password", "")
        pw2 = request.form.get("confirm", "")
        errors = []
        if len(name) < 2:
            errors.append("Please enter your full name.")
        if "@" not in email or "." not in email.split("@")[-1]:
            errors.append("Please enter a valid email address.")
        if not student_id:
            errors.append("Roll / student ID is required.")
        if len(pw) < 6:
            errors.append("Password must be at least 6 characters.")
        if pw != pw2:
            errors.append("Passwords do not match.")
        if not errors and User.query.filter_by(email=email).first():
            errors.append("An account with this email already exists.")
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", form=request.form)
        user = User(name=name, email=email, student_id=student_id, course=course,
                    password_hash=generate_password_hash(pw))
        db.session.add(user)
        db.session.commit()
        session.clear()
        session["uid"] = user.id
        flash(f"Welcome, {user.name}! Your account is ready.", "success")
        return redirect(url_for("index"))
    return render_template("register.html", form={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, pw):
            if not user.is_active_user:
                flash("This account has been disabled. Contact the administrator.", "danger")
                return render_template("login.html")
            session.clear()
            session["uid"] = user.id
            flash(f"Welcome back, {user.name}.", "success")
            nxt = request.args.get("next", "")
            if nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("admin_dashboard" if user.is_admin else "index"))
        flash("Incorrect email or password.", "danger")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------
# Items
# --------------------------------------------------------------------------
@app.route("/report/<kind>", methods=["GET", "POST"])
@login_required
def report(kind):
    if kind not in ("lost", "found"):
        abort(404)
    kind_label = kind.capitalize()
    if request.method == "POST":
        f = request.form
        title = f.get("title", "").strip()
        category = f.get("category", "")
        location = f.get("location", "")
        description = f.get("description", "").strip()
        date_str = f.get("event_date", "")
        errors = []
        if len(title) < 3:
            errors.append("Item name must be at least 3 characters.")
        if category not in CATEGORIES:
            errors.append("Please choose a category.")
        if location not in LOCATIONS:
            errors.append("Please choose a campus location.")
        if len(description) < 10:
            errors.append("Please describe the item in at least 10 characters.")
        event_date = None
        if date_str:
            try:
                event_date = datetime.strptime(date_str, "%Y-%m-%d").date()
                if event_date > datetime.now().date():
                    errors.append("Date cannot be in the future.")
            except ValueError:
                errors.append("Invalid date.")
        photo = None
        if not errors:
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as e:
                errors.append(str(e))
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("report.html", kind=kind, kind_label=kind_label, form=f)

        user = current_user()
        item = Item(title=title, kind=kind_label, category=category, location=location,
                    description=description, event_date=event_date, photo=photo,
                    status=kind_label, reporter_id=user.id)
        db.session.add(item)
        db.session.flush()                      # get item.id for the notifications
        verb = "lost" if kind == "lost" else "found"
        notify_everyone(
            f"{kind_label} item: \"{title}\" ({category}) was {verb} near {location}.",
            kind=kind, item_id=item.id, exclude={user.id})
        db.session.commit()
        flash(f"Your {kind} report was posted and everyone on campus has been notified.", "success")
        return redirect(url_for("item_detail", item_id=item.id))
    return render_template("report.html", kind=kind, kind_label=kind_label, form={})


@app.route("/item/<int:item_id>")
def item_detail(item_id):
    item = db.get_or_404(Item, item_id)
    user = current_user()
    my_claim = None
    if user:
        my_claim = Claim.query.filter_by(item_id=item.id, claimant_id=user.id)\
            .order_by(Claim.id.desc()).first()
    can_manage = bool(user and (user.is_admin or user.id == item.reporter_id))
    claims = sorted(item.claims, key=lambda c: c.created_at, reverse=True) if can_manage else []
    return render_template("item.html", item=item, my_claim=my_claim,
                           can_manage=can_manage, claims=claims)


@app.route("/item/<int:item_id>/claim", methods=["POST"])
@login_required
def claim_item(item_id):
    item = db.get_or_404(Item, item_id)
    user = current_user()
    note = request.form.get("note", "").strip()
    if item.kind != "Found":
        flash("Only found items can be claimed.", "warning")
    elif item.status == "Returned":
        flash("This item has already been returned to its owner.", "warning")
    elif item.reporter_id == user.id:
        flash("You cannot claim an item you reported yourself.", "warning")
    elif Claim.query.filter_by(item_id=item.id, claimant_id=user.id, status="Pending").first():
        flash("You already have a pending claim on this item.", "info")
    elif len(note) < 15:
        flash("Please give more identifying details (at least 15 characters) "
              "such as serial number, wallpaper, or contents.", "danger")
    else:
        db.session.add(Claim(item_id=item.id, claimant_id=user.id, note=note))
        item.status = "Claim Pending"
        notify((set(admin_ids()) | {item.reporter_id}) - {user.id},
               f"{user.name} submitted an ownership claim for \"{item.title}\".",
               kind="claim", item_id=item.id)
        db.session.commit()
        flash("Claim submitted. The administrator will verify your details.", "success")
    return redirect(url_for("item_detail", item_id=item.id))


@app.route("/item/<int:item_id>/recovered", methods=["POST"])
@login_required
def mark_recovered(item_id):
    """Reporter of a LOST item says they got it back (or admin closes it)."""
    item = db.get_or_404(Item, item_id)
    user = current_user()
    if not (user.is_admin or user.id == item.reporter_id) or item.kind != "Lost":
        abort(403)
    item.status = "Returned"
    notify_everyone(f"Good news: lost item \"{item.title}\" has been recovered.",
                    kind="returned", item_id=item.id)
    db.session.commit()
    flash("Marked as recovered. Glad you got it back!", "success")
    return redirect(url_for("item_detail", item_id=item.id))


@app.route("/item/<int:item_id>/delete", methods=["POST"])
@login_required
def delete_item_route(item_id):
    item = db.get_or_404(Item, item_id)
    user = current_user()
    if not (user.is_admin or user.id == item.reporter_id):
        abort(403)
    if user.is_admin and user.id != item.reporter_id:
        notify([item.reporter_id],
               f"Your post \"{item.title}\" was removed by the administrator.", kind="info")
    delete_item(item)
    db.session.commit()
    flash("Post deleted.", "info")
    return redirect(url_for("admin_dashboard" if user.is_admin else "my_activity"))


@app.route("/my")
@login_required
def my_activity():
    user = current_user()
    items = Item.query.filter_by(reporter_id=user.id).order_by(Item.created_at.desc()).all()
    claims = Claim.query.filter_by(claimant_id=user.id).order_by(Claim.created_at.desc()).all()
    return render_template("my.html", items=items, claims=claims)


# --------------------------------------------------------------------------
# Notifications
# --------------------------------------------------------------------------
@app.route("/notifications")
@login_required
def notifications():
    user = current_user()
    page = request.args.get("page", 1, type=int)
    pagination = Notification.query.filter_by(user_id=user.id)\
        .order_by(Notification.created_at.desc(), Notification.id.desc())\
        .paginate(page=page, per_page=20, error_out=False)
    return render_template("notifications.html", pagination=pagination)


@app.route("/notifications/poll")
def notifications_poll():
    """Tiny JSON endpoint the navbar bell polls every few seconds."""
    user = current_user()
    if not user:
        return jsonify(unread=0, latest=[])
    after = request.args.get("after", 0, type=int)
    q = Notification.query.filter_by(user_id=user.id, is_read=False)
    unread = q.count()
    fresh = q.filter(Notification.id > after).order_by(Notification.id.asc()).limit(5).all()
    last_id = db.session.query(db.func.max(Notification.id))\
        .filter(Notification.user_id == user.id).scalar() or 0
    return jsonify(
        unread=unread, last_id=last_id,
        latest=[dict(id=n.id, kind=n.kind, message=n.message,
                     url=url_for("open_notification", nid=n.id)) for n in fresh])


@app.route("/notifications/<int:nid>/open")
@login_required
def open_notification(nid):
    n = db.get_or_404(Notification, nid)
    if n.user_id != current_user().id:
        abort(403)
    n.is_read = True
    db.session.commit()
    if n.item_id and db.session.get(Item, n.item_id):
        return redirect(url_for("item_detail", item_id=n.item_id))
    return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all_notifications():
    Notification.query.filter_by(user_id=current_user().id, is_read=False)\
        .update({"is_read": True})
    db.session.commit()
    return redirect(request.referrer or url_for("notifications"))


# --------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin_dashboard():
    pending = Claim.query.filter_by(status="Pending").order_by(Claim.created_at).all()
    decided = Claim.query.filter(Claim.status != "Pending")\
        .order_by(Claim.decided_at.desc()).limit(15).all()
    items = Item.query.order_by(Item.created_at.desc()).all()
    users = User.query.order_by(User.created_at.desc()).all()
    counts = dict(users=len(users), items=len(items), pending=len(pending),
                  returned=sum(1 for i in items if i.status == "Returned"))
    return render_template("admin.html", pending=pending, decided=decided,
                           items=items, users=users, counts=counts)


@app.route("/admin/claim/<int:claim_id>/<action>", methods=["POST"])
@admin_required
def decide_claim(claim_id, action):
    claim = db.get_or_404(Claim, claim_id)
    if action not in ("approve", "reject") or claim.status != "Pending":
        abort(400)
    item = claim.item
    claim.decided_at = now()
    if action == "approve":
        claim.status = "Approved"
        item.status = "Returned"
        for other in item.pending_claims:
            if other.id != claim.id:
                other.status = "Rejected"
                other.decided_at = now()
                notify([other.claimant_id],
                       f"Your claim for \"{item.title}\" was not approved - "
                       "another claim was verified first.", "claim", item.id)
        notify([claim.claimant_id],
               f"Your claim for \"{item.title}\" was approved. Please collect it "
               "from the security desk with your college ID.", "returned", item.id)
        notify_everyone(f"Found item \"{item.title}\" has been returned to its owner.",
                        kind="returned", item_id=item.id,
                        exclude={claim.claimant_id})
        flash("Claim approved and item marked as Returned.", "success")
    else:
        claim.status = "Rejected"
        if not [c for c in item.pending_claims if c.id != claim.id]:
            item.status = "Found"
        notify([claim.claimant_id],
               f"Your claim for \"{item.title}\" was rejected. Details did not match.",
               "claim", item.id)
        flash("Claim rejected.", "info")
    db.session.commit()
    return redirect(url_for("admin_dashboard") + "#claims")


@app.route("/admin/user/<int:uid>/toggle", methods=["POST"])
@admin_required
def toggle_user(uid):
    user = db.get_or_404(User, uid)
    if user.id == current_user().id:
        flash("You cannot disable your own account.", "warning")
    else:
        user.is_active_user = not user.is_active_user
        db.session.commit()
        flash(f"{user.name} is now {'active' if user.is_active_user else 'disabled'}.", "info")
    return redirect(url_for("admin_dashboard") + "#users")


@app.route("/admin/user/<int:uid>/delete", methods=["POST"])
@admin_required
def delete_user(uid):
    user = db.get_or_404(User, uid)
    if user.id == current_user().id:
        flash("You cannot delete your own account.", "warning")
        return redirect(url_for("admin_dashboard") + "#users")
    # remove everything the user owns
    for item in Item.query.filter_by(reporter_id=user.id).all():
        delete_item(item)
    Claim.query.filter_by(claimant_id=user.id).delete()
    Notification.query.filter_by(user_id=user.id).delete()
    db.session.delete(user)
    db.session.commit()
    flash("User and their posts were deleted.", "info")
    return redirect(url_for("admin_dashboard") + "#users")


@app.route("/admin/broadcast", methods=["POST"])
@admin_required
def broadcast():
    msg = request.form.get("message", "").strip()
    if len(msg) < 5:
        flash("Announcement is too short.", "danger")
    else:
        notify_everyone(f"Announcement: {msg}", kind="info", exclude={current_user().id})
        db.session.commit()
        flash("Announcement sent to all users.", "success")
    return redirect(url_for("admin_dashboard") + "#broadcast")


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(400)
@app.errorhandler(413)
def error_page(e):
    code = getattr(e, "code", 500)
    msgs = {400: "Bad request", 403: "You do not have access to this page",
            404: "Page not found", 413: "That file is too large (max 5 MB)"}
    return render_template("error.html", code=code,
                           message=msgs.get(code, "Something went wrong"),
                           detail=getattr(e, "description", "")), code


# --------------------------------------------------------------------------
# Setup + demo data
# --------------------------------------------------------------------------
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@campus.edu")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def init_db():
    db.create_all()
    if not User.query.filter_by(is_admin=True).first():
        db.session.add(User(name="Campus Admin", email=ADMIN_EMAIL, student_id="ADMIN",
                            course="Administration", is_admin=True,
                            password_hash=generate_password_hash(ADMIN_PASSWORD)))
        db.session.commit()
        print(f"[setup] Admin created -> {ADMIN_EMAIL} / {ADMIN_PASSWORD}  (change this!)")


def seed_demo_data():
    init_db()
    people = [("Aarav Sharma", "aarav@campus.edu", "MCA101", "MCA"),
              ("Diya Patel", "diya@campus.edu", "MCA102", "MCA"),
              ("Rohan Mehta", "rohan@campus.edu", "BCA215", "BCA")]
    users = []
    for n, e, s, c in people:
        u = User.query.filter_by(email=e).first()
        if not u:
            u = User(name=n, email=e, student_id=s, course=c,
                     password_hash=generate_password_hash("student123"))
            db.session.add(u)
        users.append(u)
    db.session.commit()
    samples = [
        ("Black leather wallet", "Lost", "Wallets & Keys", "Canteen", users[0],
         "Black bi-fold wallet with a college ID and two bank cards inside."),
        ("Casio FX-991EX calculator", "Found", "Electronics", "Library", users[1],
         "Found on a reading table on the second floor. Has a sticker on the back."),
        ("Blue water bottle", "Found", "Accessories", "Sports Ground", users[2],
         "Steel bottle, dented near the base, left beside the volleyball court."),
        ("Data Structures lab record", "Lost", "Books", "Computer Lab", users[1],
         "Green-cover record with my name on the first page, left near system 14."),
    ]
    for title, kind, cat, loc, owner, desc in samples:
        if not Item.query.filter_by(title=title).first():
            db.session.add(Item(title=title, kind=kind, category=cat, location=loc,
                                description=desc, status=kind, reporter_id=owner.id,
                                event_date=datetime.now().date()))
    db.session.commit()
    print("Demo data added. Students log in with password: student123")


@app.cli.command("seed-demo")
def seed_demo():
    """Add sample students and items:  flask --app app seed-demo"""
    seed_demo_data()


with app.app_context():
    init_db()
    # Optional: SEED_DEMO=1 adds sample data on startup when the database has no items
    if os.environ.get("SEED_DEMO") == "1" and Item.query.count() == 0:
        seed_demo_data()

if __name__ == "__main__":
    app.run(debug=True)
