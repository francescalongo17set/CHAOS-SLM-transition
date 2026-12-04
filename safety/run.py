"""Safety check. STUB: passes everything, filters nothing."""
from contracts.safety import ChunkSafetyIn, ChunkSafetyOut, ChunkVerdict, SafetyIn, SafetyOut


def run(x: SafetyIn) -> SafetyOut:
    return SafetyOut(safety_pass=True, status_code="OK", question=x.question, context=x.context)


def run_chunks(x: ChunkSafetyIn) -> ChunkSafetyOut:
    """Check the chunks of an attached document before they enter the knowledge base. STUB: every chunk is safe."""
    return ChunkSafetyOut([ChunkVerdict(c.chunk_id, True, "OK") for c in x.chunks])
