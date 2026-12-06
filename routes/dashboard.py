"""
Dashboard Blueprint for EPICS SIS.
Renders the Asymmetric Bento Grid, KPI metrics, Chart.js telemetry,
live audit activity feed, and instant global search API.
"""

from flask import Blueprint, render_template, jsonify, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash
from db import query_db, query_parallel, LOGIN_FACULTY_SQL
from routes.auth import login_required, is_privileged_staff, get_authorized_courses, get_authorized_student_ids

dashboard_bp = Blueprint("dashboard", __name__)

_DEPT_DIST_SQL = (
    "SELECT d.dept_name, COUNT(s.student_id) AS count "
    "FROM Department d "
    "LEFT JOIN Student s ON d.dept_id = s.dept_id "
    "GROUP BY d.dept_id, d.dept_name ORDER BY count DESC"
)
_COURSE_MARKS_SQL = (
    "SELECT c.course_code, c.title, ROUND(AVG(m.score), 1) AS avg_score "
    "FROM Course c "
    "JOIN Enrollment e ON c.course_code = e.course_code "
    "JOIN Marks m ON e.enrollment_id = m.enrollment_id "
    "GROUP BY c.course_code, c.title "
    "ORDER BY avg_score DESC LIMIT 8"
)
_ATT_TREND_SQL = (
    "SELECT DATE_FORMAT(att_date, '%Y-%m-%d') AS session_date, "
    "ROUND((SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / COUNT(*)) * 100, 1) AS rate "
    "FROM Attendance "
    "GROUP BY att_date ORDER BY att_date ASC LIMIT 12"
)


def _format_charts_payload(dept_data, course_marks, attendance_trend):
    return {
        "dept_distribution": {
            "labels": [d["dept_name"] for d in (dept_data or [])],
            "data": [d["count"] for d in (dept_data or [])]
        },
        "course_performance": {
            "labels": [c["course_code"] for c in (course_marks or [])],
            "tooltips": [c["title"] for c in (course_marks or [])],
            "data": [float(c["avg_score"]) for c in (course_marks or [])]
        },
        "attendance_trend": {
            "labels": [a["session_date"] for a in (attendance_trend or [])],
            "data": [float(a["rate"]) for a in (attendance_trend or [])]
        }
    }


def _build_charts_payload():
    """Collects Chart.js telemetry payload in parallel."""
    dept_data, course_marks, attendance_trend = query_parallel([
        (_DEPT_DIST_SQL, None, False),
        (_COURSE_MARKS_SQL, None, False),
        (_ATT_TREND_SQL, None, False),
    ])
    return _format_charts_payload(dept_data, course_marks, attendance_trend)


@dashboard_bp.route("/")
@login_required
def index():
    """Renders the central Bento Grid SaaS Dashboard."""
    try:
        kpi_sql = (
            "SELECT "
            "(SELECT COUNT(*) FROM Student) AS total_students, "
            "(SELECT COUNT(*) FROM Course) AS total_courses, "
            "(SELECT COUNT(*) FROM Department) AS total_depts, "
            "COALESCE((SELECT ROUND((SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) / "
            "NULLIF(COUNT(*), 0)) * 100, 1) FROM Attendance), 0.0) AS avg_attendance"
        )
        audit_sql = (
            "SELECT log_id, action, table_name, record_id, details, performed_at "
            "FROM Audit_Log ORDER BY performed_at DESC LIMIT 8"
        )

        kpi_row, audit_logs, dept_data, course_marks, attendance_trend = query_parallel([
            (kpi_sql, None, True),
            (audit_sql, None, False),
            (_DEPT_DIST_SQL, None, False),
            (_COURSE_MARKS_SQL, None, False),
            (_ATT_TREND_SQL, None, False),
        ])

        kpi_row = kpi_row or {}
        audit_logs = audit_logs or []
        dept_summary = [
            {"dept_name": d["dept_name"], "student_count": d["count"]}
            for d in (dept_data or [])[:5]
        ]

        kpis = {
            "total_students": kpi_row.get("total_students", 0),
            "total_courses": kpi_row.get("total_courses", 0),
            "total_depts": kpi_row.get("total_depts", 0),
            "avg_attendance": kpi_row.get("avg_attendance", 0.0)
        }

        initial_charts = _format_charts_payload(dept_data, course_marks, attendance_trend)

    except Exception:
        kpis = {"total_students": 0, "total_courses": 0, "total_depts": 0, "avg_attendance": 0.0}
        audit_logs = []
        dept_summary = []
        initial_charts = {
            "dept_distribution": {"labels": [], "data": []},
            "course_performance": {"labels": [], "tooltips": [], "data": []},
            "attendance_trend": {"labels": [], "data": []}
        }

    admin_faculties = []
    if session.get("role") == "Admin":
        try:
            admin_faculties = query_db(LOGIN_FACULTY_SQL) or []
        except Exception:
            admin_faculties = []

    return render_template(
        "dashboard.html",
        kpis=kpis,
        audit_logs=audit_logs,
        dept_summary=dept_summary,
        initial_charts=initial_charts,
        admin_faculties=admin_faculties,
    )


