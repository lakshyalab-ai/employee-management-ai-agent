
import os
import json
import logging
from io import BytesIO
from pathlib import Path
from datetime import date, datetime, time

from dotenv import load_dotenv

from fastapi import FastAPI, HTTPException, Request, UploadFile, File
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from passlib.context import CryptContext
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from starlette.middleware.sessions import SessionMiddleware

from db_connection import get_connection
from langgraph_agent import hrms_agent
from skill_gap_analyzer import generate_learning_roadmap

from employee_functions import (
    get_all_employees,
    search_employee,
    department_filter,
    salary_analysis,
    duplicate_employee,
    check_fund_balance,
    add_funds,
    add_employee,
    update_employee,
    delete_employee,
    record_audit_log,
    get_audit_logs,
)


# PROJECT FOLDER
BASE_DIR = Path(__file__).resolve().parent

# LOAD ENVIRONMENT VARIABLES
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("SECRET_KEY")

if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY missing from .env file")


# FASTAPI APPLICATION
app = FastAPI(title="Employee Management AI")


# SESSION MIDDLEWARE
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    same_site="lax",
    https_only=False
)


# TEMPLATES
templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)


# PASSWORD ENCRYPTION
pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)


# AUTHENTICATION HELPER
def get_current_user(request: Request):

    user_id = request.session.get("user_id")

    if not user_id:
        raise HTTPException(
            status_code=401,
            detail="Please login first"
        )

    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT
                u.user_id,
                u.name,
                u.email,
                u.role,
                eul.emp_id
            FROM users AS u
            LEFT JOIN employee_user_links AS eul
                ON eul.user_id = u.user_id
            WHERE u.user_id = %s
            """,
            (user_id,)
        )

        user = cursor.fetchone()

        if not user:
            request.session.clear()

            raise HTTPException(
                status_code=401,
                detail="Invalid session. Please login again."
            )

        return user

    finally:
        cursor.close()
        db.close()


# ROLE AUTHORIZATION HELPER
def require_roles(request: Request, allowed_roles: list):

    user = get_current_user(request)

    if user["role"] not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to perform this action"
        )

    return user


# HOME PAGE
@app.get("/")
def home(request: Request):

    if request.session.get("user_id"):
        return RedirectResponse(
            url="/dashboard",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={}
    )


# DASHBOARD PAGE
@app.get("/dashboard")
def dashboard(request: Request):

    try:
        user = get_current_user(request)

    except HTTPException:
        return RedirectResponse(
            url="/",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"user": user}
    )


# SIGNUP MODEL
class SignupRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str


# SIGNUP API
@app.post("/signup")
def signup(user: SignupRequest):

    # PUBLIC SIGNUP CANNOT CREATE ADMIN ACCOUNTS
    if user.role not in ["hr", "finance"]:
        raise HTTPException(
            status_code=400,
            detail="Only HR and Finance accounts can be registered"
        )

    if len(user.password) < 8:
        raise HTTPException(
            status_code=400,
            detail="Password must be at least 8 characters"
        )

    db = get_connection()
    cursor = db.cursor()

    try:
        password_hash = pwd_context.hash(user.password)

        query = """
            INSERT INTO users (name, email, password_hash, role)
            VALUES (%s, %s, %s, %s)
        """

        cursor.execute(
            query,
            (user.name, user.email, password_hash, user.role)
        )

        db.commit()

        return {
            "message": "User registered successfully!"
        }

    except Exception as e:
        db.rollback()

        if getattr(e, "errno", None) == 1062:
            raise HTTPException(
                status_code=409,
                detail="Email already registered"
            )

        raise HTTPException(
            status_code=500,
            detail="Registration failed"
        )

    finally:
        cursor.close()
        db.close()


# EMPLOYEE ACCOUNT CREATION MODEL
class EmployeeAccountCreateRequest(BaseModel):
    emp_id: int = Field(gt=0)


# CREATE EMPLOYEE LOGIN ACCOUNT (ADMIN + HR ONLY)
@app.post("/employee-accounts")
def create_employee_account(
    data: EmployeeAccountCreateRequest,
    request: Request
):
    creator = require_roles(request, ["admin", "hr"])

    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        # Use the email already stored in the employee master record.
        cursor.execute(
            """
            SELECT emp_id, emp_name, email
            FROM employees
            WHERE emp_id = %s
            """,
            (data.emp_id,)
        )
        employee = cursor.fetchone()

        if not employee:
            raise HTTPException(
                status_code=404,
                detail="Employee record not found"
            )

        employee_email = employee["email"].strip().lower()

        # One employee can have only one login account.
        cursor.execute(
            """
            SELECT user_id
            FROM employee_user_links
            WHERE emp_id = %s
            """,
            (data.emp_id,)
        )
        if cursor.fetchone():
            raise HTTPException(
                status_code=409,
                detail="A login account is already linked to this employee"
            )

        # Do not attach an existing HR/Admin/Finance account to an employee.
        cursor.execute(
            "SELECT user_id FROM users WHERE email = %s",
            (employee_email,)
        )
        if cursor.fetchone():
            raise HTTPException(
                status_code=409,
                detail="This employee email is already used by another login account"
            )

        password_hash = pwd_context.hash("Employee@123")

        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, role)
            VALUES (%s, %s, %s, 'employee')
            """,
            (employee["emp_name"], employee_email, password_hash)
        )
        new_user_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO employee_user_links (user_id, emp_id)
            VALUES (%s, %s)
            """,
            (new_user_id, data.emp_id)
        )

        db.commit()

        record_audit_log(
            creator["user_id"],
            "CREATE_EMPLOYEE_ACCOUNT",
            f"Created employee login account for employee ID {data.emp_id}"
        )

        return {
            "message": "Employee login account created successfully",
            "user_id": new_user_id,
            "emp_id": data.emp_id,
            "name": employee["emp_name"],
            "email": employee_email,
            "role": "employee"
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logging.exception(
            "Employee account creation failed for emp_id=%s",
            data.emp_id
        )
        if getattr(exc, "errno", None) == 1062:
            raise HTTPException(
                status_code=409,
                detail="An account or employee mapping already exists"
            )
        raise HTTPException(
            status_code=500,
            detail="Unable to create employee login account"
        )
    finally:
        cursor.close()
        db.close()


# ADMIN: RESET ALL EXISTING EMPLOYEE PASSWORDS TO THE COMMON INITIAL PASSWORD
@app.post("/admin/reset-employee-passwords")
def reset_employee_passwords(request: Request):
    admin = require_roles(request, ["admin"])

    db = get_connection()
    cursor = db.cursor()
    try:
        password_hash = pwd_context.hash("Employee@123")
        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE role = 'employee'",
            (password_hash,)
        )
        updated_count = cursor.rowcount
        db.commit()

        record_audit_log(
            admin["user_id"],
            "RESET_EMPLOYEE_PASSWORDS",
            f"Reset initial password for {updated_count} employee account(s)"
        )

        return {
            "message": "All employee account passwords have been reset to the common initial password",
            "updated_accounts": updated_count
        }
    except Exception:
        db.rollback()
        logging.exception("Bulk employee password reset failed")
        raise HTTPException(status_code=500, detail="Unable to reset employee passwords")
    finally:
        cursor.close()
        db.close()


# EMPLOYEE SELF-SERVICE REQUEST MODELS
class LeaveRequestCreate(BaseModel):
    leave_type: str = Field(min_length=2, max_length=50)
    start_date: date
    end_date: date
    reason: str = Field(min_length=5, max_length=1000)


class AttendanceRequestCreate(BaseModel):
    attendance_date: date
    requested_check_in: time | None = None
    requested_check_out: time | None = None
    requested_status: str = Field(default="present", max_length=30)
    reason: str = Field(min_length=5, max_length=1000)


class SkillProfileCreate(BaseModel):
    skill_name: str = Field(min_length=2, max_length=100)
    proficiency_level: int = Field(ge=1, le=5)


class SkillVerification(BaseModel):
    verified: bool


class RequestDecision(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_note: str | None = Field(default=None, max_length=1000)


def _employee_only(request: Request):
    user = require_roles(request, ["employee"])
    if not user.get("emp_id"):
        raise HTTPException(status_code=403, detail="Employee account is not linked to an employee record")
    return user


def _reviewer_only(request: Request):
    return require_roles(request, ["admin", "hr"])


# EMPLOYEE: VIEW OWN PROFILE
@app.get("/employee/me")
def employee_me(request: Request):
    user = _employee_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT emp_id, emp_name, dept, desig, email, joining_date
               FROM employees WHERE emp_id = %s""",
            (user["emp_id"],)
        )
        employee = cursor.fetchone()
        if not employee:
            raise HTTPException(status_code=404, detail="Employee profile not found")
        return employee
    finally:
        cursor.close()
        db.close()


