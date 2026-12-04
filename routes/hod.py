"""
HOD (Head of Department) Executive Governance & Oversight Blueprint for MITS SIS.
Provides the supreme institutional command center where the HOD monitors and governs
all Students, Faculty/Staff accounts, Departments, Courses, Attendance, Grades,
Official ID Card verification status, and Live System Audit Logs.
"""

from io import StringIO
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, make_response, session
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
from mysql.connector import Error
from db import query_db, query_parallel
from routes.auth import login_required, role_required
from routes.students import compute_letter_grade, resolve_student_id_card

hod_bp = Blueprint("hod", __name__, url_prefix="/hod")


def _safe_float(val, default=0.0):
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _safe_int(val, default=0):
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _build_hod_overview_data(dept_filter=None, standing_filter="all"):
    """Collects unified institutional telemetry across departments, faculty, courses, students, and audit logs in parallel."""
    dept_sql = (
        "SELECT d.dept_id, d.dept_name, d.dept_head, "
        "COUNT(DISTINCT s.student_id) AS student_count, "
        "COUNT(DISTINCT c.course_code) AS course_count, "
        "COALESCE(ROUND((SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) / "
        "NULLIF(COUNT(a.attendance_id), 0)) * 100, 1), 0.0) AS avg_attendance_pct, "
        "COALESCE(ROUND(AVG(m.score), 1), 0.0) AS avg_score "
        "FROM Department d "
        "LEFT JOIN Student s ON d.dept_id = s.dept_id "
        "LEFT JOIN Course c ON d.dept_id = c.dept_id "
        "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
        "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
        "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id "
        "GROUP BY d.dept_id, d.dept_name, d.dept_head "
        "ORDER BY d.dept_name ASC"
    )
    staff_sql = (
        "SELECT user_id, username, role, COALESCE(is_registered, 1) AS is_registered, created_at "
        "FROM Users ORDER BY FIELD(role, 'HOD', 'Admin', 'Faculty'), username ASC"
    )
    courses_sql = (
        "SELECT c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, "
        "d.dept_name, d.dept_head, u.username AS faculty_name, "
        "COUNT(DISTINCT e.enrollment_id) AS enrolled_count, "
        "COUNT(DISTINCT a.att_date) AS sessions_conducted, "
        "COALESCE(ROUND((SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) / "
        "NULLIF(COUNT(a.attendance_id), 0)) * 100, 1), 0.0) AS avg_attendance_pct, "
        "COALESCE(ROUND(AVG(m.score), 1), 0.0) AS avg_score "
        "FROM Course c "
        "JOIN Department d ON c.dept_id = d.dept_id "
        "LEFT JOIN Users u ON c.faculty_user_id = u.user_id "
        "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
        "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
        "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id "
    )
    course_params = []
    if dept_filter:
        courses_sql += "WHERE c.dept_id = %s "
        course_params.append(int(dept_filter))
    courses_sql += "GROUP BY c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, d.dept_name, d.dept_head, u.username ORDER BY c.course_code ASC"

    stu_sql = (
        "SELECT s.student_id, s.full_name, s.email, s.phone, s.photo_path, "
        "s.id_card_path, s.id_card_back_path, s.dept_id, d.dept_name "
        "FROM Student s JOIN Department d ON s.dept_id = d.dept_id "
    )
    stu_params = []
    if dept_filter:
        stu_sql += "WHERE s.dept_id = %s "
        stu_params.append(int(dept_filter))
    stu_sql += "ORDER BY s.student_id ASC"

    enrollments_sql = (
        "SELECT e.enrollment_id, e.student_id, e.course_code, "
        "(SELECT COUNT(*) FROM Attendance a WHERE a.enrollment_id = e.enrollment_id) AS rec_sessions, "
        "(SELECT COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) "
        " FROM Attendance a WHERE a.enrollment_id = e.enrollment_id) AS att_sessions, "
        "(SELECT m.score FROM Marks m WHERE m.enrollment_id = e.enrollment_id AND m.exam_type = 'Midterm' LIMIT 1) AS mid_score, "
        "(SELECT m.score FROM Marks m WHERE m.enrollment_id = e.enrollment_id AND m.exam_type = 'Final' LIMIT 1) AS fin_score "
        "FROM Enrollment e"
    )
    audit_sql = (
        "SELECT log_id, action, table_name, record_id, details, performed_at "
        "FROM Audit_Log ORDER BY performed_at DESC LIMIT 20"
    )

    tasks = [
        (dept_sql, None, False),
        (staff_sql, None, False),
        (courses_sql, tuple(course_params) if course_params else None, False),
        (stu_sql, tuple(stu_params) if stu_params else None, False),
        (enrollments_sql, None, False),
        (audit_sql, None, False),
    ]
    if dept_filter:
        tasks.append((
            "SELECT e.course_code, COUNT(DISTINCT a.att_date) AS total_sessions "
            "FROM Attendance a JOIN Enrollment e ON a.enrollment_id = e.enrollment_id "
            "GROUP BY e.course_code",
            None,
            False,
        ))

    res = query_parallel(tasks)
    departments = res[0] or []
    staff_users = res[1] or []
    courses = res[2] or []
    raw_students = res[3] or []
    enrollments_all = res[4] or []
    audit_logs = res[5] or []

    if dept_filter:
        course_session_rows = res[6] or []
        course_sessions_map = {r["course_code"]: _safe_int(r["total_sessions"]) for r in course_session_rows}
    else:
        course_sessions_map = {c["course_code"]: _safe_int(c.get("sessions_conducted")) for c in courses}

    for d in departments:
        att = _safe_float(d.get("avg_attendance_pct"))
        stu_cnt = _safe_int(d.get("student_count"))
        if stu_cnt == 0:
            d["health_status"] = "Inactive"
            d["health_color"] = "secondary"
        elif att >= 75.0:
            d["health_status"] = "Optimal"
            d["health_color"] = "success"
        elif att >= 60.0:
            d["health_status"] = "Watch"
            d["health_color"] = "warning"
        else:
            d["health_status"] = "Critical"
            d["health_color"] = "danger"

    dept_heads_map = {
        (d.get("dept_head") or "").strip().lower(): d["dept_name"]
        for d in departments if d.get("dept_head")
    }
    for u in staff_users:
        uname_key = (u.get("username") or "").strip().lower()
        u["assigned_dept"] = dept_heads_map.get(uname_key, "All Departments" if u["role"] in ("HOD", "Admin") else "General Faculty")

    enr_by_student = {}
    for enr in enrollments_all:
        enr_by_student.setdefault(enr["student_id"], []).append(enr)

    students_roster = []
    at_risk_count = 0
    verified_id_count = 0
    att_sum = 0.0
    att_counted = 0
    score_sum = 0.0
    score_counted = 0

    for stu in raw_students:
        sid = stu["student_id"]
        stu_enrs = enr_by_student.get(sid, [])
        total_eff = 0
        total_att = 0
        course_scores = []

        for enr in stu_enrs:
            cc = enr["course_code"]
            eff = max(_safe_int(enr["rec_sessions"]), course_sessions_map.get(cc, 0))
            total_eff += eff
            total_att += _safe_int(enr["att_sessions"])

            mid = _safe_float(enr["mid_score"], None) if enr["mid_score"] is not None else None
            fin = _safe_float(enr["fin_score"], None) if enr["fin_score"] is not None else None
            if mid is not None and fin is not None:
                course_scores.append(round((0.40 * mid) + (0.60 * fin), 1))
            elif mid is not None:
                course_scores.append(round(mid, 1))
            elif fin is not None:
                course_scores.append(round(fin, 1))

        att_pct = round((total_att / total_eff) * 100.0, 1) if total_eff > 0 else 0.0
        avg_score = round(sum(course_scores) / len(course_scores), 1) if course_scores else None
        letter_grade = compute_letter_grade(avg_score)

        if total_eff > 0:
            att_sum += att_pct
            att_counted += 1
        if avg_score is not None:
            score_sum += avg_score
            score_counted += 1

        if total_eff == 0 and not stu_enrs:
            standing = "Unenrolled"
            status_color = "secondary"
        elif total_eff == 0:
            standing = "No Sessions Yet"
            status_color = "secondary"
        elif att_pct < 75.0:
            standing = "Attendance Alert"
            status_color = "danger"
            at_risk_count += 1
        elif avg_score is not None and avg_score < 50.0:
            standing = "Academic Warning"
            status_color = "warning"
            at_risk_count += 1
        elif avg_score is not None and avg_score >= 90.0:
            standing = "Top Scholar"
            status_color = "success"
        else:
            standing = "Good Standing"
            status_color = "success"

        id_front, _ = resolve_student_id_card(stu)
        has_id_card = bool(id_front)
        if has_id_card:
            verified_id_count += 1

        entry = {
            **stu,
            "enrolled_courses": len(stu_enrs),
            "attended_sessions": total_att,
            "total_sessions": total_eff,
            "attendance_pct": att_pct,
            "avg_score": avg_score,
            "letter_grade": letter_grade,
            "standing": standing,
            "status_color": status_color,
            "has_id_card": has_id_card
        }

        if standing_filter == "risk" and status_color not in ("danger", "warning"):
            continue
        elif standing_filter == "scholars" and standing != "Top Scholar":
            continue
        elif standing_filter == "pending_id" and has_id_card:
            continue

        students_roster.append(entry)

    kpis = {
        "total_departments": len(departments),
        "total_courses": len(courses),
        "total_students": len(raw_students),
        "total_staff": len(staff_users),
        "faculty_count": sum(1 for u in staff_users if u["role"] == "Faculty"),
        "avg_attendance": round(att_sum / att_counted, 1) if att_counted > 0 else 0.0,
        "avg_score": round(score_sum / score_counted, 1) if score_counted > 0 else 0.0,
        "at_risk_count": at_risk_count,
        "verified_id_count": verified_id_count
    }

    return {
        "kpis": kpis,
        "departments": departments,
        "staff_users": staff_users,
        "courses": courses,
        "students_roster": students_roster,
        "audit_logs": audit_logs
    }


