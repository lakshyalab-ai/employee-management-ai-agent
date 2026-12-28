
import pandas as pd
from pathlib import Path

# Excel file ka path
file_path = Path(__file__).resolve().parent.parent / "data" / "employee_test.xlsx"

# Excel read karna
df = pd.read_excel(file_path)

# Duplicate emp_id find karna
duplicates = df[df.duplicated(subset=["emp_id"], keep=False)]

# Duplicate report ka path
report_path = Path(__file__).resolve().parent.parent / "data" / "duplicate_report.xlsx"

# Report generate karna
if not duplicates.empty:
    duplicates.to_excel(report_path, index=False)
    print("Duplicate emp_id found!")
    print(duplicates)
    print("Report generated successfully!")
else:
    print("No duplicate emp_id found!")
