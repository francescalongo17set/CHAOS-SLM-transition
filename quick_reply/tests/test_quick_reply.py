import pytest

from contracts.common import ContextWindow
from contracts.quick_reply import QuickReplyIn
from quick_reply import templates as t
from quick_reply.run import run


def reply(q):
    return run(QuickReplyIn(q, ContextWindow())).answer


@pytest.mark.parametrize("q,text", [
    ("Ciao!", t.GREETING), ("Buongiorno", t.GREETING), ("salve", t.GREETING),
    ("Cosa puoi fare?", t.CAPABILITIES), ("come funzioni", t.CAPABILITIES), ("Aiuto", t.CAPABILITIES),
    ("Grazie mille", t.THANKS), ("Ti ringrazio!", t.THANKS),
    ("Arrivederci", t.GOODBYE), ("a presto", t.GOODBYE),
    ("asdf qwerty", t.FALLBACK), ("", t.FALLBACK), ("ciaone", t.FALLBACK),
])
def test_templates(q, text):
    a = reply(q)
    assert a.text == text and not a.sources


def test_accents_and_punctuation_are_ignored():
    assert reply("  CIAO, ").text == t.GREETING
    assert reply("Cosa puoi fare???").text == t.CAPABILITIES


def test_capabilities_claims_only_what_works():
    low = t.CAPABILITIES.lower()
    assert "broker" in low and "pdf" in low
    assert "verific" not in low


def test_refusal_text():
    assert t.refusal().count("\n- ") == len(t.SUGGESTIONS)
    assert t.REFUSAL_OFF_TOPIC in t.refusal(True) and t.REFUSAL_OFF_TOPIC not in t.refusal()
