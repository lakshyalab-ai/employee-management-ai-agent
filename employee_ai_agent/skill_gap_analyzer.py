import json
import logging

from db_connection import get_connection
from agent import client, MODEL

logger = logging.getLogger("skill_gap_analyzer")


def get_employee_skill_data(emp_id):
    """Fetch employee details and compare current skills with role requirements."""

    db = get_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT emp_id, emp_name, dept, desig
            FROM employees
            WHERE emp_id = %s
            """,
            (emp_id,)
        )

        employee = cursor.fetchone()

        if not employee:
            raise ValueError("Employee not found.")

        cursor.execute(
            """
            SELECT
                r.skill_name,
                CASE
                    WHEN COALESCE(s.verified, FALSE) = TRUE
                    THEN COALESCE(s.proficiency_level, 0)
                    ELSE 0
                END AS current_level,
                CASE
                    WHEN s.id IS NOT NULL AND COALESCE(s.verified, FALSE) = FALSE
                    THEN s.proficiency_level
                    ELSE NULL
                END AS pending_verification_level,
                r.required_level,
                GREATEST(
                    r.required_level - CASE
                        WHEN COALESCE(s.verified, FALSE) = TRUE
                        THEN COALESCE(s.proficiency_level, 0)
                        ELSE 0
                    END,
                    0
                ) AS skill_gap,
                COALESCE(s.verified, FALSE) AS verified
            FROM designation_required_skills r
            LEFT JOIN employee_skills s
                ON s.emp_id = %s
                AND LOWER(TRIM(s.skill_name)) =
                    LOWER(TRIM(r.skill_name))
            WHERE LOWER(TRIM(r.designation)) =
                  LOWER(TRIM(%s))
            ORDER BY skill_gap DESC, r.skill_name
            """,
            (emp_id, employee["desig"])
        )

        skills = cursor.fetchall()

        if not skills:
            raise ValueError(
                "No required skills configured for this designation."
            )

        return employee, skills

    finally:
        cursor.close()
        db.close()


def save_skill_gap_analysis(employee, skills, roadmap):
    """
    Save one complete analysis run.
    Each run is stored once, including its skill snapshot and AI roadmap.
    """

    db = get_connection()
    cursor = db.cursor()

    try:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS skill_gap_analysis_history (
                analysis_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                emp_id INT NOT NULL,
                employee_name VARCHAR(100) NOT NULL,
                department VARCHAR(50),
                designation VARCHAR(100),
                skill_gap_data JSON NOT NULL,
                learning_roadmap LONGTEXT NOT NULL,
                assessed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_skill_gap_history_emp_date (emp_id, assessed_at),
                CONSTRAINT fk_skill_gap_history_employee
                    FOREIGN KEY (emp_id)
                    REFERENCES employees(emp_id)
                    ON DELETE CASCADE
            )
            """
        )

        cursor.execute(
            """
            INSERT INTO skill_gap_analysis_history
            (
                emp_id,
                employee_name,
                department,
                designation,
                skill_gap_data,
                learning_roadmap
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                employee["emp_id"],
                employee["emp_name"],
                employee["dept"],
                employee["desig"],
                json.dumps(skills, default=str),
                roadmap
            )
        )

        analysis_id = cursor.lastrowid
        db.commit()
        return analysis_id

    except Exception:
        db.rollback()
        logger.exception("Unable to save skill gap analysis history")
        raise RuntimeError(
            "AI roadmap was generated, but saving the analysis history failed."
        )

    finally:
        cursor.close()
        db.close()


def generate_learning_roadmap(emp_id):
    """Generate a personalized roadmap and save the analysis in MySQL."""

    employee, skills = get_employee_skill_data(emp_id)

    skill_data = json.dumps(skills, default=str)

    prompt = f"""
You are an expert corporate Learning and Development AI.

Create a personalized skill improvement roadmap using the
employee information and skill-gap data below.

EMPLOYEE:
Name: {employee['emp_name']}
Employee ID: {employee['emp_id']}
Department: {employee['dept']}
Designation: {employee['desig']}

SKILL GAP DATA:
{skill_data}

Instructions:

1. Analyze each skill's current level and required level.
2. Prioritize skills with the largest gaps.
3. Explain why each skill matters for this designation.
4. Create a practical 30-day learning roadmap.
5. Include weekly learning goals and practical exercises.
6. Suggest projects that demonstrate the improved skills.
7. Recommend measurable outcomes to track progress.
8. Do not invent employee skills or assessment results.
9. Levels range from 1 (Beginner) to 5 (Expert).
10. ONLY use current_level when calculating confirmed capability.
11. An unverified skill has current_level = 0 for this analysis.
12. If pending_verification_level has a value, show it separately as
    employee-reported and pending HR verification. Never treat it as
    confirmed proficiency or reduce the skill gap using that value.
13. If verified is false and pending_verification_level is null, explain
    that no skill profile has been submitted for that required skill.

Return the response in clear Markdown with these sections:

- Employee Skill Summary
- Biggest Skill Gaps
- Priority Recommendations
- 30-Day Learning Roadmap
- Practical Projects
- Progress Measurement
"""

    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt
        )

        roadmap = response.text

        if not roadmap or not roadmap.strip():
            raise RuntimeError("Gemini returned an empty response.")

        analysis_id = save_skill_gap_analysis(
            employee,
            skills,
            roadmap
        )

        return {
            "analysis_id": analysis_id,
            "employee": employee,
            "skill_gaps": skills,
            "learning_roadmap": roadmap,
            "saved": True
        }

    except ValueError:
        raise

    except RuntimeError:
        raise

    except Exception:
        logger.exception("Skill gap roadmap generation failed")
        raise RuntimeError(
            "Unable to generate the AI learning roadmap."
        )
