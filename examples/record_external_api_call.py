"""Record an external API call, its outcome and the agent's decision.

Run it:

    pip install epi-recorder
    python record_external_api_call.py            # calls the PyPI JSON API
    python record_external_api_call.py <url>      # or any JSON endpoint

The sealed file lands in ``epi-recordings/api-call.epi``. Check it offline:

    epi verify epi-recordings/api-call.epi

For ``epi verify --policy strict`` to pass, pin the signing key first
(``epi keys trust default``); the run already declares its capture scope.

The record holds the request (``tool.call``), the result with
``status: success`` or ``status: error`` (``tool.response``) and the agent's
decision with its rationale (``agent.decision``). Verification shows the file
was not altered after sealing; it does not show that every call the agent
made was recorded, only the ones this code records.

A paid call (for example an HTTP 402 payment flow) follows the same pattern:
record the payment requirement, the payment the agent submitted, the
settlement receipt and the resource it received as further steps.
"""

from __future__ import annotations

import json
import sys
import urllib.request

from epi_recorder import record

URL = sys.argv[1] if len(sys.argv) > 1 else "https://pypi.org/pypi/epi-recorder/json"

with record("api-call.epi", capture_scope=["agent framework"]) as session:
    with session.agent_run("data-agent") as agent:
        agent.tool_call("http_get", {"url": URL})
        try:
            with urllib.request.urlopen(URL, timeout=10) as response:
                body = json.load(response)
            agent.tool_result(
                "http_get",
                {
                    "http_status": response.status,
                    "latest_version": body.get("info", {}).get("version"),
                },
            )
            agent.decision("accept_result", rationale="HTTP request completed successfully")
        except Exception as exc:  # record any failure as the outcome
            agent.tool_result("http_get", {"error": str(exc)}, status="error")
            agent.decision("reject_result", rationale="HTTP request failed")
