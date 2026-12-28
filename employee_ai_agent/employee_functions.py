from db_connection import get_connection


# 1. SEARCH EMPLOYEE
def search_employee(emp_id):
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT * FROM employees WHERE emp_id = %s",
            (emp_id,)
        )
        return cursor.fetchone()
    finally:
        cursor.close()
        db.close()


# 2. DEPARTMENT FILTER
def department_filter(dept):
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT * FROM employees WHERE dept = %s",
            (dept,)
        )
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 3. SALARY ANALYSIS
def salary_analysis():
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                AVG(salary) AS average_salary,
                MAX(salary) AS highest_salary,
                MIN(salary) AS lowest_salary,
                SUM(salary) AS total_salary
            FROM employees
        """)
        return cursor.fetchone()
    finally:
        cursor.close()
        db.close()


# 4. DEPARTMENT-WISE EMPLOYEE COUNT
def department_employee_count():
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                dept,
                COUNT(*) AS total_employees
            FROM employees
            GROUP BY dept
            ORDER BY total_employees DESC
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 5. SALARY DISTRIBUTION
def salary_distribution():
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                CASE
                    WHEN salary < 30000 THEN 'Below 30,000'
                    WHEN salary < 50000 THEN '30,000 - 49,999'
                    WHEN salary < 75000 THEN '50,000 - 74,999'
                    WHEN salary < 100000 THEN '75,000 - 99,999'
                    ELSE '100,000 and above'
                END AS salary_range,
                COUNT(*) AS employee_count
            FROM employees
            GROUP BY salary_range
            ORDER BY MIN(salary)
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 6. EMPLOYEE GROWTH INSIGHTS
def employee_growth_insights():
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                YEAR(joining_date) AS joining_year,
                COUNT(*) AS employees_joined
            FROM employees
            WHERE joining_date IS NOT NULL
            GROUP BY YEAR(joining_date)
            ORDER BY joining_year
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 7. DUPLICATE EMAIL DETECTION
def duplicate_employee():
    """Return every employee record that shares an email address, including IDs and names."""
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                e.emp_id,
                e.emp_name,
                e.dept,
                e.desig,
                duplicates.duplicate_count
            FROM employees AS e
            INNER JOIN (
                SELECT
                    LOWER(TRIM(email)) AS email_key,
                    COUNT(*) AS duplicate_count
                FROM employees
                WHERE email IS NOT NULL
                  AND TRIM(email) <> ''
                GROUP BY LOWER(TRIM(email))
                HAVING COUNT(*) > 1
            ) AS duplicates
                ON LOWER(TRIM(e.email)) = duplicates.email_key
            ORDER BY duplicates.duplicate_count DESC, LOWER(TRIM(e.email)), e.emp_id
        """)
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 8. SEARCH EMPLOYEE BY EMAIL
def search_employee_by_email(email: str):
    """Find employee records by exact email address, case-insensitively."""
    normalized_email = (email or "").strip().lower()
    if not normalized_email or "@" not in normalized_email:
        return []

    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT emp_id, emp_name, dept, desig, email, joining_date
            FROM employees
            WHERE LOWER(TRIM(email)) = %s
            ORDER BY emp_id
            """,
            (normalized_email,)
        )
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 8. FUND BALANCE CHECK (READ ONLY)
def check_fund_balance(requested_amount):
    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        requested_amount = float(requested_amount)

        if requested_amount <= 0:
            return {"error": "Amount must be greater than zero"}

        cursor.execute(
            "SELECT available_balance FROM funds WHERE fund_id = 1"
        )

        result = cursor.fetchone()

        if not result:
            return {"error": "Fund Record Not Found!"}

        available_balance = float(result["available_balance"])
        shortfall = max(requested_amount - available_balance, 0)

        status = (
            "SUFFICIENT"
            if requested_amount <= available_balance
            else "INSUFFICIENT"
        )

        return {
            "available_balance": available_balance,
            "requested_amount": requested_amount,
            "shortfall": shortfall,
            "status": status
        }

    finally:
        cursor.close()
        db.close()


# 9. VIEW ALL EMPLOYEES
def get_all_employees():
    db = get_connection()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM employees")
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# 10. ADD EMPLOYEE
def add_employee(emp_id, emp_name, dept, desig, salary, email, joining_date):
    db = get_connection()
    cursor = db.cursor()
    try:
        query = """
            INSERT INTO employees
            (emp_id, emp_name, dept, desig, salary, email, joining_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(query, (
            emp_id, emp_name, dept, desig,
            salary, email, joining_date
        ))
        db.commit()
        return {"message": "Employee added successfully"}
    except Exception:
        db.rollback()
        raise
    finally:
        cursor.close()
        db.close()


# 11. UPDATE EMPLOYEE
def update_employee(emp_id, emp_name, dept, desig, salary, email, joining_date):
    db = get_connection()
    cursor = db.cursor()
    try:
        query = """
            UPDATE employees
            SET emp_name = %s,
                dept = %s,
                desig = %s,
                salary = %s,
                email = %s,
                joining_date = %s
            WHERE emp_id = %s
        """
        cursor.execute(query, (
            emp_name, dept, desig, salary,
            email, joining_date, emp_id
        ))
        db.commit()

        if cursor.rowcount == 0:
            return {"message": "Employee not found or no changes made"}

        return {"message": "Employee updated successfully"}
    except Exception:
        db.rollback()
        raise
    finally:
        cursor.close()
        db.close()


# 12. DELETE EMPLOYEE
def delete_employee(emp_id):
    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            "DELETE FROM employees WHERE emp_id = %s",
            (emp_id,)
        )
        db.commit()

        if cursor.rowcount == 0:
            return {"message": "Employee not found"}

        return {"message": "Employee deleted successfully"}
    except Exception:
        db.rollback()
        raise
    finally:
        cursor.close()
        db.close()


# 13. ADD FUNDS
def add_funds(amount):
    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        amount = float(amount)

        if amount <= 0:
            return {"error": "Amount must be greater than zero"}

        cursor.execute("""
            UPDATE funds
            SET available_balance = available_balance + %s
            WHERE fund_id = 1
        """, (amount,))

        if cursor.rowcount == 0:
            return {"error": "Fund record not found"}

        db.commit()

        cursor.execute("""
            SELECT available_balance
            FROM funds
            WHERE fund_id = 1
        """)

        result = cursor.fetchone()

        return {
            "message": "Funds added successfully",
            "added_amount": amount,
            "new_balance": float(result["available_balance"])
        }

    except Exception:
        db.rollback()
        raise

    finally:
        cursor.close()
        db.close()


# 14. RECORD AUDIT LOG
def record_audit_log(user_id, action, details):
    db = get_connection()
    cursor = db.cursor()

    try:
        query = """
            INSERT INTO audit_logs (user_id, action, details)
            VALUES (%s, %s, %s)
        """

        cursor.execute(query, (user_id, action, details))
        db.commit()

        return {"message": "Audit log recorded successfully"}

    except Exception:
        db.rollback()
        raise

    finally:
        cursor.close()
        db.close()


# 15. GET AUDIT LOGS
def get_audit_logs():
    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        query = """
            SELECT
                log_id,
                user_id,
                action,
                details,
                created_at
            FROM audit_logs
            ORDER BY created_at DESC
        """

        cursor.execute(query)
        return cursor.fetchall()

    finally:
        cursor.close()
        db.close()
