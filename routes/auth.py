"""
Authentication Blueprint for EPICS SIS.
Manages user authentication, role-based access control (RBAC), and session tokens.
"""

import logging
import time
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash, generate_password_hash
from mysql.connector import Error
from db import query_db, query_parallel, LOGIN_FACULTY_SQL

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.after_request
def _disable_auth_page_cache(response):
    """Prevent browser/bfcache from showing stale registration/login state."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def is_privileged_staff():
    """Returns True for HOD and Admin roles, who retain full institutional oversight."""
    return session.get("role") in ("Admin", "HOD")


def get_authorized_courses(user_id=None, role=None):
    """
    Returns courses accessible to the current user.
    Admin & HOD see all courses; Faculty see strictly courses assigned to their user_id.
    """
    uid = user_id if user_id is not None else session.get("user_id")
    effective_role = role if role is not None else session.get("role")

    all_courses = query_db(
        "SELECT c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, "
        "d.dept_name, u.username AS faculty_name, COUNT(DISTINCT e.enrollment_id) AS enrolled_count "
        "FROM Course c "
        "JOIN Department d ON c.dept_id = d.dept_id "
        "LEFT JOIN Users u ON c.faculty_user_id = u.user_id "
        "LEFT JOIN Enrollment e ON c.course_code = e.course_code "
        "GROUP BY c.course_code, c.title, c.credits, c.dept_id, c.faculty_user_id, d.dept_name, u.username "
        "ORDER BY c.course_code ASC"
    ) or []

    if effective_role in ("Admin", "HOD"):
        return all_courses
    if effective_role == "Faculty":
        return [c for c in all_courses if uid is not None and c.get("faculty_user_id") == uid]
    return []


def is_course_authorized(course_code):
    """Checks whether the logged-in user can view or modify a specific course."""
    if not course_code:
        return False
    if is_privileged_staff():
        return True
    code_up = course_code.strip().upper()
    return any((c.get("course_code") or "").upper() == code_up for c in get_authorized_courses())


def get_authorized_student_ids():
    """
    Returns None for Admin/HOD (unrestricted access), or a set of student_ids
    enrolled in at least one course owned by the current Faculty user.
    """
    if is_privileged_staff():
        return None
    uid = session.get("user_id")
    if not uid:
        return set()
    rows = query_db(
        "SELECT DISTINCT e.student_id "
        "FROM Enrollment e "
        "JOIN Course c ON e.course_code = c.course_code "
        "WHERE c.faculty_user_id = %s",
        (uid,)
    ) or []
    return {r["student_id"] for r in rows}


def _fetch_login_faculty_context():
    """Fetches all HOD-added faculty accounts (pending first-time setup and registered) via single query with retry."""
    last_exc = None
    for attempt in range(2):
        try:
            all_faculties = query_db(LOGIN_FACULTY_SQL) or []
            registered_faculties = [f for f in all_faculties if f.get("is_registered")]
            pending_faculties = [f for f in all_faculties if not f.get("is_registered")]
            return all_faculties, registered_faculties, pending_faculties, []
        except Exception as exc:
            last_exc = exc
            logger.warning(f"Login faculty query attempt {attempt + 1} failed: {exc}")
            if attempt == 0:
                time.sleep(0.25)
    logger.warning(f"Returning empty faculty list after retries: {last_exc}")
    return [], [], [], []


def login_required(f):
    """Decorator ensuring that only authenticated users can access the endpoint."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            flash("Please sign in to access this resource.", "warning")
            return redirect(url_for("auth.login", next=request.url))
        return f(*args, **kwargs)
    return decorated_function

def role_required(allowed_roles):
    """Decorator restricting endpoint access to specific user roles (HOD has supreme master clearance)."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if "user" not in session:
                flash("Please sign in to access this portal.", "warning")
                return redirect(url_for("auth.login", next=request.url))
            user_role = session.get("role")
            if user_role != "HOD" and user_role not in allowed_roles:
                flash(f"Access Denied: Your account role ({user_role}) lacks permission for this action.", "danger")
                return redirect(url_for("dashboard.index"))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Renders 3D Glassmorphic Login portal and validates credentials."""
    if "user" in session:
        if session.get("role") == "HOD":
            return redirect(url_for("hod.index"))
        if session.get("role") == "Faculty":
            return redirect(url_for("faculty.index"))
        return redirect(url_for("dashboard.index"))

    active_tab = request.args.get("tab", "staff")
    preselected_faculty = (
        request.args.get("registered")
        or request.args.get("pending")
        or ""
    ).strip()

    if request.method == "POST":
        login_portal = request.form.get("login_portal", "staff").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if login_portal == "faculty":
            active_tab = "faculty"

        if not username or not password:
            flash("Username and password are required.", "danger")
            all_fac, reg_fac, pend_fac, un_courses = _fetch_login_faculty_context()
            return render_template(
                "login.html",
                all_faculties=all_fac,
                registered_faculties=reg_fac,
                pending_faculties=pend_fac,
                unassigned_courses=un_courses,
                active_tab=active_tab,
                preselected_faculty=username or preselected_faculty,
            )

        try:
            user = query_db(
                "SELECT user_id, username, password_hash, role, COALESCE(is_registered, 1) AS is_registered "
                "FROM Users WHERE username = %s",
                (username,),
                one=True
            )

            if user and user["role"] == "Faculty" and (
                user.get("password_hash") == "!PENDING_FACULTY_REGISTRATION!"
                or not user.get("is_registered", 1)
            ):
                flash(
                    f"First-time login for '{user['username']}': please enter and re-enter a custom password to register and continue.",
                    "info"
                )
                return redirect(url_for("auth.login", tab="faculty", pending=user["username"]))

            if login_portal == "faculty" and user and user["role"] != "Faculty":
                flash("Please use the Admin & Staff tab for Admin/HOD accounts.", "warning")
            elif user and check_password_hash(user["password_hash"], password):
                session.clear()
                session.permanent = True
                session["user"] = user["username"]
                session["user_id"] = user["user_id"]
                session["role"] = user["role"]

                flash(f"Welcome back, {user['username']}! Logged in as {user['role']}.", "success")
                next_page = request.args.get("next")
                if next_page and next_page.startswith("/"):
                    return redirect(next_page)
                if user["role"] == "HOD":
                    return redirect(url_for("hod.index"))
                if user["role"] == "Faculty":
                    return redirect(url_for("faculty.index"))
                return redirect(url_for("dashboard.index"))
            else:
                flash("Invalid username or password. Please verify your credentials.", "danger")
                preselected_faculty = username if login_portal == "faculty" else preselected_faculty
        except Exception as e:
            flash(f"Database connection error: {str(e)}. Ensure MySQL is running.", "danger")

    all_faculties, registered_faculties, pending_faculties, unassigned_courses = _fetch_login_faculty_context()
    return render_template(
        "login.html",
        all_faculties=all_faculties,
        registered_faculties=registered_faculties,
        pending_faculties=pending_faculties,
        unassigned_courses=unassigned_courses,
        active_tab=active_tab,
        preselected_faculty=preselected_faculty,
    )


