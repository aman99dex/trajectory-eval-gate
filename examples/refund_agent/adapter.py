"""trajeval adapter for the refund agent: one case in, one trajectory out."""

from . import agent


def run_case(case):
    result = agent.run_agent(
        case["input"]["order_id"],
        case.get("model_script", []),
        case.get("decisions", []),
    )
    return {"schema_version": 1, "case_id": case["case_id"], **result}
