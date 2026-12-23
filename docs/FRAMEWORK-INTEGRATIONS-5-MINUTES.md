# Framework Integrations in 5 Minutes

**Product version:** 4.12.11. Most framework adapters are part of EPI Enterprise; the LangChain callback is in the free package. Wrappers capture **calls they wrap**. They do not prove every model call in the process was captured.

Pick the integration that already matches your stack. The goal is to get one good `.epi` artifact quickly, not redesign your whole system.

The free `epi-recorder` install records, seals and verifies, and includes the OpenAI and Anthropic wrappers and the LangChain callback (`pip install "epi-recorder[langchain]"`). LangGraph, LiteLLM, OpenAI Agents, OpenTelemetry and Guardrails adapters ship with **EPI Enterprise** (Growth, Enterprise and the full engagement), installed from the private index or the wheel EPI Labs sends with your licence — `epi-enterprise` on public PyPI is a 0.0.0 name holder with no code. Install the framework dependency from PyPI first, then the paid package without resolving dependencies: `pip install litellm` then `pip install --no-deps "./epi_enterprise-1.3.2-py3-none-any.whl[litellm]"`.

## Fast comparison

| Integration | Best when | What it captures |
| --- | --- | --- |
| OpenAI wrapper | You already call the OpenAI SDK directly | request/response steps, model metadata, usage, surrounding workflow steps inside `record()` |
| Anthropic wrapper | You use Claude via the Anthropic SDK | messages request/response steps, model metadata, usage, surrounding workflow steps inside `record()` |
| LiteLLM callback | You fan out across many providers through LiteLLM | `litellm.completion` / `acompletion` calls that pass through the EPI callback (including streaming); provider SDK calls made outside LiteLLM are not captured |
| LangChain callback | You already use chains, tools, or agents in LangChain | chain/tool/agent callbacks plus whatever your app logs around them |
| LangGraph checkpoint saver | You want stateful agent graphs and replayable checkpoints | graph checkpoint save/load events and graph state transitions |
| OpenTelemetry exporter | You already have tracing and want portable signed repros | spans grouped into `.epi` artifacts per trace |
| pytest plugin | You want repro artifacts from tests with almost no app changes | per-test metadata, test result, and any captured LLM/tool calls inside that test |

## OpenAI wrapper

```python
from openai import OpenAI
from epi_recorder import record, wrap_openai

client = wrap_openai(OpenAI())

with record("openai-run.epi", goal="Debug one agent run"):
    client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Debug this workflow"}],
    )
```

Use this when you want the shortest path from "existing SDK call" to "portable repro artifact."

