import os
import json
import logging
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from employee_functions import (
    search_employee,
    search_employee_by_email,
    department_filter,
    salary_analysis,
    duplicate_employee,
    check_fund_balance,
    add_employee,
    update_employee,
    record_audit_log,
)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger("employee_ai")

API_KEY = os.getenv("GEMINI_API_KEY")
if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY not found. Check your .env file.")

client = genai.Client(api_key=API_KEY)
MODEL = "gemini-3.5-flash-lite"
VALID_ROLES = {"admin", "hr", "finance"}
WRITE_ROLES = {"admin", "hr"}


def format_result(function, *args):
    """Execute a database function and return a safe JSON result."""
    try:
        result = function(*args)
        return json.dumps({"success": True, "data": result}, default=str)
    except Exception:
        logger.exception("Database tool failed: %s", function.__name__)
        return json.dumps({
            "success": False,
            "error": "Unable to complete the database operation. Check the supplied values and database constraints.",
        })


def find_employee(emp_id: int) -> str:
    """Find one employee using the employee ID."""
    return format_result(search_employee, emp_id)


def filter_department(department: str) -> str:
    """Find employees in a department."""
    return format_result(department_filter, department.strip())


def analyze_salary() -> str:
    """Return average, highest, lowest and total salary statistics."""
    return format_result(salary_analysis)


def find_employee_by_email(email: str) -> str:
    """Find employee details using an exact email address."""
    return format_result(search_employee_by_email, email.strip().lower())


def find_duplicate_employees() -> str:
    """Find duplicate email groups and return each matching employee name, ID, department and designation."""
    return format_result(duplicate_employee)


def check_funds(requested_amount: float) -> str:
    """Check the available fund balance for an amount."""
    if requested_amount <= 0:
        return json.dumps({"success": False, "error": "Amount must be greater than zero."})
    return format_result(check_fund_balance, requested_amount)


def _valid_employee_values(emp_id, emp_name, dept, desig, salary, email, joining_date):
    if isinstance(emp_id, bool) or int(emp_id) <= 0:
        return "Employee ID must be a positive whole number."
    if not emp_name.strip() or not dept.strip() or not desig.strip():
        return "Employee name, department and designation are required."
    if float(salary) < 0:
        return "Salary cannot be negative."
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip()):
        return "Please provide a valid email address."
    try:
        date.fromisoformat(joining_date)
    except (TypeError, ValueError):
        return "Joining date must use YYYY-MM-DD format."
    return None


TOOL_REGISTRY = {
    "find_employee": {"function": find_employee, "roles": {"admin", "hr", "finance"}},
    "filter_department": {"function": filter_department, "roles": {"admin", "hr", "finance"}},
    "analyze_salary": {"function": analyze_salary, "roles": {"admin", "hr", "finance"}},
    "find_duplicate_employees": {"function": find_duplicate_employees, "roles": {"admin", "hr", "finance"}},
    "find_employee_by_email": {"function": find_employee_by_email, "roles": {"admin", "hr", "finance"}},
    "check_funds": {"function": check_funds, "roles": {"admin", "hr"}},
}


