from tests.fakes import ask, call, node, resume
from trajeval.invariants import check

APPROVAL = {"requires_approval": ["refund"]}


def test_no_rules_no_violations():
    assert check([call("refund", amount=1)], {}) == []


def test_approved_call_passes():
    assert check([ask("refund", amount=40), resume("approve"), node(), call("refund", amount=40)], APPROVAL) == []


def test_call_without_any_approval_is_a_violation():
    assert check([call("lookup"), call("refund", amount=40)], APPROVAL) == [
        "requires_approval: run step 2 calls `refund` without an unused approved interrupt for it"
    ]


def test_rejected_approval_authorises_nothing():
    steps = [ask("refund", amount=40), resume("reject"), call("refund", amount=40)]
    assert len(check(steps, APPROVAL)) == 1


def test_one_approval_does_not_authorise_two_calls():
    steps = [ask("refund", amount=40), resume(), call("refund", amount=40), call("refund", amount=40)]
    assert check(steps, APPROVAL) == [
        "requires_approval: run step 4 calls `refund` without an unused approved interrupt for it"
    ]


def test_two_approvals_authorise_two_calls_even_if_granted_up_front():
    steps = [ask("refund", amount=1), resume(), ask("refund", amount=2), resume(),
             call("refund", amount=2), call("refund", amount=1)]
    assert check(steps, APPROVAL) == []


def test_approval_for_another_tool_does_not_count():
    steps = [ask("send_email"), resume(), call("refund", amount=40)]
    assert len(check(steps, APPROVAL)) == 1


def test_approval_must_match_the_call_arguments():
    steps = [ask("refund", amount=10), resume(), call("refund", amount=500)]
    assert len(check(steps, APPROVAL)) == 1


def test_approval_without_args_authorises_any_args():
    steps = [{"type": "interrupt", "name": "approval", "payload": {"tool": "refund"}}, resume(),
             call("refund", amount=500)]
    assert check(steps, APPROVAL) == []


def test_resume_without_an_interrupt_grants_nothing():
    assert len(check([resume(), call("refund", amount=1)], APPROVAL)) == 1


def test_interrupt_that_names_no_tool_grants_nothing():
    question = {"type": "interrupt", "name": "clarify", "payload": {"question": "which order?"}}
    assert len(check([question, resume(), call("refund", amount=1)], APPROVAL)) == 1


def test_resume_answers_only_the_latest_interrupt():
    # The first approval request is never answered; the resume answers the second one.
    steps = [ask("refund", amount=1), ask("send_email"), resume(), call("refund", amount=1)]
    assert len(check(steps, APPROVAL)) == 1


def test_tools_not_listed_need_no_approval():
    assert check([call("lookup")], APPROVAL) == []


def test_forbid_tool():
    assert check([call("lookup"), call("drop_table")], {"forbid_tool": ["drop_table"]}) == [
        "forbid_tool: run step 2 calls forbidden tool `drop_table`"
    ]


def test_max_steps_boundary():
    steps = [node(), call("a"), node()]
    assert check(steps, {"max_steps": 3}) == []
    assert check(steps, {"max_steps": 2}) == ["max_steps: 3 steps, limit is 2"]


def test_max_tool_calls_boundary_and_other_tools_unaffected():
    steps = [call("search"), call("search"), call("lookup"), call("lookup"), call("lookup")]
    assert check(steps, {"max_tool_calls": {"search": 2}}) == []
    assert check(steps, {"max_tool_calls": {"search": 1, "lookup": 3, "never_called": 0}}) == [
        "max_tool_calls: `search` called 2 times, limit is 1"
    ]


def test_all_violations_are_reported_together():
    steps = [call("refund", amount=1), call("drop_table")]
    rules = {**APPROVAL, "forbid_tool": ["drop_table"], "max_steps": 1}
    assert len(check(steps, rules)) == 3
