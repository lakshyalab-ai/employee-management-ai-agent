from airflow import DAG
from airflow.operators.python import PythonOperator
from datetime import datetime

def extract_data():
    print("Step 1: Extracting data from Excel")

def transform_data():
    print("Step 2: Transforming employee data")

def load_data():
    print("Step 3: Loading data into MySQL")

with DAG(
    dag_id="employee_etl_pipeline",
    start_date=datetime(2026, 12, 15),
    schedule=None,
    catchup=False
) as dag:

    extract = PythonOperator(
        task_id="extract",
        python_callable=extract_data
    )

    transform = PythonOperator(
        task_id="transform",
        python_callable=transform_data
    )

    load = PythonOperator(
        task_id="load",
        python_callable=load_data
    )

    extract >> transform >> load