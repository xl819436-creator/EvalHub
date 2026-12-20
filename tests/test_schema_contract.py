import pytest

from evalhub_core.evaluators import JsonSchemaEvaluator, EvaluationItem
from evalhub_core.retry_policy import RetryPolicy, parse_retry_after
from tests.conftest import client

SCHEMA = {"type": "object", "required": ["answer"], "additionalProperties": False,
          "properties": {"answer": {"type": "integer", "enum": [1, 2]}}}


@pytest.mark.parametrize("output,expected", [
    ('{"answer":1}', True), ('{}', False), ('{"answer":"1"}', False),
    ('{"answer":3}', False), ('{"answer":1,"extra":2}', False), ('{"answer":NaN}', False)
])
def test_structured_output(output, expected):
    item = EvaluationItem("i", "all", "q", "", output)
    JsonSchemaEvaluator(SCHEMA).evaluate(item)
    assert item.passed is expected
    assert item.scores["format_rate"] == float(expected)


def test_api_separates_content_and_format():
    data = {"name": "demo", "samples": [{"input": "hi", "expected_output": "Mock response: hi"}]}
    client.post("/datasets", json=data)
    payload = {"dataset_id": "ds-1", "providers": ["mock"],
               "evaluators": ["exact_match", "json_schema"], "output_schema": SCHEMA}
    for bad in [{"type": "bad"}, {"properties": {"a": {"$ref": "https://example.com"}}}]:
        assert client.post("/evaluations", json={**payload, "output_schema": bad}).status_code == 422
    job = client.post("/evaluations", json=payload).json()["job_id"]
    url = f"/evaluations/{job}"
    assert client.post(url + "/run").json()["status"] == "completed_with_errors"
    run = client.get(url).json()["runs"][0]
    assert run["scores"] == {"accuracy": 1, "format_rate": 0}
    assert run["score"] == 0.5 and run["reason"]
    report = client.get(url + "/report").text
    assert "answer" in report and "mean_score" in report and "历史任务无快照" not in report


def test_retry_upper_bound(monkeypatch):
    monkeypatch.setattr("random.uniform", lambda a, b: b)
    assert RetryPolicy(max_delay=2).delay_for(6) == 2
    for bad in ["NaN", "inf", "-1"]:
        assert parse_retry_after(bad) is None