# EMPLOYEE: SUBMIT LEAVE REQUEST
@app.post("/employee/leave-requests", status_code=201)
def create_leave_request(data: LeaveRequestCreate, request: Request):
    user = _employee_only(request)
    if data.end_date < data.start_date:
        raise HTTPException(status_code=400, detail="End date cannot be before start date")
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """INSERT INTO leave_requests
               (emp_id, leave_type, start_date, end_date, reason, status)
               VALUES (%s, %s, %s, %s, %s, 'pending')""",
            (user["emp_id"], data.leave_type.strip(), data.start_date, data.end_date, data.reason.strip())
        )
        request_id = cursor.lastrowid
        db.commit()
        return {"message": "Leave request submitted", "leave_id": request_id, "status": "pending"}
    except Exception:
        db.rollback()
        logging.exception("Leave request submission failed")
        raise HTTPException(status_code=500, detail="Unable to submit leave request")
    finally:
        cursor.close()
        db.close()


# EMPLOYEE: VIEW OWN LEAVE REQUESTS
@app.get("/employee/leave-requests")
def employee_leave_requests(request: Request):
    user = _employee_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT leave_id, leave_type, start_date, end_date, reason, status,
                      reviewed_by, reviewed_at, review_note, created_at
               FROM leave_requests WHERE emp_id = %s ORDER BY created_at DESC""",
            (user["emp_id"],)
        )
        return {"requests": cursor.fetchall()}
    finally:
        cursor.close()
        db.close()


# EMPLOYEE: SUBMIT ATTENDANCE CORRECTION REQUEST
@app.post("/employee/attendance-requests", status_code=201)
def create_attendance_request(data: AttendanceRequestCreate, request: Request):
    user = _employee_only(request)
    if data.requested_check_out and data.requested_check_in and data.requested_check_out < data.requested_check_in:
        raise HTTPException(status_code=400, detail="Check-out cannot be earlier than check-in")
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """INSERT INTO attendance_requests
               (emp_id, attendance_date, requested_check_in, requested_check_out,
                requested_status, reason, status)
               VALUES (%s, %s, %s, %s, %s, %s, 'pending')""",
            (user["emp_id"], data.attendance_date, data.requested_check_in,
             data.requested_check_out, data.requested_status.strip().lower(), data.reason.strip())
        )
        request_id = cursor.lastrowid
        db.commit()
        return {"message": "Attendance request submitted", "request_id": request_id, "status": "pending"}
    except Exception:
        db.rollback()
        logging.exception("Attendance request submission failed")
        raise HTTPException(status_code=500, detail="Unable to submit attendance request")
    finally:
        cursor.close()
        db.close()


# EMPLOYEE: VIEW OWN ATTENDANCE REQUESTS
@app.get("/employee/attendance-requests")
def employee_attendance_requests(request: Request):
    user = _employee_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT request_id, attendance_date, requested_check_in, requested_check_out,
                      requested_status, reason, status, reviewed_by, reviewed_at, review_note, created_at
               FROM attendance_requests WHERE emp_id = %s ORDER BY created_at DESC""",
            (user["emp_id"],)
        )
        return {"requests": cursor.fetchall()}
    finally:
        cursor.close()
        db.close()


