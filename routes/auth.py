"""
Authentication Blueprint for EPICS SIS.
Manages user authentication, role-based access control (RBAC), and session tokens.
"""

from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash
from db import query_db

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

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
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "danger")
            return render_template("login.html")

        try:
            user = query_db(
                "SELECT user_id, username, password_hash, role FROM Users WHERE username = %s",
                (username,),
                one=True
            )

            if user and check_password_hash(user["password_hash"], password):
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
                return redirect(url_for("dashboard.index"))
            else:
                flash("Invalid username or password. Please verify your credentials.", "danger")
        except Exception as e:
            flash(f"Database connection error: {str(e)}. Ensure MySQL is running.", "danger")

    return render_template("login.html")

@auth_bp.route("/logout")
def logout():
    """Terminates session and redirects to login portal."""
    username = session.get("user")
    session.clear()
    flash(f"Session terminated safely. Have a great day, {username or 'User'}!", "info")
    return redirect(url_for("auth.login"))
