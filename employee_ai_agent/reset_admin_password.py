
from getpass import getpass
from db_connection import get_connection
from passlib.context import CryptContext

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)

print("=== RESET ADMIN PASSWORD ===")

email = input("Enter Admin Email: ").strip()
new_password = getpass("Enter New Password: ")

if not email or len(new_password) < 8:
    print("Invalid email or password must be at least 8 characters.")
    raise SystemExit

db = get_connection()
cursor = db.cursor()

try:
    cursor.execute(
        """
        SELECT user_id FROM users
        WHERE email = %s AND role = 'admin'
        """,
        (email,)
    )

    if not cursor.fetchone():
        print("Admin account not found. Check the email.")
    else:
        password_hash = pwd_context.hash(new_password)

        cursor.execute(
            """
            UPDATE users
            SET password_hash = %s
            WHERE email = %s AND role = 'admin'
            """,
            (password_hash, email)
        )

        db.commit()
        print("Admin password updated successfully!")

except Exception as e:
    db.rollback()
    print("Error:", e)

finally:
    cursor.close()
    db.close()
