<div align="center">

<!-- Animated Wave Banner -->
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0F172A,50:0284C7,100:0D9488&height=210&section=header&text=MITS%20SIS&fontSize=58&fontColor=ffffff&animation=fadeIn&fontAlignY=38&desc=Executive%203D%20Academic%20Information%20System&descAlignY=62&descSize=20" width="100%" alt="MITS SIS Banner"/>

<!-- Animated Typing Tagline -->
<a href="#-key-capabilities--modules">
  <img src="https://readme-typing-svg.demolab.com?font=Space+Grotesk&weight=700&size=21&duration=3000&pause=900&color=38BDF8&center=true&vCenter=true&width=720&lines=3D+Glassmorphic+Academic+OS+%E2%80%A2+Python+Flask+%2B+MySQL+8;Role-Isolated+HOD+Command+Center+%26+Faculty+Course+Monitor;Real+Student+ID+Card+Showcase+%E2%80%A2+Lookup+by+Name+or+PIN;Strict+3NF+Database+%E2%80%A2+Triggers%2C+Stored+Procedures+%26+Audit+Logs" alt="Animated Feature Ticker"/>
</a>

<br/>

<!-- Tech Stack Badges -->
![Python](https://img.shields.io/badge/Python-3.11-0284C7?style=for-the-badge&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-0F172A?style=for-the-badge&logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0%203NF-0D9488?style=for-the-badge&logo=mysql&logoColor=white)
![Render](https://img.shields.io/badge/Deploy-Render%20Cloud-46E3B7?style=for-the-badge&logo=render&logoColor=0F172A)
![Aiven](https://img.shields.io/badge/Cloud%20DB-Aiven%20MySQL-FF3554?style=for-the-badge&logo=aiven&logoColor=white)
![Three.js](https://img.shields.io/badge/3D%20Engine-Three.js%20%2B%20Anime.js-7C3AED?style=for-the-badge&logo=threedotjs&logoColor=white)

<br/>

**An enterprise-grade, multi-role Student Information System (SIS) uniting strict Third Normal Form (3NF) MySQL engineering with an interactive 3D glassmorphic interface, real institutional ID card fetching, and dedicated HOD/Faculty/Student portals.**

[Explore Portals](#-live-3d-persona-portals-showcase) • [Architecture](#-3nf-database-er-diagram) • [Deploy to Render](#%EF%B8%8F-cloud-deployment-render--aiven-mysql) • [Local Setup](#-local-quickstart)

</div>

---

## ✨ Live 3D Persona Portals Showcase

<div align="center">

| 🛡️ Isolated HOD Gateway | 👨‍🏫 Faculty & Staff Portal | 🎓 Student Self-Service Portal |
| :---: | :---: | :---: |
| <img src="static/img/hod_3d_avatar.webp" height="175" alt="3D HOD Executive Model"/> | <img src="static/img/faculty_3d_avatar.webp" height="175" alt="3D Faculty Professor Model"/> | <img src="static/img/student_3d_avatar.webp" height="175" alt="3D Student Avatar"/> |
| **Dedicated `/hod/login` Clearance** | **Multi-Course Desk & Logs** | **Name / PIN Lookup & Real ID** |
| Monitors all students, faculty, courses, departments, verified ID cards & audit trails. | Sticky course selector (`<select>` + tabs), attendance velocity, marks & CSV export. | Auto-fetches official physical ID cards, live attendance bars & continuous marksheets. |

</div>

---

## 🚀 Key Capabilities & Modules

| Module | Endpoint | Highlights |
| :--- | :--- | :--- |
| **HOD Executive Command Center** | `/hod/login` & `/hod/` | Completely isolated from Admin & Faculty UI; master oversight over Students, Staff Governance (create/promote/revoke faculty), Departments, Courses & Live Audit Ledger. |
| **Faculty Course & Student Desk** | `/faculty/` | Switch effortlessly between assigned courses via dropdown `<select>` or descriptive tabs with sticky session persistence across Desk, Attendance, Marks & Logs. |
| **Student Self-Service Portal** | `/students/portal` | Public PIN **or Name** lookup with live autocomplete suggestions, multi-match disambiguation cards, continuous evaluation grades (`40%` Mid / `60%` Final), and printable **Real Institutional ID Cards**. |
| **Coordinator Attendance Audit Logs** | `/faculty/attendance-logs` | Granular date-by-date attendance audit ledger with 1-click per-student modal inspection and Pandas CSV exports. |
| **Bulk Data & Media Import Hub** | `/imports/` | Schema-validated CSV batch importers + Bulk Photo ZIP (auto square-crop WebP) + Bulk Official ID Card ZIP (orientation-preserving WebP). |
| **Analytics & Academic Leaderboard** | `/reports/` | Real-time low-attendance shortage detection (`< 75%`), department summaries via stored procedures, and GPA leaderboards. |

---

## 🧠 Continuous Evaluation & Velocity Engine

```mermaid
flowchart LR
    A[Midterm 40% & Final 60%] --> B{Final Conducted?}
    B -- Yes --> C["Weighted = (Mid × 0.40) + (Fin × 0.60)"]
    B -- No --> D["Evaluated = Available Exam Score"]
    C --> E[Stored Procedure Grade A+ to F]
    D --> E
    F[Course Sessions Held] --> G["Attendance Velocity = Attended / Total Held"]
    G --> H{"Attendance >= 75%?"}
    H -- Yes --> I[Exam Eligible]
    H -- No --> J[Shortage / Critical Alert]
```

---

## 🗄️ 3NF Database ER Diagram

```mermaid
erDiagram
    Department ||--o{ Course : "offers"
    Department ||--o{ Student : "enrolls"
    Student ||--o{ Enrollment : "registers"
    Course ||--o{ Enrollment : "contains"
    Enrollment ||--o{ Attendance : "tracks"
    Enrollment ||--o{ Marks : "evaluates"
    Users ||--o{ Audit_Log : "audits"

    Department {
        int dept_id PK
        string dept_name UK
        string dept_head
        timestamp created_at
    }

    Course {
        string course_code PK
        string title
        int credits
        int dept_id FK
        timestamp created_at
    }

    Student {
        string student_id PK
        string full_name
        string email UK
        string phone
        date dob
        date enrollment_date
        int dept_id FK
        string photo_path
        string id_card_path
        string id_card_back_path
    }

    Enrollment {
        int enrollment_id PK
        string student_id FK
        string course_code FK
        string semester
        timestamp enrolled_at
    }

    Attendance {
        int attendance_id PK
        int enrollment_id FK
        date att_date
        enum status "Present | Absent"
    }

    Marks {
        int mark_id PK
        int enrollment_id FK
        enum exam_type "Midterm | Final"
        decimal score "0.00 - 100.00"
    }

    Users {
        int user_id PK
        string username UK
        string password_hash
        enum role "HOD | Admin | Faculty"
    }

    Audit_Log {
        int log_id PK
        string action
        string table_name
        string record_id
        string details
        timestamp performed_at
    }
```

<details>
<summary><b>📘 View Stored Procedures, Database Triggers & 3NF Normalization Proof</b></summary>

### Stored Procedures (`schema.sql`)
1. `enroll_student(p_student_id, p_course_code, p_semester)` — Validates FK existence, enforces duplicate prevention, and records audit logs.
2. `attendance_percentage(p_student_id, p_course_code)` — Computes session attendance totals and percentage accurately.
3. `student_marksheet(p_student_id)` — Calculates continuous weighted evaluation totals and assigns collegiate letter grades (`A+` through `F`).
4. `department_summary(p_dept_id)` — Aggregates student counts, course counts, average marks, and attendance metrics per department.

### Integrity Triggers (`schema.sql`)
- `trg_prevent_duplicate_enrollment` (`BEFORE INSERT ON Enrollment`)
- `trg_validate_marks_score_insert` / `trg_validate_marks_score_update` (`0.00 <= score <= 100.00`)
- `trg_student_after_insert` / `update` / `delete` (Automatic immutable ledger logging in `Audit_Log`)

### 3NF Compliance
- **1NF**: Atomic column domains, zero multivalued groups.
- **2NF**: Full functional dependency on primary keys (`Student`, `Course`, `Enrollment` decomposed).
- **3NF**: Transitive dependencies removed (`Department` isolated via `dept_id` foreign keys).

</details>

---

## ☁️ Cloud Deployment (Render + Aiven MySQL)

This project includes pre-configured production files: [`render.yaml`](render.yaml), [`Procfile`](Procfile), [`db.py`](db.py) (with SSL URI parsing & auto-reconnect), [`app.py`](app.py) (`ProxyFix` + `/healthz`), and [`migrate_to_cloud_db.py`](migrate_to_cloud_db.py).

### 1. Sync Local MySQL to Cloud MySQL (Aiven / TiDB / Railway)
```bash
python migrate_to_cloud_db.py "mysql://user:password@cloud-mysql-host:port/defaultdb?ssl-mode=REQUIRED"
```

### 2. Deploy Blueprint on Render
1. Push this repository to GitHub.
2. In **Render Dashboard** → **New +** → **Blueprint** → connect your repository.
3. Paste your Cloud MySQL URI into **`MYSQL_URL`** when prompted and click **Apply**.
4. Verify live health at `https://<your-service>.onrender.com/healthz`.

---

## 💻 Local Quickstart

```bash
# 1. Create & activate virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1    # Windows PowerShell
# source venv/bin/activate     # Linux / macOS

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env           # Update with local MySQL credentials

# 4. Initialize database & administrator account
python setup_admin.py --init-db

# 5. Start development server
python run.py
```

Open **`http://127.0.0.1:5000`** in your browser.

---

## 🛡️ Tech Stack

- **Backend & Security**: Python 3.11, Flask, Gunicorn, `Flask-WTF` (CSRF), `Werkzeug` (Password Hashing & `ProxyFix`), `mysql-connector-python` (Pooled SSL MySQL)
- **Data & Imaging**: `pandas`, `openpyxl`, `Pillow`, `NumPy`
- **Frontend & Motion**: Bootstrap 5, DataTables, Chart.js, SweetAlert2, Three.js, Anime.js, Adaptive Dark & Light Glassmorphic UI

---

<div align="center">

<!-- Animated Footer Wave -->
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:0D9488,50:0284C7,100:0F172A&height=110&section=footer" width="100%" alt="MITS SIS Footer"/>

**Built with precision for Academic Governance & Institutional Operations**

</div>
