"""
Academic Operations Blueprint for EPICS SIS.
Encompasses course enrollment via stored procedures, interactive attendance console with
bulk upsert, and examination marks management with database trigger validations.
"""

from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from db import query_db, call_proc, query_parallel, execute_batch
from routes.auth import login_required, role_required, get_authorized_courses, is_course_authorized, is_privileged_staff
from mysql.connector import Error

academic_bp = Blueprint("academic", __name__, url_prefix="/academic")

# ====================================================================
# 1. ENROLLMENT MANAGER
# ====================================================================

@academic_bp.route("/enrollment")
@login_required
def enrollment():
    """Renders the course enrollment roster with semester filters."""
    try:
        enrollments, students, courses = query_parallel([
            (
                "SELECT e.enrollment_id, e.student_id, s.full_name, s.photo_path, "
                "e.course_code, c.title AS course_title, c.credits, e.semester, e.enrolled_at "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "JOIN Course c ON e.course_code = c.course_code "
                "ORDER BY e.enrolled_at DESC",
                None,
                False,
            ),
            ("SELECT student_id, full_name FROM Student ORDER BY full_name ASC", None, False),
            ("SELECT course_code, title FROM Course ORDER BY course_code ASC", None, False),
        ])
        enrollments = enrollments or []
        students = students or []
        courses = courses or []

        if not is_privileged_staff():
            allowed_codes = {c["course_code"] for c in get_authorized_courses()}
            enrollments = [e for e in enrollments if e.get("course_code") in allowed_codes]
            courses = [c for c in courses if c.get("course_code") in allowed_codes]
    except Exception as e:
        flash(f"Error fetching enrollments: {e}", "danger")
        enrollments, students, courses = [], [], []

    return render_template(
        "enrollment.html",
        enrollments=enrollments,
        students=students,
        courses=courses
    )

@academic_bp.route("/enrollment/add", methods=["POST"])
@login_required
@role_required(["Admin"])
def add_enrollment():
    """
    Enrolls a student via the stored procedure `enroll_student`.
    Gracefully handles custom SIGNAL SQLSTATE '45000' trigger and procedure exceptions.
    """
    student_id = request.form.get("student_id", "").strip().upper()
    course_code = request.form.get("course_code", "").strip().upper()
    semester = request.form.get("semester", "").strip()

    if not student_id or not course_code or not semester:
        flash("Student ID, Course Code, and Semester are all required.", "danger")
        return redirect(url_for("academic.enrollment"))

    try:
        call_proc("enroll_student", [student_id, course_code, semester])
        flash(f"Successfully enrolled {student_id} into {course_code} ({semester}) via Stored Procedure.", "success")
    except Error as e:
        if e.errno == 1267:
            # Direct collation-safe fallback for managed cloud MySQL servers
            try:
                query_db(
                    "INSERT INTO Enrollment (student_id, course_code, semester) VALUES (%s, %s, %s)",
                    (student_id, course_code, semester),
                    commit=True
                )
                flash(f"Successfully enrolled {student_id} into {course_code} ({semester}).", "success")
            except Error as e2:
                flash(f"Enrollment failed: {e2.msg}", "danger")
        elif e.sqlstate == '45000':
            flash(f"Enrollment Conflict: {e.msg}", "warning")
        elif e.errno == 1062:
            flash(f"Duplicate Error: Student {student_id} is already enrolled in {course_code} for {semester}.", "warning")
        else:
            flash(f"Database error during enrollment: {e.msg}", "danger")

    return redirect(url_for("academic.enrollment"))

@academic_bp.route("/enrollment/delete/<int:enrollment_id>", methods=["POST"])
@login_required
@role_required(["Admin"])
def delete_enrollment(enrollment_id):
    """Deletes an enrollment and cascade deletes linked attendance and marks."""
    try:
        query_db("DELETE FROM Enrollment WHERE enrollment_id = %s", (enrollment_id,), commit=True)
        flash("Enrollment record removed.", "success")
    except Error as e:
        flash(f"Could not remove enrollment: {e.msg}", "danger")

    return redirect(url_for("academic.enrollment"))

# ====================================================================
# 2. ATTENDANCE CONSOLE
# ====================================================================

@academic_bp.route("/attendance", methods=["GET"])
@login_required
def attendance():
    """Renders the interactive glass attendance console."""
    requested_course = request.args.get("course_code", "").strip()
    selected_date = request.args.get("att_date", date.today().strftime("%Y-%m-%d"))

    courses = []
    roster = []
    selected_course = ""
    try:
        courses = get_authorized_courses()
        valid_codes = {c["course_code"] for c in courses}

        if requested_course:
            if requested_course in valid_codes:
                selected_course = requested_course
                session["faculty_active_course"] = selected_course
            else:
                flash(f"Access Denied: Course '{requested_course}' is not assigned to your faculty account.", "danger")
        elif session.get("faculty_active_course") in valid_codes:
            selected_course = session["faculty_active_course"]
        elif courses:
            selected_course = courses[0]["course_code"]

        if selected_course:
            roster = query_db(
                "SELECT e.enrollment_id, s.student_id, s.full_name, s.photo_path, "
                "COALESCE(a.status, 'Present') AS current_status, a.attendance_id "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id AND a.att_date = %s "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_date, selected_course),
            ) or []
    except Exception as e:
        flash(f"Error loading attendance console: {e}", "danger")

    return render_template(
        "attendance.html",
        courses=courses,
        selected_course=selected_course,
        selected_date=selected_date,
        roster=roster
    )

