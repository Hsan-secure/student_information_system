# EPICS SIS — Modern 3D Student Information System

An ultra-modern, production-grade **Student Information System (SIS)** engineered with **Python Flask**, **MySQL 8+**, **Three.js WebGL**, **Anime.js**, and an **Enterprise SaaS Design System**.

Designed specifically for enterprise SaaS workflows and high-impact academic defense vivas, EPICS SIS combines strict **Third Normal Form (3NF)** relational rigor, database triggers, and stored procedures with an interactive dashboard.

---

## 1. System Architecture & Tech Stack

- **Backend**: Python 3.11+, Flask (Application Factory & Blueprints), `mysql-connector-python` (Connection Pooling), `Flask-WTF` (CSRF Protection), `Werkzeug` (PBKDF2/scrypt password hashing), `pandas` (Validation & CSV Streaming), `Pillow` (Biometric Photo Verification, EXIF stripping, square-cropping).
- **Database Engine**: MySQL 8.0+ (`InnoDB`, `utf8mb4_unicode_ci`, 3NF Normalization, ACID Transactions, Stored Procedures, Constraints, and Audit Triggers).
- **Frontend Architecture**: Bootstrap 5, Bootstrap Icons, DataTables (BS5), Chart.js (Dark glass theme), SweetAlert2 (Glass modal theme).
- **3D & Motion Engine**:
  - **Three.js (WebGL)**: Real-time particle node network and floating academic polyhedra with cursor parallax and scroll depth.
  - **Anime.js**: Staggered cascade entrances, spring-physics numeric metric counters, magnetic CTA buttons, and SVG path drawing.
  - **CSS 3D Perspective**: Mouse-tracking tilt physics with dynamic radial cursor glare overlays.

---

## 2. Entity-Relationship (ER) Diagram (3NF)

```mermaid
erDiagram
    Department ||--o{ Course : "offers"
    Department ||--o{ Student : "belongs to"
    Student ||--o{ Enrollment : "registers"
    Course ||--o{ Enrollment : "contains"
    Enrollment ||--o{ Attendance : "logs"
    Enrollment ||--o{ Marks : "evaluates"
    Users ||--o{ Audit_Log : "triggers"

    Department {
        int dept_id PK "AUTO_INCREMENT"
        string dept_name UK "UNIQUE, NOT NULL"
        string dept_head "VARCHAR(100)"
        timestamp created_at
    }

    Course {
        string course_code PK "VARCHAR(20)"
        string title "VARCHAR(150), NOT NULL"
        int credits "CHECK (credits > 0)"
        int dept_id FK "REFERENCES Department(dept_id)"
        timestamp created_at
    }

    Student {
        string student_id PK "VARCHAR(30)"
        string full_name "VARCHAR(150), NOT NULL"
        string email UK "VARCHAR(150), UNIQUE, NOT NULL"
        string phone "VARCHAR(20)"
        date dob
        date enrollment_date
        int dept_id FK "REFERENCES Department(dept_id)"
        string photo_path "VARCHAR(255)"
        timestamp created_at
        timestamp updated_at
    }

    Enrollment {
        int enrollment_id PK "AUTO_INCREMENT"
        string student_id FK "REFERENCES Student(student_id) ON DELETE CASCADE"
        string course_code FK "REFERENCES Course(course_code) ON DELETE RESTRICT"
        string semester "VARCHAR(20), NOT NULL"
        timestamp enrolled_at
    }

    Attendance {
        int attendance_id PK "AUTO_INCREMENT"
        int enrollment_id FK "REFERENCES Enrollment(enrollment_id) ON DELETE CASCADE"
        date att_date "DATE, NOT NULL"
        enum status "Present, Absent"
        timestamp created_at
    }

    Marks {
        int mark_id PK "AUTO_INCREMENT"
        int enrollment_id FK "REFERENCES Enrollment(enrollment_id) ON DELETE CASCADE"
        enum exam_type "Midterm, Final"
        decimal score "CHECK (score >= 0 AND score <= 100)"
        timestamp recorded_at
    }

    Users {
        int user_id PK "AUTO_INCREMENT"
        string username UK "VARCHAR(80), UNIQUE"
        string password_hash "VARCHAR(255), NOT NULL"
        enum role "Admin, Faculty"
        timestamp created_at
    }

    Audit_Log {
        int log_id PK "AUTO_INCREMENT"
        string action "VARCHAR(20), NOT NULL"
        string table_name "VARCHAR(50), NOT NULL"
        string record_id "VARCHAR(50), NOT NULL"
        string details "VARCHAR(255)"
        timestamp performed_at
    }
```