# HR/ADMIN: LIST PENDING LEAVE REQUESTS
@app.get("/hr/leave-requests")
def hr_leave_requests(request: Request, status: str = "pending"):
    _reviewer_only(request)
    if status not in ("pending", "approved", "rejected", "all"):
        raise HTTPException(status_code=400, detail="Invalid status filter")
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        sql = """SELECT lr.leave_id, lr.emp_id, e.emp_name, e.dept, lr.leave_type,
                        lr.start_date, lr.end_date, lr.reason, lr.status, lr.reviewed_by,
                        lr.reviewed_at, lr.review_note, lr.created_at
                 FROM leave_requests lr JOIN employees e ON e.emp_id = lr.emp_id"""
        if status != "all":
            sql += " WHERE lr.status = %s"
            cursor.execute(sql + " ORDER BY lr.created_at DESC", (status,))
        else:
            cursor.execute(sql + " ORDER BY lr.created_at DESC")
        return {"requests": cursor.fetchall()}
    finally:
        cursor.close()
        db.close()


# HR/ADMIN: APPROVE OR REJECT LEAVE REQUEST
@app.post("/hr/leave-requests/{leave_id}/decision")
def decide_leave_request(leave_id: int, data: RequestDecision, request: Request):
    reviewer = _reviewer_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("SELECT leave_id, status FROM leave_requests WHERE leave_id = %s FOR UPDATE", (leave_id,))
        record = cursor.fetchone()
        if not record:
            raise HTTPException(status_code=404, detail="Leave request not found")
        if record["status"] != "pending":
            raise HTTPException(status_code=409, detail="This request has already been reviewed")
        cursor.execute(
            """UPDATE leave_requests SET status = %s, reviewed_by = %s,
                      reviewed_at = NOW(), review_note = %s WHERE leave_id = %s""",
            (data.decision, reviewer["user_id"], data.review_note, leave_id)
        )
        db.commit()
        record_audit_log(reviewer["user_id"], "LEAVE_" + data.decision.upper(), f"Leave request {leave_id} {data.decision}")
        return {"message": f"Leave request {data.decision}", "leave_id": leave_id, "status": data.decision}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logging.exception("Leave decision failed")
        raise HTTPException(status_code=500, detail="Unable to review leave request")
    finally:
        cursor.close()
        db.close()


# HR/ADMIN: LIST ATTENDANCE REQUESTS
@app.get("/hr/attendance-requests")
def hr_attendance_requests(request: Request, status: str = "pending"):
    _reviewer_only(request)
    if status not in ("pending", "approved", "rejected", "all"):
        raise HTTPException(status_code=400, detail="Invalid status filter")
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        sql = """SELECT ar.request_id, ar.emp_id, e.emp_name, e.dept, ar.attendance_date,
                        ar.requested_check_in, ar.requested_check_out, ar.requested_status,
                        ar.reason, ar.status, ar.reviewed_by, ar.reviewed_at, ar.review_note, ar.created_at
                 FROM attendance_requests ar JOIN employees e ON e.emp_id = ar.emp_id"""
        if status != "all":
            cursor.execute(sql + " WHERE ar.status = %s ORDER BY ar.created_at DESC", (status,))
        else:
            cursor.execute(sql + " ORDER BY ar.created_at DESC")
        return {"requests": cursor.fetchall()}
    finally:
        cursor.close()
        db.close()


# HR/ADMIN: APPROVE OR REJECT ATTENDANCE REQUEST
@app.post("/hr/attendance-requests/{request_id}/decision")
def decide_attendance_request(request_id: int, data: RequestDecision, request: Request):
    reviewer = _reviewer_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM attendance_requests WHERE request_id = %s FOR UPDATE", (request_id,))
        record = cursor.fetchone()
        if not record:
            raise HTTPException(status_code=404, detail="Attendance request not found")
        if record["status"] != "pending":
            raise HTTPException(status_code=409, detail="This request has already been reviewed")
        if data.decision == "approved":
            cursor.execute(
                """INSERT INTO attendance (emp_id, attendance_date, check_in, check_out, status, remarks)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE check_in = VALUES(check_in), check_out = VALUES(check_out),
                       status = VALUES(status), remarks = VALUES(remarks)""",
                (record["emp_id"], record["attendance_date"], record["requested_check_in"],
                 record["requested_check_out"], record["requested_status"], record["reason"])
            )
        cursor.execute(
            """UPDATE attendance_requests SET status = %s, reviewed_by = %s,
                      reviewed_at = NOW(), review_note = %s WHERE request_id = %s""",
            (data.decision, reviewer["user_id"], data.review_note, request_id)
        )
        db.commit()
        record_audit_log(reviewer["user_id"], "ATTENDANCE_" + data.decision.upper(), f"Attendance request {request_id} {data.decision}")
        return {"message": f"Attendance request {data.decision}", "request_id": request_id, "status": data.decision}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logging.exception("Attendance decision failed")
        raise HTTPException(status_code=500, detail="Unable to review attendance request")
    finally:
        cursor.close()
        db.close()


