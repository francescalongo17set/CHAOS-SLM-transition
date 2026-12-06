"""Fixed Italian messages: the single source of truth for quick_reply and the refuse route."""

GREETING = "Ciao! Sono Navisio, l'assistente per polizze e documenti assicurativi. Come posso aiutarti?"
CAPABILITIES = (
    "Posso rispondere a domande sulle polizze caricate nel sistema e sui PDF che carichi tu. "
    "Le richieste complesse vengono passate alla revisione di un broker."
)
THANKS = "Prego! Se hai altre domande su polizze o documenti, sono qui."
GOODBYE = "A presto! Se hai altre domande su polizze o documenti, torna pure quando vuoi."
FALLBACK = "Non ho capito bene. Puoi riformulare la domanda? Per sapere cosa posso fare, scrivi \"aiuto\"."
REFUSAL_GENERIC = "Questa richiesta è fuori da ciò con cui posso aiutare: polizze e documenti assicurativi."
REFUSAL_OFF_TOPIC = (
    "Questa domanda non riguarda il mondo assicurativo, quindi è fuori da ciò con cui posso aiutare: "
    "polizze e documenti assicurativi."
)
SUGGESTIONS = [
    "chiedere cosa copre o esclude una polizza",
    "confrontare condizioni tra documenti",
    "cercare un'informazione in un PDF che hai caricato",
    "capire come funziona una clausola o una franchigia",
]


def refusal(off_topic: bool = False) -> str:
    bullets = "\n".join(f"- {s}" for s in SUGGESTIONS)
    return f"{REFUSAL_OFF_TOPIC if off_topic else REFUSAL_GENERIC}\n\nPosso aiutarti, ad esempio, a:\n{bullets}"