For a file that passes `epi verify --policy strict`, declare what you captured:
`record("openai-run.epi", goal=..., capture_scope=["openai.chat.completions"])`
(`"anthropic.messages"` for the Anthropic wrapper, `"integration.langchain"`
for the LangChain callback). Strict WARNs (exit 2) on a run with no declared
scope: [VERIFICATION_CONTRACT.md](./VERIFICATION_CONTRACT.md#what-a-strict-pass-needs).

## Anthropic wrapper

```python
from anthropic import Anthropic
from epi_recorder import record, wrap_anthropic

client = wrap_anthropic(Anthropic())

with record("anthropic-run.epi", goal="Inspect one Claude exchange"):
    client.messages.create(
        model="claude-sonnet-4-5",  # or any current Claude model ID
        max_tokens=256,
        messages=[{"role": "user", "content": "Summarize the failing trace"}],
    )
```

Use this when Claude is already in your stack and you want the same capture flow as `wrap_openai()`.

## LiteLLM

```python
import litellm
from epi_recorder import record
from epi_enterprise.integrations.litellm import enable_epi

enable_epi()

with record("litellm-run.epi", goal="Capture one LiteLLM exchange"):
    response = litellm.completion(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Explain the regression"}],
    )
```

Use this when your app already routes multiple providers through LiteLLM. The
callback fires for calls that go through `litellm.completion()` /
`litellm.acompletion()` (sync, async, and streaming). If your app also calls a
provider SDK directly, wrap that client separately; those calls never reach the
LiteLLM callback. `enable_epi()` only registers callbacks — it does not patch
the SDKs.

## LangChain

Free and open source. The `langchain` extra installs only `langchain-core`. The
example below also needs the provider package, so install it explicitly:

```bash
pip install "epi-recorder[langchain]" langchain-openai
```

If the callback cannot record a step (for example, it is used outside
`with record(...)`), it never breaks your chain: it warns once, and the sealed
record lists the missing step under `known_gaps`, so the file never looks more
complete than it is.

```python
from langchain_openai import ChatOpenAI
from epi_recorder import record
from epi_recorder.adapters.langchain import EpiCallbackHandler

with record("run.epi", goal="Capture one LangChain call") as session:
    llm = ChatOpenAI(
        model="gpt-4o-mini",
        callbacks=[EpiCallbackHandler(session)],
    )
    result = llm.invoke("Analyze this tool trace")
    print(result.content)
```

The handler must be given the active `session` and used inside `with record(...)`.
That is what writes the file. Here `record("run.epi")` writes `epi-recordings/run.epi`.

The old `from epi_recorder.integrations import EPICallbackHandler` no longer
works in the free package: it raises an `ImportError` that points here. Use
`epi_recorder.adapters.langchain.EpiCallbackHandler` as above.

Checked without an API key by swapping `ChatOpenAI` for LangChain's
`FakeListChatModel` (`pip install langchain-core`):

```text
$ python lc.py
Looks fine.

[EPI] 3 steps → epi-recordings/run.epi  Signed ✓
      1x llm · 1x print · 1x custom
```

For agents and chains, pass the handler per call instead:
`agent_executor.invoke({"input": "..."}, config={"callbacks": [EpiCallbackHandler(session)]})`.

Use this when you want chain, retriever, tool, and agent callback events in the same artifact.

## LangGraph

```python
from epi_enterprise.integrations.langgraph import record_langgraph


async def run_graph(graph, input_data):
    async with record_langgraph("langgraph-run.epi", goal="Capture one graph run") as checkpointer:
        return await graph.ainvoke(
            input_data,
            config={"configurable": {"thread_id": "thread-1"}},
            checkpointer=checkpointer,
        )
```

Use this when graph state and checkpoint history matter as much as the final answer.

## OpenTelemetry

```python
from opentelemetry import trace
from epi_enterprise.integrations.opentelemetry import setup_epi_tracing

exporter = setup_epi_tracing(
    output_dir="./epi-recordings",
    service_name="support-agent",
)

tracer = trace.get_tracer("support-agent")
with tracer.start_as_current_span("refund-decision"):
    pass

exporter.shutdown()
```

Use this when you already have tracing instrumentation and want portable, signed repro artifacts in addition to traces.

## HTTP / no-code connectors

Start the gateway (it seals exports with your key, so run `epi keys generate` once first):

```bash
epi keys generate
epi gateway serve --host 127.0.0.1 --port 8787
```

Send each tool call **and** its result. Every event with the same `traceId`
lands in the same case; `payload.call_id` pairs a `tool.call` with its
`tool.response`:

```http
POST /capture
Content-Type: application/json

{
  "eventType": "tool.call",
  "traceId": "trace-123",
  "workflowName": "Refund approvals",
  "sourceApp": "n8n",
  "payload": {
    "tool": "lookup_order",
    "call_id": "call-1",
    "input": {"order_id": "123"}
  }
}
```

```http
POST /capture
Content-Type: application/json

{
  "eventType": "tool.response",
  "traceId": "trace-123",
  "workflowName": "Refund approvals",
  "sourceApp": "n8n",
  "payload": {
    "tool": "lookup_order",
    "call_id": "call-1",
    "output": {"status": "shipped"}
  }
}
```

Export the case (its id is `trace::<traceId>`) and verify it:

```bash
epi gateway export --case-id "trace::trace-123" --out refund.epi
epi verify refund.epi
```

`Forensic: PASS` confirms every call has its response. A `tool.call` sent
without a matching `tool.response` seals fine but verifies as
`Forensic: FAIL — tool.call at step 2 is missing a corresponding tool.response`,
which is a WARN under the default policy and a FAIL under `--policy strict`.

Use this for n8n, Flowise, Langflow, Dify, or any adapter that can send JSON to the EPI gateway. The gateway also accepts `kind` / `content` if you prefer the native schema, and `/capture/batch` accepts either `items` or `events`.

## pytest

```bash
pytest --epi
pytest --epi --epi-dir=evidence
pytest --epi --epi-on-pass
```

Use this when you want artifacts from failing tests with almost no application code changes. Files go to `./test-evidence/` by default, one per failing test (`--epi-on-pass` keeps passing tests too); a re-run replaces the file for the same test. Add `--epi-capture-scope "agent framework"` (repeatable, or set `EPI_CAPTURE_SCOPE`) when the test body records identity-carrying pairs — with a pinned sealer that is what lets the sealed test evidence pass `--policy strict`. One condition, measured: the `agent framework` surface counts as observed only when an `agent.*` step is recorded, so use the `with` form — `with get_current_session().agent_run("name") as agent:` (records `agent.run.start`/`agent.run.end`) — or call `agent.decision(...)`. With only `agent_run("a")` plus `tool_call`/`tool_result`, strict instead warns “Declared capture scope was not fully observed (agent framework)”.

## After capture

No matter which integration you choose, the next commands are the same:

```bash
epi view my_agent.epi
epi verify my_agent.epi
```

That is the core loop:

```text
capture -> open -> verify -> share
```

## I already use tracing. Do I still need EPI?

Usually yes, if you want something portable to attach to a bug report or PR.

Tracing and EPI solve different problems:

- tracing is great for live observability and cross-service debugging
- EPI is for portable, signed, shareable run artifacts

If you already use OpenTelemetry, EPI works well as the handoff layer:

- traces help you find the bad run
- `.epi` helps you package that run and hand it to another engineer

## Suggested starting points

- already on OpenAI or Anthropic SDKs: start with wrappers
- already on LiteLLM: start with `EPICallback`
- already on LangChain or LangGraph: use the native integration first
- already invested in tracing: layer EPI on top with OpenTelemetry
- debugging a failing workflow today: start with `pytest --epi`

## Related guides

- [Share one failure with `.epi`](SHARE-A-FAILURE.md)
- [Use `pytest --epi` for agent regressions](PYTEST-AGENT-REGRESSIONS.md)
- [Share with your team locally](CONNECT.md)
