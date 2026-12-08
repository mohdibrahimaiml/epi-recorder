"""Moved.

The free LangChain callback is ``epi_recorder.adapters.langchain.EpiCallbackHandler``
(``pip install "epi-recorder[langchain]"``), used inside ``with record(...) as session``.
The older handler that lived here is in the licensed epi-enterprise package.
"""

from __future__ import annotations

raise ImportError(
    "epi_recorder.integrations.langchain has moved. For the free LangChain callback use "
    "`from epi_recorder.adapters.langchain import EpiCallbackHandler` "
    "(pip install \"epi-recorder[langchain]\") inside `with record(...) as session`. "
    "The older EPICallbackHandler is in the licensed epi-enterprise package "
    "(epi_enterprise.integrations.langchain); see https://epilabs.org/plans"
)