@academic_bp.route("/attendance/save", methods=["POST"])
@login_required
def save_attendance():
    """Saves bulk attendance records in a single atomic batch UPSERT transaction."""
    course_code = request.form.get("course_code", "").strip()
    att_date = request.form.get("att_date", "").strip()

    if not course_code or not att_date:
        flash("Course and Date are required to log attendance.", "danger")
        return redirect(url_for("academic.attendance"))

    if not is_course_authorized(course_code):
        flash(f"Access Denied: You are not authorized to save attendance for '{course_code}'.", "danger")
        return redirect(url_for("academic.attendance"))

    # Parse student statuses from form and verify enrollment IDs belong to this course
    enrollment_ids = request.form.getlist("enrollment_id")
    if not enrollment_ids:
        flash("No enrolled students found for the selected course.", "warning")
        return redirect(url_for("academic.attendance", course_code=course_code, att_date=att_date))

    try:
        allowed_eids = {
            r["enrollment_id"] for r in (
                query_db("SELECT enrollment_id FROM Enrollment WHERE course_code = %s", (course_code,)) or []
            )
        }
        batch_rows = [
            (int(eid), att_date, "Present" if request.form.get(f"status_{eid}") == "Present" else "Absent")
            for eid in enrollment_ids
            if eid.isdigit() and int(eid) in allowed_eids
        ]
        if not batch_rows:
            flash("No valid enrolled students matched the selected course.", "warning")
            return redirect(url_for("academic.attendance", course_code=course_code, att_date=att_date))

        execute_batch(
            "INSERT INTO Attendance (enrollment_id, att_date, status) "
            "VALUES (%s, %s, %s) "
            "ON DUPLICATE KEY UPDATE status = VALUES(status)",
            batch_rows
        )
        flash(f"Successfully recorded attendance for {len(batch_rows)} student(s) on {att_date}.", "success")
    except Error as e:
        flash(f"Error saving attendance: {e.msg}", "danger")

    return redirect(url_for("academic.attendance", course_code=course_code, att_date=att_date))

# ====================================================================
# 3. MARKS ENTRY CONSOLE
# ====================================================================

@academic_bp.route("/marks", methods=["GET"])
@login_required
def marks():
    """Renders the examination marks entry portal."""
    requested_course = request.args.get("course_code", "").strip()
    selected_exam = request.args.get("exam_type", "Midterm")

    courses = []
    roster = []
    selected_course = ""
    try:
        courses = get_authorized_courses()
        valid_codes = {c["course_code"] for c in courses}

        if requested_course:
            if requested_course in valid_codes:
                selected_course = requested_course
                session["faculty_active_course"] = selected_course
            else:
                flash(f"Access Denied: Course '{requested_course}' is not assigned to your faculty account.", "danger")
        elif session.get("faculty_active_course") in valid_codes:
            selected_course = session["faculty_active_course"]
        elif courses:
            selected_course = courses[0]["course_code"]

        if selected_course and selected_exam:
            roster = query_db(
                "SELECT e.enrollment_id, s.student_id, s.full_name, s.photo_path, "
                "m.mark_id, m.score "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id AND m.exam_type = %s "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_exam, selected_course),
            ) or []
    except Exception as e:
        flash(f"Error loading marks console: {e}", "danger")

    return render_template(
        "marks.html",
        courses=courses,
        selected_course=selected_course,
        selected_exam=selected_exam,
        roster=roster
    )

@academic_bp.route("/marks/save", methods=["POST"])
@login_required
def save_marks():
    """
    Saves examination scores in a single atomic batch UPSERT transaction
    with real-time database trigger verification.
    """
    course_code = request.form.get("course_code", "").strip()
    exam_type = request.form.get("exam_type", "Midterm").strip()

    if not course_code or exam_type not in ("Midterm", "Final"):
        flash("Invalid course or exam type specified.", "danger")
        return redirect(url_for("academic.marks"))

    if not is_course_authorized(course_code):
        flash(f"Access Denied: You are not authorized to record marks for '{course_code}'.", "danger")
        return redirect(url_for("academic.marks"))

    enrollment_ids = request.form.getlist("enrollment_id")
    if not enrollment_ids:
        flash("No student records available to update.", "warning")
        return redirect(url_for("academic.marks", course_code=course_code, exam_type=exam_type))

    try:
        allowed_eids = {
            r["enrollment_id"] for r in (
                query_db("SELECT enrollment_id FROM Enrollment WHERE course_code = %s", (course_code,)) or []
            )
        }
        batch_rows = []
        for eid in enrollment_ids:
            if not eid.isdigit() or int(eid) not in allowed_eids:
                continue
            score_val = request.form.get(f"score_{eid}", "").strip()
            if score_val == "":
                continue
            batch_rows.append((int(eid), exam_type, float(score_val)))

        if batch_rows:
            execute_batch(
                "INSERT INTO Marks (enrollment_id, exam_type, score) "
                "VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE score = VALUES(score)",
                batch_rows
            )

        flash(f"Successfully recorded {exam_type} scores for {len(batch_rows)} student(s).", "success")
    except ValueError:
        flash("Scores must be valid numbers between 0.00 and 100.00.", "danger")
    except Error as e:
        if e.sqlstate == '45000':
            flash(f"Trigger Validation Error: {e.msg}", "danger")
        else:
            flash(f"Failed to record marks: {e.msg}", "danger")

    return redirect(url_for("academic.marks", course_code=course_code, exam_type=exam_type))
