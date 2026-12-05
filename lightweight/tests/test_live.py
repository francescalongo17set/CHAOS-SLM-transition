"""The real writer on Modal. Not run by default: `pytest -m live lightweight/tests/test_live.py` with .env loaded."""
import os

import pytest

import lightweight.src.run as w
from contracts.rag import Hit, Retrieval

pytestmark = [pytest.mark.live, pytest.mark.skipif(not (os.environ.get("LIGHTWEIGHT_URL") and os.environ.get("LIGHTWEIGHT_API_KEY")), reason="LIGHTWEIGHT_URL / LIGHTWEIGHT_API_KEY not set")]

PASSAGE = Hit("zurich_salute_p001_c01", "zurich_salute", 1.0, 1, "Forma diretta",
              "Per attivare la forma diretta, l'Assicurato deve chiedere, con un preavviso di almeno 2 giorni lavorativi, "
              "un'autorizzazione a MyAssistance per il pagamento diretto da parte della Compagnia.")


def test_answers_from_the_passage():
    out = w.write("Quanto preavviso serve per attivare la forma diretta?", Retrieval(kb_hits=[PASSAGE]))
    assert not out.abstained and "2" in out.answer.text
    assert [s.id for s in out.answer.sources] == ["kb:zurich_salute_p001_c01"]
