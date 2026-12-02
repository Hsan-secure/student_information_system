"""
Academic Operations Blueprint for EPICS SIS.
Encompasses course enrollment via stored procedures, interactive attendance console with
bulk upsert, and examination marks management with database trigger validations.
"""

from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from db import query_db, call_proc
from routes.auth import login_required, role_required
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
        enrollments = query_db(
            "SELECT e.enrollment_id, e.student_id, s.full_name, s.photo_path, "
            "e.course_code, c.title AS course_title, c.credits, e.semester, e.enrolled_at "
            "FROM Enrollment e "
            "JOIN Student s ON e.student_id = s.student_id "
            "JOIN Course c ON e.course_code = c.course_code "
            "ORDER BY e.enrolled_at DESC"
        ) or []

        students = query_db("SELECT student_id, full_name FROM Student ORDER BY full_name ASC") or []
        courses = query_db("SELECT course_code, title FROM Course ORDER BY course_code ASC") or []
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
    selected_course = request.args.get("course_code", "").strip()
    if selected_course:
        session["faculty_active_course"] = selected_course
    elif session.get("faculty_active_course"):
        selected_course = session["faculty_active_course"]
    selected_date = request.args.get("att_date", date.today().strftime("%Y-%m-%d"))

    courses = []
    roster = []
    try:
        courses = query_db("SELECT course_code, title FROM Course ORDER BY course_code ASC") or []

        if selected_course:
            # Fetch enrolled students along with their attendance status on the chosen date
            roster = query_db(
                "SELECT e.enrollment_id, s.student_id, s.full_name, s.photo_path, "
                "COALESCE(a.status, 'Present') AS current_status, a.attendance_id "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id AND a.att_date = %s "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_date, selected_course)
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
    """Saves bulk attendance records using atomic UPSERT (INSERT ... ON DUPLICATE KEY UPDATE)."""
    course_code = request.form.get("course_code", "").strip()
    att_date = request.form.get("att_date", "").strip()

    if not course_code or not att_date:
        flash("Course and Date are required to log attendance.", "danger")
        return redirect(url_for("academic.attendance"))

    # Parse student statuses from form
    enrollment_ids = request.form.getlist("enrollment_id")
    if not enrollment_ids:
        flash("No enrolled students found for the selected course.", "warning")
        return redirect(url_for("academic.attendance", course_code=course_code, att_date=att_date))

    saved_count = 0
    try:
        for eid in enrollment_ids:
            # Checkbox / switch logic: if checked -> Present, else -> Absent
            status = request.form.get(f"status_{eid}", "Absent")
            query_db(
                "INSERT INTO Attendance (enrollment_id, att_date, status) "
                "VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE status = VALUES(status)",
                (int(eid), att_date, status),
                commit=True
            )
            saved_count += 1

        flash(f"Successfully recorded attendance for {saved_count} student(s) on {att_date}.", "success")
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
    selected_course = request.args.get("course_code", "").strip()
    if selected_course:
        session["faculty_active_course"] = selected_course
    elif session.get("faculty_active_course"):
        selected_course = session["faculty_active_course"]
    selected_exam = request.args.get("exam_type", "Midterm")

    courses = []
    roster = []
    try:
        courses = query_db("SELECT course_code, title FROM Course ORDER BY course_code ASC") or []

        if selected_course and selected_exam:
            roster = query_db(
                "SELECT e.enrollment_id, s.student_id, s.full_name, s.photo_path, "
                "m.mark_id, m.score "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id AND m.exam_type = %s "
                "WHERE e.course_code = %s "
                "ORDER BY s.student_id ASC",
                (selected_exam, selected_course)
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
    Saves examination scores with real-time database trigger verification.
    Captures `trg_validate_marks_score_insert` / `update` exceptions.
    """
    course_code = request.form.get("course_code", "").strip()
    exam_type = request.form.get("exam_type", "Midterm").strip()

    if not course_code or exam_type not in ("Midterm", "Final"):
        flash("Invalid course or exam type specified.", "danger")
        return redirect(url_for("academic.marks"))

    enrollment_ids = request.form.getlist("enrollment_id")
    if not enrollment_ids:
        flash("No student records available to update.", "warning")
        return redirect(url_for("academic.marks", course_code=course_code, exam_type=exam_type))

    updated_count = 0
    try:
        for eid in enrollment_ids:
            score_val = request.form.get(f"score_{eid}", "").strip()
            if score_val == "":
                continue

            score = float(score_val)
            query_db(
                "INSERT INTO Marks (enrollment_id, exam_type, score) "
                "VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE score = VALUES(score)",
                (int(eid), exam_type, score),
                commit=True
            )
            updated_count += 1

        flash(f"Successfully recorded {exam_type} scores for {updated_count} student(s).", "success")
    except ValueError:
        flash("Scores must be valid numbers between 0.00 and 100.00.", "danger")
    except Error as e:
        if e.sqlstate == '45000':
            flash(f"Trigger Validation Error: {e.msg}", "danger")
        else:
            flash(f"Failed to record marks: {e.msg}", "danger")

    return redirect(url_for("academic.marks", course_code=course_code, exam_type=exam_type))