@auth_bp.route("/faculty/register", methods=["POST"])
def faculty_register():
    """
    Sets custom password on first-time login strictly for HOD-added Faculty accounts,
    logs them directly into their session, and redirects straight to their assigned course.
    """
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")
    course_code = request.form.get("course_code", "").strip().upper()

    if not username or len(username) < 2 or len(username) > 60:
        flash("Please choose your HOD-approved faculty name.", "danger")
        return redirect(url_for("auth.login", tab="faculty"))

    if not password or len(password) < 6:
        flash("Custom password must be at least 6 characters long.", "danger")
        return redirect(url_for("auth.login", tab="faculty", pending=username))

    if password != confirm_password:
        flash("Password and re-entered confirmation password do not match.", "danger")
        return redirect(url_for("auth.login", tab="faculty", pending=username))

    try:
        existing = query_db(
            "SELECT user_id, username, role, password_hash, COALESCE(is_registered, 1) AS is_registered "
            "FROM Users WHERE LOWER(username) = LOWER(%s)",
            (username,),
            one=True,
        )
        if not existing or existing.get("role") != "Faculty":
            flash(
                f"Access Denied: '{username}' has not been added by the HOD. Only HOD-added faculty members can register an account.",
                "danger"
            )
            return redirect(url_for("auth.login", tab="faculty"))

        has_saved_pw = (
            existing.get("password_hash") not in (None, "", "!PENDING_FACULTY_REGISTRATION!")
        )
        if existing.get("is_registered", 1) or has_saved_pw:
            if not existing.get("is_registered", 1):
                query_db(
                    "UPDATE Users SET is_registered = 1 WHERE user_id = %s",
                    (existing["user_id"],),
                    commit=True,
                )
            flash(
                f"Faculty account '{existing['username']}' is already registered with a saved password. "
                "Please sign in below, or contact the Admin if you need a password reset.",
                "warning",
            )
            return redirect(url_for("auth.login", tab="faculty", registered=existing["username"]))

        uid = existing["user_id"]
        canonical_name = existing["username"]
        query_db(
            "UPDATE Users SET password_hash = %s, is_registered = 1 WHERE user_id = %s",
            (generate_password_hash(password), uid),
            commit=True,
        )

        assigned_note = ""
        if course_code:
            course_row = query_db(
                "SELECT course_code, faculty_user_id FROM Course WHERE course_code = %s",
                (course_code,),
                one=True,
            )
            if course_row and course_row.get("faculty_user_id") is None:
                query_db(
                    "UPDATE Course SET faculty_user_id = %s WHERE course_code = %s AND faculty_user_id IS NULL",
                    (uid, course_code),
                    commit=True,
                )
                assigned_note = f" Assigned course {course_code}."

        try:
            query_db(
                "INSERT INTO Audit_Log (action, table_name, record_id, details) VALUES (%s, %s, %s, %s)",
                ("REGISTER", "Users", str(uid), f"HOD-approved Faculty completed first-time password registration: {canonical_name}.{assigned_note}"),
                commit=True,
            )
        except Exception:
            pass

        # Continue directly into the faculty session on first-time registration
        session.clear()
        session.permanent = True
        session["user"] = canonical_name
        session["user_id"] = uid
        session["role"] = "Faculty"
        flash(f"Welcome, {canonical_name}! Your custom password has been registered and saved for future logins.{assigned_note}", "success")
        return redirect(url_for("faculty.index"))
    except Error as e:
        flash(f"Registration failed: {e.msg}", "danger")
    except Exception as e:
        flash(f"Registration error: {e}", "danger")

    return redirect(url_for("auth.login", tab="faculty"))

@auth_bp.route("/logout")
def logout():
    """Terminates session and redirects to login portal."""
    username = session.get("user")
    session.clear()
    flash(f"Session terminated safely. Have a great day, {username or 'User'}!", "info")
    return redirect(url_for("auth.login"))
