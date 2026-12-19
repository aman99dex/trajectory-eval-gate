# ADR 0002: The agent is reached through an in-process adapter function

**Status:** accepted

## Context
trajeval must work with any agent framework (LangGraph, a hand-written loop, anything) without
importing any of them. It needs one narrow seam: "here is a case, give me a trajectory".

## Decision
The user provides `run_case(case: dict) -> dict`, referenced as `module.path:function`.
trajeval imports it with `importlib` and calls it in-process, once per case per run, with a
deep copy of the case.

## Alternatives rejected
- **HTTP endpoint.** The agent would need a server, a port, readiness checks and a teardown in
  CI. Every failure mode of networking becomes a failure mode of the gate.
- **Subprocess with JSON on stdin/stdout.** Language-agnostic, which is real value, but costs a
  process start per case, makes tracebacks harder to surface, and every stray `print` in the
  agent corrupts the protocol. Python agents are the target; a non-Python agent can still be
  wrapped by a ten-line Python adapter that calls a subprocess.
- **A framework plugin (e.g. a LangGraph callback).** Ties trajeval to one framework.

## Consequences
- The adapter is where framework knowledge lives: turning framework events into the four step
  types. trajeval stays framework-free.
- An exception in the adapter is caught per case (traceback in the report); it does not abort
  the run.
- In-process means a badly behaved agent could leak state between cases (globals, caches). The
  deep copy protects the case data; protecting the agent's own globals is the adapter's job.
- The working directory is put on `sys.path`, because a console script's `sys.path[0]` is its
  own `bin/` directory, not the project.
