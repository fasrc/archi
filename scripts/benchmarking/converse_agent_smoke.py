#!/usr/bin/env python3
"""Live smoke test: run Bedrock models through archi's real agent loop over Converse.

Unit tests for the `huit_bedrock_converse` provider fake the transport, so they cannot
see the proxy reject a conversation for its shape. This script asks one question through
the real agent, with the context bound on, twice for each model given:

  forced      archi's forced first search is on. This sends the conversation shape archi
              builds itself (an assistant turn with empty text and a tool call). Passes
              when no request failed and the answer is not empty.
  own-search  the forced search is off, so the model has to search for itself. Passes
              when, in addition, the model issued a tool call, was called again after
              that call's result, and (for a model that returned reasoning blocks
              before its last reply) a reasoning block was present in a later request,
              i.e. it was sent back.

The second pass exists because a model may answer straight from the forced search, and
then no turn the model wrote is ever sent back: the replay path would go untested.
A model PASSES when both passes do.

It costs real money (cents per model) and needs a running retrieval stack. It is not
part of the gate.

Usage, against a benchmark stack that is up:

  STACK=~/.archi/archi-<name>
  PG_PASSWORD_FILE=$STACK/secrets/pg_password.txt \\
  HUIT_API_KEY_FILE=$STACK/secrets/huit_api_key.txt \\
  python scripts/benchmarking/converse_agent_smoke.py \\
      --config $STACK/configs/config.yaml \\
      --agent-spec $STACK/data/agents/fasrc-docs.md \\
      --model us.anthropic.claude-haiku-5-5 --model nvidia.nemotron-nano-3-30b
"""

from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

PROVIDER = "huit_bedrock_converse"
DEFAULT_QUESTION = (
    "How do I request one GPU in a Slurm batch job on the FASRC Cannon cluster?"
)
MODES = {"forced": True, "own-search": False}


def _kinds(blocks: List[Dict[str, Any]]) -> List[str]:
    return [next(iter(block), "?") for block in blocks]


def evaluate(
    exchanges: List[Dict[str, Any]],
    answer: str,
    error: Optional[str],
    require_own_search: bool = True,
) -> Dict[str, Any]:
    """Judge one run from its recorded request/reply pairs. Pure.

    Each exchange is ``{"body": <request body>, "reply": <Converse reply>}``. With
    ``require_own_search`` off (the forced pass) only the first two checks apply.
    """
    replies = [
        ((e["reply"].get("output") or {}).get("message") or {}).get("content") or []
        for e in exchanges
    ]
    reply_kinds = [_kinds(blocks) for blocks in replies]
    tool_rounds = [i for i, kinds in enumerate(reply_kinds) if "toolUse" in kinds]
    # Reasoning in the last reply has no later request to be sent back in.
    reasoning_returned = any("reasoningContent" in kinds for kinds in reply_kinds[:-1])
    reasoning_replayed = any(
        "reasoningContent" in _kinds(turn.get("content") or [])
        for e in exchanges
        for turn in e["body"].get("messages") or []
        if turn.get("role") == "assistant"
    )
    usage = [e["reply"].get("usage") or {} for e in exchanges]
    checks = {
        "no_request_failed": error is None,
        "final_answer_not_empty": bool(answer and answer.strip()),
    }
    if require_own_search:
        checks["model_issued_a_tool_call"] = bool(tool_rounds)
        checks["model_called_again_after_its_tool_call"] = (
            bool(tool_rounds) and tool_rounds[0] < len(exchanges) - 1
        )
        checks["reasoning_sent_back"] = reasoning_replayed or not reasoning_returned
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "model_calls": len(exchanges),
        "model_tool_calls": sum(kinds.count("toolUse") for kinds in reply_kinds),
        "reply_block_kinds": reply_kinds,
        "stop_reasons": [e["reply"].get("stopReason") for e in exchanges],
        "input_tokens": sum(int(u.get("inputTokens") or 0) for u in usage),
        "output_tokens": sum(int(u.get("outputTokens") or 0) for u in usage),
        "cache_read_tokens": sum(
            int(u.get("cacheReadInputTokens") or 0) for u in usage
        ),
        "cache_write_tokens": sum(
            int(u.get("cacheWriteInputTokens") or 0) for u in usage
        ),
        "error": error,
    }


