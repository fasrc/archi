"""Run a compiled agent graph and keep the last state it committed (#840).

``Pregel.invoke`` returns the final state only when the run ends. When it raises
``GraphRecursionError`` there is no return value, so the recursion-limit wrap-up
was built from an empty transcript and the benchmark row lost every search that
led to it.

``Pregel.invoke`` is itself a loop over ``Pregel.stream(stream_mode=["updates",
"values"], output_keys=self.output_channels)`` that keeps the last ``values``
payload and merges any interrupts.
``invoke_keeping_state`` runs that same loop and stores each payload as it
arrives, so the caller still holds the last committed state after an exception.
That state is LangGraph's own, committed in LangGraph's own order; nothing is
rebuilt from callbacks, and no callback is added to the run.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.messages import BaseMessage
from langgraph.pregel import Pregel

# ``langgraph._internal._constants.INTERRUPT``. The public alias is deprecated in
# LangGraph 1.0, so the value ``Pregel.invoke`` merges under is spelled here.
_INTERRUPT_KEY = "__interrupt__"


class LastState:
    """The last state a graph run committed, kept across an exception."""

    def __init__(self) -> None:
        self.value: Any = None

    @property
    def messages(self) -> List[BaseMessage]:
        """The ``messages`` channel of that state, or ``[]`` if none was committed."""
        if isinstance(self.value, dict):
            return list(self.value.get("messages") or [])
        return []


def invoke_keeping_state(
    graph: Any,
    inputs: Dict[str, Any],
    config: Optional[Dict[str, Any]],
    last: LastState,
) -> Any:
    """Return what ``graph.invoke(inputs, config)`` returns; keep state in *last*.

    A compiled LangGraph graph runs through the same stream loop
    ``Pregel.invoke`` uses. Any other runnable (an agent subclass may set one,
    and the unit tests use doubles) is invoked as before and leaves *last* empty.
    """
    if not isinstance(graph, Pregel):
        return graph.invoke(inputs, config)
    interrupts: List[Any] = []
    # ``invoke`` limits its output to ``output_channels``; ``stream`` would default
    # to every stream channel, private middleware state included, and hand that
    # to callbacks and to the caller.
    for mode, payload in graph.stream(
        inputs,
        config,
        stream_mode=["updates", "values"],
        output_keys=graph.output_channels,
    ):
        if mode == "values":
            last.value = payload
        elif (
            mode == "updates"
            and isinstance(payload, dict)
            and payload.get(_INTERRUPT_KEY) is not None
        ):
            interrupts.extend(payload[_INTERRUPT_KEY])
    if interrupts:
        if isinstance(last.value, dict):
            return {**last.value, _INTERRUPT_KEY: interrupts}
        return {_INTERRUPT_KEY: interrupts}
    return last.value
