"""Tracing: every Claude call, tool call, Gmail call and job run is sent to Langfuse.

Langfuse runs as its own stack on this Mac, shared with other projects; it is not part of
this repo (see SETUP.md). Tracing is on only when LANGFUSE_HOST and the project's two API
keys are set; without them every function here does nothing, so the CLI and the tests run
the same with no Langfuse.

What a trace holds:
- each Claude call made through the Agent SDK: prompt, reply, model, tokens and cost;
- each tool Claude calls inside it (the chat's database tools, WebSearch, WebFetch, the
  research subagents), with the tool's input and output;
- the spans opened with `span()` below: one per job run, per chat turn, per synced email
  and per Gmail API call.

The spans carry OpenInference attribute names (input.value, session.id, ...), which Langfuse
reads. The traces hold private data (lease text, tenant names, email bodies). They stay on
this Mac.
"""

import base64
import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from openinference.instrumentation import get_attributes_from_context, using_session
from opentelemetry import trace

from rental_agent import config

log = logging.getLogger(__name__)

HOST_VAR = "LANGFUSE_HOST"         # where Langfuse runs, such as http://localhost:3000
# The API keys of the Langfuse project the traces go to; both are in the env file.
PUBLIC_KEY_VAR = "LANGFUSE_PUBLIC_KEY"
SECRET_KEY_VAR = "LANGFUSE_SECRET_KEY"
SERVICE = "rental-agent"
MAX_CHARS = 20_000                 # per input or output written by span(); longer text is cut

# OpenInference span kinds; they set the observation's type and icon in the trace view.
CHAIN = "CHAIN"                    # a step of our own code that groups other spans
TOOL = "TOOL"                      # a call to an outside service, such as Gmail

_tracer = trace.get_tracer("rental_agent")   # does nothing until setup() replaces it


def setup() -> bool:
    """Start sending traces to Langfuse. Returns False, and changes nothing, when tracing is off.

    Must run before any module does `from claude_agent_sdk import query`: the instrumentor
    replaces that function, and a module that imported it earlier keeps the untraced one.
    rental_agent/__init__.py calls this for that reason.
    """
    host = os.environ.get(HOST_VAR)
    if not host:
        return False
    public_key, secret_key = config.setting(PUBLIC_KEY_VAR), config.setting(SECRET_KEY_VAR)
    if not public_key or not secret_key:
        log.warning("Tracing is off: %s is set, but %s or %s is not.",
                    HOST_VAR, PUBLIC_KEY_VAR, SECRET_KEY_VAR)
        return False
    # Imported here so a run with tracing off never loads the exporter.
    from openinference.instrumentation.claude_agent_sdk import ClaudeAgentSDKInstrumentor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    login = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    exporter = OTLPSpanExporter(
        endpoint=f"{host.rstrip('/')}/api/public/otel/v1/traces",
        headers={
            "Authorization": f"Basic {login}",
            "x-langfuse-ingestion-version": "4",   # new traces show at once, not after minutes
        },
    )
    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE}))
    # Sent in batches in the background; a slow Langfuse never slows a job.
    provider.add_span_processor(BatchSpanProcessor(exporter))
    # The provider is not installed as OpenTelemetry's global one. Libraries that trace by
    # themselves through the global provider (FastAPI: every page request and health check;
    # the MCP client) would send their spans too and bury the agent's traces.
    global _tracer
    _tracer = provider.get_tracer("rental_agent")
    ClaudeAgentSDKInstrumentor().instrument(tracer_provider=provider)
    return True


@contextmanager
def span(name: str, *, kind: str = CHAIN, input: Any = None,
         session: str | None = None) -> Iterator[trace.Span]:
    """Open a span; Claude calls and other spans started inside it become its children.

    `session` groups traces in Langfuse's Sessions view (one chat = one session). Langfuse
    keeps the session on each span, so a span opened inside this one gets the same session.
    An exception that leaves the block is recorded on the span and marks it as failed.
    """
    grouping = using_session(session) if session else _no_session()
    with grouping, _tracer.start_as_current_span(name) as current:
        current.set_attribute("openinference.span.kind", kind)
        current.set_attributes(dict(get_attributes_from_context()))   # session.id, if any
        if input is not None:
            current.set_attribute("input.value", _text(input))
        yield current


def set_output(current: trace.Span, output: Any, *, ok: bool = True) -> None:
    """Record what the span produced. `ok=False` marks it as failed without an exception."""
    current.set_attribute("output.value", _text(output))
    current.set_status(trace.StatusCode.OK if ok else trace.StatusCode.ERROR)


@contextmanager
def _no_session() -> Iterator[None]:
    yield


def _text(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + " …(cut)"
