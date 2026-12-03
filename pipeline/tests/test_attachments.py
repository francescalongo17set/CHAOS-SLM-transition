import pytest

import pipeline.run as p
from contracts.common import Attachment
from contracts.orchestrator import OrchestratorOut
from contracts.safety import ChunkSafetyOut, ChunkVerdict
from pipeline.context import build_context



@pytest.fixture
def pdf():
    fitz = pytest.importorskip("pymupdf")
    d = fitz.open()
    pg = d.new_page()
    pg.insert_text((60, 100), "Il periodo di carenza del contratto aziendale e di novanta giorni.", fontsize=10)
    return d.tobytes()


@pytest.fixture(autouse=True)
def lightweight_route(monkeypatch):
    monkeypatch.setattr(p.orch.run, "run", lambda x: OrchestratorOut("lightweight", "test", 1.0))


def ask(pdf_bytes, session="s1", name="doc.pdf"):
    ctx = build_context(attachments=[Attachment(name, pdf_bytes)], session_id=session)
    return p.run("periodo di carenza contratto", ctx)


def test_attachment_goes_through_safety_into_the_kb_and_comes_first(knowledge_base, pdf, monkeypatch):
    seen = []
    monkeypatch.setattr(p.safety.run, "run_chunks", lambda x: seen.append(x) or ChunkSafetyOut([ChunkVerdict(c.chunk_id, True, "OK") for c in x.chunks]))
    a = ask(pdf)
    assert seen and a.sources[0].id.startswith("att:") and "carenza" in a.sources[0].text
    assert any(s.id.startswith("kb:") for s in a.sources)
    assert "\n\n" not in a.text  # no note when everything went fine
    assert len(knowledge_base.attachments.chunks) == 1


def test_other_session_does_not_see_the_attachment(knowledge_base, pdf):
    ask(pdf, "s1")
    a = p.run("periodo di carenza contratto", build_context(session_id="s2"))
    assert not any(s.id.startswith("att:") for s in a.sources)


def test_unsafe_chunks_are_dropped_and_reported(knowledge_base, pdf, monkeypatch):
    monkeypatch.setattr(p.safety.run, "run_chunks", lambda x: ChunkSafetyOut([ChunkVerdict(c.chunk_id, False, "BLOCK") for c in x.chunks]))
    a = ask(pdf)
    assert "rejected by the safety check" in a.text and knowledge_base.attachments.chunks == []
    assert not any(s.id.startswith("att:") for s in a.sources)


def test_missing_verdict_counts_as_unsafe(knowledge_base, pdf, monkeypatch):
    monkeypatch.setattr(p.safety.run, "run_chunks", lambda x: ChunkSafetyOut([]))
    assert "rejected" in ask(pdf).text


def test_bad_attachment_never_blocks_the_question(knowledge_base):
    a = ask(b"not a pdf", name="x.txt")
    assert "x.txt: unsupported file type" in a.text and a.text.startswith("[lightweight stub]")
    assert any(s.id.startswith("kb:") for s in a.sources)


def test_attachment_without_session_is_ignored(knowledge_base, pdf):
    assert "no session" in ask(pdf, session="").text


def test_reattaching_is_a_noop(knowledge_base, pdf):
    ask(pdf)
    n = len(knowledge_base.attachments.chunks)
    ask(pdf)
    assert len(knowledge_base.attachments.chunks) == n
