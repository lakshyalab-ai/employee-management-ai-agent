import pandas as pd
from sqlalchemy import create_engine
from pathlib import Path

# Step 1: Read Excel file
file_path = Path(__file__).resolve().parent.parent / "data" / "employee.xlsx"

df = pd.read_excel(file_path)

print("Excel Data:")
print(df)

# Step 2: Connect to MySQL
engine = create_engine(
    "mysql+pymysql://root:sql%40200619@localhost/employee_db"
)

# Step 3: Insert data into MySQL
df.to_sql(
    name="employees",
    con=engine,
    if_exists="append",
    index=False
)

print("Data successfully inserted into MySQL!")