"""
Students Blueprint for EPICS SIS.
Manages student directory, photo uploads with Pillow processing (verify, EXIF strip, square crop),
student profile view, and printable 3D ID card generator.
"""

import os
from io import BytesIO
from PIL import Image, ImageOps
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, jsonify
from werkzeug.utils import secure_filename
from db import query_db, call_proc, query_parallel
from routes.auth import login_required, role_required, is_privileged_staff, get_authorized_courses, get_authorized_student_ids
from mysql.connector import Error

students_bp = Blueprint("students", __name__, url_prefix="/students")

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
MAX_FILE_SIZE = 2 * 1024 * 1024  # 2MB
MAX_ID_CARD_SIZE = 5 * 1024 * 1024  # 5MB for high-res official ID card scans

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def compute_letter_grade(score):
    """Computes collegiate letter grade based on continuous evaluation score."""
    if score is None:
        return "N/A"
    try:
        val = float(score)
        if val >= 90.0:
            return "A+"
        elif val >= 80.0:
            return "A"
        elif val >= 70.0:
            return "B"
        elif val >= 60.0:
            return "C"
        elif val >= 50.0:
            return "D"
        else:
            return "F"
    except (ValueError, TypeError):
        return "N/A"

def process_student_marksheet(marksheet_records):
    """
    Standardizes marksheet records for student profile and portal views.
    Ensures continuous evaluation logic matching faculty staff expectations:
    - If both Midterm (40%) and Final (60%) exist: weighted total = (midterm * 0.40) + (final * 0.60)
    - If only Midterm exists (Final pending): evaluated score = midterm score
    - If only Final exists: evaluated score = final score
    - If neither exists: score = None, grade = 'N/A'
    """
    processed = []
    for r in (marksheet_records or []):
        row = dict(r)
        mid = float(row["midterm_score"]) if row.get("midterm_score") is not None else None
        fin = float(row["final_score"]) if row.get("final_score") is not None else None
        
        if mid is not None and fin is not None:
            weighted = round((0.40 * mid) + (0.60 * fin), 2)
        elif mid is not None:
            weighted = round(mid, 2)
        elif fin is not None:
            weighted = round(fin, 2)
        else:
            weighted = None
            
        row["midterm_score"] = mid
        row["final_score"] = fin
        row["weighted_total"] = weighted
        row["letter_grade"] = compute_letter_grade(weighted)
        processed.append(row)
    return processed


def process_and_save_photo(file_storage, student_id):
    """
    Validates, strips EXIF, square-crops, and resizes an uploaded avatar to 400x400 WebP.
    
    Returns:
        str: Relative path stored in database (e.g., 'photos/STU001.webp') or None if failed.
    """
    if not file_storage or file_storage.filename == "":
        return None

    filename = secure_filename(file_storage.filename)
    if not allowed_file(filename):
        raise ValueError("Invalid image format. Allowed formats: PNG, JPG, JPEG, WEBP.")

    # Read binary stream to inspect size
    stream = file_storage.read()
    if len(stream) > MAX_FILE_SIZE:
        raise ValueError("Image file exceeds the 2 MB limit.")

    # Integrity verification via Pillow
    try:
        verify_img = Image.open(BytesIO(stream))
        verify_img.verify()
    except Exception:
        raise ValueError("Corrupt or invalid image file detected.")

    # Re-open for actual processing (verify invalidates original handle)
    img = Image.open(BytesIO(stream))
    img = ImageOps.exif_transpose(img)  # Orient properly from EXIF orientation

    # Square Center Crop
    width, height = img.size
    min_dim = min(width, height)
    left = (width - min_dim) / 2
    top = (height - min_dim) / 2
    right = (width + min_dim) / 2
    bottom = (height + min_dim) / 2
    img_cropped = img.crop((left, top, right, bottom))

    # High-quality resize to 400x400
    img_resized = img_cropped.resize((400, 400), Image.Resampling.LANCZOS)

    # Convert to RGB if palette/RGBA for clean WebP encoding
    if img_resized.mode in ("RGBA", "P"):
        img_resized = img_resized.convert("RGB")

    output_filename = f"{secure_filename(student_id)}.webp"
    dest_path = os.path.join(current_app.config["UPLOAD_FOLDER"], output_filename)
    img_resized.save(dest_path, "WEBP", quality=88, optimize=True)

    return f"photos/{output_filename}"


