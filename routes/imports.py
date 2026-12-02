"""
Real Data Import Engine Blueprint for EPICS SIS.
Empowers administrators to batch import Departments, Courses, Students,
and Enrollments from CSV files with pandas validation, and batch process student
profile avatars from ZIP archives using Pillow.
"""

import os
import re
import uuid
import zipfile
from io import BytesIO, StringIO
from datetime import datetime
import pandas as pd
from PIL import Image, ImageOps
from flask import (
    Blueprint, render_template, request, redirect, url_for,
    flash, current_app, make_response, send_from_directory, session
)
from werkzeug.utils import secure_filename
from db import query_db
from routes.auth import login_required, role_required

imports_bp = Blueprint("imports", __name__, url_prefix="/imports")

EMAIL_REGEX = re.compile(r"^[\w\.-]+@[\w\.-]+\.\w+$")
DATE_FORMAT = "%Y-%m-%d"
MAX_PHOTO_SIZE = 2 * 1024 * 1024  # 2MB

def validate_date(date_str):
    """Validates date string format YYYY-MM-DD."""
    if not date_str or pd.isna(date_str):
        return None
    date_str = str(date_str).strip()
    try:
        dt = datetime.strptime(date_str, DATE_FORMAT)
        return dt.strftime(DATE_FORMAT)
    except ValueError:
        return False

# ====================================================================
# TEMPLATES GENERATOR
# ====================================================================

@imports_bp.route("/template/<target>")
@login_required
def download_template(target):
    """Generates starter CSV templates for departments, courses, students, and enrollments."""
    templates = {
        "departments": "dept_name,dept_head\nComputer Science,Dr. Alan Turing\nInformation Technology,Dr. Ada Lovelace\nCybersecurity,Dr. Claude Shannon\n",
        "courses": "course_code,title,credits,dept_id\nCS101,Introduction to Computing,4,1\nCYB201,Network Security & Cryptography,3,1\nIT301,Cloud Architecture,4,2\n",
        "students": "student_id,full_name,email,phone,dob,enrollment_date,dept_id\n26MLA08013,Hsan,hsan@university.edu,+1-555-0101,2004-05-14,2026-08-15,1\nSTU2026002,Sophia Chen,sophia.chen@university.edu,+1-555-0102,2003-11-22,2026-08-15,1\n",
        "enrollments": "student_id,course_code,semester\n26MLA08013,CS101,Fall 2026\n26MLA08013,CYB201,Fall 2026\nSTU2026002,CS101,Fall 2026\n"
    }

    content = templates.get(target, "id,name\n")
    response = make_response(content)
    response.headers["Content-Disposition"] = f"attachment; filename=template_{target}.csv"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response

# ====================================================================
# MAIN IMPORT HUB
# ====================================================================

@imports_bp.route("/", methods=["GET"])
@login_required
@role_required(["Admin"])
def index():
    """Renders the comprehensive Import Hub."""
    summary = session.pop("import_summary", None)
    return render_template("import_data.html", summary=summary)

# ====================================================================
# CSV IMPORTER
# ====================================================================