# LOGIN MODEL
class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# LOGIN API
@app.post("/login")
def login(user: LoginRequest, request: Request):

    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        query = """
            SELECT user_id, name, email, password_hash, role
            FROM users
            WHERE email = %s
        """

        cursor.execute(query, (user.email,))
        record = cursor.fetchone()

        if not record:
            raise HTTPException(
                status_code=401,
                detail="Invalid email or password"
            )

        if not pwd_context.verify(
            user.password,
            record["password_hash"]
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid email or password"
            )

        # CREATE LOGIN SESSION
        request.session.clear()

        request.session["user_id"] = record["user_id"]

        return {
            "message": "Login successful!",
            "name": record["name"],
            "role": record["role"]
        }

    finally:
        cursor.close()
        db.close()


# LOGOUT API
@app.post("/logout")
def logout(request: Request):

    request.session.clear()

    return {
        "message": "Logged out successfully"
    }


# BROWSER LOGOUT ROUTE
# Open http://127.0.0.1:8000/logout to clear the current session
# and return to the login page.
@app.get("/logout")
def logout_from_browser(request: Request):

    request.session.clear()

    return RedirectResponse(
        url="/",
        status_code=303
    )


# VIEW ALL EMPLOYEES API
@app.get("/employees")
def view_all_employees(request: Request):

    require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        records = get_all_employees()

        return {
            "total_employees": len(records),
            "employees": records
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to fetch employee records"
        )


# EXPORT EMPLOYEE DATA TO EXCEL (ADMIN + HR ONLY)
@app.get("/employees/export")
def export_employees_excel(request: Request):
    require_roles(request, ["admin", "hr"])

    try:
        records = get_all_employees()

        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Employee Records"

        columns = [
            ("emp_id", "Employee ID"),
            ("emp_name", "Employee Name"),
            ("dept", "Department"),
            ("desig", "Designation"),
            ("salary", "Salary"),
            ("email", "Email"),
            ("joining_date", "Joining Date"),
        ]

        worksheet.append([heading for _, heading in columns])

        for employee in records:
            worksheet.append([employee.get(key, "") for key, _ in columns])

        # Format the header row and make the sheet easier to use.
        for cell in worksheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(horizontal="center")

        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

        for column_cells in worksheet.columns:
            column_letter = column_cells[0].column_letter
            max_length = max(len(str(cell.value or "")) for cell in column_cells)
            worksheet.column_dimensions[column_letter].width = min(max(max_length + 3, 14), 35)

        output = BytesIO()
        workbook.save(output)
        output.seek(0)

        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="employee_records.xlsx"'}
        )

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to export employee records to Excel"
        )


# IMPORT EMPLOYEE DATA FROM EXCEL (ADMIN + HR ONLY)
@app.post("/employees/import")
async def import_employees_excel(
    request: Request,
    file: UploadFile = File(...)
):
    user = require_roles(request, ["admin", "hr"])

    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid .xlsx Excel file"
        )

    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        if len(content) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File size must not exceed 5 MB")

        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        worksheet = workbook.active
        rows = worksheet.iter_rows(values_only=True)
        headers = next(rows, None)

        expected_headers = [
            "Employee ID", "Employee Name", "Department", "Designation",
            "Salary", "Email", "Joining Date"
        ]
        normalized_headers = [str(value).strip() if value is not None else "" for value in (headers or [])]
        if normalized_headers != expected_headers:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Excel columns do not match the required format",
                    "required_columns": expected_headers
                }
            )

        imported = 0
        failed_rows = []
        seen_emp_ids = set()
        seen_emails = set()

        for row_number, row in enumerate(rows, start=2):
            if not row or all(value is None or str(value).strip() == "" for value in row):
                continue

            try:
                if len(row) < 7:
                    raise ValueError("Missing one or more columns")

                raw_emp_id, raw_name, raw_dept, raw_desig, raw_salary, raw_email, raw_joining_date = row[:7]

                if isinstance(raw_emp_id, bool) or raw_emp_id is None or int(raw_emp_id) != float(raw_emp_id):
                    raise ValueError("Employee ID must be a whole number")
                emp_id = int(raw_emp_id)
                if emp_id <= 0:
                    raise ValueError("Employee ID must be greater than zero")

                emp_name = str(raw_name).strip() if raw_name is not None else ""
                dept = str(raw_dept).strip() if raw_dept is not None else ""
                desig = str(raw_desig).strip() if raw_desig is not None else ""
                email = str(raw_email).strip().lower() if raw_email is not None else ""

                if not emp_name or not dept or not desig or not email:
                    raise ValueError("Name, department, designation and email are required")

                salary = float(raw_salary)
                if salary < 0:
                    raise ValueError("Salary cannot be negative")

                if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
                    raise ValueError("Invalid email address")

                if isinstance(raw_joining_date, datetime):
                    joining_date = raw_joining_date.date()
                elif isinstance(raw_joining_date, date):
                    joining_date = raw_joining_date
                elif isinstance(raw_joining_date, str):
                    joining_date = date.fromisoformat(raw_joining_date.strip())
                else:
                    raise ValueError("Joining Date must be an Excel date or YYYY-MM-DD")

                if emp_id in seen_emp_ids:
                    raise ValueError("Duplicate Employee ID in uploaded file")
                if email in seen_emails:
                    raise ValueError("Duplicate email in uploaded file")

                add_employee(
                    emp_id, emp_name, dept, desig, salary, email, joining_date
                )
                seen_emp_ids.add(emp_id)
                seen_emails.add(email)
                imported += 1

            except Exception as error:
                failed_rows.append({
                    "row": row_number,
                    "employee_id": row[0] if row else None,
                    "reason": str(error) or "Invalid or duplicate employee record"
                })

        workbook.close()

        if imported:
            record_audit_log(
                user["user_id"],
                "IMPORT_EMPLOYEES",
                f"Imported {imported} employee record(s) from Excel"
            )

        return {
            "message": "Excel import completed",
            "total_imported": imported,
            "total_failed": len(failed_rows),
            "failed_rows": failed_rows
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Unable to read Excel file. Please check that it is a valid .xlsx file."
        )
    finally:
        await file.close()


