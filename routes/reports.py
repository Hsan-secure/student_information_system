"""
Reports and Institutional Analytics Blueprint for EPICS SIS.
Generates comprehensive academic marksheet, low-attendance alerts (<75%),
top performer leaderboards, and automated pandas-driven CSV exports.
"""

from io import StringIO
from flask import Blueprint, render_template, request, make_response, flash, redirect, url_for
import pandas as pd
from db import query_db, call_proc
from routes.auth import login_required
from routes.students import _fetch_student_academic_data

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")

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
        # Lists for filter dropdowns
        students = query_db("SELECT student_id, full_name FROM Student ORDER BY full_name ASC") or []
        courses = query_db("SELECT course_code, title FROM Course ORDER BY course_code ASC") or []

        # 1. Low Attendance Alert Report (< 75%)
        low_attendance_list = query_db(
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
        ) or []

        # 2. Top Performers Academic Leaderboard
        leaderboard = query_db(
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
        ) or []

        # 3. Individual Marksheet Data (if selected)
        if selected_student:
            student_details = query_db(
                "SELECT s.*, d.dept_name FROM Student s JOIN Department d ON s.dept_id = d.dept_id WHERE s.student_id = %s",
                (selected_student,),
                one=True
            )
            if student_details:
                _, marksheet_records, _, _, _ = _fetch_student_academic_data(selected_student)

        # 4. Course Attendance Roster
        if selected_course:
            course_attendance = query_db(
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
                (selected_course,)
            ) or []

        # 5. Department Summary
        departments_summary = query_db(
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
        ) or []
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
        df = pd.DataFrame(data_records)

    # Convert to CSV string via pandas
    output = StringIO()
    df.to_csv(output, index=False, encoding="utf-8")
    csv_content = output.getvalue()

    response = make_response(csv_content)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response