def process_and_save_id_card(file_storage, student_id, side="front"):
    """
    Validates, strips EXIF, and optimizes an uploaded physical/official student ID card scan
    to crisp WebP while preserving exact original card aspect ratio and orientation.

    Returns:
        str: Relative path stored in database (e.g., 'id_cards/26MLA08006.webp') or None.
    """
    if not file_storage or file_storage.filename == "":
        return None

    filename = secure_filename(file_storage.filename)
    if not allowed_file(filename):
        raise ValueError("Invalid ID card image format. Allowed formats: PNG, JPG, JPEG, WEBP.")

    stream = file_storage.read()
    if len(stream) > MAX_ID_CARD_SIZE:
        raise ValueError("ID card image exceeds the 5 MB limit.")

    try:
        verify_img = Image.open(BytesIO(stream))
        verify_img.verify()
    except Exception:
        raise ValueError("Corrupt or invalid ID card image file detected.")

    img = Image.open(BytesIO(stream))
    img = ImageOps.exif_transpose(img)

    # Preserve exact orientation & aspect ratio; cap largest edge to 1400px for crisp rendering
    max_dim = 1400
    if max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    suffix = "" if side == "front" else f"_{side}"
    output_filename = f"{secure_filename(student_id.upper())}{suffix}.webp"
    id_card_dir = current_app.config.get("ID_CARD_FOLDER") or os.path.join(current_app.root_path, "static", "id_cards")
    os.makedirs(id_card_dir, exist_ok=True)
    dest_path = os.path.join(id_card_dir, output_filename)
    img.save(dest_path, "WEBP", quality=95, optimize=True)

    return f"id_cards/{output_filename}"


def resolve_student_id_card(student):
    """
    Automatically resolves the student's actual physical ID card image (front and optional back).
    Checks DB columns first, then auto-discovers files in static/id_cards/ named by Student ID / PIN.
    """
    if not student:
        return None, None

    static_root = os.path.join(current_app.root_path, "static")
    sid = str(student.get("student_id", "")).strip()
    front_path = None
    back_path = None

    # 1. Check DB id_card_path
    db_front = student.get("id_card_path")
    if db_front and os.path.exists(os.path.join(static_root, db_front.replace("/", os.sep))):
        front_path = db_front

    # 2. Auto-discover by PIN in static/id_cards/ if not found
    if not front_path and sid:
        id_dir = os.path.join(static_root, "id_cards")
        if os.path.isdir(id_dir):
            candidates = []
            for base_name in (sid.upper(), sid.lower(), sid, f"{sid.upper()}_front", f"{sid.lower()}_front"):
                for ext in ("webp", "png", "jpg", "jpeg"):
                    candidates.append(f"{base_name}.{ext}")
            for cand in candidates:
                if os.path.exists(os.path.join(id_dir, cand)):
                    front_path = f"id_cards/{cand}"
                    break

    # 3. Check DB id_card_back_path or auto-discover back side
    db_back = student.get("id_card_back_path")
    if db_back and os.path.exists(os.path.join(static_root, db_back.replace("/", os.sep))):
        back_path = db_back

    if not back_path and sid:
        id_dir = os.path.join(static_root, "id_cards")
        if os.path.isdir(id_dir):
            for base_name in (f"{sid.upper()}_back", f"{sid.lower()}_back"):
                for ext in ("webp", "png", "jpg", "jpeg"):
                    cand = f"{base_name}.{ext}"
                    if os.path.exists(os.path.join(id_dir, cand)):
                        back_path = f"id_cards/{cand}"
                        break
                if back_path:
                    break

    return front_path, back_path