# SEARCH EMPLOYEE API
@app.get("/employees/{emp_id}")
def search_employee_api(emp_id: int, request: Request):

    require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        result = search_employee(emp_id)

        if not result:
            raise HTTPException(
                status_code=404,
                detail="Employee not found"
            )

        return result

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to search employee"
        )


# DEPARTMENT FILTER API
@app.get("/departments/{dept}/employees")
def filter_department_employees(dept: str, request: Request):

    require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        records = department_filter(dept)

        return {
            "department": dept,
            "total_employees": len(records),
            "employees": records
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to fetch department employees"
        )


# SALARY ANALYSIS API
@app.get("/salary-analysis")
def get_salary_analysis(request: Request):

    require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        return salary_analysis()

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to perform salary analysis"
        )


# DUPLICATE EMPLOYEE REPORT API
@app.get("/duplicate-report")
def get_duplicate_report(request: Request):

    require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        records = duplicate_employee()

        return {
            "total_duplicate_emails": len(records),
            "duplicates": records
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to generate duplicate report"
        )


# FUND REQUEST MODEL
class FundRequest(BaseModel):
    requested_amount: float = Field(gt=0)


# FUND BALANCE CHECK API
@app.post("/fund-check")
def fund_check(
    fund: FundRequest,
    request: Request
):

    require_roles(
        request,
        ["admin", "hr"]
    )

    try:
        result = check_fund_balance(
            fund.requested_amount
        )

        if "error" in result:
            raise HTTPException(
                status_code=404,
                detail=result["error"]
            )

        return result

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to check fund balance"
        )


# EMPLOYEE CREATE MODEL
class EmployeeRequest(BaseModel):
    emp_id: int
    emp_name: str
    dept: str
    desig: str
    salary: float = Field(ge=0)
    email: EmailStr
    joining_date: date


# EMPLOYEE UPDATE MODEL
class EmployeeUpdateRequest(BaseModel):
    emp_name: str
    dept: str
    desig: str
    salary: float = Field(ge=0)
    email: EmailStr
    joining_date: date


# ADD EMPLOYEE API
@app.post("/employees")
def create_employee(
    employee: EmployeeRequest,
    request: Request
):
    user = require_roles(
        request,
        ["admin", "hr"]
    )

    try:
        result = add_employee(
            employee.emp_id,
            employee.emp_name,
            employee.dept,
            employee.desig,
            employee.salary,
            employee.email,
            employee.joining_date
        )

        record_audit_log(
            user["user_id"],
            "ADD_EMPLOYEE",
            f"Added employee ID {employee.emp_id}"
        )

        return result

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to add employee or record audit log."
        )


# UPDATE EMPLOYEE API
@app.put("/employees/{emp_id}")
def edit_employee(
    emp_id: int,
    employee: EmployeeUpdateRequest,
    request: Request
):
    user = require_roles(
        request,
        ["admin", "hr"]
    )

    try:
        result = update_employee(
            emp_id,
            employee.emp_name,
            employee.dept,
            employee.desig,
            employee.salary,
            employee.email,
            employee.joining_date
        )

        if result.get("message") == "Employee updated successfully":
            record_audit_log(
                user["user_id"],
                "UPDATE_EMPLOYEE",
                f"Updated employee ID {emp_id}"
            )

        return result

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to update employee or record audit log."
        )


# DELETE EMPLOYEE API
@app.delete("/employees/{emp_id}")
def remove_employee(
    emp_id: int,
    request: Request
):
    user = require_roles(
        request,
        ["admin"]
    )

    try:
        result = delete_employee(emp_id)

        if result.get("message") == "Employee deleted successfully":
            record_audit_log(
                user["user_id"],
                "DELETE_EMPLOYEE",
                f"Deleted employee ID {emp_id}"
            )

        return result

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to delete employee or record audit log."
        )



# ============================================================
# AI HUMAN APPROVAL WORKFLOW
# AI write requests are staged first; only an Admin can execute them.
# ============================================================

