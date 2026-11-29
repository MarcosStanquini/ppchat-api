from src.modules.response.services.prompts import system_instructions


def test_prompt_forbids_latex_visible_reasoning_and_non_page_citations():
    text = system_instructions("Curso X", "Campus Y")
    assert "Não use LaTeX" in text and "$$" in text
    assert "Não mostre passos de raciocínio" in text
    assert "Cite fontes só no formato [Página N]" in text
    assert "Não complete com números típicos" in text
