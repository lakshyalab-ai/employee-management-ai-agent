
"""
LangGraph orchestration layer for Employee AI HRMS.

Routes requests to focused specialist nodes and reuses the existing Gemini
employee_agent and its role-scoped database tools.
"""

from typing import TypedDict, Literal

from langgraph.graph import StateGraph, START, END
from agent import employee_agent


class HRMSState(TypedDict, total=False):
    message: str
    role: str
    user_id: int
    route: str
    response: str


def _route_request(message: str) -> Literal[
    "workforce_analytics",
    "finance_operations",
    "employee_operations"
]:
    text = (message or "").lower()

    analytics_terms = (
        "headcount", "employee count", "department count",
        "salary analysis", "salary distribution",
        "average salary", "highest salary", "lowest salary",
        "total salary", "growth", "joining trend",
        "workforce", "analytics", "statistics", "attrition",
    )

    finance_terms = (
        "fund", "funds", "balance", "available amount",
        "budget", "financial", "finance",
    )

    if any(term in text for term in analytics_terms):
        return "workforce_analytics"

    if any(term in text for term in finance_terms):
        return "finance_operations"

    return "employee_operations"


def supervisor_node(state: HRMSState) -> HRMSState:
    return {
        "route": _route_request(state.get("message", ""))
    }


def workforce_analytics_agent(state: HRMSState) -> HRMSState:
    prompt = (
        "You are the Workforce Intelligence specialist inside an HRMS. "
        "Handle workforce metrics, department headcount, salary statistics, "
        "salary bands, and employee joining trends. Use existing database "
        "tools for every factual claim. Do not invent attrition or workforce "
        "metrics; explain when available tools/data cannot support a request. "
        "Do not perform writes. User request: "
        + state["message"]
    )

    return {
        "response": employee_agent(prompt, state["role"])
    }


def finance_operations_agent(state: HRMSState) -> HRMSState:
    prompt = (
        "You are the Finance Operations specialist inside an HRMS. "
        "Answer fund-balance and salary-related finance questions using only "
        "existing role-authorized tools. Never claim funds were transferred, "
        "paid, or disbursed. Respect the user's role permissions. User request: "
        + state["message"]
    )

    return {
        "response": employee_agent(prompt, state["role"])
    }


def employee_operations_agent(state: HRMSState) -> HRMSState:
    prompt = (
        "You are the Employee Operations specialist inside an HRMS. "
        "Handle employee lookup, department filtering, duplicate checks, and "
        "employee add/update proposals using existing tools only. Never delete "
        "employees through AI. Add/update requests must remain pending for the "
        "existing Admin approval workflow; never claim completion before approval. "
        "Collect all required fields before submitting a proposal. User request: "
        + state["message"]
    )

    return {
        "response": employee_agent(prompt, state["role"])
    }


def _select_specialist(state: HRMSState) -> str:
    return state.get("route", "employee_operations")


_builder = StateGraph(HRMSState)

_builder.add_node("supervisor", supervisor_node)
_builder.add_node("workforce_analytics", workforce_analytics_agent)
_builder.add_node("finance_operations", finance_operations_agent)
_builder.add_node("employee_operations", employee_operations_agent)

_builder.add_edge(START, "supervisor")

_builder.add_conditional_edges(
    "supervisor",
    _select_specialist,
    {
        "workforce_analytics": "workforce_analytics",
        "finance_operations": "finance_operations",
        "employee_operations": "employee_operations",
    },
)

_builder.add_edge("workforce_analytics", END)
_builder.add_edge("finance_operations", END)
_builder.add_edge("employee_operations", END)

hrms_graph = _builder.compile()


def hrms_agent(
    user_input: str,
    role: str,
    user_id: int | None = None
) -> str:

    if not user_input or not user_input.strip():
        return "Please enter a request."

    result = hrms_graph.invoke({
        "message": user_input.strip(),
        "role": (role or "").strip().lower(),
        "user_id": user_id,
    })

    return result.get(
        "response",
        "I could not generate a response."
    )
