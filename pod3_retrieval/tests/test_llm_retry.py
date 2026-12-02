
from types import SimpleNamespace
from unittest.mock import Mock

from pod3_retrieval.llm import GeminiClient


def test_successful_generation_calls_gemini_exactly_once():
    response = SimpleNamespace(
        candidates=[],
        text="CMSC351 is Algorithms.",
    )

    generate_content = Mock(return_value=response)

    # Construct without __init__ so no API key or real Gemini client is needed.
    client = GeminiClient.__new__(GeminiClient)
    client.model = "gemini-2.5-flash"
    client._client = SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content)
    )
    client._config = {}

    result = client.generate("You are a UMD advisor.", "What is CMSC351?")

    assert result == "CMSC351 is Algorithms."
    assert generate_content.call_count == 1
