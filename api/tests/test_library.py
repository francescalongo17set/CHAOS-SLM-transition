import pytest
from fastapi.testclient import TestClient

import api.app as app_module
import pipeline.library as lib
from contracts.safety import ChunkSafetyOut, ChunkVerdict
from rag.tests.conftest import make_pdf

U1, U2 = {"X-User-Id": "u1"}, {"X-User-Id": "u2"}
TEXT = [[("Titolo", 18), ("Il periodo di carenza del contratto aziendale e di novanta giorni.", 10)]]


@pytest.fixture
def client(knowledge_base):
    app_module._done.clear()  # answers are remembered per (conversationId, requestId)
    return TestClient(app_module.app)


def upload(client, data, user=U1, name="polizza.pdf"):
    return client.post("/library", files={"file": (name, data, "application/pdf")}, headers=user)


def verdicts(safe):
    return lambda x: ChunkSafetyOut([ChunkVerdict(c.chunk_id, safe, "OK" if safe else "BLOCK") for c in x.chunks])


def test_upload_list_and_download_shape(client):
    r = upload(client, make_pdf(TEXT))
    assert r.status_code == 201
    doc = r.json()
    assert doc["title"] == "polizza.pdf" and doc["pages"] == 1 and doc["passages"] >= 1 and doc["uploadedAt"]
    assert client.get("/library", headers=U1).json()["documents"] == [doc]


def test_same_file_twice_is_a_noop(client, knowledge_base):
    pdf = make_pdf(TEXT)  # the PDF carries a creation time: only the same bytes are the same file
    first = upload(client, pdf).json()
    n = len(knowledge_base.attachments.chunks)
    again = upload(client, pdf)
    assert again.status_code == 200 and again.json() == first and len(knowledge_base.attachments.chunks) == n


def test_users_are_isolated(client):
    pdf = make_pdf(TEXT)
    doc = upload(client, pdf).json()
    assert client.get("/library", headers=U2).json()["documents"] == []
    assert client.delete(f"/library/{doc['id']}", headers=U2).status_code == 404  # not even its existence leaks
    assert len(client.get("/library", headers=U1).json()["documents"]) == 1
    assert upload(client, pdf, U2).json()["id"] != doc["id"]  # the same file is a separate copy per user


def test_delete_removes_the_document_and_its_passages(client, knowledge_base):
    doc = upload(client, make_pdf(TEXT)).json()
    assert client.delete(f"/library/{doc['id']}", headers=U1).status_code == 200
    assert client.get("/library", headers=U1).json()["documents"] == [] and knowledge_base.attachments.chunks == []
    assert client.delete(f"/library/{doc['id']}", headers=U1).status_code == 404


def test_no_user_is_unauthorized(client):
    assert client.get("/library").status_code == 401
    assert upload(client, make_pdf(TEXT), {}).status_code == 401
    assert client.delete("/library/x").status_code == 401


def test_only_pdf(client, knowledge_base):
    r = upload(client, b"hello, plain text", name="note.txt")
    assert r.status_code == 415 and "PDF" in r.json()["error"] and knowledge_base.attachments.chunks == []
    assert upload(client, b"%PDF-1.4 but not really a pdf").status_code == 422


def test_pdf_without_text_is_refused(client):
    r = upload(client, make_pdf([[]]))
    assert r.status_code == 422 and "scansione" in r.json()["error"]


def test_file_over_10_mb(client, monkeypatch):
    monkeypatch.setattr(lib, "MAX_BYTES", 100)
    assert upload(client, b"%PDF-" + b"x" * 200).status_code == 413


def test_one_unsafe_passage_rejects_the_whole_document(client, knowledge_base, monkeypatch):
    long_text = [[("Titolo", 18)] + [(f"Paragrafo {i}: " + "testo del contratto " * 8, 10) for i in range(40)]]
    pdf = make_pdf(long_text)

    def one_bad(x, **kw):
        assert len(x.chunks) > 1
        return ChunkSafetyOut([ChunkVerdict(c.chunk_id, i != 0, "OK") for i, c in enumerate(x.chunks)])
    monkeypatch.setattr(lib.safety.run, "run_chunks", one_bad)
    r = upload(client, pdf)
    assert r.status_code == 422 and "1 passaggi su" in r.json()["error"]
    assert knowledge_base.attachments.chunks == []  # nothing was stored


def test_missing_verdict_counts_as_unsafe(client, monkeypatch):
    monkeypatch.setattr(lib.safety.run, "run_chunks", lambda x, **kw: ChunkSafetyOut([]))
    assert upload(client, make_pdf(TEXT)).status_code == 422


def test_uploaded_document_is_retrieved_for_its_owner_only(client, monkeypatch):
    from contracts.orchestrator import OrchestratorOut
    import pipeline.run as p
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "test", 0.9))
    upload(client, make_pdf(TEXT))
    body = {"conversationId": "c1", "requestId": "r1", "question": "periodo di carenza contratto aziendale", "history": []}
    mine = client.post("/answers", json=body, headers=U1).json()
    assert any(s["documentId"].startswith("att_") and "carenza" in s["excerpt"] for s in mine["sources"])
    theirs = client.post("/answers", json=dict(body, requestId="r2"), headers=U2).json()
    assert not any(s["documentId"].startswith("att_") for s in theirs["sources"])


def test_selected_policy_limits_the_answer_sources(client, monkeypatch):
    from contracts.orchestrator import OrchestratorOut
    import pipeline.run as p
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "test", 0.9))
    body = {"policyId": "missing", "conversationId": "c1", "requestId": "r1", "question": "recesso", "history": []}
    assert client.post("/answers", json=body).json()["sources"] == []


def test_policies_list_has_page_counts(client):
    assert client.get("/policies").json()["policies"][0]["pages"] == 2


IMPRESA = "ZURICH-Zurich_Impresa-SET_INFORMATIVO-8435ac.pdf"


def test_tracked_impresa_pdf_uploads(client):
    """The Zurich Impresa PDF in git is the document to try the upload with: it is the pinned edition and the library accepts it."""
    import hashlib, json
    from rag.build_kb import DEFAULT_RAW
    data = (DEFAULT_RAW / IMPRESA).read_bytes()
    env = json.loads((DEFAULT_RAW.parent / "logs" / "env.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(data).hexdigest() == env["pdfs"][IMPRESA]
    r = upload(client, data, name=IMPRESA)
    assert r.status_code == 201 and r.json()["passages"] > 0
