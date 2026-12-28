
from db_connection import get_connection

print("=== CHANGE HR EMAIL ===")

old_email = input("Enter current HR email: ").strip()
new_email = input("Enter new HR email: ").strip()

if not old_email or not new_email:
    print("Email cannot be empty.")
    raise SystemExit

db = get_connection()
cursor = db.cursor()

try:
    cursor.execute(
        """
        UPDATE users
        SET email = %s
        WHERE email = %s AND role = 'hr'
        """,
        (new_email, old_email)
    )

    if cursor.rowcount == 1:
        db.commit()
        print("HR email updated successfully!")
    else:
        db.rollback()
        print("HR account not found. Check current email.")

except Exception as e:
    db.rollback()
    print("Error:", e)

finally:
    cursor.close()
    db.close()
