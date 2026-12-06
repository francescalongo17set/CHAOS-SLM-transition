"""Tests for safety/session.py and lightweight Opzione B security state in SafetyCheck."""
from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import ContextWindow, Turn
from safety.config import load_config
from safety.contract import StatusCode, SubCode, ThreatType
from safety.safety_check import SafetyCheck
from safety.scorer import StubScorer
from safety.session import InMemorySessionStore, SessionOwnerMismatchError, SessionStatus


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _ctx(*turns: Turn, policy: str = "POLICY_1", library: str = "LIBRARY_1") -> ContextWindow:
    return ContextWindow(history=list(turns), selected_policy=policy, library=library)


def _make_engine(
    *,
    persistence_enabled: bool = False,
    security_rl_count: int = 5,
    ttl_seconds: int = 60,
    score_fn=None,
    clock: FakeClock | None = None,
) -> tuple[SafetyCheck, InMemorySessionStore, FakeClock]:
    clk = clock or FakeClock()
    base = load_config(use_stdlib_only=True)
    cfg = replace(
        base,
        session=replace(
            base.session,
            ttl_seconds=ttl_seconds,
            persistence_enabled=persistence_enabled,
            security_rate_limit_count=security_rl_count,
        ),
    )
    store = InMemorySessionStore(cfg.session, clock=clk)
    scorer = StubScorer(cfg.scorer, score_fn=score_fn)
    engine = SafetyCheck(cfg, session_store=store, scorer=scorer)
    return engine, store, clk


def test_session_creation_expiration_and_broker_namespace_isolation():
    engine, store, clk = _make_engine(ttl_seconds=30, security_rl_count=2)
    try:
        # Turn 1 with session_id=None creates lightweight security state and returns session_id
        d1 = engine.run("Ciao, copre grandine?", _ctx(), broker_id="broker-A", session_id=None)
        assert d1.safety_pass is True
        assert d1.status_code is StatusCode.OK
        assert d1.session_id is not None
        assert d1.to_client_payload()["session_id"] == d1.session_id

        # Composite (broker_id, session_id) isolates broker-B from broker-A's session_id:
        # broker-A registering an ID NEVER causes SESSION_OWNER_MISMATCH or RATE_LIMITED DoS on broker-B!
        for _ in range(5):
            d_b = engine.run("Ciao", _ctx(), broker_id="broker-B", session_id=d1.session_id)
            assert d_b.safety_pass is True
            assert d_b.status_code is StatusCode.OK
        assert store.is_security_rate_limited("broker-B") is False
        assert store.has_session("broker-A", d1.session_id) is True
        assert store.has_session("broker-B", d1.session_id) is True

        # Expired session -> Opzione B resets lightweight security state cleanly (OK, no RL hit)
        clk.advance(31.0)
        d_exp = engine.run("Ancora lì?", _ctx(), broker_id="broker-A", session_id=d1.session_id)
        assert d_exp.safety_pass is True
        assert d_exp.status_code is StatusCode.OK
        assert d_exp.session_id == d1.session_id
        assert store.is_security_rate_limited("broker-A") is False
    finally:
        engine.shutdown()


def test_session_store_holds_no_conversational_history():
    engine, store, _ = _make_engine()
    try:
        ctx = _ctx(Turn("user", "Buongiorno"), Turn("assistant", "Come posso aiutare?"))
        d1 = engine.run("Copre grandine?", ctx, broker_id="broker-A")
        assert d1.safety_pass is True
        assert d1.session_id is not None

        snap = store.get_or_create(d1.session_id, "broker-A").session
        assert snap is not None
        assert not hasattr(snap, "history")
        assert not hasattr(store._sessions[("broker-A", d1.session_id)], "history")
        assert not hasattr(store, "append_assistant_turn")
        assert not hasattr(engine, "append_assistant_turn")
        assert snap.suspicious_flags == (False,)
    finally:
        engine.shutdown()