---

## 3. Database Normalization Walkthrough (1NF -> 2NF -> 3NF)

Below is the concrete mathematical and logical proof demonstrating how the schema eliminates insertion, update, and deletion anomalies.

### Step 0: Unnormalized Form (UNF)
Consider a legacy flat spreadsheet tracking university records:
`R_UNF(student_id, student_name, student_email, dept_name, dept_head, courses_enrolled[course_code, title, credits, semester, midterm_score, final_score])`
- **Anomalies**:
  - Non-atomic multivalued attributes (`courses_enrolled` contains multiple course records per student row).
  - Massive data redundancy: Department head is repeated for every student in the department.

### Step 1: First Normal Form (1NF)
> **Definition**: A relation is in 1NF if and only if all attribute domains contain only atomic (indivisible) values, and there are no repeating groups.

We flatten multivalued groups and establish a composite candidate key:
`R_1NF(student_id, course_code, semester, student_name, student_email, dept_name, dept_head, title, credits, midterm_score, final_score)`
- Primary Key Candidate: `{student_id, course_code, semester}`
- **Anomalies Persisting**:
  - **Partial Dependency**: `student_name` and `student_email` depend solely on `{student_id}`, NOT the entire composite key `{student_id, course_code, semester}`.
  - `title` and `credits` depend solely on `{course_code}`.

### Step 2: Second Normal Form (2NF)
> **Definition**: A relation is in 2NF if it is in 1NF and every non-prime attribute is fully functionally dependent on the entire primary key (no partial dependencies on any candidate key).

We decompose `R_1NF` into separate relations based on full functional dependencies:
1. `Student(student_id, full_name, email, dept_name, dept_head)`
   - Functional Dependency: `student_id -> full_name, email, dept_name, dept_head` (Full dependency on PK).
2. `Course(course_code, title, credits, dept_name, dept_head)`
   - Functional Dependency: `course_code -> title, credits, dept_name, dept_head`.
3. `Enrollment(enrollment_id, student_id, course_code, semester)`
   - Functional Dependency: `{student_id, course_code, semester} -> enrollment_id`.
- **Anomalies Persisting**:
  - **Transitive Dependency**: In `Student`, `dept_head` is determined by `dept_name` (`student_id -> dept_name` and `dept_name -> dept_head`). If all students in a department graduate, deleting them accidentally deletes the department head.

### Step 3: Third Normal Form (3NF)
> **Definition**: A relation is in 3NF if it is in 2NF and there are no transitive functional dependencies (for every non-trivial dependency `X -> Y`, either `X` is a superkey or `Y` is a prime attribute).

We extract the transitive dependency `dept_id -> dept_name, dept_head` into its own relation:
1. `Department(dept_id, dept_name, dept_head)`
   - Dependencies: `dept_id -> dept_name, dept_head` (PK is superkey).
2. `Course(course_code, title, credits, dept_id)`
   - Dependencies: `course_code -> title, credits, dept_id` (dept_id is FK).
3. `Student(student_id, full_name, email, phone, dob, enrollment_date, dept_id, photo_path)`
   - Dependencies: `student_id -> ... , dept_id` (dept_id is FK).