def arm_config(
    base: Dict[str, Any],
    model: str,
    agent_class: str,
    max_tokens: int,
    forced_search: bool = True,
) -> Dict[str, Any]:
    """The stack's config, pointed at one Converse model. Pure."""
    config = deepcopy(base)
    chat = config.setdefault("services", {}).setdefault("chat_app", {})
    chat["agent_class"] = agent_class
    chat["default_provider"] = PROVIDER
    chat["default_model"] = model
    chat["force_initial_retrieval"] = forced_search
    chat.pop("evaluations", None)
    providers = chat.get("providers")
    if not isinstance(providers, dict):
        providers = chat["providers"] = {}
    providers[PROVIDER] = {"enabled": True, "extra_kwargs": {"max_tokens": max_tokens}}
    # Keep the trial's context bound on: it rewrites older tool results mid-loop,
    # which is the edit a replayed reasoning block has to survive.
    editing = chat.get("context_editing")
    if not isinstance(editing, dict):
        editing = chat["context_editing"] = {}
    editing.setdefault("keep", 1)
    return config


def run_model(
    base: Dict[str, Any], spec: Any, model: str, mode: str, args: argparse.Namespace
) -> Dict[str, Any]:
    from importlib import import_module

    from src.archi.providers.huit_bedrock_converse_provider import (
        HuitBedrockConverseChat,
    )
    from src.evaluation.qa.runtime import ArchiAgentRuntime, LazyVectorstore

    exchanges: List[Dict[str, Any]] = []
    original_post = HuitBedrockConverseChat._post

    def recording_post(self: Any, body: Dict[str, Any]) -> Dict[str, Any]:
        reply = original_post(self, body)
        exchanges.append({"body": deepcopy(body), "reply": reply})
        return reply

    forced = MODES[mode]
    config = arm_config(base, model, args.agent_class, args.max_tokens, forced)
    pipeline_class = getattr(import_module("src.archi.pipelines"), args.agent_class)
    runtime = ArchiAgentRuntime(
        config, spec, pipeline_class, vectorstore=LazyVectorstore(config)
    )
    answer, error = "", None
    HuitBedrockConverseChat._post = recording_post  # type: ignore[method-assign]
    try:
        answer = runtime.run(args.question)
    except Exception as exc:  # the verdict records it; the next model still runs
        error = f"{type(exc).__name__}: {str(exc)[:400]}"
    finally:
        HuitBedrockConverseChat._post = original_post  # type: ignore[method-assign]
    result = evaluate(exchanges, answer, error, require_own_search=not forced)
    result["model"] = model
    result["mode"] = mode
    result["answer_preview"] = " ".join((answer or "").split())[:200]
    return result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--agent-spec", required=True, type=Path)
    parser.add_argument("--model", action="append", required=True)
    parser.add_argument("--agent-class", default="FASRCDocsAgent")
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--out", type=Path, help="write the full results as JSON")
    args = parser.parse_args(argv)

    from src.evaluation.qa.runtime import load_agent_inputs

    seed = deepcopy_config_with_agent(args.config, args.agent_class)
    base, spec, _, _ = load_agent_inputs_from(seed, args.agent_spec, load_agent_inputs)

    results = []
    for model, mode in [(m, mode) for m in args.model for mode in MODES]:
        result = run_model(base, spec, model, mode, args)
        results.append(result)
        failed = [name for name, ok in result["checks"].items() if not ok]
        print(
            f"{'PASS' if result['passed'] else 'FAIL'}  {model}  [{mode}]\n"
            f"      model calls {result['model_calls']}, "
            f"model tool calls {result['model_tool_calls']}, "
            f"stops {result['stop_reasons']}\n"
            f"      reply blocks {result['reply_block_kinds']}\n"
            f"      tokens in {result['input_tokens']} out {result['output_tokens']} "
            f"cache read {result['cache_read_tokens']} "
            f"write {result['cache_write_tokens']}"
            + (f"\n      failed checks: {', '.join(failed)}" if failed else "")
            + (f"\n      error: {result['error']}" if result["error"] else "")
        )
    if args.out:
        args.out.write_text(json.dumps(results, indent=2))
    return 0 if all(r["passed"] for r in results) else 1


def deepcopy_config_with_agent(config_path: Path, agent_class: str) -> Dict[str, Any]:
    """Read the stack config and make it loadable as an agent config.

    A benchmark stack's rendered config names the benchmark's agent under
    `services.benchmarking`, and its `services.chat_app` may lack a default model.
    """
    import yaml

    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    chat = config.setdefault("services", {}).setdefault("chat_app", {})
    chat["agent_class"] = agent_class
    chat["default_provider"] = PROVIDER
    chat["default_model"] = chat.get("default_model") or "unset"
    return config


def load_agent_inputs_from(config: Dict[str, Any], spec_path: Path, loader: Any) -> Any:
    """Run the QA runtime's own loader on an adjusted copy of the config."""
    import tempfile

    import yaml

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "agent-config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return loader(path, spec_path)


if __name__ == "__main__":
    sys.exit(main())
