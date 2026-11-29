"""RAG do PPChat: em vez do PPC inteiro, o currículo estruturado + as páginas do PPC ligadas à pergunta.

O currículo estruturado (disciplinas, pré-requisitos, cargas, cadeia de atraso) vai sempre junto: é pequeno e
responde as perguntas que dependem do curso inteiro. As páginas vêm de:
- plano de ensino de cada disciplina citada (pelo nome, código ou sigla, ex. "apoo") ou em foco;
- busca BM25 por palavras (minúsculas, sem acento, sem palavras vazias, radical simples), com a página seguinte
  das mais relevantes (regras que continuam na outra página).

Perguntas complexas (comparações, planos, hipóteses) vão direto ao PPC inteiro (`needs_full_context`). Nas demais,
o modelo pode pedir o PPC inteiro começando a resposta com `NEED_FULL_MARKER` quando faltar algo nos trechos.
"""
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from src.modules.knowledge.services.knowledge_base import KnowledgeBase

PAGE_SPLIT = re.compile(r"(?m)^\[Página (\d+)\]\s*$")
NEED_FULL_MARKER = "<<PPC_COMPLETO>>"
MAX_PAGES = 14
NEIGHBORS_OF_TOP = 4  # as 4 páginas mais relevantes trazem também a seguinte

STOPWORDS = {
    "a", "o", "e", "de", "da", "do", "das", "dos", "em", "no", "na", "nos", "nas", "um", "uma", "uns", "umas",
    "para", "por", "com", "sem", "que", "se", "ao", "aos", "as", "os", "ou", "como", "qual", "quais", "quanto",
    "quantos", "quantas", "eu", "meu", "minha", "meus", "minhas", "tem", "ter", "posso", "pode", "preciso",
    "curso", "sobre", "isso", "esse", "essa", "este", "esta", "mais", "menos", "ja", "onde", "quando", "ele",
    "ela", "eles", "elas", "seu", "sua", "oq", "pq", "vc",
}

# Pedidos que juntam muitas partes do PPC: aí o PPC inteiro responde melhor que os trechos
_COMPLEX = re.compile(
    r"\b(compar\w*|diferen[cç]\w*|competenc\w*|habilidade\w*|plano de estudo\w*|planej\w*|monte\w*|"
    r"quanto tempo (levaria|leva|demora)|levaria|e se\b|cenario\w*|simul\w*|todas? as regras|resum\w* (do|o) ppc)",
)
# Duas disciplinas numeradas na mesma frase ("reprovei em Cálculo 1 e Física 1"): raciocínio entre disciplinas
_TWO_NUMBERED = re.compile(r"\b\d+\s+e\s+[^?.!]*\b\d+\b")
_LONG_QUESTION = 220  # caracteres


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def needs_full_context(question: str) -> bool:
    """Pergunta complexa (comparar, planejar, hipóteses, competências) ou longa: usar o PPC inteiro."""
    text = normalize(question)
    return len(text) > _LONG_QUESTION or bool(_COMPLEX.search(text) or _TWO_NUMBERED.search(text))


def _stem(word: str) -> str:
    """Radical bem simples para português (plural e algumas terminações)."""
    for suffix in ("coes", "cao", "mente", "idades", "idade", "ais", "eis", "oes", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", normalize(text)) if w not in STOPWORDS and len(w) > 1]


def split_pages(document: str) -> list[tuple[int, str]]:
    parts = PAGE_SPLIT.split(document)
    return [(int(parts[i]), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]


def acronym(name: str) -> str:
    small = {"e", "a", "o", "de", "da", "do", "das", "dos", "para", "em"}
    words = [w for w in re.findall(r"[a-z0-9]+", normalize(name)) if w not in small]
    return "".join(w[0] for w in words if not w.isdigit()) + "".join(w for w in words if w.isdigit())


@dataclass
class Retrieved:
    pages: list[int]
    context: str


class PageIndex:
    def __init__(self, kb: KnowledgeBase, k1: float = 1.4, b: float = 0.75):
        self.kb = kb
        self.pages = split_pages(kb.document_text)
        self.text = dict(self.pages)
        self.docs = [Counter(tokens(t)) for _, t in self.pages]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lengths) / max(len(self.lengths), 1)
        df = Counter(term for d in self.docs for term in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b
        self.by_code = {d.codigo: d for d in kb.curriculo.disciplinas}
        # Nome, código (com e sem o prefixo do campus) e sigla de cada disciplina
        self.disciplinas = []
        for d in kb.curriculo.disciplinas:
            keys = {normalize(d.nome), d.codigo.lower(), acronym(d.nome)}
            if len(d.codigo) > 3:
                keys.add(d.codigo[3:].lower())
            self.disciplinas.append((d, {k for k in keys if len(k) >= 3}))

    def _bm25(self, query: list[str]) -> list[float]:
        scores = []
        for doc, length in zip(self.docs, self.lengths, strict=True):
            s = 0.0
            for term in query:
                f = doc.get(term)
                if f:
                    s += self.idf[term] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self.avg))
            scores.append(s)
        return scores

    def mentioned(self, question: str) -> list:
        q = " " + " ".join(re.findall(r"[a-z0-9]+", normalize(question))) + " "
        return [d for d, keys in self.disciplinas if any(f" {k} " in q or (len(k) > 12 and k in q) for k in keys)]

    def retrieve(self, question: str, focus: Sequence[str] = (), previous: Sequence[str] = (),
                 k: int = MAX_PAGES) -> Retrieved:
        """Páginas para a pergunta. `previous`: perguntas anteriores da conversa (para "e quantas horas valem?")."""
        query = " ".join([*previous[-2:], question])
        chosen: list[int] = []

        def add(page: int) -> None:
            if page in self.text and page not in chosen and len(chosen) < k:
                chosen.append(page)

        # 1. Plano de ensino das disciplinas citadas ou em foco (a página do plano e a seguinte)
        for d in [*self.mentioned(query), *(self.by_code[c] for c in focus if c in self.by_code)]:
            if d.pagina_plano_ensino:
                add(d.pagina_plano_ensino)
                add(d.pagina_plano_ensino + 1)
        # 2. Busca por palavras; as mais relevantes trazem a página seguinte
        scores = self._bm25(tokens(query))
        ranked = [i for i in sorted(range(len(self.pages)), key=lambda i: -scores[i]) if scores[i] > 0]
        for position, i in enumerate(ranked):
            add(self.pages[i][0])
            if position < NEIGHBORS_OF_TOP:
                add(self.pages[i][0] + 1)
            if len(chosen) >= k:
                break
        pages = sorted(chosen)
        excerpt = "\n\n".join(f"[Página {p}]\n{self.text[p]}" for p in pages)
        context = (
            f"<curriculo_estruturado>\n{self.kb.curriculum_context}\n</curriculo_estruturado>\n\n"
            "<ppc_trechos>\nTrechos do PPC escolhidos por busca para esta pergunta (não é o PPC inteiro). "
            "Se faltar nos trechos e no currículo estruturado algo necessário para responder a pergunta por "
            f"completo, responda apenas {NEED_FULL_MARKER} e nada mais: o PPC inteiro será consultado.\n\n"
            f"{excerpt}\n</ppc_trechos>"
        )
        return Retrieved(pages, context)


_indexes: dict[str, PageIndex] = {}


def get_index(kb: KnowledgeBase) -> PageIndex:
    """Um índice por curso, montado na primeira pergunta sobre ele."""
    if kb.course.slug not in _indexes:
        _indexes[kb.course.slug] = PageIndex(kb)
    return _indexes[kb.course.slug]
