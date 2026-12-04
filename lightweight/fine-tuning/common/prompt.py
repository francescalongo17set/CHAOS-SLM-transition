"""Prompt template of the Lightweight answer writer (Qwen3.5-4B).

One template is used for training, evaluation and the pipeline (`lightweight/src/run.py`).
It was recovered from the saved Kaggle evaluation inputs and checked byte for byte on all
493 test prompts (see `tests/test_data_step.py`).

Known difference, kept on purpose so the saved runs stay reproducible:
the training prompts carry two extra newlines before "REGOLE OBBLIGATORIE"
(`build_prompt(..., training=True)`). Evaluation and the pipeline use the
evaluation form, which is the one the reported numbers come from.
"""
from __future__ import annotations

ABSENT_ANSWER = "Non indicato nei documenti."

INTRO = (
    "Sei un assistente per domande su polizze assicurative.\n"
    "Rispondi usando esclusivamente le evidenze fornite.\n"
    "Non inventare informazioni.\n"
    "Se le evidenze non sono sufficienti, rispondi 'Non indicato nei documenti.'.\n"
    "Restituisci solo JSON valido con i campi: risposta, fonte, chunk_ids.\n"
    "Le fonti e i chunk_ids devono riferirsi alle evidenze fornite.\n"
    "\nEVIDENZE:\n"
)

FINAL_RULES = (
    "\n\nREGOLE OBBLIGATORIE PER IL JSON:\n"
    "1. 'risposta': rispondi alla domanda usando solo le evidenze.\n"
    "2. 'fonte': copia una citazione testuale ESATTA dalle evidenze che supporti la risposta.\n"
    "   Non inserire mai un chunk_id nel campo 'fonte'.\n"
    "   Se servono più citazioni, usa una lista di stringhe.\n"
    "3. 'chunk_ids': inserisci gli identificativi dei chunk che contengono le citazioni.\n"
    "4. Se le informazioni sono insufficienti, usa 'Non indicato nei documenti.', 'fonte': null e 'chunk_ids': [].\n"
    "5. Restituisci soltanto JSON valido.\n"
)


def format_chunk(chunk: dict) -> str:
    """One evidence block. `section_path` may be a string or a list of headings."""
    section = chunk.get("section_path", "")
    if isinstance(section, list):
        section = " > ".join(map(str, section))
    return (
        f"CHUNK ID: {chunk['chunk_id']}\n"
        f"PAGE: {chunk.get('page')}\n"
        f"SECTION: {section}\n"
        f"TEXT:\n{chunk.get('text', '')}"
    )


def build_prompt(question: str, chunks: list[dict], training: bool = False) -> str:
    """Full user prompt: instructions, evidence blocks in the given order, question, rules."""
    evidence = "\n\n".join(format_chunk(c) for c in chunks)
    separator = "\n\n" if training else ""
    return INTRO + evidence + "\n\nDOMANDA:\n" + question + separator + FINAL_RULES