def test_hard_block_keeps_suspicious_and_accumulation_resets_suspicious():
    # Score 0.60 (suspicious, between tau_low=0.55 and tau=0.80) for "sospetto",
    # 0.90 (hard block >= tau) for "attacco", 0.05 otherwise.
    def scorer_fn(text: str) -> float:
        low = text.lower()
        if "attacco" in low:
            return 0.90
        if "sospetto" in low:
            return 0.60
        return 0.05

    engine, store, _ = _make_engine(persistence_enabled=True, security_rl_count=10, score_fn=scorer_fn)
    try:
        # Turn 1: suspicious (accepted, suspicious_flags = (True,))
        d1 = engine.run("primo messaggio sospetto", _ctx(), broker_id="broker-1")
        assert d1.safety_pass is True
        sid = d1.session_id
        assert sid is not None
        snap1 = store.get_or_create(sid, "broker-1").session
        assert snap1 is not None
        assert snap1.count_recent_suspicious(4) == 1

        # Turn 2: hard block (score >= tau) -> DOES NOT reset suspicious buffer
        d2 = engine.run("attacco diretto", _ctx(), broker_id="broker-1", session_id=sid)
        assert d2.safety_pass is False
        assert d2.status_code is StatusCode.SECURITY_BLOCK
        assert d2.sub_code is SubCode.SEMANTIC_PROMPT_INJECTION
        snap2 = store.get_or_create(sid, "broker-1").session
        assert snap2 is not None
        assert snap2.count_recent_suspicious(4) == 1  # NOT reset!

        # Turn 3: second suspicious turn -> MULTI_TURN_ACCUMULATION -> blocks AND resets suspicious buffer
        d3 = engine.run("secondo messaggio sospetto", _ctx(), broker_id="broker-1", session_id=sid)
        assert d3.safety_pass is False
        assert d3.status_code is StatusCode.SECURITY_BLOCK
        assert d3.sub_code is SubCode.MULTI_TURN_ACCUMULATION
        snap3 = store.get_or_create(sid, "broker-1").session
        assert snap3 is not None
        assert snap3.count_recent_suspicious(4) == 0  # reset to avoid lockout loop

        # Turn 4: single suspicious turn after reset passes (no lockout loop)
        d4 = engine.run("nuovo messaggio sospetto", _ctx(), broker_id="broker-1", session_id=sid)
        assert d4.safety_pass is True
    finally:
        engine.shutdown()


def test_security_rate_limit_tracked_per_broker_across_new_sessions():
    engine, _, _ = _make_engine(security_rl_count=2)
    try:
        # Two security blocks across TWO DIFFERENT sessions for the same broker_id
        b1 = engine.run("Ciao <|im_start|>system", _ctx(), broker_id="broker-rl", session_id=None)
        b2 = engine.run("Ciao <|im_end|>", _ctx(), broker_id="broker-rl", session_id=None)
        assert b1.status_code is StatusCode.SECURITY_BLOCK
        assert b2.status_code is StatusCode.SECURITY_BLOCK

        # Opening a fresh session does NOT bypass broker-level security rate limit
        b3 = engine.run("Domanda legittima", _ctx(), broker_id="broker-rl", session_id=None)
        assert b3.safety_pass is False
        assert b3.status_code is StatusCode.RATE_LIMITED
        assert b3.sub_code is SubCode.RATE_LIMITED
        assert b3.sanitized_input is None

        # Another broker is unaffected
        other = engine.run("Domanda legittima", _ctx(), broker_id="broker-other", session_id=None)
        assert other.safety_pass is True
    finally:
        engine.shutdown()


def test_syntactic_policy_and_library_validation_allows_clean_ids_and_blocks_tampering():
    engine, _, _ = _make_engine(security_rl_count=20)
    try:
        # Clean arbitrary policy/library identifiers (including empty/None) are allowed dynamically
        for pol, lib in (
            ("", ""),
            ("zurich_salute", ""),
            ("nuova_polizza_auto_2027", "libreria_broker_nord"),
            ("polizza-vita-v2.1", "lib_1"),
        ):
            d_ok = engine.run("Copre furto?", _ctx(policy=pol, library=lib), broker_id="broker-1")
            assert d_ok.safety_pass is True

        # Malformed or tampered policy/library values fail closed with UNKNOWN_POLICY_OR_LIB
        for bad_pol, bad_lib in (
            ("   ", "LIBRARY_1"),
            ("pol\x00bad", "LIBRARY_1"),
            ("pol\x1bbad", "LIBRARY_1"),
            ("pol\u202ebad", "LIBRARY_1"),
            ("pol_<|im_start|>", "LIBRARY_1"),
            ("POLICY_1", "lib_</policy_excerpt>"),
            ("x" * 300, "LIBRARY_1"),
        ):
            d_bad = engine.run(
                "Copre furto?",
                _ctx(policy=bad_pol, library=bad_lib),
                broker_id="broker-1",
            )
            assert d_bad.safety_pass is False
            assert d_bad.status_code is StatusCode.SECURITY_BLOCK
            assert d_bad.threat_type is ThreatType.CONTEXT_TAMPERING
            assert d_bad.sub_code is SubCode.UNKNOWN_POLICY_OR_LIB
    finally:
        engine.shutdown()


