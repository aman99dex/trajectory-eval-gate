from tests.fakes import ask, call, done, node, resume
from trajeval.match import MatchOptions, compare, normalize, options

STRICT = MatchOptions()
SUBSET = MatchOptions(mode="ordered_subset")


def traj(*steps, final=None):
    return {"steps": list(steps), "final": final or done()}


GOLDEN = traj(call("lookup", id=1), ask("refund", amount=40), resume(), call("refund", amount=40))


def test_identical_trajectories_match_in_both_modes():
    assert compare(GOLDEN, GOLDEN, STRICT) == ([], "")
    assert compare(GOLDEN, GOLDEN, SUBSET) == ([], "")


def test_strict_rejects_an_extra_step_and_points_at_it():
    actual = traj(call("lookup", id=1), call("lookup", id=1), ask("refund", amount=40), resume(),
                  call("refund", amount=40))
    problems, diff = compare(GOLDEN, actual, STRICT)
    assert problems[0].startswith("step 2: expected `interrupt approval")
    assert "got `tool_call lookup" in problems[0]
    assert "+tool_call lookup" in diff


def test_strict_reports_a_run_that_stops_early():
    actual = traj(call("lookup", id=1), ask("refund", amount=40), resume())
    problems, _ = compare(GOLDEN, actual, STRICT)
    assert problems[0] == 'step 4: expected `tool_call refund {"args": {"amount": 40}}`, got `(end of run)`'


def test_strict_rejects_reordered_steps():
    golden = traj(call("a"), call("b"))
    problems, diff = compare(golden, traj(call("b"), call("a")), STRICT)
    assert problems[0] == 'step 1: expected `tool_call a {"args": {}}`, got `tool_call b {"args": {}}`'
    assert "-tool_call b" in diff and "+tool_call b" in diff


def test_ordered_subset_allows_extra_steps():
    actual = traj(node(), call("lookup", id=1), call("search", q="x"), ask("refund", amount=40), resume(),
                  call("refund", amount=40), call("log"))
    assert compare(GOLDEN, actual, SUBSET) == ([], "")


def test_ordered_subset_still_catches_reordering():
    golden = traj(call("a"), call("b"))
    problems, _ = compare(golden, traj(call("b"), call("x"), call("a")), SUBSET)
    assert problems[0] == 'expected step 2 `tool_call b {"args": {}}` not found in order in the actual run'


def test_ordered_subset_catches_a_missing_step():
    actual = traj(call("lookup", id=1), call("refund", amount=40))
    problems, _ = compare(GOLDEN, actual, SUBSET)
    assert problems[0].startswith("expected step 2 `interrupt approval")


def test_ignored_step_types_are_dropped_from_both_sides():
    golden = traj(node("agent"), call("a"), node("tools"))
    actual = traj(call("a"), node("other"))
    assert compare(golden, actual, STRICT)[0]
    assert compare(golden, actual, MatchOptions(ignore_step_types=("node",))) == ([], "")


def test_ignore_args_removes_only_that_tools_arg():
    opts = MatchOptions(ignore_args=("email.body",))
    golden = traj(call("email", to="a@x", body="Hi"), call("note", body="kept"))
    actual = traj(call("email", to="a@x", body="Hello"), call("note", body="kept"))
    assert compare(golden, actual, opts) == ([], "")
    changed_other_tool = traj(call("email", to="a@x", body="Hello"), call("note", body="changed"))
    assert compare(golden, changed_other_tool, opts)[0]
    changed_recipient = traj(call("email", to="b@x", body="Hi"), call("note", body="kept"))
    assert compare(golden, changed_recipient, opts)[0]


def test_ignore_args_supports_nested_paths():
    opts = MatchOptions(ignore_args=("email.meta.sent_at",))
    golden = traj(call("email", meta={"sent_at": 1, "lang": "en"}))
    assert compare(golden, traj(call("email", meta={"sent_at": 2, "lang": "en"})), opts) == ([], "")
    assert compare(golden, traj(call("email", meta={"sent_at": 2, "lang": "fr"})), opts)[0]


def test_ignore_args_also_applies_to_the_approval_payload_for_that_tool():
    opts = MatchOptions(ignore_args=("email.body",))
    golden = traj(ask("email", body="Hi"), resume(), call("email", body="Hi"))
    actual = traj(ask("email", body="Hello"), resume(), call("email", body="Hello"))
    assert compare(golden, actual, opts) == ([], "")


def test_normalize_does_not_mutate_the_input():
    steps = [call("email", body="Hi")]
    normalize(steps, MatchOptions(ignore_args=("email.body",)))
    assert steps == [call("email", body="Hi")]


def test_changed_argument_is_reported_field_by_field():
    actual = traj(call("lookup", id=1), ask("refund", amount=55), resume(), call("refund", amount=55, note="x"))
    problems, _ = compare(GOLDEN, actual, STRICT)
    assert problems[0].startswith("step 2: expected `interrupt approval")
    assert "interrupt approval.payload.args.amount: expected 40, got 55" in problems
    assert "tool_call refund.args.amount: expected 40, got 55" in problems
    assert 'tool_call refund.args.note: unexpected "x"' in problems


def test_missing_argument_is_reported():
    problems, _ = compare(traj(call("a", x=1, y=2)), traj(call("a", x=1)), STRICT)
    assert "tool_call a.args.y: missing (expected 2)" in problems


def test_final_status_is_always_compared():
    problems, diff = compare(GOLDEN, {**GOLDEN, "final": {"status": "failed"}}, SUBSET)
    assert problems == ["final.status: expected 'completed', got 'failed'"]
    assert diff == ""


def test_final_output_is_compared_only_when_enabled():
    actual = {**GOLDEN, "final": done("different words")}
    assert compare(GOLDEN, actual, STRICT) == ([], "")
    problems, _ = compare(GOLDEN, actual, MatchOptions(compare_final_output=True))
    assert problems == ['final.output: expected "ok", got "different words"']


def test_case_overrides_replace_project_defaults_key_by_key():
    opts = options({"mode": "strict", "ignore_args": ["a.b"], "ignore_step_types": ["node"]},
                   {"ignore_args": ["c.d"]})
    assert opts == MatchOptions(mode="strict", ignore_args=("c.d",), ignore_step_types=("node",))
    assert options({}, {}) == MatchOptions()
