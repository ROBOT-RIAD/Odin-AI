from collections.abc import Collection, Mapping, Sequence
from typing import Literal, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from odin.config import settings
from odin.guardrails import check_evidence, check_input, check_output
from odin.observability import initialize, trace

initialize()

from odin.llm_model import answer, embed
from odin.vector import search


class Principal(Protocol):
    tenant: str
    groups: Collection[str]
    subject: str


class SearchHit(TypedDict):
    id: str
    score: float
    metadata: Mapping[str, object]


class Source(TypedDict):
    index: int
    document_id: str
    title: str
    page: int
    excerpt: str


class State(TypedDict, total=False):
    question: str
    principal: Principal
    passages: list[SearchHit]
    answer: str
    sources: list[Source]
    status: Literal["answered", "no_evidence"]
    history: Sequence[Mapping[str, str]]



@trace("odin.graph.guard")
def guard(state: State) -> dict[str, str]:
    return {"question": check_input(state.get("question"))}


@trace("odin.graph.retrieve")
def retrieve(state: State) -> dict[str, list[SearchHit] | list[Source]]:
    principal = state["principal"]
    history = state.get("history", ())
    recent_user_questions = []
    for message in history:
        content = message.get("content")
        if (
            message.get("role") == "user"
            and isinstance(content, str)
            and content.strip()
        ):
            recent_user_questions.append(content)
    memory_turns = max(settings().MEMORY_TURNS, 0)
    recent_user_questions = (
        recent_user_questions[-memory_turns:] if memory_turns else []
    )
    question = state["question"]
    query = (
        f"{recent_user_questions[-1]}\nFollow-up: {question}"
        if recent_user_questions
        else question
    )

    candidates = search(
        principal.tenant,
        embed(query),
        principal.groups,
        principal.subject,
    )
    min_relevance = settings().MIN_RELEVANCE
    passages: list[SearchHit] = []
    for candidate in candidates:
        score = candidate.get("score")
        metadata = candidate.get("metadata")
        if (
            isinstance(score, (int, float))
            and score >= min_relevance
            and isinstance(metadata, Mapping)
        ):
            passages.append(
                {
                    "id": str(candidate.get("id", "")),
                    "score": float(score),
                    "metadata": metadata,
                }
            )

    sources: list[Source] = []
    for source_index, passage in enumerate(passages, start=1):
        metadata = passage["metadata"]
        document_id = metadata.get("document_id", "")
        title = metadata.get("title", "Document")
        page = metadata.get("page", 1)
        excerpt = metadata.get("text", "")
        sources.append(
            {
                "index": source_index,
                "document_id": document_id if isinstance(document_id, str) else "",
                "title": title if isinstance(title, str) else "Document",
                "page": page if isinstance(page, int) else 1,
                "excerpt": excerpt[:320] if isinstance(excerpt, str) else "",
            }
        )
    return {"passages": passages, "sources": sources}


def route(state: State) -> Literal["generate", "no_evidence"]:
    return "generate" if state.get("passages") else "no_evidence"


@trace("odin.graph.no_evidence")
def no_evidence(state: State) -> dict[str, object]:
    return {
        "answer": (
            "I could not find supporting evidence in documents you are "
            "authorized to access."
        ),
        "status": "no_evidence",
        "sources": state.get("sources", []),
    }


@trace("odin.graph.generate")
def generate(state: State) -> dict[str, str]:
    passages = state["passages"]
    evidence = check_evidence(
        "\n\n".join(
            f'[{index}] {passage["metadata"].get("title", "Document")}, '
            f'page {passage["metadata"].get("page", 1)}: '
            f'{passage["metadata"].get("text", "")}'
            for index, passage in enumerate(passages, start=1)
        )
    )
    return {
        "answer": answer(
            state["question"],
            evidence,
            state.get("history", ()),
        ),
        "status": "answered",
    }


@trace("odin.graph.validate")
def validate(state: State) -> dict[str, str]:
    return {"answer": check_output(state["answer"])}


def make_graph():
    workflow = StateGraph(State)
    workflow.add_node("guard", guard)
    workflow.add_node("retrieve", retrieve)
    workflow.add_node("no_evidence", no_evidence)
    workflow.add_node("generate", generate)
    workflow.add_node("validate", validate)

    workflow.add_edge(START, "guard")
    workflow.add_edge("guard", "retrieve")
    workflow.add_conditional_edges(
        "retrieve",
        route,
        {"generate": "generate", "no_evidence": "no_evidence"},
    )
    workflow.add_edge("generate", "validate")
    workflow.add_edge("validate", END)
    workflow.add_edge("no_evidence", END)
    return workflow.compile()


graph = make_graph()


@trace("odin.graph.chat")
def chat(
    principal: Principal,
    question: str,
    history: Sequence[Mapping[str, str]] | None = None,
) -> dict[str, object]:
    result = graph.invoke(
        {
            "principal": principal,
            "question": question,
            "history": history or (),
        }
    )
    return {
        "answer": result["answer"],
        "sources": result.get("sources", []),
        "status": result.get("status", "answered"),
    }