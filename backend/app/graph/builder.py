from __future__ import annotations

from dataclasses import dataclass

from langgraph.graph import END, StateGraph

from app.core.exceptions import ValidationFailedError
from app.core.llm import LLMClientFactory
from app.core.observability import ObservabilityService
from app.graph.nodes.composer import ComposerNode
from app.graph.nodes.hotel_executor import HotelExecutorNode
from app.graph.nodes.memory_loader import MemoryLoaderNode
from app.graph.nodes.memory_writer import MemoryWriterNode
from app.graph.nodes.planner import PlannerNode
from app.graph.nodes.poi_executor import POIExecutorNode
from app.graph.nodes.repair import RepairNode
from app.graph.nodes.request_normalizer import RequestNormalizerNode
from app.graph.nodes.response_mapper import ResponseMapperNode
from app.graph.nodes.validator import ValidatorNode
from app.graph.nodes.weather_executor import WeatherExecutorNode
from app.graph.state import TripPlanningState
from app.memory.profile_memory import ProfileMemoryService
from app.models.requests import TripRequest
from app.models.responses import TripPlanResponse
from app.tools.amap_adapter import AmapToolAdapter


@dataclass(frozen=True)
class WorkflowDependencies:
    llm_factory: LLMClientFactory
    amap_adapter: AmapToolAdapter
    memory_service: ProfileMemoryService
    observability: ObservabilityService


class ValidationFailureNode:
    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        report = state["validation_report"]
        raise ValidationFailedError(
            "Trip plan validation failed after repair.",
            details=report.model_dump(mode="json"),
        )


class TripPlanningWorkflow:
    def __init__(self, dependencies: WorkflowDependencies) -> None:
        self._dependencies = dependencies
        self._graph = self._build_graph()

    async def run(self, *, request: TripRequest, user_id: str, trace_id: str) -> TripPlanResponse:
        # 每次请求都构造独立 state，避免多请求之间串数据。
        result = await self._graph.ainvoke(
            {
                "request": request,
                "user_id": user_id,
                "trace_id": trace_id,
                "memory_summary": {},
                "poi_candidates": [],
                "hotel_candidates": [],
                "weather_data": [],
                "trip_plan": None,
                "validation_report": None,
                "retry_count": 0,
                "errors": [],
                "response": None,
            },
            config={
                "callbacks": self._dependencies.observability.get_callbacks(),
                "metadata": {"trace_id": trace_id},
            },
        )
        return result["response"]

    def _build_graph(self):
        graph = StateGraph(TripPlanningState)
        graph.add_node("request_normalizer", RequestNormalizerNode())
        graph.add_node(
            "memory_loader",
            MemoryLoaderNode(self._dependencies.memory_service, self._dependencies.observability),
        )
        graph.add_node(
            "planner",
            PlannerNode(self._dependencies.llm_factory.create("planner"), self._dependencies.observability),
        )
        graph.add_node(
            "poi_executor",
            POIExecutorNode(
                self._dependencies.llm_factory.create("executor"),
                self._dependencies.amap_adapter,
                self._dependencies.observability,
            ),
        )
        graph.add_node(
            "weather_executor",
            WeatherExecutorNode(self._dependencies.amap_adapter, self._dependencies.observability),
        )
        graph.add_node(
            "hotel_executor",
            HotelExecutorNode(
                self._dependencies.llm_factory.create("executor"),
                self._dependencies.amap_adapter,
                self._dependencies.observability,
            ),
        )
        graph.add_node(
            "composer",
            ComposerNode(self._dependencies.llm_factory.create("composer"), self._dependencies.observability),
        )
        graph.add_node("validator", ValidatorNode(self._dependencies.observability))
        graph.add_node(
            "repair",
            RepairNode(self._dependencies.llm_factory.create("repair"), self._dependencies.observability),
        )
        graph.add_node(
            "memory_writer",
            MemoryWriterNode(self._dependencies.memory_service, self._dependencies.observability),
        )
        graph.add_node("response_mapper", ResponseMapperNode())
        graph.add_node("validation_failure", ValidationFailureNode())

        # Phase 1 主链路：标准化 -> 记忆 -> planner -> 三路并发 executor -> composer -> validator/repair。
        graph.set_entry_point("request_normalizer")
        graph.add_edge("request_normalizer", "memory_loader")
        graph.add_edge("memory_loader", "planner")
        graph.add_edge("planner", "poi_executor")
        graph.add_edge("planner", "weather_executor")
        graph.add_edge("planner", "hotel_executor")
        graph.add_edge(["poi_executor", "weather_executor", "hotel_executor"], "composer")
        graph.add_edge("composer", "validator")
        graph.add_conditional_edges(
            "validator",
            self._route_after_validation,
            {
                "memory_writer": "memory_writer",
                "repair": "repair",
                "validation_failure": "validation_failure",
            },
        )
        graph.add_edge("repair", "validator")
        graph.add_edge("memory_writer", "response_mapper")
        graph.add_edge("response_mapper", END)
        graph.add_edge("validation_failure", END)
        return graph.compile()

    @staticmethod
    def _route_after_validation(state: TripPlanningState) -> str:
        report = state["validation_report"]
        if report and report.success:
            return "memory_writer"
        # repair 最多只允许执行一次，失败后直接返回错误而不是伪造成功。
        if state.get("retry_count", 0) >= 1:
            return "validation_failure"
        return "repair"