4. `Enrollment(enrollment_id, student_id, course_code, semester)`
5. `Attendance(attendance_id, enrollment_id, att_date, status)`
6. `Marks(mark_id, enrollment_id, exam_type, score)`

**Result**: Zero insertion, update, or deletion anomalies. Modifying a department head requires updating exactly one row in `Department`.

---

## 4. Stored Procedures & Triggers Reference

### Stored Procedures
1. **`enroll_student(IN p_student_id, IN p_course_code, IN p_semester)`**:
   - Validates student existence and course existence in database.
   - Enrolls student into semester; raises custom SQLSTATE `'45000'` signal if duplicate enrollment is attempted.
   - Automatically writes record to `Audit_Log`.
2. **`attendance_percentage(IN p_student_id, IN p_course_code)`**:
   - Aggregates total conducted sessions, attended sessions (`Present`), and calculates accurate attendance percentage formatted to 2 decimals.
3. **`student_marksheet(IN p_student_id)`**:
   - Combines midterm (40% weight) and final (60% weight) exam marks across all enrolled courses.
   - Calculates weighted total and assigns collegiate letter grades (`A+`, `A`, `B`, `C`, `D`, `F`).
4. **`department_summary(IN p_dept_id)`**:
   - Produces institutional metrics: student headcount, accredited course offerings, average marks, and average attendance rate.

### Triggers
1. **`trg_prevent_duplicate_enrollment`**: `BEFORE INSERT ON Enrollment` — rejects duplicate enrollment attempts with descriptive SQLSTATE error message.
2. **`trg_validate_marks_score_insert` & `trg_validate_marks_score_update`**: `BEFORE INSERT / UPDATE ON Marks` — guarantees scores remain strictly within `0.00` to `100.00`.
3. **`trg_student_after_insert`, `trg_student_after_update`, `trg_student_after_delete`**: Automatic ledger audit logging on all Student profile modifications.

---

## 5. Quickstart & Installation Guide

### Prerequisites
- Python 3.10+
- MySQL 8.0+

### Step 1: Clone and Set Up Virtual Environment
```bash
# Navigate to the project directory
cd cyber

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

# Install production dependencies
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables
Copy `.env.example` to `.env` and fill in your MySQL credentials:
```ini
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_password
DB_NAME=sis_db
SECRET_KEY=your_generated_cryptographic_secret_key
FLASK_DEBUG=1
```

### Step 3: Run Setup & Initialize Admin
Run the interactive CLI setup script. This executes `schema.sql` (creating database, 3NF tables, triggers, and stored procedures) and prompts you to create the initial Admin account with secure password masking:
```bash
python setup_admin.py --init-db
```

### Step 4: Launch Web Application
```bash
python app.py
```
Open your browser and navigate to: **`http://localhost:5000`**

---

## 6. Live Viva Presentation & College Demo Script

Use this sequence of steps to demonstrate the technical depth of the project during an evaluation:

1. **The 3D Glassmorphic Experience**:
   - Open `http://localhost:5000/auth/login`. Show the Three.js WebGL particle background responding to mouse parallax.
   - Log in with the Admin credentials you created.
   - On the Dashboard, highlight the Asymmetric Bento Grid, 3D tilt perspective cards, spring-animated numeric counters, and Chart.js telemetry.
   - Toggle the Sun/Moon button to show the frosted alabaster Light Mode switch.
2. **Real Data Import Engine (Zero Dummy Data)**:
   - Navigate to the **Import Hub** (`/imports`).
   - Download the sample CSV templates directly from the UI.
   - Upload your real Departments, Courses, Students, and Enrollments CSV files. Show how pandas validates date formats, email syntax, and foreign key integrity.
   - Upload a bulk ZIP containing student photos named `<student_id>.jpg`. Show how Pillow verifies image headers, strips EXIF, square-crops, and updates student avatars.