@dashboard_bp.route("/admin/faculty-passwords")
@login_required
def admin_faculty_passwords():
    """
    Strictly Admin-only dedicated console to inspect faculty credential status
    and reset/update registered faculty passwords.
    """
    if session.get("role") != "Admin":
        flash("Access Denied: Only the System Admin can manage faculty password resets.", "danger")
        return redirect(url_for("dashboard.index"))

    admin_faculties = []
    reset_logs = []
    try:
        admin_faculties, reset_logs = query_parallel([
            (LOGIN_FACULTY_SQL, None, False),
            (
                "SELECT log_id, action, table_name, record_id, details, performed_at "
                "FROM Audit_Log WHERE table_name = 'Users' AND action IN ('REGISTER', 'ADMIN_RESET') "
                "ORDER BY performed_at DESC LIMIT 15",
                None,
                False,
            ),
        ])
    except Exception:
        admin_faculties = []
        reset_logs = []

    return render_template(
        "admin_passwords.html",
        admin_faculties=admin_faculties or [],
        reset_logs=reset_logs or [],
    )


@dashboard_bp.route("/admin/faculty/reset-password/<int:user_id>", methods=["POST"])
@login_required
def admin_reset_faculty_password(user_id):
    """
    Strictly Admin-only endpoint to reset a registered faculty password:
    either setting a new password directly or resetting back to First-Time Setup mode.
    """
    if session.get("role") != "Admin":
        flash("Access Denied: Only the System Admin can reset faculty passwords.", "danger")
        return redirect(url_for("dashboard.index"))

    return_target = (
        url_for("dashboard.admin_faculty_passwords")
        if request.form.get("return_to") == "admin_passwords"
        else url_for("dashboard.index")
    )
    reset_mode = request.form.get("reset_mode", "first_time").strip()
    new_password = request.form.get("new_password", "")

    try:
        fac = query_db(
            "SELECT user_id, username, role FROM Users WHERE user_id = %s AND role = 'Faculty'",
            (user_id,),
            one=True,
        )
        if not fac:
            flash("Faculty account not found.", "warning")
            return redirect(return_target)

        if reset_mode == "set_password":
            if not new_password or len(new_password) < 6:
                flash(
                    f"New password for '{fac['username']}' must be at least 6 characters long.",
                    "warning",
                )
                return redirect(return_target)
            query_db(
                "UPDATE Users SET password_hash = %s, is_registered = 1 WHERE user_id = %s AND role = 'Faculty'",
                (generate_password_hash(new_password), user_id),
                commit=True,
            )
            detail = f"Admin '{session.get('user')}' set a new password for faculty '{fac['username']}'."
            msg = f"Updated password permanently for '{fac['username']}'. They can sign in immediately with the new password."
        else:
            query_db(
                "UPDATE Users SET password_hash = %s, is_registered = 0 WHERE user_id = %s AND role = 'Faculty'",
                ("!PENDING_FACULTY_REGISTRATION!", user_id),
                commit=True,
            )
            detail = f"Admin '{session.get('user')}' reset '{fac['username']}' back to First-Time Setup."
            msg = f"Reset '{fac['username']}' to First-Time Setup. They can set a new custom password on next login."

        try:
            query_db(
                "INSERT INTO Audit_Log (action, table_name, record_id, details) VALUES (%s, %s, %s, %s)",
                ("ADMIN_RESET", "Users", str(user_id), detail),
                commit=True,
            )
        except Exception:
            pass

        flash(msg, "success")
    except Exception as exc:
        flash(f"Faculty password reset failed: {exc}", "danger")

    return redirect(return_target)

@dashboard_bp.route("/api/dashboard-charts")
@login_required
def dashboard_charts_api():
    """Returns serialized telemetry data for dynamic Chart.js rendering."""
    try:
        return jsonify(_build_charts_payload())
    except Exception as e:
        return jsonify({
            "status": "fallback",
            "message": str(e),
            "dept_distribution": {"labels": [], "data": []},
            "course_performance": {"labels": [], "data": []},
            "attendance_trend": {"labels": [], "data": []}
        }), 200

@dashboard_bp.route("/api/global-search")
@login_required
def global_search_api():
    """Provides rapid fuzzy search across Students, Courses, and Departments."""
    query = request.args.get("q", "").strip()
    if not query or len(query) < 2:
        return jsonify({"results": []})

    param = f"%{query}%"
    results = []

    try:
        students, courses, departments = query_parallel([
            (
                "SELECT student_id, full_name, email FROM Student "
                "WHERE student_id LIKE %s OR full_name LIKE %s OR email LIKE %s LIMIT 5",
                (param, param, param),
                False,
            ),
            (
                "SELECT course_code, title, credits FROM Course "
                "WHERE course_code LIKE %s OR title LIKE %s LIMIT 5",
                (param, param),
                False,
            ),
            (
                "SELECT dept_id, dept_name, dept_head FROM Department "
                "WHERE dept_name LIKE %s OR dept_head LIKE %s LIMIT 3",
                (param, param),
                False,
            ),
        ])

        allowed_sids = get_authorized_student_ids()
        allowed_codes = None if is_privileged_staff() else {c["course_code"] for c in get_authorized_courses()}

        for s in (students or []):
            if allowed_sids is not None and s["student_id"] not in allowed_sids:
                continue
            results.append({
                "category": "Student",
                "title": s["full_name"],
                "subtitle": f"ID: {s['student_id']} • {s['email']}",
                "url": f"/students/profile/{s['student_id']}"
            })

        for c in (courses or []):
            if allowed_codes is not None and c["course_code"] not in allowed_codes:
                continue
            results.append({
                "category": "Course",
                "title": f"{c['course_code']} - {c['title']}",
                "subtitle": f"{c['credits']} Academic Credits",
                "url": "/courses/"
            })

        for d in (departments or []):
            results.append({
                "category": "Department",
                "title": d["dept_name"],
                "subtitle": f"Head: {d['dept_head'] or 'N/A'}",
                "url": "/departments/"
            })

    except Exception:
        pass

    return jsonify({"results": results})