@students_bp.route("/")
@login_required
def index():
    """Renders the comprehensive Student Directory with Card & Table views."""
    try:
        students, departments = query_parallel([
            (
                "SELECT s.student_id, s.full_name, s.email, s.phone, s.dob, "
                "s.enrollment_date, s.dept_id, s.photo_path, s.id_card_path, s.id_card_back_path, d.dept_name, "
                "COUNT(e.enrollment_id) AS enrolled_courses "
                "FROM Student s "
                "JOIN Department d ON s.dept_id = d.dept_id "
                "LEFT JOIN Enrollment e ON s.student_id = e.student_id "
                "GROUP BY s.student_id, s.full_name, s.email, s.phone, s.dob, "
                "s.enrollment_date, s.dept_id, s.photo_path, s.id_card_path, s.id_card_back_path, d.dept_name "
                "ORDER BY s.student_id ASC",
                None,
                False,
            ),
            ("SELECT dept_id, dept_name FROM Department ORDER BY dept_name ASC", None, False),
        ])
        students = students or []
        departments = departments or []

        allowed_sids = get_authorized_student_ids()
        if allowed_sids is not None:
            students = [s for s in students if s.get("student_id") in allowed_sids]
    except Exception as e:
        flash(f"Error loading student directory: {e}", "danger")
        students = []
        departments = []

    return render_template(
        "students.html",
        students=students,
        departments=departments
    )

@students_bp.route("/add", methods=["POST"])
@login_required
@role_required(["Admin"])
def add():
    """Enrolls and registers a new student record with optional photo upload."""
    student_id = request.form.get("student_id", "").strip().upper()
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip()
    phone = request.form.get("phone", "").strip()
    dob = request.form.get("dob", "").strip()
    enrollment_date = request.form.get("enrollment_date", "").strip()
    dept_id = request.form.get("dept_id", "").strip()

    if not student_id or not full_name or not email or not dept_id:
        flash("Student ID, Name, Email, and Department are mandatory.", "danger")
        return redirect(url_for("students.index"))

    photo_path = None
    if "photo" in request.files and request.files["photo"].filename != "":
        try:
            photo_path = process_and_save_photo(request.files["photo"], student_id)
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    id_card_path = None
    if "id_card" in request.files and request.files["id_card"].filename != "":
        try:
            id_card_path = process_and_save_id_card(request.files["id_card"], student_id, side="front")
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    id_card_back_path = None
    if "id_card_back" in request.files and request.files["id_card_back"].filename != "":
        try:
            id_card_back_path = process_and_save_id_card(request.files["id_card_back"], student_id, side="back")
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    try:
        query_db(
            "INSERT INTO Student (student_id, full_name, email, phone, dob, enrollment_date, dept_id, photo_path, id_card_path, id_card_back_path) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                student_id,
                full_name,
                email,
                phone or None,
                dob or None,
                enrollment_date or None,
                int(dept_id),
                photo_path,
                id_card_path,
                id_card_back_path
            ),
            commit=True
        )
        flash(f"Student '{full_name}' ({student_id}) registered successfully.", "success")
    except Error as e:
        if e.errno == 1062:
            flash(f"Duplicate Error: Student ID '{student_id}' or Email '{email}' already registered.", "warning")
        else:
            flash(f"Database error: {e.msg}", "danger")

    return redirect(url_for("students.index"))

