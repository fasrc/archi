"""The answering model's token usage in a benchmark result file (#835).

A result file stored the judge's usage (``judge_usage``) and nothing for the model
that answered, so an arm's real cost could only be read from Phoenix traces.
"""

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.utils.benchmark_answer_usage import (
    NOT_RECORDED,
    answer_recorder,
    arm_answer_usage,
    format_answer_usage_markdown,
    question_usage,
)


def _reply(input_tokens=None, output_tokens=None, model=None, **cache):
    usage = None
    if input_tokens is not None:
        usage = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }
        if cache:
            usage["input_token_details"] = cache
    return AIMessage(
        content="an answer",
        usage_metadata=usage,
        response_metadata={"model_name": model} if model else {},
    )


def _call(recorder, message):
    recorder.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]))


CHAIN = {"default_provider": "openrouter", "default_model": "openai/gpt-5-mini"}


# --- the recorder ------------------------------------------------------------------


def test_the_recorder_is_labelled_with_the_answering_provider_and_model():
    recorder = answer_recorder(CHAIN)
    _call(recorder, _reply(10, 2))

    (entry,) = question_usage(recorder)["by_model"]
    assert (entry["provider"], entry["model"]) == ("openrouter", "openai/gpt-5-mini")


def test_a_chain_with_no_provider_or_model_is_labelled_unknown():
    recorder = answer_recorder(None)
    _call(recorder, _reply(10, 2))

    (entry,) = question_usage(recorder)["by_model"]
    assert (entry["provider"], entry["model"]) == ("unknown", "unknown")


# --- one question ------------------------------------------------------------------


def test_a_question_with_no_model_call_has_no_usage():
    assert question_usage(answer_recorder(CHAIN)) is None


def test_a_question_keeps_its_counts_and_calls():
    recorder = answer_recorder(CHAIN)
    _call(recorder, _reply(100, 20, cache_read=40))
    _call(recorder, _reply(150, 30))

    usage = question_usage(recorder)

    assert usage["input_tokens"] == 250
    assert usage["output_tokens"] == 50
    assert usage["cache_read_tokens"] == 40
    assert (usage["calls"], usage["unreported_calls"]) == (2, 0)


def test_a_question_whose_calls_reported_nothing_has_no_invented_zeros():
    recorder = answer_recorder(CHAIN)
    _call(recorder, _reply())
    _call(recorder, _reply())

    usage = question_usage(recorder)

    assert (usage["calls"], usage["unreported_calls"]) == (2, 2)
    assert usage["input_tokens"] is None
    assert usage["output_tokens"] is None
    (entry,) = usage["by_model"]
    assert entry["input_tokens"] is None and entry["output_tokens"] is None


def test_a_partly_reported_question_keeps_the_reported_counts():
    recorder = answer_recorder(CHAIN)
    _call(recorder, _reply(100, 20))
    _call(recorder, _reply())

    usage = question_usage(recorder)

    assert (usage["input_tokens"], usage["output_tokens"]) == (100, 20)
    assert (usage["calls"], usage["unreported_calls"]) == (2, 1)


# --- the arm -----------------------------------------------------------------------


def _question(*replies):
    recorder = answer_recorder(CHAIN)
    for reply in replies:
        _call(recorder, reply)
    return {"status": "ok", "usage": question_usage(recorder)}


def test_the_arm_total_is_the_sum_of_the_questions():
    results = {
        "question_1": _question(_reply(100, 20, cache_read=40)),
        "question_2": _question(_reply(150, 30), _reply(50, 10, cache_creation=5)),
        "question_3": _question(_reply()),
    }

    total = arm_answer_usage(results)

    assert total["input_tokens"] == 300
    assert total["output_tokens"] == 60
    assert total["cache_read_tokens"] == 40
    assert total["cache_write_tokens"] == 5
    assert (total["calls"], total["unreported_calls"]) == (4, 1)
    for key in ("input_tokens", "output_tokens", "calls", "unreported_calls"):
        assert total[key] == sum(q["usage"][key] or 0 for q in results.values())


def test_an_arm_with_no_usage_is_null_not_zeros():
    assert arm_answer_usage({}) is None
    assert arm_answer_usage({"question_1": {"status": "failed"}}) is None
    assert arm_answer_usage({"question_1": {"usage": None}}) is None


def test_an_arm_whose_provider_reports_nothing_shows_unreported_calls():
    results = {
        "question_1": _question(_reply(), _reply()),
        "question_2": _question(_reply()),
    }

    total = arm_answer_usage(results)

    assert (total["calls"], total["unreported_calls"]) == (3, 3)
    assert total["input_tokens"] is None
    assert total["output_tokens"] is None


