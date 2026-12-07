"""Tracing spans; no Langfuse needed (spans are collected in memory)."""

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from rental_agent import gmail, tracing


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "_tracer", provider.get_tracer("test"))
    return exporter


def test_setup_does_nothing_without_a_host(monkeypatch):
    monkeypatch.delenv(tracing.HOST_VAR, raising=False)
    assert tracing.setup() is False


def test_setup_does_nothing_without_the_api_keys(monkeypatch, tmp_path):
    monkeypatch.setenv(tracing.HOST_VAR, "http://localhost:3000")
    monkeypatch.setenv("RENTAL_ENV_FILE", str(tmp_path / "rental.env"))   # no such file
    monkeypatch.delenv(tracing.PUBLIC_KEY_VAR, raising=False)
    monkeypatch.delenv(tracing.SECRET_KEY_VAR, raising=False)
    assert tracing.setup() is False


def test_span_records_input_output_session_and_parent(spans):
    with tracing.span("job sync-email", input={"dry_run": True}, session="chat-7") as job:
        with tracing.span("gmail search", kind=tracing.TOOL, input="from:bank"):
            pass
        tracing.set_output(job, "done", ok=False)

    child, parent = spans.get_finished_spans()
    assert child.parent.span_id == parent.context.span_id
    assert child.attributes["openinference.span.kind"] == "TOOL"
    assert parent.attributes["input.value"] == '{"dry_run": true}'
    assert parent.attributes["output.value"] == "done"
    assert parent.attributes["session.id"] == "chat-7"
    assert child.attributes["session.id"] == "chat-7"
    assert not parent.status.is_ok


def test_span_marks_an_exception_as_failed(spans):
    with pytest.raises(ValueError), tracing.span("job backup"):
        raise ValueError("no disk")
    (failed,) = spans.get_finished_spans()
    assert not failed.status.is_ok
    assert failed.events[0].name == "exception"


def test_long_text_is_cut(spans):
    with tracing.span("chat turn", input="x" * (tracing.MAX_CHARS + 5)):
        pass
    (span,) = spans.get_finished_spans()
    assert len(span.attributes["input.value"]) < tracing.MAX_CHARS + 20


class _Call:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class _Gmail:
    """The two Gmail calls the sync makes, without the network."""

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **_):
        return _Call({"messages": [{"id": "m1"}, {"id": "m2"}]})


def test_gmail_search_is_traced_with_its_query_and_result(spans):
    assert gmail.search_message_ids(_Gmail(), "from:bank after:2027/01/01") == ["m1", "m2"]
    (span,) = spans.get_finished_spans()
    assert span.name == "gmail search"
    assert span.attributes["input.value"] == "from:bank after:2027/01/01"
    assert '"found": 2' in span.attributes["output.value"]
