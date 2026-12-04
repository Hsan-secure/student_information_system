"""
Reports and Institutional Analytics Blueprint for EPICS SIS.
Generates comprehensive academic marksheet, low-attendance alerts (<75%),
top performer leaderboards, and automated pandas-driven CSV exports.
"""

from io import StringIO
from flask import Blueprint, render_template, request, make_response, flash, redirect, url_for
import pandas as pd
from db import query_db, query_parallel
from routes.auth import login_required, is_privileged_staff, get_authorized_courses, is_course_authorized, get_authorized_student_ids
from routes.students import _fetch_student_academic_data

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")

_LOW_ATT_SQL = (
    "SELECT s.student_id, s.full_name, s.email, c.course_code, c.title AS course_title, "
    "COUNT(a.attendance_id) AS total_sessions, "
    "COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_sessions, "
    "ROUND((COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) / "
    "NULLIF(COUNT(a.attendance_id), 0)) * 100, 1) AS attendance_pct "
    "FROM Enrollment e "
    "JOIN Student s ON e.student_id = s.student_id "
    "JOIN Course c ON e.course_code = c.course_code "
    "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
    "GROUP BY s.student_id, s.full_name, s.email, c.course_code, c.title, e.enrollment_id "
    "HAVING total_sessions > 0 AND attendance_pct < 75.0 "
    "ORDER BY attendance_pct ASC"
)
_LEADERBOARD_SQL = (
    "SELECT s.student_id, s.full_name, d.dept_name, s.photo_path, "
    "COUNT(e.enrollment_id) AS courses_enrolled, "
    "ROUND(AVG( "
    "  CASE "
    "    WHEN m_mid.score IS NOT NULL AND m_fin.score IS NOT NULL THEN (m_mid.score * 0.40) + (m_fin.score * 0.60) "
    "    WHEN m_mid.score IS NOT NULL THEN m_mid.score "
    "    WHEN m_fin.score IS NOT NULL THEN m_fin.score "
    "    ELSE NULL "
    "  END "
    "), 2) AS gpa_score "
    "FROM Student s "
    "JOIN Department d ON s.dept_id = d.dept_id "
    "JOIN Enrollment e ON s.student_id = e.student_id "
    "LEFT JOIN Marks m_mid ON e.enrollment_id = m_mid.enrollment_id AND m_mid.exam_type = 'Midterm' "
    "LEFT JOIN Marks m_fin ON e.enrollment_id = m_fin.enrollment_id AND m_fin.exam_type = 'Final' "
    "GROUP BY s.student_id, s.full_name, d.dept_name, s.photo_path "
    "HAVING gpa_score > 0 "
    "ORDER BY gpa_score DESC LIMIT 15"
)
_DEPT_SUMMARY_SQL = (
    "SELECT d.dept_id, d.dept_name, d.dept_head, "
    "COUNT(DISTINCT s.student_id) AS student_count, "
    "COUNT(DISTINCT c.course_code) AS course_count, "
    "ROUND(AVG(m.score), 1) AS avg_mark "
    "FROM Department d "
    "LEFT JOIN Student s ON d.dept_id = s.dept_id "
    "LEFT JOIN Course c ON d.dept_id = c.dept_id "
    "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
    "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id "
    "GROUP BY d.dept_id, d.dept_name, d.dept_head "
    "ORDER BY d.dept_name ASC"
)


@reports_bp.route("/")
@login_required
def index():
    """Renders the comprehensive Reports & Analytics Intelligence Hub."""
    active_tab = request.args.get("tab", "low_attendance")
    selected_student = request.args.get("student_id", "")
    selected_course = request.args.get("course_code", "")

    students = []
    courses = []
    low_attendance_list = []
    leaderboard = []
    marksheet_records = []
    student_details = None
    course_attendance = []

    try:
        tasks = [
            ("SELECT student_id, full_name FROM Student ORDER BY full_name ASC", None, False),
            ("SELECT course_code, title FROM Course ORDER BY course_code ASC", None, False),
            (_LOW_ATT_SQL, None, False),
            (_LEADERBOARD_SQL, None, False),
            (_DEPT_SUMMARY_SQL, None, False),
        ]
        stu_idx = None
        course_idx = None
        if selected_student:
            stu_idx = len(tasks)
            tasks.append((
                "SELECT s.*, d.dept_name FROM Student s JOIN Department d ON s.dept_id = d.dept_id WHERE s.student_id = %s",
                (selected_student,),
                True,
            ))
        if selected_course:
            course_idx = len(tasks)
            tasks.append((
                "SELECT s.student_id, s.full_name, s.email, "
                "COUNT(a.attendance_id) AS total_classes, "
                "COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_classes, "
                "ROUND((COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) / "
                "NULLIF(COUNT(a.attendance_id), 0)) * 100, 1) AS attendance_pct "
                "FROM Enrollment e "
                "JOIN Student s ON e.student_id = s.student_id "
                "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
                "WHERE e.course_code = %s "
                "GROUP BY s.student_id, s.full_name, s.email, e.enrollment_id "
                "ORDER BY s.student_id ASC",
                (selected_course,),
                False,
            ))

        results = query_parallel(tasks)
        students = results[0] or []
        courses = results[1] or []
        low_attendance_list = results[2] or []
        leaderboard = results[3] or []
        departments_summary = results[4] or []

        if stu_idx is not None:
            student_details = results[stu_idx]
            if student_details:
                _, marksheet_records, _, _, _ = _fetch_student_academic_data(selected_student)
        if course_idx is not None:
            course_attendance = results[course_idx] or []

        if not is_privileged_staff():
            allowed_codes = {c["course_code"] for c in get_authorized_courses()}
            allowed_sids = get_authorized_student_ids() or set()
            courses = [c for c in courses if c.get("course_code") in allowed_codes]
            students = [s for s in students if s.get("student_id") in allowed_sids]
            low_attendance_list = [r for r in low_attendance_list if r.get("course_code") in allowed_codes]
            leaderboard = [l for l in leaderboard if l.get("student_id") in allowed_sids]
            if selected_course and selected_course not in allowed_codes:
                flash(f"Access Denied: Course '{selected_course}' is not assigned to your faculty account.", "danger")
                course_attendance = []
                selected_course = ""
            if selected_student:
                if selected_student not in allowed_sids:
                    flash(f"Access Denied: Student '{selected_student}' is not enrolled in your assigned course(s).", "danger")
                    student_details = None
                    marksheet_records = []
                else:
                    marksheet_records = [m for m in marksheet_records if m.get("course_code") in allowed_codes]
    except Exception as e:
        flash(f"Error loading analytics reports: {e}", "danger")
        departments_summary = []

    return render_template(
        "reports.html",
        active_tab=active_tab,
        students=students,
        courses=courses,
        selected_student=selected_student,
        selected_course=selected_course,
        student_details=student_details,
        marksheet_records=marksheet_records,
        low_attendance_list=low_attendance_list,
        leaderboard=leaderboard,
        course_attendance=course_attendance,
        departments_summary=departments_summary
    )