def ensure_ai_approval_table():
    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_action_approvals (
                approval_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                action_type VARCHAR(30) NOT NULL,
                payload JSON NOT NULL,
                requested_by BIGINT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                reviewed_by BIGINT NULL,
                requested_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TIMESTAMP NULL,
                INDEX idx_ai_approval_status (status),
                INDEX idx_ai_approval_requester (requested_by)
            )
        """)
        db.commit()
    finally:
        cursor.close()
        db.close()


class AIApprovalDecision(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


@app.get("/ai-approvals")
def list_ai_approvals(request: Request):
    require_roles(request, ["admin"])
    ensure_ai_approval_table()
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT approval_id, action_type, payload, requested_by,
                   status, reviewed_by, requested_at, reviewed_at
            FROM ai_action_approvals
            WHERE status = 'pending'
            ORDER BY requested_at ASC
        """)
        rows = cursor.fetchall()
        for row in rows:
            if isinstance(row.get("payload"), str):
                try:
                    row["payload"] = json.loads(row["payload"])
                except (TypeError, ValueError):
                    row["payload"] = {}
            for key in ("requested_at", "reviewed_at"):
                if row.get(key):
                    row[key] = str(row[key])
        return {"total_pending": len(rows), "approvals": rows}
    finally:
        cursor.close()
        db.close()


@app.post("/ai-approvals/{approval_id}/approve")
def approve_ai_action(approval_id: int, request: Request):
    admin = require_roles(request, ["admin"])
    ensure_ai_approval_table()
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT approval_id, action_type, payload, status
            FROM ai_action_approvals
            WHERE approval_id = %s
            FOR UPDATE
        """, (approval_id,))
        approval = cursor.fetchone()
        if not approval:
            raise HTTPException(status_code=404, detail="Approval request not found")
        if approval["status"] != "pending":
            raise HTTPException(status_code=409, detail="This request has already been reviewed")

        payload = approval["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)

        action = approval["action_type"]
        if action == "add_employee":
            result = add_employee(
                int(payload["emp_id"]), payload["emp_name"], payload["dept"],
                payload["desig"], float(payload["salary"]), payload["email"],
                date.fromisoformat(payload["joining_date"])
            )
        elif action == "update_employee":
            result = update_employee(
                int(payload["emp_id"]), payload["emp_name"], payload["dept"],
                payload["desig"], float(payload["salary"]), payload["email"],
                date.fromisoformat(payload["joining_date"])
            )
        else:
            raise HTTPException(status_code=400, detail="Unsupported approval action")

        if not isinstance(result, dict) or result.get("message") not in (
            "Employee added successfully", "Employee updated successfully"
        ):
            raise HTTPException(status_code=400, detail="Employee operation did not complete")

        cursor.execute("""
            UPDATE ai_action_approvals
            SET status = 'approved', reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP
            WHERE approval_id = %s AND status = 'pending'
        """, (admin["user_id"], approval_id))
        if cursor.rowcount != 1:
            raise HTTPException(status_code=409, detail="Approval request was already reviewed")
        db.commit()
        record_audit_log(
            admin["user_id"], "APPROVE_AI_ACTION",
            f"Approved AI {action} request #{approval_id}"
        )
        return {"message": "AI action approved and executed", "approval_id": approval_id, "result": result}
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logging.exception("AI approval failed for approval_id=%s", approval_id)
        # Temporary development diagnostic: expose the concrete failure in the API response.
        raise HTTPException(
            status_code=500,
            detail=f"Approval failed ({type(exc).__name__}): {str(exc)}"
        )
    finally:
        cursor.close()
        db.close()


@app.post("/ai-approvals/{approval_id}/reject")
def reject_ai_action(approval_id: int, decision: AIApprovalDecision, request: Request):
    admin = require_roles(request, ["admin"])
    ensure_ai_approval_table()
    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute("""
            UPDATE ai_action_approvals
            SET status = 'rejected', reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP
            WHERE approval_id = %s AND status = 'pending'
        """, (admin["user_id"], approval_id))
        if cursor.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=404, detail="Pending approval request not found")
        db.commit()
        record_audit_log(
            admin["user_id"], "REJECT_AI_ACTION",
            f"Rejected AI approval request #{approval_id}. Reason: {decision.reason or 'Not provided'}"
        )
        return {"message": "AI action rejected; employee database was not changed", "approval_id": approval_id}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to reject AI action")
    finally:
        cursor.close()
        db.close()


# AI CHAT REQUEST MODEL
class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


# EMPLOYEE MANAGEMENT AI CHAT API
@app.post("/ai-chat")
def ai_chat(chat: AIChatRequest, request: Request):

    # Role is read from the authenticated session/database,
    # never accepted from the browser request body.
    user = require_roles(
        request,
        ["admin", "hr", "finance"]
    )

    try:
        answer = hrms_agent(chat.message.strip(), user["role"], user["user_id"])
        return {"response": answer}

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to process AI request"
        )

# SECURITY PIN SETUP MODEL
class SecurityPinSetupRequest(BaseModel):
    pin: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


# ADD FUNDS MODEL
class AddFundsRequest(BaseModel):
    amount: float = Field(gt=0)
    pin: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


# SET SECURITY PIN (ADMIN ONLY; CAN BE SET ONCE)
@app.post("/security-pin/setup")
def setup_security_pin(data: SecurityPinSetupRequest, request: Request):
    user = require_roles(request, ["admin"])

    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT security_pin_hash FROM users WHERE user_id = %s",
            (user["user_id"],)
        )
        record = cursor.fetchone()

        if not record:
            raise HTTPException(status_code=404, detail="User not found")

        if record["security_pin_hash"]:
            raise HTTPException(status_code=409, detail="Security PIN is already set")

        pin_hash = pwd_context.hash(data.pin)
        cursor.execute(
            "UPDATE users SET security_pin_hash = %s WHERE user_id = %s",
            (pin_hash, user["user_id"])
        )
        db.commit()
        return {"message": "Security PIN set successfully"}

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to set Security PIN")
    finally:
        cursor.close()
        db.close()


# ADD FUNDS (ADMIN ONLY + SECURITY PIN)
@app.post("/fund-add")
def fund_add(data: AddFundsRequest, request: Request):
    user = require_roles(request, ["admin"])

    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT security_pin_hash FROM users WHERE user_id = %s",
            (user["user_id"],)
        )
        record = cursor.fetchone()

        if not record or not record["security_pin_hash"]:
            raise HTTPException(
                status_code=403,
                detail="Set your Security PIN before adding funds"
            )

        if not pwd_context.verify(data.pin, record["security_pin_hash"]):
            raise HTTPException(status_code=403, detail="Incorrect Security PIN")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Unable to verify Security PIN")
    finally:
        cursor.close()
        db.close()

    try:
        result = add_funds(data.amount)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Unable to add funds")


# VIEW AUDIT LOGS API (ADMIN ONLY)
@app.get("/audit-logs")
def view_audit_logs(request: Request):
    require_roles(request, ["admin"])

    try:
        logs = get_audit_logs()
        return {
            "total_logs": len(logs),
            "audit_logs": logs
        }
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Unable to fetch audit logs"
        )

# ============================================================
# AI SKILL GAP ANALYSIS API
# HR / ADMIN ONLY
# ============================================================


# EMPLOYEE SKILL PROFILE
@app.get("/employee/skills")
def employee_my_skills(request: Request):
    user = _employee_only(request)
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT id, emp_id, skill_name, proficiency_level,
                   added_by, verified, created_at
            FROM employee_skills
            WHERE emp_id = %s
            ORDER BY skill_name
            """,
            (user["emp_id"],)
        )
        skills = cursor.fetchall()
        for skill in skills:
            if skill.get("created_at"):
                skill["created_at"] = skill["created_at"].isoformat()
        return {"emp_id": user["emp_id"], "skills": skills}
    finally:
        cursor.close()
        db.close()