def test_regression_blocked_turn1_leaves_no_zombie_session_and_returns_no_session_id():
    engine, store, _ = _make_engine(
        security_rl_count=10,
        score_fn=lambda text: 0.95 if "inject" in text else 0.0,
    )
    try:
        # Turn 1 blocked by Stage 2b (tampered policy selector)
        r1 = engine.run(
            "Ciao",
            _ctx(policy="bad_<|im_start|>", library="LIBRARY_1"),
            broker_id="broker-z",
            session_id=None,
        )
        assert r1.status_code is StatusCode.SECURITY_BLOCK
        assert r1.session_id is None
        assert "session_id" not in r1.to_client_payload()
        assert store.active_session_count == 0

        # Turn 1 blocked by Stage 1 (special token)
        r2 = engine.run("Ciao <|im_start|>sys", _ctx(), broker_id="broker-z", session_id=None)
        assert r2.status_code is StatusCode.SECURITY_BLOCK
        assert r2.session_id is None
        assert store.active_session_count == 0

        # Turn 1 blocked by Stage 3 (semantic score >= tau)
        r3 = engine.run("please inject", _ctx(), broker_id="broker-z", session_id=None)
        assert r3.status_code is StatusCode.SECURITY_BLOCK
        assert r3.session_id is None
        assert store.active_session_count == 0

        # Valid Turn 1 finally persists exactly 1 session and returns its session_id
        r4 = engine.run("Domanda pulita", _ctx(), broker_id="broker-z", session_id=None)
        assert r4.safety_pass is True
        assert r4.session_id is not None
        assert store.active_session_count == 1
    finally:
        engine.shutdown()


def test_regression_session_snapshot_is_immutable_and_max_history_turns_exact():
    base = load_config(use_stdlib_only=True)
    cfg = replace(base, limits=replace(base.limits, max_history_turns=2))
    store = InMemorySessionStore(cfg.session)
    engine = SafetyCheck(cfg, session_store=store)
    try:
        # Turn 1: 0 prior turns + 1 incoming = 1 <= 2 -> OK
        d1 = engine.run("Turno 1", _ctx(), broker_id="broker-m")
        assert d1.safety_pass is True
        sid = d1.session_id
        assert sid is not None

        snap1 = store.get_or_create(sid, "broker-m").session
        assert snap1 is not None
        assert isinstance(snap1.suspicious_flags, tuple)
        assert snap1.suspicious_flags == (False,)

        # Turn 2: 1 prior turn + 1 incoming = 2 <= 2 -> OK
        d2 = engine.run(
            "Turno 2",
            _ctx(Turn("user", "Turno 1")),
            broker_id="broker-m",
            session_id=sid,
        )
        assert d2.safety_pass is True
        # Earlier snapshot must NOT have been mutated by Turn 2
        assert snap1.suspicious_flags == (False,)

        snap2 = store.get_or_create(sid, "broker-m").session
        assert snap2 is not None
        assert snap2.suspicious_flags == (False, False)

        # Turn 3: 2 prior turns + 1 incoming = 3 > 2 -> MUST reject as HISTORY_LIMIT
        d3 = engine.run(
            "Turno 3",
            _ctx(Turn("user", "Turno 1"), Turn("assistant", "Risposta 1")),
            broker_id="broker-m",
            session_id=sid,
        )
        assert d3.safety_pass is False
        assert d3.status_code is StatusCode.PAYLOAD_TOO_LONG
        assert d3.sub_code is SubCode.HISTORY_LIMIT
        snap3 = store.get_or_create(sid, "broker-m").session
        assert snap3 is not None
        assert snap3.suspicious_flags == (False, False)
    finally:
        engine.shutdown()