@imports_bp.route("/csv/<target>", methods=["POST"])
@login_required
@role_required(["Admin"])
def import_csv(target):
    """Batch imports CSV datasets with pandas validation and foreign key integrity."""
    if "csv_file" not in request.files:
        flash("No CSV file selected.", "danger")
        return redirect(url_for("imports.index"))

    file = request.files["csv_file"]
    if file.filename == "":
        flash("No CSV file chosen.", "danger")
        return redirect(url_for("imports.index"))

    try:
        df = pd.read_csv(file)
        # Strip string columns
        df = df.apply(lambda col: col.str.strip() if col.dtype == "object" else col)
    except Exception as e:
        flash(f"Error parsing CSV file: {e}", "danger")
        return redirect(url_for("imports.index"))

    inserted_count = 0
    rejected_rows = []

    # 1. DEPARTMENTS
    if target == "departments":
        required = {"dept_name"}
        if not required.issubset(df.columns):
            flash(f"Missing required columns. Expected at least: {', '.join(required)}", "danger")
            return redirect(url_for("imports.index"))

        existing_depts = {d["dept_name"].lower() for d in (query_db("SELECT dept_name FROM Department") or [])}

        for idx, row in df.iterrows():
            row_num = idx + 2
            dept_name = str(row.get("dept_name", "")).strip()
            dept_head = str(row.get("dept_head", "")).strip() if pd.notna(row.get("dept_head")) else None

            if not dept_name or dept_name.lower() in existing_depts:
                rejected_rows.append({"row": row_num, "data": dept_name, "reason": "Department name missing or already exists"})
                continue

            try:
                query_db("INSERT INTO Department (dept_name, dept_head) VALUES (%s, %s)", (dept_name, dept_head), commit=True)
                existing_depts.add(dept_name.lower())
                inserted_count += 1
            except Exception as e:
                rejected_rows.append({"row": row_num, "data": dept_name, "reason": str(e)})

    # 2. COURSES
    elif target == "courses":
        required = {"course_code", "title", "credits", "dept_id"}
        if not required.issubset(df.columns):
            flash(f"Missing required columns. Expected: {', '.join(required)}", "danger")
            return redirect(url_for("imports.index"))

        valid_dept_ids = {d["dept_id"] for d in (query_db("SELECT dept_id FROM Department") or [])}
        existing_courses = {c["course_code"].upper() for c in (query_db("SELECT course_code FROM Course") or [])}

        for idx, row in df.iterrows():
            row_num = idx + 2
            code = str(row.get("course_code", "")).strip().upper()
            title = str(row.get("title", "")).strip()
            credits_val = row.get("credits")
            dept_id_val = row.get("dept_id")

            if not code or not title:
                rejected_rows.append({"row": row_num, "data": f"{code} - {title}", "reason": "Missing course code or title"})
                continue
            if code in existing_courses:
                rejected_rows.append({"row": row_num, "data": code, "reason": "Course code already exists"})
                continue

            try:
                credits_int = int(credits_val)
                dept_id_int = int(dept_id_val)
                if credits_int <= 0:
                    rejected_rows.append({"row": row_num, "data": code, "reason": "Credits must be > 0"})
                    continue
                if dept_id_int not in valid_dept_ids:
                    rejected_rows.append({"row": row_num, "data": code, "reason": f"Foreign Key Error: Department ID {dept_id_int} does not exist"})
                    continue

                query_db(
                    "INSERT INTO Course (course_code, title, credits, dept_id) VALUES (%s, %s, %s, %s)",
                    (code, title, credits_int, dept_id_int),
                    commit=True
                )
                existing_courses.add(code)
                inserted_count += 1
            except Exception as e:
                rejected_rows.append({"row": row_num, "data": code, "reason": str(e)})

    # 3. STUDENTS
    elif target == "students":
        required = {"student_id", "full_name", "email", "dept_id"}
        if not required.issubset(df.columns):
            flash(f"Missing required columns. Expected at least: {', '.join(required)}", "danger")
            return redirect(url_for("imports.index"))

        valid_dept_ids = {d["dept_id"] for d in (query_db("SELECT dept_id FROM Department") or [])}
        existing_students = {s["student_id"].upper() for s in (query_db("SELECT student_id FROM Student") or [])}
        existing_emails = {s["email"].lower() for s in (query_db("SELECT email FROM Student") or [])}

        for idx, row in df.iterrows():
            row_num = idx + 2
            sid = str(row.get("student_id", "")).strip().upper()
            name = str(row.get("full_name", "")).strip()
            email = str(row.get("email", "")).strip().lower()
            phone = str(row.get("phone", "")).strip() if pd.notna(row.get("phone")) else None
            dept_id_val = row.get("dept_id")

            # Validate date formats
            dob = validate_date(row.get("dob"))
            if row.get("dob") and dob is False:
                rejected_rows.append({"row": row_num, "data": sid, "reason": "Invalid DOB format (must be YYYY-MM-DD)"})
                continue

            enr_date = validate_date(row.get("enrollment_date"))
            if row.get("enrollment_date") and enr_date is False:
                rejected_rows.append({"row": row_num, "data": sid, "reason": "Invalid enrollment_date (must be YYYY-MM-DD)"})
                continue

            if not sid or not name or not email:
                rejected_rows.append({"row": row_num, "data": sid, "reason": "Missing student_id, full_name, or email"})
                continue

            if not EMAIL_REGEX.match(email):
                rejected_rows.append({"row": row_num, "data": email, "reason": "Invalid email format"})
                continue

            if sid in existing_students:
                rejected_rows.append({"row": row_num, "data": sid, "reason": f"Student ID '{sid}' already registered"})
                continue

            if email in existing_emails:
                rejected_rows.append({"row": row_num, "data": email, "reason": f"Email '{email}' already registered"})
                continue

            try:
                dept_id_int = int(dept_id_val)
                if dept_id_int not in valid_dept_ids:
                    rejected_rows.append({"row": row_num, "data": sid, "reason": f"Foreign Key Error: Department ID {dept_id_int} does not exist"})
                    continue

                query_db(
                    "INSERT INTO Student (student_id, full_name, email, phone, dob, enrollment_date, dept_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (sid, name, email, phone, dob, enr_date, dept_id_int),
                    commit=True
                )
                existing_students.add(sid)
                existing_emails.add(email)
                inserted_count += 1
            except Exception as e:
                rejected_rows.append({"row": row_num, "data": sid, "reason": str(e)})

    # 4. ENROLLMENTS
    elif target == "enrollments":
        required = {"student_id", "course_code", "semester"}
        if not required.issubset(df.columns):
            flash(f"Missing required columns. Expected: {', '.join(required)}", "danger")
            return redirect(url_for("imports.index"))

        valid_students = {s["student_id"].upper() for s in (query_db("SELECT student_id FROM Student") or [])}
        valid_courses = {c["course_code"].upper() for c in (query_db("SELECT course_code FROM Course") or [])}

        for idx, row in df.iterrows():
            row_num = idx + 2
            sid = str(row.get("student_id", "")).strip().upper()
            code = str(row.get("course_code", "")).strip().upper()
            sem = str(row.get("semester", "")).strip()

            if not sid or not code or not sem:
                rejected_rows.append({"row": row_num, "data": f"{sid} - {code}", "reason": "Missing required fields"})
                continue

            if sid not in valid_students:
                rejected_rows.append({"row": row_num, "data": sid, "reason": f"Foreign Key Error: Student ID '{sid}' does not exist"})
                continue

            if code not in valid_courses:
                rejected_rows.append({"row": row_num, "data": code, "reason": f"Foreign Key Error: Course Code '{code}' does not exist"})
                continue

            try:
                query_db(
                    "INSERT INTO Enrollment (student_id, course_code, semester) VALUES (%s, %s, %s)",
                    (sid, code, sem),
                    commit=True
                )
                inserted_count += 1
            except Exception as e:
                rejected_rows.append({"row": row_num, "data": f"{sid} - {code} ({sem})", "reason": str(e)})

    # Generate downloadable rejected CSV if errors occurred
    rejected_file_id = None
    if rejected_rows:
        rej_df = pd.DataFrame(rejected_rows)
        rejected_file_id = f"rejected_{target}_{uuid.uuid4().hex[:8]}.csv"
        rej_path = os.path.join(current_app.config["TEMP_UPLOAD_FOLDER"], rejected_file_id)
        rej_df.to_csv(rej_path, index=False)

    session["import_summary"] = {
        "target": target.capitalize(),
        "inserted": inserted_count,
        "rejected": len(rejected_rows),
        "rejected_details": rejected_rows[:20],  # preview top 20
        "rejected_file": rejected_file_id
    }

    flash(f"Batch import completed: {inserted_count} record(s) inserted, {len(rejected_rows)} rejected.", "info")
    return redirect(url_for("imports.index"))

