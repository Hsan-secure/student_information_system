#!/usr/bin/env python3
"""
Interactive CLI setup tool for Student Information System (SIS).
Allows administrators to initialize database tables and register the primary
Administrator account with zero hardcoded credentials using secure password masking.
"""

import os
import sys
import getpass
from werkzeug.security import generate_password_hash
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import Error

# Load environment configuration
load_dotenv()

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", 3306))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "sis_db")

def print_banner():
    print("""
======================================================================
     STUDENT INFORMATION SYSTEM (SIS) - ADMINISTRATIVE SETUP
======================================================================
   Zero-Hardcoded Credential Initializer & DB Table Verification
======================================================================
""")

def get_direct_connection(include_db=True):
    """Establishes direct connection to MySQL server."""
    config = {
        'host': DB_HOST,
        'port': DB_PORT,
        'user': DB_USER,
        'password': DB_PASSWORD,
        'charset': 'utf8mb4'
    }
    if include_db:
        config['database'] = DB_NAME
    return mysql.connector.connect(**config)

def execute_schema_file(schema_path="schema.sql"):
    """Reads and executes schema.sql respecting DELIMITER directives."""
    if not os.path.exists(schema_path):
        print(f"[-] Error: Schema file not found at '{schema_path}'.")
        return False

    print(f"[*] Reading and executing database definitions from '{schema_path}'...")
    try:
        # First connect without database to ensure database exists
        conn = get_direct_connection(include_db=False)
        cursor = conn.cursor()
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
        cursor.execute(f"USE `{DB_NAME}`;")
        conn.commit()
        cursor.close()
        conn.close()

        # Reconnect with database selected
        conn = get_direct_connection(include_db=True)
        cursor = conn.cursor()

        with open(schema_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Parse commands accounting for DELIMITER //
        statements = []
        current_delimiter = ";"
        current_stmt = []

        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("--") or not stripped:
                continue

            if stripped.upper().startswith("DELIMITER"):
                parts = stripped.split()
                if len(parts) >= 2:
                    current_delimiter = parts[1]
                continue

            current_stmt.append(line)

            if stripped.endswith(current_delimiter):
                full_stmt = "\n".join(current_stmt)
                # Remove delimiter at end
                if full_stmt.endswith(current_delimiter):
                    full_stmt = full_stmt[:-len(current_delimiter)].strip()
                if full_stmt:
                    statements.append(full_stmt)
                current_stmt = []

        for idx, stmt in enumerate(statements, 1):
            try:
                cursor.execute(stmt)
            except Error as e:
                # Ignore duplicate trigger/procedure drop warnings if any
                print(f"  [!] Notice on statement {idx}: {e.msg}")

        conn.commit()
        cursor.close()
        conn.close()
        print("[+] Database schema, triggers, and stored procedures initialized successfully.")
        return True
    except Error as e:
        print(f"[-] Database initialization failed: {e}")
        return False

def create_admin_user():
    """Interactively prompts for Admin username and password and inserts into Users."""
    print("\n--- Create Primary Administrator Account ---")
    while True:
        username = input("Enter Admin username: ").strip()
        if username:
            break
        print("[-] Username cannot be empty.")

    while True:
        password = getpass.getpass("Enter secure Admin password: ")
        if len(password) < 6:
            print("[-] Password must be at least 6 characters long.")
            continue
        confirm = getpass.getpass("Confirm Admin password: ")
        if password != confirm:
            print("[-] Passwords do not match. Please re-enter.")
            continue
        break

    # Hash using Werkzeug PBKDF2 / scrypt
    hashed = generate_password_hash(password, method='scrypt')

    try:
        conn = get_direct_connection(include_db=True)
        cursor = conn.cursor()

        # Check if username already exists
        cursor.execute("SELECT user_id, role FROM Users WHERE username = %s", (username,))
        existing = cursor.fetchone()

        if existing:
            update_choice = input(f"[!] User '{username}' already exists. Overwrite password? (y/N): ").strip().lower()
            if update_choice == 'y':
                cursor.execute("UPDATE Users SET password_hash = %s, role = 'Admin' WHERE username = %s", (hashed, username))
                conn.commit()
                print(f"[+] Admin password for '{username}' updated successfully.")
            else:
                print("[-] Operation aborted.")
        else:
            cursor.execute(
                "INSERT INTO Users (username, password_hash, role) VALUES (%s, %s, 'Admin')",
                (username, hashed)
            )
            conn.commit()
            print(f"[+] Administrator account '{username}' created successfully!")

        cursor.close()
        conn.close()
        return True
    except Error as e:
        print(f"[-] Database Error: {e}")
        return False

def create_faculty_user():
    """Interactively creates a Faculty account."""
    print("\n--- Optional: Create Faculty Account ---")
    choice = input("Would you like to create a Faculty user account now? (y/N): ").strip().lower()
    if choice != 'y':
        return

    while True:
        username = input("Enter Faculty username: ").strip()
        if username:
            break
        print("[-] Username cannot be empty.")

    while True:
        password = getpass.getpass("Enter Faculty password: ")
        if len(password) < 6:
            print("[-] Password must be at least 6 characters long.")
            continue
        confirm = getpass.getpass("Confirm Faculty password: ")
        if password != confirm:
            print("[-] Passwords do not match.")
            continue
        break

    hashed = generate_password_hash(password, method='scrypt')

    try:
        conn = get_direct_connection(include_db=True)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO Users (username, password_hash, role) VALUES (%s, %s, 'Faculty') "
            "ON DUPLICATE KEY UPDATE password_hash = VALUES(password_hash), role = 'Faculty'",
            (username, hashed)
        )
        conn.commit()
        cursor.close()
        conn.close()
        print(f"[+] Faculty account '{username}' registered successfully!")
    except Error as e:
        print(f"[-] Database Error: {e}")

def main():
    print_banner()

    if len(sys.argv) > 1 and sys.argv[1] == "--init-db":
        execute_schema_file()
        create_admin_user()
        create_faculty_user()
        return

    print("Options:")
    print(" 1) Run full database initialization from schema.sql + create Admin")
    print(" 2) Create Admin account only (if tables already exist)")
    print(" 3) Create Faculty account only")
    print(" 4) Exit")

    choice = input("\nSelect an option (1-4): ").strip()
    if choice == "1":
        if execute_schema_file():
            create_admin_user()
            create_faculty_user()
    elif choice == "2":
        create_admin_user()
    elif choice == "3":
        create_faculty_user()
    else:
        print("[*] Exiting.")

if __name__ == "__main__":
    main()
