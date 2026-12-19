import copy

import pytest

from tests.fakes import call, done, resume
from trajeval import config
from trajeval.schema import SchemaError, validate_case, validate_trajectory

CASE = {
    "schema_version": 1,
    "case_id": "c1",
    "input": {"order_id": "A-1"},
    "decisions": [{"decision": "approve", "by": "alice"}],
    "model_script": [],
    "expected": {"steps": [call("lookup", id=1), resume()], "final": done()},
    "match": {"mode": "ordered_subset", "ignore_args": ["send.body"], "ignore_step_types": ["node"]},
}
TRAJ = {"schema_version": 1, "case_id": "c1", "steps": [call("lookup", id=1)], "final": done(),
        "usage": {"input_tokens": 5, "output_tokens": 1, "llm_calls": 1}}


def broken(base, change):
    data = copy.deepcopy(base)
    change(data)
    return data


def test_valid_case_and_trajectory_pass():
    validate_case(CASE, "c1.json")
    validate_trajectory(TRAJ, "c1.json (adapter output)")


@pytest.mark.parametrize("change, message", [
    (lambda c: c.pop("input"), "c1.json: missing field(s): input"),
    (lambda c: c.update(expectd={}), "c1.json: unknown field(s): expectd"),
    (lambda c: c.update(schema_version=2), "c1.json: schema_version: unsupported schema_version 2 (expected 1)"),
    (lambda c: c.update(case_id=""), "c1.json: case_id: must be a non-empty string"),
    (lambda c: c["expected"]["steps"].append({"type": "thought", "name": "x"}),
     "c1.json: expected.steps[2].type: must be one of node, tool_call, interrupt, resume, got 'thought'"),
    (lambda c: c["expected"]["steps"][0].update(args="id=1"), "c1.json: expected.steps[0].args: must be an object"),
    (lambda c: c["expected"]["steps"][0].pop("name"), "c1.json: expected.steps[0]: missing field(s): name"),
    (lambda c: c["expected"]["steps"][1].update(note="x"), "c1.json: expected.steps[1]: unknown field(s): note"),
    (lambda c: c["expected"]["final"].update(status="done"),
     "c1.json: expected.final.status: must be one of completed, rejected, failed, paused, got 'done'"),
    (lambda c: c["match"].update(mode="fuzzy"), "c1.json: match.mode: must be one of strict, ordered_subset, got 'fuzzy'"),
    (lambda c: c["match"].update(ignore_args=["body"]),
     "c1.json: match.ignore_args[0]: must look like 'tool.arg' or 'tool.arg.nested', got 'body'"),
    (lambda c: c["match"].update(ignore_step_types=["tool"]),
     "c1.json: match.ignore_step_types[0]: must be one of node, tool_call, interrupt, resume, got 'tool'"),
    (lambda c: c["match"].update(compare_final_output="yes"), "c1.json: match.compare_final_output: must be true or false"),
    (lambda c: c.update(decisions={}), "c1.json: decisions: must be a list"),
])
def test_case_errors_name_the_file_and_field(change, message):
    with pytest.raises(SchemaError) as e:
        validate_case(broken(CASE, change), "c1.json")
    assert str(e.value) == message


@pytest.mark.parametrize("change, message", [
    (lambda t: t.pop("final"), "out: missing field(s): final"),
    (lambda t: t["usage"].update(llm_calls=True), "out: usage.llm_calls: must be a non-negative integer"),
    (lambda t: t["usage"].update(input_tokens=-1), "out: usage.input_tokens: must be a non-negative integer"),
    (lambda t: t["usage"].update(cost=1), "out: usage: unknown field(s): cost"),
    (lambda t: t["steps"].append({"type": "resume"}), "out: steps[1]: missing field(s): decision"),
])
def test_trajectory_errors(change, message):
    with pytest.raises(SchemaError) as e:
        validate_trajectory(broken(TRAJ, change), "out")
    assert str(e.value) == message


def test_case_without_expected_is_valid():
    validate_case(broken(CASE, lambda c: c.pop("expected")), "c1.json")


def test_config_rejects_misspelt_invariant(tmp_path):
    path = tmp_path / "t.toml"
    path.write_text('[invariants]\nrequire_approval = ["refund"]\n')
    with pytest.raises(SchemaError, match=r"\[invariants\]: unknown key\(s\): require_approval"):
        config.load(path)


def test_config_validates_types(tmp_path):
    path = tmp_path / "t.toml"
    path.write_text("[invariants]\nmax_tool_calls = { refund = -1 }\n")
    with pytest.raises(SchemaError, match="max_tool_calls.refund: must be a non-negative integer"):
        config.load(path)
    path.write_text('[match]\nmode = "loose"\n')
    with pytest.raises(SchemaError, match=r"\[match\].mode"):
        config.load(path)


def test_explicit_config_must_exist_but_default_is_optional(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert config.load() == ({}, None)
    with pytest.raises(SchemaError, match="config file not found"):
        config.load("missing.toml")


def test_config_loads_full_example(tmp_path):
    path = tmp_path / "t.toml"
    path.write_text(
        '[match]\nmode = "strict"\nignore_step_types = ["node"]\n'
        '[invariants]\nrequires_approval = ["refund"]\nforbid_tool = ["drop"]\nmax_steps = 10\n'
        "max_tool_calls = { refund = 1 }\n"
    )
    data, used = config.load(path)
    assert used == str(path)
    assert data["invariants"]["max_tool_calls"] == {"refund": 1}
