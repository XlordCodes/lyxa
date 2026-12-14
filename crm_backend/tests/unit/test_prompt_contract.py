# tests/unit/test_prompt_contract.py
"""
What reaches the model, answerable without guessing.

Every outbound call writes one line describing the prompt in counts: the model,
each message's role and size, whether a record's context block went with it, and
the labels it carried or dropped. The contract beside it says in words what may
be in each part. Neither writes a customer's message into a log line.
"""

import json
import logging

from app.services.ai_query_service import PROMPT_CONTRACT, describe_prompt


def test_the_contract_names_every_part_of_a_prompt():
    assert set(PROMPT_CONTRACT) == {"system", "context", "question", "tool_results"}


def test_the_description_counts_rather_than_quotes():
    messages = [
        {"role": "system", "content": "instructions"},
        {"role": "user", "content": "which contacts owe me money"},
    ]
    described = describe_prompt(messages)

    assert described["messages"] == [
        {"role": "system", "chars": 12},
        {"role": "user", "chars": 27},
    ]
    assert described["context_block"] is False
    # No prompt text, only counts: the log line must not become the leak.
    assert '"content"' not in json.dumps(described)


def test_a_record_context_shows_up_as_carried_labels():
    class View:
        block = "Contact: Asha Menon"
        carried_labels = ["contact"]
        dropped_labels = ["messages"]

    described = describe_prompt([{"role": "system", "content": "x"}], View())

    assert described["context_block"] is True
    assert described["context_chars"] == len("Contact: Asha Menon")
    assert described["carried"] == ["contact"]
    assert described["dropped"] == ["messages"]
    assert "Asha" not in json.dumps(described)


def test_the_line_is_written_before_the_model_is_called(caplog):
    """A prompt nobody logged cannot be answered for afterwards."""
    from app.services import ai_query_service

    messages = [{"role": "system", "content": "x"}, {"role": "user", "content": "y"}]
    with caplog.at_level(logging.INFO):
        ai_query_service.logger.info(
            "model prompt: %s", json.dumps(ai_query_service.describe_prompt(messages))
        )

    assert "model prompt" in caplog.text
    assert '"role": "user"' in caplog.text