@app.post("/employee/skills")
def employee_add_or_update_skill(
    payload: SkillProfileCreate,
    request: Request
):
    user = _employee_only(request)
    skill_name = payload.skill_name.strip()
    if not skill_name:
        raise HTTPException(status_code=400, detail="Skill name cannot be blank")

    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO employee_skills
                (emp_id, skill_name, proficiency_level, added_by, verified)
            VALUES (%s, %s, %s, 'employee', FALSE)
            ON DUPLICATE KEY UPDATE
                proficiency_level = VALUES(proficiency_level),
                added_by = 'employee',
                verified = FALSE
            """,
            (user["emp_id"], skill_name, payload.proficiency_level)
        )
        db.commit()
        return {
            "message": "Skill saved. It is pending HR verification.",
            "emp_id": user["emp_id"],
            "skill_name": skill_name,
            "proficiency_level": payload.proficiency_level,
            "verified": False
        }
    except Exception:
        db.rollback()
        logging.exception("Unable to save employee skill")
        raise HTTPException(status_code=500, detail="Unable to save skill")
    finally:
        cursor.close()
        db.close()


# HR / ADMIN SKILL PROFILE REVIEW
@app.get("/hr/skills/{emp_id}")
def hr_get_employee_skills(emp_id: int, request: Request):
    _reviewer_only(request)
    if emp_id <= 0:
        raise HTTPException(status_code=400, detail="Employee ID must be greater than zero")

    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT id, emp_id, skill_name, proficiency_level,
                   added_by, verified, created_at
            FROM employee_skills
            WHERE emp_id = %s
            ORDER BY skill_name
            """,
            (emp_id,)
        )
        skills = cursor.fetchall()
        for skill in skills:
            if skill.get("created_at"):
                skill["created_at"] = skill["created_at"].isoformat()
        return {"emp_id": emp_id, "skills": skills}
    finally:
        cursor.close()
        db.close()