@students_bp.route("/edit/<student_id>", methods=["POST"])
@login_required
@role_required(["Admin"])
def edit(student_id):
    """Updates student demographic information, avatar, and physical ID card scans."""
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip()
    phone = request.form.get("phone", "").strip()
    dob = request.form.get("dob", "").strip()
    enrollment_date = request.form.get("enrollment_date", "").strip()
    dept_id = request.form.get("dept_id", "").strip()

    if not full_name or not email or not dept_id:
        flash("Name, Email, and Department are mandatory.", "danger")
        return redirect(url_for("students.index"))

    # Check existing photo & id card paths
    existing = query_db(
        "SELECT photo_path, id_card_path, id_card_back_path FROM Student WHERE student_id = %s",
        (student_id,),
        one=True
    )
    photo_path = existing["photo_path"] if existing else None
    id_card_path = existing.get("id_card_path") if existing else None
    id_card_back_path = existing.get("id_card_back_path") if existing else None

    if "photo" in request.files and request.files["photo"].filename != "":
        try:
            photo_path = process_and_save_photo(request.files["photo"], student_id)
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    if "id_card" in request.files and request.files["id_card"].filename != "":
        try:
            id_card_path = process_and_save_id_card(request.files["id_card"], student_id, side="front")
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    if "id_card_back" in request.files and request.files["id_card_back"].filename != "":
        try:
            id_card_back_path = process_and_save_id_card(request.files["id_card_back"], student_id, side="back")
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("students.index"))

    try:
        query_db(
            "UPDATE Student SET full_name = %s, email = %s, phone = %s, dob = %s, "
            "enrollment_date = %s, dept_id = %s, photo_path = %s, id_card_path = %s, id_card_back_path = %s "
            "WHERE student_id = %s",
            (
                full_name,
                email,
                phone or None,
                dob or None,
                enrollment_date or None,
                int(dept_id),
                photo_path,
                id_card_path,
                id_card_back_path,
                student_id
            ),
            commit=True
        )
        flash(f"Student profile for '{full_name}' updated successfully.", "success")
    except Error as e:
        flash(f"Update failed: {e.msg}", "danger")

    return redirect(url_for("students.index"))

@students_bp.route("/delete/<student_id>", methods=["POST"])
@login_required
@role_required(["Admin"])
def delete(student_id):
    """Deletes student record, cascade removes enrollments, and cleans up photo and ID card files."""
    try:
        # Get photo and ID card paths to remove
        existing = query_db(
            "SELECT photo_path, id_card_path, id_card_back_path FROM Student WHERE student_id = %s",
            (student_id,),
            one=True
        )
        if existing:
            for col in ("photo_path", "id_card_path", "id_card_back_path"):
                if existing.get(col):
                    full_file_path = os.path.join(current_app.root_path, "static", existing[col])
                    if os.path.exists(full_file_path):
                        try:
                            os.remove(full_file_path)
                        except OSError:
                            pass

        query_db("DELETE FROM Student WHERE student_id = %s", (student_id,), commit=True)
        flash(f"Student '{student_id}' and all associated academic records removed.", "success")
    except Error as e:
        flash(f"Deletion error: {e.msg}", "danger")

    return redirect(url_for("students.index"))

def _compute_academic_summary(rows):
    """Transforms raw enrollment/attendance/marks SQL rows into summary metrics."""
    rows = rows or []
    attendance_stats = []
    for r in rows:
        rec_s = int(r.get("rec_sessions") or 0)
        course_s = int(r.get("course_total_sessions") or 0)
        total_s = max(rec_s, course_s)
        att_s = int(r.get("attended_classes") or 0)
        att_pct = round((att_s / total_s) * 100.0, 2) if total_s > 0 else 0.0
        attendance_stats.append({
            "course_code": r["course_code"],
            "course_title": r["course_title"],
            "semester": r["semester"],
            "total_classes": total_s,
            "attended_classes": att_s,
            "attendance_pct": att_pct,
        })

    marksheet = process_student_marksheet(rows)
    total_classes = sum(a["total_classes"] for a in attendance_stats)
    attended_classes = sum(a["attended_classes"] for a in attendance_stats)
    overall_attendance = round((attended_classes / total_classes * 100), 1) if total_classes > 0 else 0.0
    valid_scores = [float(m["weighted_total"]) for m in marksheet if m.get("weighted_total") is not None and m.get("letter_grade") != "N/A"]
    overall_avg_mark = round(sum(valid_scores) / len(valid_scores), 1) if valid_scores else 0.0
    total_credits = sum(int(m.get("credits", 0)) for m in marksheet if m.get("credits"))

    return attendance_stats, marksheet, overall_attendance, overall_avg_mark, total_credits