def test_two_models_in_one_arm_stay_apart():
    recorder = answer_recorder(CHAIN)
    _call(recorder, _reply(10, 1))
    _call(recorder, _reply(20, 2, model="openai/gpt-5-nano"))
    results = {"question_1": {"usage": question_usage(recorder)}}

    total = arm_answer_usage(results)

    assert [entry["model"] for entry in total["by_model"]] == [
        "openai/gpt-5-mini",
        "openai/gpt-5-nano",
    ]


# --- the Markdown report -------------------------------------------------------------


def test_an_artifact_without_the_field_renders_nothing():
    assert format_answer_usage_markdown(NOT_RECORDED) == ""


def test_an_arm_with_no_usage_says_so():
    text = format_answer_usage_markdown(None)

    assert "## 🪙 Answering-model tokens" in text
    assert "No answering-model call was recorded" in text


def test_the_section_shows_each_model_and_the_total():
    results = {
        "question_1": _question(_reply(1200, 340, cache_read=800)),
        "question_2": _question(_reply()),
    }

    text = format_answer_usage_markdown(arm_answer_usage(results))

    assert (
        "| Provider | Model | Input | Output | Cache read | Cache write "
        "| Calls | Unreported calls |" in text
    )
    assert (
        "| openrouter | `openai/gpt-5-mini` | 1,200 | 340 | 800 | – | 2 | 1 |" in text
    )
    assert "| **Total** |  | 1,200 | 340 | 800 | – | 2 | 1 |" in text
    assert "1 call reported no usage" in text


def test_the_cache_columns_are_left_out_when_no_model_reported_a_cache():
    text = format_answer_usage_markdown(
        arm_answer_usage({"q": _question(_reply(5, 1))})
    )

    assert "Cache read" not in text
    assert "| openrouter | `openai/gpt-5-mini` | 5 | 1 | 1 | 0 |" in text


def test_unreported_counts_are_not_shown_as_zero():
    text = format_answer_usage_markdown(arm_answer_usage({"q": _question(_reply())}))

    assert (
        "| openrouter | `openai/gpt-5-mini` | not reported | not reported | 1 | 1 |"
        in (text)
    )


def test_a_pipe_in_a_model_name_does_not_break_the_table():
    usage = {
        "input_tokens": 1,
        "output_tokens": 1,
        "calls": 1,
        "unreported_calls": 0,
        "by_model": [
            {
                "provider": "p|q",
                "model": "a|b`c",
                "input_tokens": 1,
                "output_tokens": 1,
                "calls": 1,
                "unreported_calls": 0,
            }
        ],
    }

    text = format_answer_usage_markdown(usage)

    assert "| p\\|q | `a\\|bc` | 1 | 1 | 1 | 0 |" in text


def test_the_report_keeps_the_cache_keys_of_the_recorder():
    """The report CLI imports nothing from src, so it keeps its own copy."""
    from src.utils import generate_benchmark_report as report
    from src.utils.llm_usage import CACHE_TOKEN_KEYS

    assert report.CACHE_TOKEN_KEYS == CACHE_TOKEN_KEYS


def test_the_report_script_still_imports_nothing_from_src():
    """The docs run the report as a bare script, where ``src`` is not importable."""
    import ast
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[2] / "src/utils/generate_benchmark_report.py"
    )
    tree = ast.parse(script.read_text())
    imported = [
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    ]

    assert not [name for name in imported if name and name.split(".")[0] == "src"]


def _fake_model():
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

    return GenericFakeChatModel(messages=iter([_reply(10, 2), _reply(10, 2)]))


def test_recording_counts_only_the_calls_inside_the_block():
    from src.utils.benchmark_answer_usage import recording

    model = _fake_model()
    recorder = answer_recorder({"default_provider": "p", "default_model": "m"})

    with recording(recorder):
        model.invoke("inside, with no callbacks")
    model.invoke("after the block")

    assert recorder.snapshot()["calls"] == 1


def test_an_inner_recording_does_not_leak_into_the_outer_one():
    from src.utils.benchmark_answer_usage import recording

    model = _fake_model()
    outer = answer_recorder(None)
    inner = answer_recorder(None)

    with recording(outer):
        with recording(inner):
            model.invoke("inner")
        model.invoke("outer")

    assert (inner.snapshot()["calls"], outer.snapshot()["calls"]) == (1, 1)
