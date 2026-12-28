from db_connection import get_connection
from passlib.context import CryptContext

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)

from getpass import getpass

new_password = getpass("Enter New Password: ")
password_hash = pwd_context.hash(new_password)

db = get_connection()
cursor = db.cursor()

cursor.execute(
    "UPDATE users SET password_hash = %s WHERE email = %s",
    (password_hash, "hr@bajaj.com")
)

db.commit()

print("Password reset successfully!")

cursor.close()
db.close()  
