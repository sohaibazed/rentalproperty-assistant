"""Tracing: every Claude call, tool call, Gmail call and job run is sent to Arize Phoenix.

Phoenix runs as its own container (see docker-compose.yml) and keeps the traces in traces/.
Tracing is on only when PHOENIX_COLLECTOR_ENDPOINT is set; without it every function here
does nothing, so the CLI and the tests run the same with no Phoenix.

What a trace holds:
- each Claude call made through the Agent SDK: prompt, reply, model, tokens and cost;
- each tool Claude calls inside it (the chat's database tools, WebSearch, WebFetch, the
  research subagents), with the tool's input and output;
- the spans opened with `span()` below: one per job run, per chat turn, per synced email
  and per Gmail API call.

The traces hold private data (lease text, tenant names, email bodies). They stay on this Mac.
"""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from openinference.instrumentation import using_session
from opentelemetry import trace

ENDPOINT_VAR = "PHOENIX_COLLECTOR_ENDPOINT"
API_KEY_VAR = "PHOENIX_API_KEY"    # or PHOENIX_API_KEY_FILE, a Docker secret; Phoenix needs a login
PROJECT = "rental-agent"
MAX_CHARS = 20_000                 # per input or output written by span(); longer text is cut

# Span kinds Phoenix knows; they set the icon and filter in the trace view.
CHAIN = "CHAIN"                    # a step of our own code that groups other spans
TOOL = "TOOL"                      # a call to an outside service, such as Gmail

_tracer = trace.get_tracer("rental_agent")   # does nothing until setup() installs a provider


def setup() -> bool:
    """Start sending traces to Phoenix. Returns False, and changes nothing, when tracing is off.

    Must run before any module does `from claude_agent_sdk import query`: the instrumentor
    replaces that function, and a module that imported it earlier keeps the untraced one.
    rental_agent/__init__.py calls this for that reason.
    """
    endpoint = os.environ.get(ENDPOINT_VAR)
    if not endpoint:
        return False
    # Imported here so a run with tracing off never loads the exporter.
    from openinference.instrumentation.claude_agent_sdk import ClaudeAgentSDKInstrumentor
    from phoenix.otel import register

    provider = register(
        project_name=PROJECT,
        endpoint=f"{endpoint.rstrip('/')}/v1/traces",
        protocol="http/protobuf",
        api_key=_api_key(),
        batch=True,                # sent in the background; a slow Phoenix never slows a job
        verbose=False,
    )
    ClaudeAgentSDKInstrumentor().instrument(tracer_provider=provider)
    return True


@contextmanager
def span(name: str, *, kind: str = CHAIN, input: Any = None,
         session: str | None = None) -> Iterator[trace.Span]:
    """Open a span; Claude calls and other spans started inside it become its children.

    `session` groups traces in Phoenix's Sessions view (one chat = one session). An exception
    that leaves the block is recorded on the span and marks it as failed.
    """
    grouping = using_session(session) if session else _no_session()
    with grouping, _tracer.start_as_current_span(name) as current:
        current.set_attribute("openinference.span.kind", kind)
        if session:
            current.set_attribute("session.id", session)
        if input is not None:
            current.set_attribute("input.value", _text(input))
        yield current


def set_output(current: trace.Span, output: Any, *, ok: bool = True) -> None:
    """Record what the span produced. `ok=False` marks it as failed without an exception."""
    current.set_attribute("output.value", _text(output))
    current.set_status(trace.StatusCode.OK if ok else trace.StatusCode.ERROR)


def _api_key() -> str | None:
    """The key Phoenix asks for, from the environment or the file a Docker secret is in."""
    if key := os.environ.get(API_KEY_VAR):
        return key
    if path := os.environ.get(f"{API_KEY_VAR}_FILE"):
        return Path(path).read_text().strip() or None
    return None


@contextmanager
def _no_session() -> Iterator[None]:
    yield


def _text(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + " …(cut)"