@imports_bp.route("/download-rejected/<filename>")
@login_required
@role_required(["Admin"])
def download_rejected(filename):
    """Downloads the generated rejected rows CSV."""
    safe_name = secure_filename(filename)
    return send_from_directory(current_app.config["TEMP_UPLOAD_FOLDER"], safe_name, as_attachment=True)

# ====================================================================
# BULK PHOTO ZIP IMPORTER
# ====================================================================

@imports_bp.route("/photos-zip", methods=["POST"])
@login_required
@role_required(["Admin"])
def import_photos_zip():
    """
    Extracts a ZIP archive of student photos named <student_id>.jpg/.png/.webp,
    validates format & integrity via Pillow, strips EXIF, center-crops to square,
    resizes to 400x400 WebP, and updates the database records.
    """
    if "zip_file" not in request.files:
        flash("No ZIP file uploaded.", "danger")
        return redirect(url_for("imports.index"))

    zip_file = request.files["zip_file"]
    if zip_file.filename == "":
        flash("Please choose a ZIP archive.", "danger")
        return redirect(url_for("imports.index"))

    # Fetch existing students map {STUDENT_ID: id}
    students = query_db("SELECT student_id FROM Student") or []
    student_ids = {s["student_id"].upper(): s["student_id"] for s in students}

    matched_count = 0
    skipped_count = 0
    errors = []

    try:
        with zipfile.ZipFile(zip_file, "r") as archive:
            for zip_info in archive.infolist():
                if zip_info.is_dir() or zip_info.filename.startswith("__MACOSX"):
                    continue

                filename = os.path.basename(zip_info.filename)
                if not filename or filename.startswith("."):
                    continue

                parts = filename.rsplit(".", 1)
                if len(parts) != 2:
                    continue

                sid_candidate, ext = parts[0].strip().upper(), parts[1].lower()
                if ext not in ("jpg", "jpeg", "png", "webp"):
                    continue

                if sid_candidate not in student_ids:
                    skipped_count += 1
                    errors.append(f"{filename}: Student ID '{sid_candidate}' not found in database.")
                    continue

                # Read image binary
                file_bytes = archive.read(zip_info)
                if len(file_bytes) > MAX_PHOTO_SIZE:
                    errors.append(f"{filename}: Image exceeds 2 MB limit.")
                    skipped_count += 1
                    continue

                try:
                    # Verify Pillow integrity
                    v_img = Image.open(BytesIO(file_bytes))
                    v_img.verify()

                    # Process
                    img = Image.open(BytesIO(file_bytes))
                    img = ImageOps.exif_transpose(img)

                    # Square Center Crop
                    w, h = img.size
                    dim = min(w, h)
                    left = (w - dim) / 2
                    top = (h - dim) / 2
                    img_cropped = img.crop((left, top, left + dim, top + dim))
                    img_resized = img_cropped.resize((400, 400), Image.Resampling.LANCZOS)

                    if img_resized.mode in ("RGBA", "P"):
                        img_resized = img_resized.convert("RGB")

                    actual_sid = student_ids[sid_candidate]
                    out_filename = f"{secure_filename(actual_sid)}.webp"
                    dest_path = os.path.join(current_app.config["UPLOAD_FOLDER"], out_filename)
                    img_resized.save(dest_path, "WEBP", quality=88, optimize=True)

                    rel_path = f"photos/{out_filename}"
                    query_db(
                        "UPDATE Student SET photo_path = %s WHERE student_id = %s",
                        (rel_path, actual_sid),
                        commit=True
                    )
                    matched_count += 1

                except Exception as img_err:
                    skipped_count += 1
                    errors.append(f"{filename}: Image processing failed ({str(img_err)})")

    except zipfile.BadZipFile:
        flash("Invalid or corrupted ZIP archive.", "danger")
        return redirect(url_for("imports.index"))

    session["import_summary"] = {
        "target": "Bulk Photos ZIP",
        "inserted": matched_count,
        "rejected": skipped_count,
        "rejected_details": [{"row": idx + 1, "data": err, "reason": "Processing failure"} for idx, err in enumerate(errors[:20])],
        "rejected_file": None
    }

    flash(f"Bulk photo import complete: {matched_count} photos processed & assigned, {skipped_count} skipped.", "success")
    return redirect(url_for("imports.index"))