@hod_bp.route("/login", methods=["GET", "POST"])
def hod_login():
    """
    Dedicated, isolated authentication gateway exclusively for the Head of Department (HOD).
    Enforces strict HOD role verification and redirects to the Executive Command Center.
    """
    if session.get("role") == "HOD":
        return redirect(url_for("hod.index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("HOD Username and Security Password are required.", "danger")
            return render_template("hod_login.html")

        try:
            user = query_db(
                "SELECT user_id, username, password_hash, role FROM Users WHERE username = %s",
                (username,),
                one=True
            )
            if user and check_password_hash(user["password_hash"], password):
                if user["role"] != "HOD":
                    flash("Access Denied: Only Head of Department (HOD) credentials are permitted on this gateway.", "danger")
                    return render_template("hod_login.html")

                session.clear()
                session.permanent = True
                session["user"] = user["username"]
                session["user_id"] = user["user_id"]
                session["role"] = user["role"]
                flash(f"Welcome, {user['username']}. HOD Master Governance Console active.", "success")
                return redirect(url_for("hod.index"))
            else:
                flash("Invalid HOD username or password.", "danger")
        except Exception as e:
            flash(f"Authentication error: {e}", "danger")

    return render_template("hod_login.html")


@hod_bp.route("/")
@login_required
@role_required(["HOD"])
def index():
    """Renders the HOD Executive Command Center with full oversight over students, faculty, departments & logs."""
    dept_filter = request.args.get("dept_id", "").strip()
    standing_filter = request.args.get("filter", "all").strip()

    try:
        data = _build_hod_overview_data(
            dept_filter=dept_filter if dept_filter.isdigit() else None,
            standing_filter=standing_filter
        )
    except Exception as e:
        flash(f"Error loading HOD Executive Command Center: {e}", "danger")
        data = {
            "kpis": {
                "total_departments": 0, "total_courses": 0, "total_students": 0,
                "total_staff": 0, "faculty_count": 0, "avg_attendance": 0.0,
                "avg_score": 0.0, "at_risk_count": 0, "verified_id_count": 0
            },
            "departments": [],
            "staff_users": [],
            "courses": [],
            "students_roster": [],
            "audit_logs": []
        }

    return render_template(
        "hod_dashboard.html",
        **data,
        dept_filter=dept_filter,
        standing_filter=standing_filter
    )


@hod_bp.route("/staff/add", methods=["POST"])
@login_required
@role_required(["HOD"])
def add_staff():
    """
    Allows the HOD to authorize/provision new Faculty, Admin, or HOD accounts.
    For Faculty, HOD can authorize them for self-registration (no initial password needed)
    and optionally assign a course immediately.
    """
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "Faculty").strip()
    course_code = request.form.get("course_code", "").strip().upper()
    require_self_reg = request.form.get("self_register") == "1"

    if not username:
        flash("Username is required to add a staff or faculty member.", "danger")
        return redirect(url_for("hod.index"))

    if role not in ("HOD", "Admin", "Faculty"):
        flash("Invalid role specified.", "danger")
        return redirect(url_for("hod.index"))

    is_pending_faculty = (role == "Faculty") and (require_self_reg or not password)
    if not is_pending_faculty and not password:
        flash("Password is required for Admin/HOD accounts or direct-password provisioning.", "danger")
        return redirect(url_for("hod.index"))

    try:
        pw_hash = "!PENDING_FACULTY_REGISTRATION!" if is_pending_faculty else generate_password_hash(password)
        is_reg_flag = 0 if is_pending_faculty else 1
        new_uid = query_db(
            "INSERT INTO Users (username, password_hash, role, is_registered) VALUES (%s, %s, %s, %s)",
            (username, pw_hash, role, is_reg_flag),
            commit=True
        )

        course_msg = ""
        if role == "Faculty" and course_code and new_uid:
            query_db(
                "UPDATE Course SET faculty_user_id = %s WHERE course_code = %s",
                (new_uid, course_code),
                commit=True,
            )
            course_msg = f" Assigned course {course_code}."

        if is_pending_faculty:
            flash(f"Faculty '{username}' added & authorized for registration on the main login page.{course_msg}", "success")
        else:
            flash(f"Staff account '{username}' created with {role} governance privileges.{course_msg}", "success")
    except Error as e:
        if e.errno == 1062:
            flash(f"Account '{username}' already exists.", "warning")
        else:
            flash(f"Failed to create staff account: {e.msg}", "danger")

    return redirect(url_for("hod.index"))


@hod_bp.route("/staff/role/<int:user_id>", methods=["POST"])
@login_required
@role_required(["HOD"])
def update_staff_role(user_id):
    """Allows the HOD to promote or reassign role clearance for any Faculty/Admin user."""
    new_role = request.form.get("role", "").strip()
    if new_role not in ("HOD", "Admin", "Faculty"):
        flash("Invalid role selection.", "danger")
        return redirect(url_for("hod.index"))

    if user_id == session.get("user_id") and new_role != "HOD":
        flash("You cannot demote your own active HOD governance session.", "warning")
        return redirect(url_for("hod.index"))

    try:
        query_db("UPDATE Users SET role = %s WHERE user_id = %s", (new_role, user_id), commit=True)
        flash("Staff role clearance updated successfully.", "success")
    except Error as e:
        flash(f"Role update failed: {e.msg}", "danger")

    return redirect(url_for("hod.index"))


@hod_bp.route("/staff/delete/<int:user_id>", methods=["POST"])
@login_required
@role_required(["HOD"])
def delete_staff(user_id):
    """Allows the HOD to revoke and remove a staff/faculty account."""
    if user_id == session.get("user_id"):
        flash("Cannot delete your own currently logged-in HOD account.", "warning")
        return redirect(url_for("hod.index"))

    try:
        query_db("DELETE FROM Users WHERE user_id = %s", (user_id,), commit=True)
        flash("Staff/Faculty account removed from governance roster.", "success")
    except Error as e:
        flash(f"Failed to delete account: {e.msg}", "danger")

    return redirect(url_for("hod.index"))


@hod_bp.route("/staff/reset-registration/<int:user_id>", methods=["POST"])
@login_required
@role_required(["HOD"])
def reset_faculty_registration(user_id):
    """Resets a faculty member back to first-time custom password setup mode."""
    try:
        query_db(
            "UPDATE Users SET password_hash = %s, is_registered = 0 WHERE user_id = %s AND role = 'Faculty'",
            ("!PENDING_FACULTY_REGISTRATION!", user_id),
            commit=True,
        )
        flash("Faculty reset to First-Time Custom Password setup mode.", "success")
    except Error as e:
        flash(f"Reset failed: {e.msg}", "danger")

    return redirect(url_for("hod.index"))


@hod_bp.route("/course/assign/<course_code>", methods=["POST"])
@login_required
@role_required(["HOD"])
def assign_course_faculty(course_code):
    """Allows the HOD to assign or reassign a Faculty owner for any course."""
    faculty_user_id = request.form.get("faculty_user_id", "").strip()
    fac_val = int(faculty_user_id) if faculty_user_id.isdigit() else None
    try:
        query_db(
            "UPDATE Course SET faculty_user_id = %s WHERE course_code = %s",
            (fac_val, course_code),
            commit=True,
        )
        flash(f"Course '{course_code}' faculty assignment updated successfully.", "success")
    except Error as e:
        flash(f"Course assignment failed: {e.msg}", "danger")

    return redirect(url_for("hod.index"))


@hod_bp.route("/export")
@login_required
@role_required(["HOD"])
def export_executive_report():
    """Exports the complete HOD institutional surveillance roster as a CSV report."""
    dept_filter = request.args.get("dept_id", "").strip()
    data = _build_hod_overview_data(dept_filter=dept_filter if dept_filter.isdigit() else None)
    rows = []
    for s in data["students_roster"]:
        rows.append({
            "Student PIN": s["student_id"],
            "Full Name": s["full_name"],
            "Email": s["email"],
            "Department": s["dept_name"],
            "Enrolled Courses": s["enrolled_courses"],
            "Sessions Attended": f"{s['attended_sessions']}/{s['total_sessions']}",
            "Attendance %": s["attendance_pct"],
            "Avg Score": s["avg_score"] if s["avg_score"] is not None else "N/A",
            "Letter Grade": s["letter_grade"],
            "Standing": s["standing"],
            "Physical ID Card": "Verified" if s["has_id_card"] else "Pending"
        })

    df = pd.DataFrame(rows) if rows else pd.DataFrame(
        columns=["Student PIN", "Full Name", "Email", "Department", "Enrolled Courses",
                 "Sessions Attended", "Attendance %", "Avg Score", "Letter Grade", "Standing", "Physical ID Card"]
    )
    buf = StringIO()
    df.to_csv(buf, index=False)

    response = make_response(buf.getvalue())
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    response.headers["Content-Disposition"] = f"attachment; filename=HOD_Executive_Surveillance_{timestamp}.csv"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response
