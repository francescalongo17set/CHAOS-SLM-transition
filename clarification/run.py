"""Ask for clarification: the tool a system triggers when it abstains for lack of context.

Reusable: the lightweight writer and the future agentic LLM both report `abstained`, and the pipeline calls this.
The message is a fixed Italian template (the writer models are not trained to write questions)."""
from contracts.clarification import ClarificationIn, ClarificationOut

MAX_ROUNDS = 2  # times the user is asked per question; the next abstention ends the turn as "unanswered"
FINAL_MESSAGE = "Non è stato possibile rispondere a questa domanda con le informazioni disponibili. Prova a riformulare la domanda in una nuova conversazione."


def run(x: ClarificationIn) -> ClarificationOut:
    if x.round > MAX_ROUNDS:
        return ClarificationOut(FINAL_MESSAGE, accepts=[], final=True)
    where = "nella polizza selezionata" if x.context.selected_policy else "nei documenti disponibili"
    if x.context.library:
        where += " e nella tua libreria"
    return ClarificationOut(f"Non ho trovato la risposta {where}. Puoi aggiungere un PDF con il documento rilevante o precisare la domanda con più dettagli?")