# ====================================================================
# BULK OFFICIAL ID CARDS ZIP IMPORTER
# ====================================================================

@imports_bp.route("/id-cards-zip", methods=["POST"])
@login_required
@role_required(["Admin"])
def import_id_cards_zip():
    """
    Extracts a ZIP archive of official student ID card images named
    <student_id>.jpg/.png/.webp (or <student_id>_front.* / <student_id>_back.*),
    preserves exact orientation & aspect ratio, optimizes to crisp WebP, and assigns to students.
    """
    if "zip_file" not in request.files:
        flash("No ZIP file uploaded.", "danger")
        return redirect(url_for("imports.index"))

    zip_file = request.files["zip_file"]
    if zip_file.filename == "":
        flash("Please choose a ZIP archive.", "danger")
        return redirect(url_for("imports.index"))

    students = query_db("SELECT student_id FROM Student") or []
    student_ids = {s["student_id"].upper(): s["student_id"] for s in students}

    id_card_dir = current_app.config.get("ID_CARD_FOLDER") or os.path.join(current_app.root_path, "static", "id_cards")
    os.makedirs(id_card_dir, exist_ok=True)

    matched_count = 0
    skipped_count = 0
    errors = []

    try:
        with zipfile.ZipFile(zip_file, "r") as archive:
            for zip_info in archive.infolist():
                if zip_info.is_dir() or zip_info.filename.startswith("__MACOSX"):
                    continue

                filename = os.path.basename(zip_info.filename)
                if not filename or filename.startswith("."):
                    continue

                parts = filename.rsplit(".", 1)
                if len(parts) != 2:
                    continue

                raw_stem, ext = parts[0].strip().upper(), parts[1].lower()
                if ext not in ("jpg", "jpeg", "png", "webp"):
                    continue

                side = "front"
                sid_candidate = raw_stem
                if raw_stem.endswith("_BACK"):
                    side = "back"
                    sid_candidate = raw_stem[:-5]
                elif raw_stem.endswith("_FRONT"):
                    side = "front"
                    sid_candidate = raw_stem[:-6]

                if sid_candidate not in student_ids:
                    skipped_count += 1
                    errors.append(f"{filename}: Student PIN '{sid_candidate}' not found in database.")
                    continue

                file_bytes = archive.read(zip_info)
                if len(file_bytes) > 5 * 1024 * 1024:
                    errors.append(f"{filename}: ID card image exceeds 5 MB limit.")
                    skipped_count += 1
                    continue

                try:
                    v_img = Image.open(BytesIO(file_bytes))
                    v_img.verify()

                    img = Image.open(BytesIO(file_bytes))
                    img = ImageOps.exif_transpose(img)

                    max_dim = 1400
                    if max(img.size) > max_dim:
                        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

                    if img.mode in ("RGBA", "P"):
                        img = img.convert("RGB")

                    actual_sid = student_ids[sid_candidate]
                    suffix = "" if side == "front" else "_back"
                    out_filename = f"{secure_filename(actual_sid)}{suffix}.webp"
                    dest_path = os.path.join(id_card_dir, out_filename)
                    img.save(dest_path, "WEBP", quality=95, optimize=True)

                    rel_path = f"id_cards/{out_filename}"
                    col = "id_card_path" if side == "front" else "id_card_back_path"
                    query_db(
                        f"UPDATE Student SET {col} = %s WHERE student_id = %s",
                        (rel_path, actual_sid),
                        commit=True
                    )
                    matched_count += 1
                except Exception as img_err:
                    skipped_count += 1
                    errors.append(f"{filename}: Image processing failed ({str(img_err)})")

    except zipfile.BadZipFile:
        flash("Invalid or corrupted ZIP archive.", "danger")
        return redirect(url_for("imports.index"))

    session["import_summary"] = {
        "target": "Bulk ID Cards ZIP",
        "inserted": matched_count,
        "rejected": skipped_count,
        "rejected_details": [{"row": idx + 1, "data": err, "reason": "Processing failure"} for idx, err in enumerate(errors[:20])],
        "rejected_file": None
    }

    flash(f"Bulk ID card import complete: {matched_count} ID cards assigned, {skipped_count} skipped.", "success")
    return redirect(url_for("imports.index"))
