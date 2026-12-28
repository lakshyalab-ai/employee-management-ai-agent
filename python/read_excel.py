import pandas as pd
from pathlib import Path

file_path = Path(__file__).resolve().parent.parent / "data" / "employee.xlsx"

df = pd.read_excel(file_path)

print(df)
print("\nTotal Employees:", len(df))