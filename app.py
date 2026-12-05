import os, re, sqlite3, secrets
from pathlib import Path
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory, session, abort
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "awn_allah.db"
ALLOWED = {"bin", "img", "rom", "zip", "rar", "7z", "hex", "txt"}
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "100"))

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "CHANGE-THIS-SECRET-BEFORE-PUBLISHING")
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS software (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board TEXT NOT NULL, model TEXT DEFAULT '', chip TEXT DEFAULT '',
            memory TEXT DEFAULT '', version TEXT DEFAULT '', notes TEXT DEFAULT '',
            filename TEXT NOT NULL, original_name TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, part_number TEXT DEFAULT '', price TEXT DEFAULT '',
            supplier TEXT DEFAULT '', buy_url TEXT DEFAULT '', notes TEXT DEFAULT ''
        )""")

def is_admin():
    return session.get("admin") is True

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not is_admin():
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def allowed_file(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in ALLOWED

@app.route("/")
def index():
    q = request.args.get("q", "").strip()
    with db() as con:
        if q:
            like = f"%{q}%"
            softwares = con.execute("""SELECT * FROM software
                WHERE board LIKE ? OR model LIKE ? OR chip LIKE ? OR memory LIKE ?
                ORDER BY created_at DESC""", (like, like, like, like)).fetchall()
        else:
            softwares = con.execute("SELECT * FROM software ORDER BY created_at DESC LIMIT 30").fetchall()
        parts = con.execute("SELECT * FROM parts ORDER BY id DESC LIMIT 12").fetchall()
    return render_template("index.html", softwares=softwares, parts=parts, q=q, admin=is_admin())

@app.route("/software/<int:item_id>/download")
def download_software(item_id):
    with db() as con:
        item = con.execute("SELECT * FROM software WHERE id=?", (item_id,)).fetchone()
    if not item:
        abort(404)
    return send_from_directory(UPLOAD_DIR, item["filename"], as_attachment=True, download_name=item["original_name"])

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        expected = os.getenv("ADMIN_PASSWORD", "")
        if not expected:
            flash("لم يتم ضبط ADMIN_PASSWORD في إعدادات التشغيل. راجع README.", "error")
        elif secrets.compare_digest(request.form.get("password", ""), expected):
            session["admin"] = True
            return redirect(request.args.get("next") or url_for("admin"))
        else:
            flash("كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/admin")
@admin_required
def admin():
    with db() as con:
        softwares = con.execute("SELECT * FROM software ORDER BY created_at DESC").fetchall()
        parts = con.execute("SELECT * FROM parts ORDER BY id DESC").fetchall()
    return render_template("admin.html", softwares=softwares, parts=parts)

@app.route("/admin/software", methods=["POST"])
@admin_required
def add_software():
    f = request.files.get("file")
    board = request.form.get("board", "").strip()
    if not board or not f or not f.filename:
        flash("رقم البوردة والملف مطلوبان.", "error")
        return redirect(url_for("admin"))
    if not allowed_file(f.filename):
        flash("امتداد الملف غير مسموح. المسموح: " + ", ".join(sorted(ALLOWED)), "error")
        return redirect(url_for("admin"))
    original = secure_filename(f.filename)
    ext = original.rsplit(".", 1)[1].lower()
    stored = secrets.token_hex(16) + "." + ext
    f.save(UPLOAD_DIR / stored)
    with db() as con:
        con.execute("""INSERT INTO software
            (board, model, chip, memory, version, notes, filename, original_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (board, request.form.get("model","").strip(),
             request.form.get("chip","").strip(), request.form.get("memory","").strip(),
             request.form.get("version","").strip(), request.form.get("notes","").strip(),
             stored, original))
    flash("تم رفع ملف السوفت وإضافته للمكتبة.", "success")
    return redirect(url_for("admin"))

@app.route("/admin/software/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_software(item_id):
    with db() as con:
        item = con.execute("SELECT * FROM software WHERE id=?", (item_id,)).fetchone()
        if item:
            try: (UPLOAD_DIR / item["filename"]).unlink(missing_ok=True)
            except OSError: pass
            con.execute("DELETE FROM software WHERE id=?", (item_id,))
    flash("تم حذف السجل والملف المرتبط به إن وجد.", "success")
    return redirect(url_for("admin"))

@app.route("/admin/parts", methods=["POST"])
@admin_required
def add_part():
    name = request.form.get("name", "").strip()
    if not name:
        flash("اسم قطعة الغيار مطلوب.", "error")
        return redirect(url_for("admin"))
    with db() as con:
        con.execute("""INSERT INTO parts (name, part_number, price, supplier, buy_url, notes)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (name, request.form.get("part_number","").strip(), request.form.get("price","").strip(),
             request.form.get("supplier","").strip(), request.form.get("buy_url","").strip(),
             request.form.get("notes","").strip()))
    flash("تمت إضافة قطعة الغيار.", "success")
    return redirect(url_for("admin"))

@app.route("/admin/parts/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_part(item_id):
    with db() as con:
        con.execute("DELETE FROM parts WHERE id=?", (item_id,))
    flash("تم حذف قطعة الغيار.", "success")
    return redirect(url_for("admin"))

@app.errorhandler(413)
def too_large(_):
    return f"حجم الملف أكبر من الحد المسموح ({MAX_MB} MB).", 413

init_db()
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