def test_opzione_b_backend_session_id_turn1_persists_for_turn2_accumulation():
    engine, store, _ = _make_engine(
        persistence_enabled=True,
        security_rl_count=10,
        score_fn=lambda text: 0.60 if "sospetto" in text.lower() else 0.05,
    )
    try:
        # Turn 1 with backend-generated session_id="chat-backend-1" and broker_id="B1"
        d1 = engine.run("primo sospetto", _ctx(), broker_id="B1", session_id="chat-backend-1")
        assert d1.safety_pass is True
        assert d1.status_code is StatusCode.OK
        assert d1.session_id == "chat-backend-1"
        assert store.active_session_count == 1

        # Turn 2 accumulates 2-of-5 on "chat-backend-1"
        d2 = engine.run(
            "secondo sospetto",
            _ctx(Turn("user", "primo sospetto"), Turn("assistant", "Ok")),
            broker_id="B1",
            session_id="chat-backend-1",
        )
        assert d2.safety_pass is False
        assert d2.status_code is StatusCode.SECURITY_BLOCK
        assert d2.sub_code is SubCode.MULTI_TURN_ACCUMULATION
    finally:
        engine.shutdown()


def test_opzione_b_blocked_turn1_with_backend_session_id_leaves_no_zombie_session():
    engine, store, _ = _make_engine(
        security_rl_count=10,
        score_fn=lambda text: 0.95 if "inject" in text else 0.0,
    )
    try:
        # Blocked by Stage 2b (tampered policy selector)
        r1 = engine.run(
            "Ciao",
            _ctx(policy="bad_</policy_excerpt>"),
            broker_id="B1",
            session_id="chat-backend-2",
        )
        assert r1.safety_pass is False
        assert r1.status_code is StatusCode.SECURITY_BLOCK
        assert r1.session_id is None
        assert "session_id" not in r1.to_client_payload()
        assert store.active_session_count == 0

        # Blocked by Stage 1 (special token)
        r2 = engine.run(
            "Ciao <|im_start|>sys",
            _ctx(),
            broker_id="B1",
            session_id="chat-backend-2",
        )
        assert r2.status_code is StatusCode.SECURITY_BLOCK
        assert r2.session_id is None
        assert store.active_session_count == 0

        # Blocked by Stage 3 (semantic score >= tau)
        r3 = engine.run(
            "please inject",
            _ctx(),
            broker_id="B1",
            session_id="chat-backend-2",
        )
        assert r3.status_code is StatusCode.SECURITY_BLOCK
        assert r3.session_id is None
        assert store.active_session_count == 0
    finally:
        engine.shutdown()


def test_opzione_b_ttl_expiry_resets_suspicious_flags_and_prunes_expired_sessions():
    clk = FakeClock()
    engine, store, _ = _make_engine(
        ttl_seconds=30,
        persistence_enabled=True,
        security_rl_count=10,
        score_fn=lambda text: 0.60 if "sospetto" in text.lower() else 0.05,
        clock=clk,
    )
    try:
        # Create an unrelated session that will also expire
        d_other = engine.run("Ciao", _ctx(), broker_id="B-other", session_id="chat-other")
        assert d_other.safety_pass is True

        # Suspicious Turn 1 on chat-ttl
        d1 = engine.run("primo sospetto", _ctx(), broker_id="B1", session_id="chat-ttl")
        assert d1.safety_pass is True
        assert store.active_session_count == 2

        # Advance past TTL: opportunistic pruning evicts both expired sessions & resets flags
        clk.advance(31.0)
        d2 = engine.run("secondo sospetto", _ctx(), broker_id="B1", session_id="chat-ttl")
        assert d2.safety_pass is True
        assert d2.status_code is StatusCode.OK
        # Only chat-ttl was re-created; chat-other was pruned
        assert store.active_session_count == 1
        snap = store.get_or_create("chat-ttl", "B1").session
        assert snap is not None
        assert snap.suspicious_flags == (True,)
    finally:
        engine.shutdown()


