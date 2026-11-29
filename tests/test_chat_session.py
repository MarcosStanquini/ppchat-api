from src.modules.response.services.chat_service import ChatSession


async def test_session_streams_text_from_any_provider(fake_provider, kb):
    session = ChatSession(kb, fake_provider(["Olá", " mundo"]))
    out = [t async for k, t in session.stream_events("oi") if k == "text"]
    assert "".join(out) == "Olá mundo"


async def test_history_is_plain_text_for_switching_providers(fake_provider, kb):
    hist = [{"role": "user", "text": "a"}, {"role": "assistant", "text": "b"}]
    session = ChatSession(kb, fake_provider(["c"]), history=hist)
    [_ async for _ in session.stream_events("d")]
    assert all(isinstance(m["content"], str) for m in session.messages)
    assert session.messages[-1] == {"role": "assistant", "content": "c"}


async def test_perfil_and_focus_go_in_user_turn_not_system(fake_provider, kb):
    p = fake_provider(["ok"])
    session = ChatSession(kb, p, rag=False)
    [_ async for _ in session.stream_events("q", focus=["X"], perfil="PERFIL")]
    assert "PERFIL" in p.last_messages[-1]["content"] and "PERFIL" not in p.last_system
    assert p.last_context == kb.full_context


async def test_failed_answer_keeps_history_valid(fake_provider, kb):
    session = ChatSession(kb, fake_provider(error=RuntimeError("caiu")))
    try:
        [_ async for _ in session.stream_events("q")]
    except RuntimeError:
        pass
    assert session.messages == []


async def test_answered_by_uses_provider_label(fake_provider, kb):
    session = ChatSession(kb, fake_provider(["a", "b"], label="Gratuito · Gemini"))
    [_ async for _ in session.stream_events("q")]
    assert session.answered_by == ("Gratuito · Gemini", 2)


class ScriptedProvider:
    """Cada chamada devolve a próxima lista de pedaços; grava o contexto de cada chamada."""

    label, usage, complete, private_ok = "Falso", None, True, True

    def __init__(self, *answers):
        self.answers, self.contexts = list(answers), []

    async def stream(self, system, context, messages):
        self.contexts.append(context)
        for chunk in self.answers.pop(0):
            yield "text", chunk


async def collect(session, question, **kw):
    return "".join([t async for k, t in session.stream_events(question, **kw) if k == "text"])


async def test_simple_question_uses_excerpts(kb):
    provider = ScriptedProvider(["75% [Página 40]"])
    assert await collect(ChatSession(kb, provider, rag=True), "Qual a frequência mínima?") == "75% [Página 40]"
    assert len(provider.contexts) == 1 and "<ppc_trechos>" in provider.contexts[0]
    assert len(provider.contexts[0]) < len(kb.full_context) / 3


async def test_model_asks_for_full_ppc_and_student_never_sees_the_marker(kb):
    from src.modules.knowledge.services.retrieval import NEED_FULL_MARKER

    provider = ScriptedProvider([NEED_FULL_MARKER[:6], NEED_FULL_MARKER[6:]], ["Resposta completa"])
    session = ChatSession(kb, provider, rag=True)
    assert await collect(session, "Quero fazer intercâmbio, o que o PPC diz?") == "Resposta completa"
    assert provider.contexts[1] == kb.full_context
    assert session.messages[-1] == {"role": "assistant", "content": "Resposta completa"}


async def test_short_answer_that_is_not_the_marker_is_not_lost(kb):
    provider = ScriptedProvider(["Sim."])
    assert await collect(ChatSession(kb, provider, rag=True), "O curso tem TCC?") == "Sim."


async def test_complex_question_goes_straight_to_full_ppc(kb):
    provider = ScriptedProvider(["ok"])
    await collect(ChatSession(kb, provider, rag=True), "Compare a extensão do curso com o mínimo legal")
    assert provider.contexts == [kb.full_context]


async def test_rag_can_be_turned_off(kb):
    provider = ScriptedProvider(["ok"])
    await collect(ChatSession(kb, provider, rag=False), "Qual a frequência mínima?")
    assert provider.contexts == [kb.full_context]


async def test_question_about_two_disciplines_goes_to_full_ppc(kb):
    provider = ScriptedProvider(["ok"])
    question = "Posso cursar Arquitetura de Software junto com Programação Orientada a Objetos?"
    await collect(ChatSession(kb, provider, rag=True), question)
    assert provider.contexts == [kb.full_context]
