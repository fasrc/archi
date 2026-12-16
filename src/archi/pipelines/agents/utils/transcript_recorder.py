"""Keep a compiled agent graph's message state while it runs (#840).

``CompiledStateGraph.invoke`` returns its state only when the run ends. When it
raises ``GraphRecursionError`` instead, the state is gone, and the recursion-limit
wrap-up used to be built from an empty transcript: the benchmark row then held the
wrap-up text and none of the searches that led to it.

``GraphTranscriptRecorder`` is a passive LangGraph callback handler. It records the
update each top-level graph node returns and, on request, replays those updates
over the input messages with LangGraph's own ``add_messages`` reducer. That is the
same reduction the graph applies to its ``messages`` channel, so the result equals
the state the graph held when it stopped. It never changes the run.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, List, Optional, Sequence, Set
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

logger = logging.getLogger(__name__)


def _message_updates(outputs: Any) -> List[Any]:
    """The ``messages`` updates in one node's return value.

    A node returns a state-update dict, a ``Command`` whose ``update`` is such a
    dict, a list of those, or nothing.
    """
    if isinstance(outputs, (list, tuple)):
        return [update for item in outputs for update in _message_updates(item)]
    update = getattr(outputs, "update", None)
    if isinstance(update, dict):
        outputs = update
    if isinstance(outputs, dict) and outputs.get("messages"):
        return [outputs["messages"]]
    return []


class GraphTranscriptRecorder(BaseCallbackHandler):
    """Rebuild the ``messages`` state of the graph run this handler is attached to.

    Attach it in the run config of one ``invoke`` call. The first chain run it sees
    is the graph itself; the runs whose parent is that run are the graph's nodes.
    Runs nested deeper (a chain inside a node) are not state updates and are
    ignored.
    """

    def __init__(self, input_messages: Optional[Sequence[BaseMessage]] = None):
        self._input_messages: List[BaseMessage] = list(input_messages or [])
        self._root: Optional[UUID] = None
        self._nodes: Set[UUID] = set()
        self._updates: List[Any] = []
        # Parallel tasks of one superstep can end on different threads.
        self._lock = threading.Lock()

    def on_chain_start(
        self,
        serialized: Any,
        inputs: Any,
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        with self._lock:
            if self._root is None:
                self._root = run_id
            elif parent_run_id == self._root:
                self._nodes.add(run_id)

    def on_chain_end(
        self,
        outputs: Any,
        *,
        run_id: UUID,
        parent_run_id: Optional[UUID] = None,
        **kwargs: Any,
    ) -> None:
        with self._lock:
            if run_id not in self._nodes:
                return
            self._nodes.discard(run_id)
            self._updates.extend(_message_updates(outputs))

    @property
    def messages(self) -> List[BaseMessage]:
        """The input messages with every recorded node update applied, in order."""
        with self._lock:
            updates = list(self._updates)
        messages: List[BaseMessage] = list(self._input_messages)
        for update in updates:
            try:
                messages = add_messages(messages, update)
            except Exception as exc:  # one unreadable update must not lose the rest
                logger.debug("Skipped a graph update the reducer rejected: %s", exc)
        return list(messages)
