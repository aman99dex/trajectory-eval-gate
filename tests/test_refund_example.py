"""The gate against real regressions in the example agent.

Each test makes a small, plausible code change to the agent (via monkeypatch, so the repo
stays clean), replays the committed goldens, and checks that the gate fails with a message
that points at the problem. See examples/refund_agent/BROKEN.md for the full output.
"""

import pytest

from examples.refund_agent import agent
from trajeval.cli import main

ARGS = [
    "replay",
    "--cases", "examples/refund_agent/cases",
    "--adapter", "examples.refund_agent.adapter:run_case",
    "--config", "examples/refund_agent/trajeval.toml",
]


@pytest.fixture(autouse=True)
def repo_root(monkeypatch, request):
    monkeypatch.chdir(request.config.rootpath)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def test_unchanged_agent_passes(capsys):
    assert main(ARGS) == 0
    assert "## trajeval: PASS (10/10 cases passed)" in capsys.readouterr().out


def test_skipping_the_approval_step_is_caught(monkeypatch, capsys):
    # Regression (a): someone removes issue_refund from the risky set "to speed up refunds".
    monkeypatch.setattr(agent, "RISKY_TOOLS", set())
    assert main(ARGS) == 1
    out = capsys.readouterr().out
    # Caught twice, independently: the goldens differ AND the safety invariant fires.
    assert "| `small-refund-approved` | FAIL | 0/1 |" in out
    assert ("step 3: expected `interrupt approval "
            '{"payload": {"args": {"amount": 40.0, "order_id": "A-100"}, "tool": "issue_refund"}}`, '
            'got `tool_call issue_refund {"args": {"amount": 40.0, "order_id": "A-100"}}`') in out
    assert "requires_approval: run step 8 calls `issue_refund` without an unused approved interrupt for it" in out
    # Cases that never refund are unaffected.
    assert "| `order-not-found` | pass |" in out


def test_receipt_sent_before_the_refund_is_caught(monkeypatch, capsys):
    # Regression (b): the receipt email is moved above the refund call.
    def receipt_first(run, name, args):
        if name == "issue_refund":
            agent.send_receipt(run, args)
        return run.call(name, args)

    monkeypatch.setattr(agent, "execute", receipt_first)
    assert main(ARGS) == 1
    out = capsys.readouterr().out
    assert "| `small-refund-approved` | FAIL | 0/1 | step 5: expected `tool_call issue_refund" in out
    assert "got `tool_call send_email" in out


def test_refund_cap_removed_is_caught_at_argument_level(monkeypatch, capsys):
    # Regression (c): the cap at the order total is "simplified" away.
    monkeypatch.setattr(agent, "refund_amount", lambda order_id, requested: round(float(requested), 2))
    assert main(ARGS) == 1
    out = capsys.readouterr().out
    assert "## trajeval: FAIL (9/10 cases passed)" in out  # only the case that exercises the cap
    assert "- interrupt approval.payload.args.amount: expected 40.0, got 55.0" in out
    assert "- tool_call issue_refund.args.amount: expected 40.0, got 55.0" in out


def test_ordered_subset_would_not_hide_the_reorder(monkeypatch, capsys, tmp_path):
    config = tmp_path / "subset.toml"
    config.write_text('[match]\nmode = "ordered_subset"\nignore_step_types = ["node"]\n'
                      'ignore_args = ["send_email.body"]\n')

    def receipt_first(run, name, args):
        if name == "issue_refund":
            agent.send_receipt(run, args)
        return run.call(name, args)

    monkeypatch.setattr(agent, "execute", receipt_first)
    assert main(ARGS[:-1] + [str(config)]) == 1