_ALL_ACADEMIC_SQL = (
    "SELECT e.enrollment_id, e.student_id, c.course_code, c.title AS course_title, c.credits, e.semester, "
    "(SELECT COUNT(a1.attendance_id) FROM Attendance a1 WHERE a1.enrollment_id = e.enrollment_id) AS rec_sessions, "
    "(SELECT COALESCE(SUM(CASE WHEN a2.status = 'Present' THEN 1 ELSE 0 END), 0) "
    " FROM Attendance a2 WHERE a2.enrollment_id = e.enrollment_id) AS attended_classes, "
    "(SELECT COUNT(DISTINCT a3.att_date) FROM Attendance a3 "
    " JOIN Enrollment e3 ON a3.enrollment_id = e3.enrollment_id "
    " WHERE e3.course_code = e.course_code) AS course_total_sessions, "
    "(SELECT m1.score FROM Marks m1 WHERE m1.enrollment_id = e.enrollment_id AND m1.exam_type = 'Midterm' LIMIT 1) AS midterm_score, "
    "(SELECT m2.score FROM Marks m2 WHERE m2.enrollment_id = e.enrollment_id AND m2.exam_type = 'Final' LIMIT 1) AS final_score "
    "FROM Enrollment e "
    "JOIN Course c ON e.course_code = c.course_code "
    "ORDER BY c.course_code ASC"
)

_PORTAL_DIR_SQL = (
    "SELECT s.*, d.dept_name, d.dept_head "
    "FROM Student s "
    "JOIN Department d ON s.dept_id = d.dept_id "
    "ORDER BY s.full_name ASC, s.student_id ASC"
)


def _fetch_student_academic_data(student_id, all_rows=None):
    """
    Fetches student attendance stats and marksheet from the shared cached
    institutional academic snapshot for 0ms student-to-student switching.
    """
    if all_rows is None:
        all_rows = query_db(_ALL_ACADEMIC_SQL) or []
    sid_up = (student_id or "").upper()
    rows = [r for r in all_rows if (r.get("student_id") or "").upper() == sid_up]
    return _compute_academic_summary(rows)


@students_bp.route("/profile/<student_id>")
@login_required
def profile(student_id):
    """
    Renders the Comprehensive 3D Student Profile & Printable ID Card.
    """
    try:
        all_students, all_academic = query_parallel([
            (_PORTAL_DIR_SQL, None, False),
            (_ALL_ACADEMIC_SQL, None, False),
        ])
        sid_up = (student_id or "").upper()
        student = next(
            (s for s in (all_students or []) if (s.get("student_id") or "").upper() == sid_up),
            None,
        )

        if not student:
            flash(f"Student '{student_id}' not found in database.", "warning")
            return redirect(url_for("students.index"))

        allowed_sids = get_authorized_student_ids()
        if allowed_sids is not None and student["student_id"] not in allowed_sids:
            flash(f"Access Denied: Student '{student_id}' is not enrolled in your assigned course(s).", "danger")
            return redirect(url_for("students.index"))

        scoped_academic = all_academic or []
        if not is_privileged_staff():
            allowed_codes = {c["course_code"] for c in get_authorized_courses()}
            scoped_academic = [r for r in scoped_academic if r.get("course_code") in allowed_codes]

        id_card_front, id_card_back = resolve_student_id_card(student)
        attendance_stats, marksheet, overall_attendance, overall_avg_mark, _ = _fetch_student_academic_data(
            student["student_id"], all_rows=scoped_academic
        )

    except Exception as e:
        flash(f"Error compiling student academic profile: {e}", "danger")
        return redirect(url_for("students.index"))

    return render_template(
        "student_profile.html",
        student=student,
        attendance_stats=attendance_stats,
        marksheet=marksheet,
        overall_attendance=overall_attendance,
        overall_avg_mark=overall_avg_mark,
        id_card_front=id_card_front,
        id_card_back=id_card_back
    )


