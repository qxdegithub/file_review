from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from file_review.extraction import (
    DEFAULT_CONTRACT_FIELDS,
    ModelGateway,
    normalize_field,
)
from file_review.parsing import parse_document

pytestmark = [
    pytest.mark.unit,
    pytest.mark.fault,
    pytest.mark.whitebox,
]


class _FailingModel:
    def __init__(self, **_kwargs):
        pass

    def invoke(self, _messages):
        raise ConnectionError("model endpoint unavailable")


def _fake_model(content: str):
    class FakeModel:
        def __init__(self, **_kwargs):
            self.content = content

        def invoke(self, _messages):
            return SimpleNamespace(content=self.content)

    return FakeModel


def _fields():
    return [
        normalize_field(field, index)
        for index, field in enumerate(DEFAULT_CONTRACT_FIELDS)
    ]


def test_model_connection_failure_falls_back_to_local_extraction(
    settings, monkeypatch
):
    import langchain_openai

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", _FailingModel)
    configured = replace(
        settings,
        model_base_url="http://model.invalid/v1",
        model_name="broken-model",
    )
    parsed = parse_document("合同.txt", "甲方：星河科技\n金额：100元".encode())
    extraction, prompt = ModelGateway(configured).extract_fields(
        _fields(), parsed.units, pack="contract"
    )

    assert prompt["mode"] == "heuristic_fallback"
    assert prompt["model"] == "broken-model"
    assert "ConnectionError" in prompt["error"]
    assert extraction["fields"][0]["value"] == "星河科技"


def test_non_json_model_response_falls_back_with_error_metadata(
    settings, monkeypatch
):
    import langchain_openai

    monkeypatch.setattr(
        langchain_openai,
        "ChatOpenAI",
        _fake_model("这不是 JSON，而是一段普通回复"),
    )
    configured = replace(settings, model_base_url="http://model.invalid/v1")
    parsed = parse_document("合同.txt", "甲方：星河科技".encode())
    extraction, prompt = ModelGateway(configured).extract_fields(
        _fields(), parsed.units, pack="contract"
    )
    assert prompt["mode"] == "heuristic_fallback"
    assert "JSONDecodeError" in prompt["error"]
    assert extraction["fields"][0]["evidence"]


def test_model_value_without_verifiable_quote_is_downgraded_to_ambiguous(
    settings, monkeypatch
):
    import langchain_openai

    hallucination = {
        "fields": [
            {
                "key": "party_a",
                "value": "模型臆造的公司",
                "normalized_value": "模型臆造的公司",
                "status": "found",
                "evidence": [{"quote": "原文中不存在的引用"}],
            }
        ]
    }
    monkeypatch.setattr(
        langchain_openai,
        "ChatOpenAI",
        _fake_model(json.dumps(hallucination, ensure_ascii=False)),
    )
    configured = replace(settings, model_base_url="http://model.invalid/v1")
    parsed = parse_document("合同.txt", "甲方：星河科技".encode())
    extraction, prompt = ModelGateway(configured).extract_fields(
        _fields(), parsed.units, pack="contract"
    )
    party_a = next(field for field in extraction["fields"] if field["key"] == "party_a")
    assert prompt["mode"] == "model"
    assert party_a["value"] == "模型臆造的公司"
    assert party_a["status"] == "ambiguous"
    assert party_a["evidence"] == []