@reports_bp.route("/export/csv")
@login_required
def export_csv():
    """Generates and streams high-fidelity CSV files using pandas."""
    report_type = request.args.get("type", "low_attendance")
    filename = f"report_{report_type}.csv"
    data_records = []

    if report_type == "low_attendance":
        data_records = query_db(
            "SELECT s.student_id, s.full_name, s.email, c.course_code, c.title AS course_title, "
            "COUNT(a.attendance_id) AS total_sessions, "
            "COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS attended_sessions, "
            "ROUND((COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) / "
            "NULLIF(COUNT(a.attendance_id), 0)) * 100, 1) AS attendance_pct "
            "FROM Enrollment e "
            "JOIN Student s ON e.student_id = s.student_id "
            "JOIN Course c ON e.course_code = c.course_code "
            "LEFT JOIN Attendance a ON e.enrollment_id = a.enrollment_id "
            "GROUP BY s.student_id, s.full_name, s.email, c.course_code, c.title, e.enrollment_id "
            "HAVING total_sessions > 0 AND attendance_pct < 75.0 "
            "ORDER BY attendance_pct ASC"
        )
        filename = "low_attendance_alert_report.csv"

    elif report_type == "leaderboard":
        data_records = query_db(
            "SELECT s.student_id, s.full_name, d.dept_name, "
            "COUNT(e.enrollment_id) AS courses_enrolled, "
            "ROUND(AVG( "
            "  CASE "
            "    WHEN m_mid.score IS NOT NULL AND m_fin.score IS NOT NULL THEN (m_mid.score * 0.40) + (m_fin.score * 0.60) "
            "    WHEN m_mid.score IS NOT NULL THEN m_mid.score "
            "    WHEN m_fin.score IS NOT NULL THEN m_fin.score "
            "    ELSE NULL "
            "  END "
            "), 2) AS gpa_score "
            "FROM Student s "
            "JOIN Department d ON s.dept_id = d.dept_id "
            "JOIN Enrollment e ON s.student_id = e.student_id "
            "LEFT JOIN Marks m_mid ON e.enrollment_id = m_mid.enrollment_id AND m_mid.exam_type = 'Midterm' "
            "LEFT JOIN Marks m_fin ON e.enrollment_id = m_fin.enrollment_id AND m_fin.exam_type = 'Final' "
            "GROUP BY s.student_id, s.full_name, d.dept_name "
            "HAVING gpa_score > 0 "
            "ORDER BY gpa_score DESC"
        )
        filename = "academic_leaderboard.csv"

    elif report_type == "marksheet":
        student_id = request.args.get("student_id", "")
        if student_id:
            _, data_records, _, _, _ = _fetch_student_academic_data(student_id)
            filename = f"marksheet_{student_id}.csv"

    elif report_type == "departments":
        data_records = query_db(
            "SELECT d.dept_id, d.dept_name, d.dept_head, "
            "COUNT(DISTINCT s.student_id) AS student_count, "
            "COUNT(DISTINCT c.course_code) AS course_count, "
            "ROUND(AVG(m.score), 1) AS avg_mark "
            "FROM Department d "
            "LEFT JOIN Student s ON d.dept_id = s.dept_id "
            "LEFT JOIN Course c ON d.dept_id = c.dept_id "
            "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
            "LEFT JOIN Marks m ON e.enrollment_id = m.enrollment_id "
            "GROUP BY d.dept_id, d.dept_name, d.dept_head "
            "ORDER BY d.dept_name ASC"
        )
        filename = "departments_summary.csv"

    if not data_records:
        df = pd.DataFrame([{"Message": "No data found for the requested report."}])
    else:
        if not is_privileged_staff():
            allowed_codes = {c["course_code"] for c in get_authorized_courses()}
            allowed_sids = get_authorized_student_ids() or set()
            if report_type in ("low_attendance", "marksheet"):
                data_records = [r for r in data_records if r.get("course_code") in allowed_codes]
            elif report_type == "leaderboard":
                data_records = [r for r in data_records if r.get("student_id") in allowed_sids]
        df = pd.DataFrame(data_records) if data_records else pd.DataFrame([{"Message": "No authorized data available."}])

    # Convert to CSV string via pandas
    output = StringIO()
    df.to_csv(output, index=False, encoding="utf-8")
    csv_content = output.getvalue()

    response = make_response(csv_content)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response
