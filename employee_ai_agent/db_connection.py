
import os
from pathlib import Path

import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

# Project configuration
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Database configuration
DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME"),
    "connection_timeout": 10
}

# Validate database configuration
missing = [
    key for key in ("host", "user", "password", "database")
    if not DB_CONFIG[key]
]

if missing:
    raise RuntimeError(
        f"Missing database configuration: {', '.join(missing)}"
    )

# Create MySQL connection pool
try:
    connection_pool = pooling.MySQLConnectionPool(
        pool_name="employee_ai_pool",
        pool_size=5,
        pool_reset_session=True,
        **DB_CONFIG
    )

except mysql.connector.Error as error:
    raise RuntimeError(
        f"Database pool initialization failed: {error}"
    ) from error


# Get database connection
def get_connection():
    try:
        return connection_pool.get_connection()

    except mysql.connector.Error as error:
        raise RuntimeError(
            f"Unable to get database connection: {error}"
        ) from error