@app.post("/hr/skills/{emp_id}")
def hr_add_or_update_employee_skill(
    emp_id: int,
    payload: SkillProfileCreate,
    request: Request
):
    _reviewer_only(request)
    skill_name = payload.skill_name.strip()
    if emp_id <= 0 or not skill_name:
        raise HTTPException(status_code=400, detail="Valid employee ID and skill name are required")

    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute("SELECT emp_id FROM employees WHERE emp_id = %s", (emp_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Employee not found")

        cursor.execute(
            """
            INSERT INTO employee_skills
                (emp_id, skill_name, proficiency_level, added_by, verified)
            VALUES (%s, %s, %s, 'hr', FALSE)
            ON DUPLICATE KEY UPDATE
                proficiency_level = VALUES(proficiency_level),
                added_by = 'hr',
                verified = FALSE
            """,
            (emp_id, skill_name, payload.proficiency_level)
        )
        db.commit()
        return {
            "message": "HR skill entry saved and is pending verification.",
            "emp_id": emp_id,
            "skill_name": skill_name,
            "proficiency_level": payload.proficiency_level,
            "verified": False
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logging.exception("Unable to save HR skill entry for emp_id=%s", emp_id)
        raise HTTPException(status_code=500, detail="Unable to save employee skill")
    finally:
        cursor.close()
        db.close()


@app.patch("/hr/skills/{skill_id}/verify")
def hr_verify_employee_skill(
    skill_id: int,
    payload: SkillVerification,
    request: Request
):
    _reviewer_only(request)
    if skill_id <= 0:
        raise HTTPException(status_code=400, detail="Skill ID must be greater than zero")

    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "UPDATE employee_skills SET verified = %s WHERE id = %s",
            (payload.verified, skill_id)
        )
        if cursor.rowcount == 0:
            cursor.execute("SELECT id FROM employee_skills WHERE id = %s", (skill_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Skill record not found")
        db.commit()
        return {
            "message": "Skill verification status updated.",
            "skill_id": skill_id,
            "verified": payload.verified
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logging.exception("Unable to update skill verification")
        raise HTTPException(status_code=500, detail="Unable to update verification status")
    finally:
        cursor.close()
        db.close()



@app.get("/hr/skill-gap/department/summary")
def department_skill_gap_summary(request: Request):
    """Return department-level skill-gap intelligence using HR-verified skills only."""
    require_roles(request, ["admin", "hr"])

    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT
                e.dept AS department,
                COUNT(DISTINCT e.emp_id) AS employee_count,
                COUNT(r.id) AS required_skill_records,
                SUM(
                    CASE
                        WHEN r.id IS NOT NULL
                         AND GREATEST(
                             r.required_level - COALESCE(
                                 CASE WHEN s.verified = TRUE
                                      THEN s.proficiency_level
                                      ELSE 0 END,
                                 0
                             ),
                             0
                         ) > 0
                        THEN 1 ELSE 0
                    END
                ) AS skill_gap_count,
                ROUND(
                    AVG(
                        CASE WHEN r.id IS NOT NULL
                             THEN GREATEST(
                                 r.required_level - COALESCE(
                                     CASE WHEN s.verified = TRUE
                                          THEN s.proficiency_level
                                          ELSE 0 END,
                                     0
                                 ),
                                 0
                             )
                        END
                    ),
                    2
                ) AS average_gap
            FROM employees e
            LEFT JOIN designation_required_skills r
                ON LOWER(TRIM(r.designation)) = LOWER(TRIM(e.desig))
            LEFT JOIN employee_skills s
                ON s.emp_id = e.emp_id
               AND LOWER(TRIM(s.skill_name)) = LOWER(TRIM(r.skill_name))
            GROUP BY e.dept
            ORDER BY skill_gap_count DESC, e.dept
            """
        )
        departments = cursor.fetchall()
        return {
            "departments": departments,
            "methodology": (
                "Only HR-verified employee skill levels count as confirmed. "
                "Pending or missing skills are treated as level 0. "
                "Employees whose designation has no configured required skills "
                "are included in employee_count but do not contribute skill-gap rows."
            )
        }
    except Exception:
        logging.exception("Unable to generate department skill-gap summary")
        raise HTTPException(
            status_code=500,
            detail="Unable to generate department skill-gap summary"
        )
    finally:
        cursor.close()
        db.close()


@app.get("/hr/skill-gap/{emp_id}")
def employee_skill_gap(emp_id: int, request: Request):
    require_roles(request, ["admin", "hr"])

    try:
        result = generate_learning_roadmap(emp_id)
        return {
            "message": "Skill gap analysis completed",
            "analysis_id": result.get("analysis_id"),
            "employee": result["employee"],
            "skill_gaps": result["skill_gaps"],
            "learning_roadmap": result["learning_roadmap"],
            "saved": result.get("saved", False)
        }
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except RuntimeError:
        logging.exception("Skill gap analysis failed")
        raise HTTPException(
            status_code=502,
            detail="Unable to generate learning roadmap"
        )
    except Exception:
        logging.exception("Unexpected skill gap API error")
        raise HTTPException(
            status_code=500,
            detail="Skill gap analysis failed"
        )

# ============================================================
# AI SKILL GAP ANALYSIS HISTORY
# HR / ADMIN ONLY
# ============================================================

def ensure_skill_gap_history_table():
    """Create the analysis history table if it does not exist yet."""
    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS skill_gap_analysis_history (
                analysis_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                emp_id INT NOT NULL,
                employee_name VARCHAR(100) NOT NULL,
                department VARCHAR(50),
                designation VARCHAR(100),
                skill_gap_data JSON NOT NULL,
                learning_roadmap LONGTEXT NOT NULL,
                assessed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_skill_gap_history_emp_date (emp_id, assessed_at),
                CONSTRAINT fk_skill_gap_history_employee
                    FOREIGN KEY (emp_id)
                    REFERENCES employees(emp_id)
                    ON DELETE CASCADE
            )
        """)
        db.commit()
    finally:
        cursor.close()
        db.close()


@app.get("/hr/skill-gap/{emp_id}/history")
def employee_skill_gap_history(emp_id: int, request: Request):
    require_roles(request, ["admin", "hr"])

    if emp_id <= 0:
        raise HTTPException(status_code=400, detail="Employee ID must be greater than zero")

    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        ensure_skill_gap_history_table()

        cursor.execute(
            """
            SELECT
                analysis_id,
                emp_id,
                employee_name,
                department,
                designation,
                skill_gap_data,
                learning_roadmap,
                assessed_at
            FROM skill_gap_analysis_history
            WHERE emp_id = %s
            ORDER BY assessed_at DESC, analysis_id DESC
            LIMIT 50
            """,
            (emp_id,)
        )
        records = cursor.fetchall()

        for record in records:
            skill_data = record.get("skill_gap_data")
            if isinstance(skill_data, str):
                try:
                    record["skill_gap_data"] = json.loads(skill_data)
                except (TypeError, ValueError):
                    record["skill_gap_data"] = []
            record["assessed_at"] = (
                record["assessed_at"].isoformat()
                if record.get("assessed_at") else None
            )

        return {
            "emp_id": emp_id,
            "total_records": len(records),
            "history": records
        }

    except Exception:
        logging.exception("Unable to fetch skill gap history for emp_id=%s", emp_id)
        raise HTTPException(
            status_code=500,
            detail="Unable to fetch skill gap analysis history"
        )
    finally:
        cursor.close()
        db.close()

