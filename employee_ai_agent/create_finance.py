
from getpass import getpass

from db_connection import get_connection
from passlib.context import CryptContext

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)

print("=== CREATE FINANCE ACCOUNT ===")

name = input("Enter Finance Name: ").strip()
email = input("Enter Finance Email: ").strip()
password = getpass("Create Finance Password: ")

if not name or not email or len(password) < 8:
    print("Invalid details. Password must be at least 8 characters.")
    raise SystemExit

db = get_connection()
cursor = db.cursor()

try:
    cursor.execute(
        "SELECT user_id FROM users WHERE email = %s",
        (email,)
    )

    if cursor.fetchone():
        print("This email is already registered.")
    else:
        password_hash = pwd_context.hash(password)

        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, role)
            VALUES (%s, %s, %s, %s)
            """,
            (name, email, password_hash, "finance")
        )

        db.commit()
        print("finance account created successfully!")

except Exception as e:
    db.rollback()
    print("Error:", e)

finally:
    cursor.close()
    db.close()