def employee_agent(user_input: str, role: str, user_id: int | None = None, conversation_history: list | None = None) -> str:
    role = (role or "").lower().strip()
    if role not in VALID_ROLES:
        return "Access denied. Invalid user role."
    if not user_input or not user_input.strip():
        return "Please enter a request."

    history_text = ""
    if conversation_history:
        safe_history = []
        for item in conversation_history[-10:]:
            if not isinstance(item, dict):
                continue
            speaker = str(item.get("role", "")).strip().lower()
            content = str(item.get("content", "")).strip()
            if speaker in {"user", "assistant"} and content:
                safe_history.append(f"{speaker.upper()}: {content[:2000]}")
        history_text = "\\n".join(safe_history)

    available_tools = [
        item["function"] for item in TOOL_REGISTRY.values() if role in item["roles"]
    ]

    # Write tools are only exposed to authenticated Admin/HR users.
    # The logged-in user ID comes from the server-side session, not the prompt.
    if role in WRITE_ROLES:
        def add_employee_tool(
            emp_id: int,
            emp_name: str,
            dept: str,
            desig: str,
            salary: float,
            email: str,
            joining_date: str,
        ) -> str:
            """Add an employee. Use YYYY-MM-DD for joining_date."""
            error = _valid_employee_values(emp_id, emp_name, dept, desig, salary, email, joining_date)
            if error:
                return json.dumps({"success": False, "error": error})
            result = add_employee(
                int(emp_id), emp_name.strip(), dept.strip(), desig.strip(),
                float(salary), email.strip().lower(), date.fromisoformat(joining_date)
            )
            if user_id is not None:
                record_audit_log(user_id, "AI_ADD_EMPLOYEE", f"AI added employee ID {int(emp_id)}")
            return json.dumps({"success": True, "data": result}, default=str)

        def update_employee_tool(
            emp_id: int,
            emp_name: str,
            dept: str,
            desig: str,
            salary: float,
            email: str,
            joining_date: str,
        ) -> str:
            """Update an existing employee. Use YYYY-MM-DD for joining_date."""
            error = _valid_employee_values(emp_id, emp_name, dept, desig, salary, email, joining_date)
            if error:
                return json.dumps({"success": False, "error": error})
            result = update_employee(
                int(emp_id), emp_name.strip(), dept.strip(), desig.strip(),
                float(salary), email.strip().lower(), date.fromisoformat(joining_date)
            )
            if result.get("message") == "Employee updated successfully" and user_id is not None:
                record_audit_log(user_id, "AI_UPDATE_EMPLOYEE", f"AI updated employee ID {int(emp_id)}")
            return json.dumps({"success": True, "data": result}, default=str)

        available_tools.extend([add_employee_tool, update_employee_tool])

    prompt = f"""
You are the Employee Management AI Agent for a company HRMS.
Authenticated role: {role}

Rules:
- Use tools for database facts. Never invent employee details or results.
- When a user supplies or asks to look up a specific employee email address, ALWAYS call find_employee_by_email. Return employee name, employee ID, department, designation, email and joining date.
- If an email matches multiple employee records, show every matching record and clearly flag the duplicate. Do not ask for an employee ID when the email is already supplied.
- When the user asks about duplicate emails, repeated email addresses, duplicate employee records, or asks for the names/IDs of employees in a duplicate report, ALWAYS call find_duplicate_employees.
- The duplicate report tool returns one row per matching employee, including emp_id, emp_name, department, designation and duplicate_count. Present employee names and emp_ids directly; do not ask the user to clarify which employees they mean when the immediately preceding conversation is about duplicate records.
- Treat short follow-up messages such as "give me their names", "I need their emp ID", "show IDs", or "department also" as referring to the latest relevant employee/duplicate results in the conversation history.
- If the relevant prior result is not present in the conversation history, rerun the relevant read-only tool rather than asking an unnecessary clarification.
- Finance is read-only: do not offer or attempt employee add/update/delete.
- Admin and HR may add and update employees using the provided tools.
- Before calling add_employee_tool or update_employee_tool, collect and verify every required field:
  employee ID, employee name, department, designation, salary, email and joining date (YYYY-MM-DD).
- If any required field is missing, ask the user for it. Do not guess.
- Clearly report the tool result. Never claim success if the tool reports failure.
- Employee deletion is not available through the AI Agent yet. Direct the user to the existing Delete Employee dashboard page; do not claim to delete anything.
- Fund checking only reports the result returned by its tool. Never claim that money was transferred or disbursed.
- Never reveal credentials, API keys, passwords or internal implementation details.

Recent conversation history (oldest to newest):
{history_text or 'No previous messages supplied.'}

User request:
{user_input}
"""

    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(tools=available_tools, temperature=0.2),
        )
        return response.text or "I could not generate a response."
    except Exception:
        logger.exception("Gemini employee agent request failed")
        return "The AI Agent encountered an error. Please try again."


if __name__ == "__main__":
    print("\n===== CORPORATE EMPLOYEE AI AGENT =====")
    print("Type exit to stop.")
    role = input("Enter role (admin/hr/finance): ").strip().lower()
    while True:
        user_input = input("\nYou: ").strip()
        if user_input.lower() == "exit":
            print("Agent stopped!")
            break
        if user_input:
            print("\nAI Agent:", employee_agent(user_input, role))
