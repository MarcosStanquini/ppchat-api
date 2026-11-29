from src.modules.knowledge.services.retrieval import (
    NEED_FULL_MARKER,
    PageIndex,
    acronym,
    needs_full_context,
    split_pages,
)


def test_split_pages_keeps_page_numbers():
    assert split_pages("[Página 1]\nCapa\n\n[Página 2]\nTexto") == [(1, "Capa"), (2, "Texto")]


def test_acronym_of_discipline_name():
    assert acronym("Análise e Projeto Orientado a Objetos") == "apoo"


def test_mentioned_discipline_by_acronym_brings_its_plan(kb):
    index = PageIndex(kb)
    apoo = next(d for d in kb.curriculo.disciplinas if d.codigo == "SCLAPOO")
    assert apoo.pagina_plano_ensino in index.retrieve("apoo é requisito de algo?").pages


def test_keyword_search_finds_complementary_activities(kb):
    index = PageIndex(kb)
    result = index.retrieve("Quantas horas de atividades complementares preciso cumprir?")
    assert any("640" in index.text[p] for p in result.pages)
    assert len(result.context) < len(kb.full_context) / 3


def test_search_is_wider_and_brings_neighbor_pages(kb):
    index = PageIndex(kb)
    result = index.retrieve("Como funciona o estágio e a prática profissional?")
    assert 10 < len(result.pages) <= 14
    assert any(p + 1 in result.pages for p in result.pages)  # regras que continuam na página seguinte


def test_follow_up_uses_previous_question_for_search(kb):
    index = PageIndex(kb)
    alone = index.retrieve("e quantas horas valem?")
    with_history = index.retrieve("e quantas horas valem?", previous=["Posso fazer estágio a partir de quando?"])
    assert set(with_history.pages) != set(alone.pages)


def test_excerpts_tell_the_model_how_to_ask_for_the_full_ppc(kb):
    context = PageIndex(kb).retrieve("Qual a frequência mínima?").context
    assert "<curriculo_estruturado>" in context and "<ppc_trechos>" in context and NEED_FULL_MARKER in context


def test_complex_questions_go_to_the_full_ppc():
    for question in (
        "Compare a carga horária de extensão com o mínimo da legislação",
        "Quais competências do perfil do egresso são desenvolvidas nas disciplinas de finanças?",
        "Trabalho de dia e só consigo fazer 3 disciplinas por semestre. Quanto tempo levaria para me formar?",
        "E se eu reprovar em duas disciplinas no mesmo semestre?",
        "Monte um plano de estudos para eu me formar mais rápido",
        "Reprovei em Cálculo 1 e Física 1. Qual o impacto na sequência de estruturas?",
    ):
        assert needs_full_context(question), question


def test_simple_questions_stay_on_excerpts():
    for question in ("Qual a frequência mínima?", "O curso tem TCC obrigatório?", "apoo é requisito de algo?",
                     "Reprovei em Algoritmos e Programação 1. Quanto isso atrasa meu curso?"):
        assert not needs_full_context(question), question