3. **Trigger & Procedure Demonstration**:
   - Go to **Enrollment Manager** (`/academic/enrollment`). Attempt to enroll a student in the same course and semester twice. Show the SweetAlert2 toast capturing the MySQL `trg_prevent_duplicate_enrollment` trigger error.
   - Go to **Attendance Console** (`/academic/attendance`). Select a course and date. Use the animated "Mark All Present" button and commit bulk attendance.
   - Go to **Marks Console** (`/academic/marks`). Try entering an invalid score like `105`. Show how both client validation and `trg_validate_marks_score_insert` reject the entry.
4. **Student Profile & Printable ID Card**:
   - Go to **Students Directory** (`/students`). Switch between the 3D Tilt Card Grid View and DataTables view.
   - Click on a student's **3D Profile**. Show the animated attendance progress bars and official marksheet computed via `student_marksheet`.
   - Hover over the 3D Student ID Card to show perspective tilting.
   - Click **"Print ID Card"** to trigger the `@media print` style sheet, stripping glass blurs and dark backgrounds to render a clean, high-contrast hardcopy card.
5. **Analytics & One-Click CSV Export**:
   - Go to **Reports & Alerts** (`/reports`).
   - Point out the glowing crimson badge on the **Low Attendance Alert List (< 75%)**.
   - Click **"Export CSV"** to demonstrate server-side pandas DataFrame streaming.

---

## 7. Directory Structure

```text
cyber/
├── app.py                  # Flask Application Factory & Server Entry Point
├── db.py                   # MySQL Connection Pooling & Stored Procedure Engine
├── schema.sql              # Normalized 3NF Schema, Triggers, & Stored Procedures
├── setup_admin.py          # Interactive CLI Zero-Hardcoded Admin Creator
├── requirements.txt        # Production Dependencies
├── .env.example            # Environment Configuration Blueprint
├── README.md               # Technical Viva Documentation & Proofs
├── routes/
│   ├── auth.py             # Authentication & RBAC Decorators
│   ├── dashboard.py        # Bento Grid Dashboard & Telemetry APIs
│   ├── departments.py      # Department CRUD & Summary Procedures
│   ├── courses.py          # Curriculum Management & Filtering
│   ├── students.py         # Student Directory & Pillow Photo Processing
│   ├── academic.py         # Enrollment, Bulk Attendance, & Marks Entry
│   ├── reports.py          # Low-Attendance Alerts, Leaderboard, & CSV Export
│   └── imports.py          # Pandas CSV Importer & Bulk Photo ZIP Engine
├── templates/
│   ├── base.html           # 3D Glass Shell, Sidebar, Navbar, & Modals
│   ├── login.html          # Cinema-Grade 3D Glassmorphic Login Portal
│   ├── dashboard.html      # Asymmetric Bento Grid Command Center
│   ├── departments.html    # Department Directory & Intelligence Modal
│   ├── courses.html        # Course Catalog & Department Filter Tabs
│   ├── students.html       # 3D Card Grid vs DataTable Directory
│   ├── student_profile.html# Student Dossier & 3D Printable ID Card
│   ├── enrollment.html     # Course Enrollment Manager
│   ├── attendance.html     # Interactive Glass Attendance Console
│   ├── marks.html          # Examination Marks Grading Console
│   ├── reports.html        # Analytics Hub & Low Attendance Alerts
│   ├── import_data.html    # Dedicated Batch Import Workbench
│   ├── 404.html            # Futuristic 404 Not Found Page
│   └── 500.html            # Engine Execution Anomaly Page
└── static/
    ├── css/
    │   └── glass3d.css     # 3D Glassmorphism, Tilt, Dark/Light Themes, Print CSS
    ├── js/
    │   ├── three_bg.js     # WebGL Ambient Particle Node Network
    │   └── motion_ui.js    # Anime.js Micro-Interactions, 3D Tilt, Glare, Counters
    ├── photos/             # Uploaded Student Profile Avatars (.gitkeep)
    └── img/
        └── default_avatar.svg # Futuristic Vector Avatar Fallback
```
