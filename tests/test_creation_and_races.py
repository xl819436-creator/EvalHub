from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.evaluation import EvaluationJob
from evalhub_core.llm_provider import ProviderFactory
from tests.conftest import client

DATA = {"name": "one", "samples": [{"input": "hi", "expected_output": "Mock response: hi"}] * 2}
JOB = {"dataset_id": "ds-1", "providers": ["mock"], "evaluators": ["exact_match"]}
HEADERS = {"Idempotency-Key": "create-1", "X-Request-Id": "request-1"}


def test_replay_and_conflict_are_scoped_to_route():
    for route, body, code in [("/datasets", DATA, 201), ("/evaluations", JOB, 202)]:
        first = client.post(route, json=body, headers=HEADERS)
        assert first.status_code == code
        replay = client.post(route, json=dict(reversed(body.items())), headers=HEADERS)
        assert replay.json() == first.json()
        assert replay.headers["X-Request-Id"] == "request-1"
        change = {"name": "other"} if route == "/datasets" else {"temperature": 0.1}
        conflict = client.post(route, json={**body, **change}, headers=HEADERS)
        assert conflict.status_code == 409
        assert conflict.json()["request_id"] == "request-1"


def test_failed_create_does_not_consume_key():
    assert client.post("/evaluations", json=JOB, headers=HEADERS).status_code == 404
    client.post("/datasets", json=DATA)
    assert client.post("/evaluations", json=JOB, headers=HEADERS).status_code == 202


def test_invalid_key_and_trace():
    response = client.post("/datasets", json=DATA, headers={
        "Idempotency-Key": "bad key", "X-Request-Id": "bad trace"})
    assert response.status_code == 422
    assert response.headers["X-Request-Id"] != "bad trace"


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    # 独立文件库 + 多条连接，不能复用单连接内存测试库做并发验证。
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)

    def session():
        with factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, session)
    assert client.post("/datasets", json=DATA).status_code == 201
    yield factory
    engine.dispose()


def test_concurrent_create_is_one_job(sessions):
    def create(_):
        return client.post("/evaluations", json=JOB, headers=HEADERS).json()["job_id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(create, range(12)))
    assert len(set(ids)) == 1
    with sessions() as db:
        assert db.query(EvaluationJob).count() == 1


@pytest.mark.parametrize("cancel", [False, True])
def test_single_owner_and_cancel_during_last_sample(sessions, monkeypatch, cancel):
    job = client.post("/evaluations", json=JOB).json()["job_id"]
    url = f"/evaluations/{job}"
    entered, release = Event(), Event()
    calls = []
    original = ProviderFactory.create

    def provider(config):
        instance = original(config)
        generate = instance.generate

        def paused(request):
            calls.append(request.input)
            if len(calls) == 2:
                entered.set()
                assert release.wait(10)
            return generate(request)

        instance.generate = paused
        return instance

    monkeypatch.setattr(ProviderFactory, "create", provider)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(client.post, url + "/run")
        try:
            assert entered.wait(10)
            assert client.post(url + "/run").json()["status"] == "running"
            if cancel:
                assert client.post(url + "/cancel").json()["status"] == "cancelled"
        finally:
            release.set()
        final = running.result().json()
    assert final["status"] == ("cancelled" if cancel else "completed")
    assert client.get(url).json()["total_runs"] == (0 if cancel else 2)
    assert calls == ["hi", "hi"]
