from operator import add
from typing import Annotated

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict


class ReducerState(TypedDict):
    items: Annotated[list[int], add]


def add_one(_: ReducerState) -> ReducerState:
    return {"items": [1]}


def add_two(_: ReducerState) -> ReducerState:
    return {"items": [2]}


def test_state_reducer_merges_parallel_outputs() -> None:
    graph = StateGraph(ReducerState)
    graph.add_node("add_one", add_one)
    graph.add_node("add_two", add_two)
    graph.add_edge(START, "add_one")
    graph.add_edge(START, "add_two")
    graph.add_edge(["add_one", "add_two"], END)
    compiled = graph.compile()

    result = compiled.invoke({"items": []})

    assert sorted(result["items"]) == [1, 2]