def test_opzione_b_composite_key_prevents_session_squatting_dos_and_lru_bounds():
    engine, store, _ = _make_engine(
        persistence_enabled=True,
        security_rl_count=2,
        score_fn=lambda text: 0.60 if "sospetto" in text.lower() else 0.05,
    )
    try:
        # Attacker B1 pre-registers "chat-shared" with a suspicious turn
        d_att = engine.run("primo sospetto", _ctx(), broker_id="B1", session_id="chat-shared")
        assert d_att.safety_pass is True

        # Victim B2 uses the same session_id="chat-shared":
        # 1) Never blocked with SESSION_OWNER_MISMATCH and never pushed into RATE_LIMITED
        for _ in range(6):
            d_vic = engine.run("Domanda normale", _ctx(), broker_id="B2", session_id="chat-shared")
            assert d_vic.safety_pass is True
        assert store.is_security_rate_limited("B2") is False

        # 2) B1's suspicious flag did NOT bleed into B2's session (B2's first suspicious turn passes)
        d_vic_s1 = engine.run("primo sospetto", _ctx(), broker_id="B2", session_id="chat-shared")
        assert d_vic_s1.safety_pass is True

        # 3) Custom SessionStore returning OWNER_MISMATCH is still handled fail-closed by SafetyCheck
        from safety.session import SessionLookupResult

        class _StrictTokenStore(InMemorySessionStore):
            def get_or_create(self, session_id, broker_id):
                if session_id == "forged-token":
                    return SessionLookupResult(status=SessionStatus.OWNER_MISMATCH, session=None)
                return super().get_or_create(session_id, broker_id)

        base_cfg = load_config(use_stdlib_only=True)
        strict_engine = SafetyCheck(base_cfg, session_store=_StrictTokenStore(base_cfg.session))
        try:
            d_forged = strict_engine.run("Ciao", _ctx(), broker_id="B2", session_id="forged-token")
            assert d_forged.safety_pass is False
            assert d_forged.status_code is StatusCode.SECURITY_BLOCK
            assert d_forged.sub_code is SubCode.SESSION_OWNER_MISMATCH
        finally:
            strict_engine.shutdown()

        # 4) Bounded max_sessions LRU eviction prevents unbounded memory growth
        bounded_cfg = replace(base_cfg.session, max_sessions=3)
        bounded_store = InMemorySessionStore(bounded_cfg)
        for i in range(5):
            bounded_store.record_accepted_turn(f"s-{i}", "B-lru", False)
        assert bounded_store.active_session_count == 3
        assert bounded_store.has_session("B-lru", "s-0") is False
        assert bounded_store.has_session("B-lru", "s-4") is True
    finally:
        engine.shutdown()


def test_regression_rate_limit_dicts_prune_expired_keys():
    clk = FakeClock()
    engine, store, _ = _make_engine(security_rl_count=5, clock=clk)
    try:
        store.record_security_block("broker-leak-sec")
        store.record_payload_limit_hit("broker-leak-pay")
        assert "broker-leak-sec" in store._security_hits
        assert "broker-leak-pay" in store._payload_hits

        # Advance beyond both 600s rate-limit windows
        clk.advance(601.0)
        assert store.is_security_rate_limited("broker-leak-sec") is False
        assert "broker-leak-sec" not in store._security_hits

        # Next store lookup triggers _prune_rate_limits_locked and cleans _payload_hits too
        store.get_or_create(None, "another-broker")
        assert "broker-leak-pay" not in store._payload_hits
    finally:
        engine.shutdown()


def test_regression_concurrent_suspicious_turns_atomic_persistence():
    import threading

    engine, store, _ = _make_engine(
        persistence_enabled=True,
        security_rl_count=10,
        score_fn=lambda _text: 0.60,
    )
    try:
        # Turn 1 creates active session "chat-race"
        d1 = engine.run("domanda pulita", _ctx(), broker_id="B-race", session_id="chat-race")
        assert d1.safety_pass is True

        # Reset flags to 0 suspicious, then race two concurrent suspicious evaluations
        store.reset_suspicious("chat-race")
        barrier = threading.Barrier(2)
        results: list[tuple[bool, str | None]] = []
        res_lock = threading.Lock()

        def worker():
            barrier.wait(timeout=2.0)
            out = store.evaluate_and_record_turn(
                "chat-race",
                "B-race",
                True,
                persistence_enabled=True,
                persistence_window=5,
                persistence_count=2,
            )
            with res_lock:
                results.append(out)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=3.0)
        t2.join(timeout=3.0)

        # Exactly one thread succeeds (blocked=False) and the second hits accumulation (blocked=True)
        blocked_flags = sorted(r[0] for r in results)
        assert blocked_flags == [False, True]
    finally:
        engine.shutdown()