@students_bp.route("/api/portal-suggest")
def portal_suggest():
    """Public read-only autocomplete endpoint allowing lookup by Student Name or PIN."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    try:
        all_students = query_db(_PORTAL_DIR_SQL) or []
        q_low = q.lower()
        q_up = q.upper()
        matches = [
            {"student_id": s["student_id"], "full_name": s["full_name"], "dept_name": s["dept_name"]}
            for s in all_students
            if q_low in (s.get("full_name") or "").lower() or q_up in (s.get("student_id") or "").upper()
        ][:8]
        return jsonify(matches)
    except Exception:
        return jsonify([])


@students_bp.route("/portal", methods=["GET", "POST"])
def portal():
    """
    Public Student Self-Service Portal.
    Allows students to check their complete academic dossier (profile, courses,
    real-time attendance %, marksheet, and real official ID card) by entering
    either their Student ID / PIN or their Name. No staff login required.
    """
    search_query = (
        request.form.get("student_id")
        or request.args.get("student_id")
        or request.args.get("pin")
        or request.args.get("q")
        or ""
    ).strip()
    student = None
    matching_students = []
    attendance_stats = []
    marksheet = []
    overall_attendance = 0.0
    overall_avg_mark = 0.0
    total_credits = 0
    id_card_front = None
    id_card_back = None
    search_performed = False

    if search_query:
        search_performed = True
        try:
            all_students, all_academic = query_parallel([
                (_PORTAL_DIR_SQL, None, False),
                (_ALL_ACADEMIC_SQL, None, False),
            ])
            all_students = all_students or []
            q_up = search_query.upper()
            q_low = search_query.lower()

            # 1. Exact PIN / Student ID match
            student = next(
                (s for s in all_students if (s.get("student_id") or "").upper() == q_up),
                None,
            )

            # 2. Case-insensitive Exact Full Name match
            if not student:
                exact_name_matches = sorted(
                    (s for s in all_students if (s.get("full_name") or "").strip().lower() == q_low),
                    key=lambda s: s["student_id"],
                )
                if len(exact_name_matches) == 1:
                    student = exact_name_matches[0]
                elif len(exact_name_matches) > 1:
                    matching_students = exact_name_matches

            # 3. Partial Name or PIN match
            if not student and not matching_students:
                partial_matches = [
                    s for s in all_students
                    if q_low in (s.get("full_name") or "").lower() or q_up in (s.get("student_id") or "").upper()
                ]
                if len(partial_matches) == 1:
                    student = partial_matches[0]
                elif len(partial_matches) > 1:
                    matching_students = partial_matches

            if not student and not matching_students:
                flash(
                    f"No student record found matching '{search_query}'. Please check your Student Name or PIN.",
                    "warning"
                )
            elif student:
                resolved_sid = student["student_id"]
                id_card_front, id_card_back = resolve_student_id_card(student)
                attendance_stats, marksheet, overall_attendance, overall_avg_mark, total_credits = _fetch_student_academic_data(
                    resolved_sid, all_rows=all_academic
                )
        except Exception as e:
            flash(f"Error querying student portal data: {e}", "danger")

    return render_template(
        "student_portal.html",
        student_id=search_query,
        student=student,
        matching_students=matching_students,
        attendance_stats=attendance_stats,
        marksheet=marksheet,
        overall_attendance=overall_attendance,
        overall_avg_mark=overall_avg_mark,
        total_credits=total_credits,
        id_card_front=id_card_front,
        id_card_back=id_card_back,
        search_performed=search_performed
    )
