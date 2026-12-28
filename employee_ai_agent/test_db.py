from db_connection import get_connection

try:
    db = get_connection()

    cursor = db.cursor()
    cursor.execute("SELECT DATABASE()")

    result = cursor.fetchone()

    print("Database connected successfully!")
    print("Database:", result[0])

    cursor.close()
    db.close()

except Exception as e:
    print("Database connection failed:", e)