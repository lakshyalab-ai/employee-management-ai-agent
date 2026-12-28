
# from employee_functions import (
#     search_employee,
#     department_filter,
#     salary_analysis
# )


# while True:

#     print("\n===== EMPLOYEE MANAGEMENT SYSTEM =====")

#     print("1. Search Employee")
#     print("2. Department Filter")
#     print("3. Salary Analysis")
#     print("4. Exit")

#     choice = input("\nEnter Your Choice: ")

#     if choice == "1":

#         emp_id = int(input("Enter Employee ID: "))
#         search_employee(emp_id)

#     elif choice == "2":

#         dept = input("Enter Department: ")
#         department_filter(dept)

#     elif choice == "3":

#         salary_analysis()

#     elif choice == "4":

#         print("Thank You!")
#         break

#     else:

#         print("Invalid Choice! Try Again.")





from employee_functions import (
    search_employee,
    department_filter,
    salary_analysis,
    duplicate_employee
)


while True:

    print("\n===== EMPLOYEE MANAGEMENT SYSTEM =====")

    print("1. Search Employee")
    print("2. Department Filter")
    print("3. Salary Analysis")
    print("4. Duplicate Employee Detection")
    print("5. Exit")

    choice = input("\nEnter Your Choice: ")

    if choice == "1":

        emp_id = int(input("Enter Employee ID: "))
        search_employee(emp_id)

    elif choice == "2":

        dept = input("Enter Department: ")
        department_filter(dept)

    elif choice == "3":

        salary_analysis()

    elif choice == "4":

        duplicate_employee()

    elif choice == "5":

        print("Thank You!")
        break

    else:

        print("Invalid Choice! Try Again.")
