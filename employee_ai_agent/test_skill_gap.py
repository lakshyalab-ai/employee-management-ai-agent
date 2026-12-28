
from skill_gap_analyzer import generate_learning_roadmap

try:
    result = generate_learning_roadmap(104)

    print("\n========== EMPLOYEE ==========")
    print(result["employee"])

    print("\n========== SKILL GAPS ==========")
    for skill in result["skill_gaps"]:
        print(
            skill["skill_name"],
            "| Current:", skill["current_level"],
            "| Required:", skill["required_level"],
            "| Gap:", skill["skill_gap"]
        )

    print("\n========== AI LEARNING ROADMAP ==========")
    print(result["learning_roadmap"])

except Exception as e:
    print("ERROR:", e)
