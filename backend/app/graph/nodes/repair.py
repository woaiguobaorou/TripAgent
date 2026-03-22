from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from app.core.llm import StructuredLLMClient
from app.core.observability import ObservabilityService
from app.graph.state import TripPlanningState
from app.models.internal import POICandidate, TripPlanPatch, TripPlanPatchOperation, ValidationIssue
from app.models.responses import TripPlan


PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "repair" / "system.md"


class RepairNode:
    def __init__(self, llm: StructuredLLMClient, observability: ObservabilityService) -> None:
        self._llm = llm
        self._observability = observability
        self._system_prompt = PROMPT_PATH.read_text(encoding="utf-8").strip()

    async def __call__(self, state: TripPlanningState) -> TripPlanningState:
        # repair 只在 validator 失败后触发，并且最多只允许一次。
        deterministic_patch = build_deterministic_patch(
            trip_plan=state["trip_plan"],
            request=state["request"],
            validation_issues=state["validation_report"].issues,
            poi_candidates=state.get("poi_candidates", []),
        )
        unresolved_issues = filter_unresolved_issues(
            validation_issues=state["validation_report"].issues,
            deterministic_patch=deterministic_patch,
        )
        llm_patch = TripPlanPatch()
        async with self._observability.node_span(
            trace_id=state["trace_id"],
            node_name="repair",
            payload={
                "issue_count": len(state["validation_report"].issues),
                "deterministic_issue_count": len(deterministic_patch.operations),
                "llm_issue_count": len(unresolved_issues),
            },
        ):
            if unresolved_issues:
                llm_patch = await self._llm.ainvoke_structured(
                    system_prompt=self._system_prompt,
                    user_payload=build_repair_payload(
                        state=state,
                        validation_issues=unresolved_issues,
                    ),
                    output_model=TripPlanPatch,
                    callbacks=self._observability.get_callbacks(),
                    metadata={"trace_id": state["trace_id"], "node_name": "repair"},
                )
        repaired_plan = apply_trip_plan_patch(
            trip_plan=state["trip_plan"],
            patch=merge_patches(deterministic_patch, llm_patch),
        )
        self._observability.log_node_output(
            trace_id=state["trace_id"],
            node_name="repair",
            output={
                "day_count": len(repaired_plan.days),
                "deterministic_patch_count": len(deterministic_patch.operations),
                "llm_patch_count": len(llm_patch.operations),
            },
        )
        return {"trip_plan": repaired_plan, "retry_count": state.get("retry_count", 0) + 1}


def build_repair_payload(
    *,
    state: TripPlanningState,
    validation_issues: list[ValidationIssue],
) -> dict[str, Any]:
    trip_plan = state["trip_plan"]
    request = state["request"]
    issue_paths = [issue.path for issue in validation_issues]
    affected_day_indexes = sorted(collect_affected_day_indexes(issue_paths))
    serialized_trip_plan = trip_plan.model_dump(mode="json")
    relevant_poi_candidates = select_relevant_poi_candidates_for_repair(
        trip_plan=trip_plan,
        poi_candidates=state.get("poi_candidates", []),
        issue_paths=issue_paths,
    )
    return {
        "request": {
            "city": request.city,
            "start_date": request.start_date,
            "end_date": request.end_date,
            "travel_days": request.travel_days,
            "transportation": request.transportation,
            "accommodation": request.accommodation,
            "preferences": request.preferences,
        },
        "validation_issues": [
            {
                "path": issue.path,
                "message": issue.message,
                "current_value": get_value_by_path(serialized_trip_plan, issue.path),
                "parent_context": get_parent_context(serialized_trip_plan, issue.path),
            }
            for issue in validation_issues
        ],
        "trip_plan_context": {
            "city": trip_plan.city,
            "start_date": trip_plan.start_date,
            "end_date": trip_plan.end_date,
            "overall_suggestions": trip_plan.overall_suggestions,
            "budget": trip_plan.budget.model_dump(mode="json") if trip_plan.budget else None,
            "days": [
                trip_plan.days[index].model_dump(mode="json")
                for index in affected_day_indexes
                if 0 <= index < len(trip_plan.days)
            ],
        },
        "poi_candidates": [
            {
                "name": candidate.name,
                "address": candidate.address,
                "location": candidate.location.model_dump(mode="json"),
                "description": candidate.description,
                "category": candidate.category,
                "rating": candidate.rating,
                "ticket_price": candidate.ticket_price,
            }
            for candidate in relevant_poi_candidates
        ],
    }


def build_deterministic_patch(
    *,
    trip_plan: TripPlan,
    request,
    validation_issues: list[ValidationIssue],
    poi_candidates: list[POICandidate],
) -> TripPlanPatch:
    operations: list[TripPlanPatchOperation] = []
    serialized_trip_plan = trip_plan.model_dump(mode="json")
    for issue in validation_issues:
        if issue.path == "city":
            operations.append(TripPlanPatchOperation(path="city", value=request.city))
            continue
        if issue.path == "start_date":
            operations.append(TripPlanPatchOperation(path="start_date", value=request.start_date))
            continue
        if issue.path == "end_date":
            operations.append(TripPlanPatchOperation(path="end_date", value=request.end_date))
            continue
        if issue.path == "budget.total" and trip_plan.budget is not None:
            operations.append(
                TripPlanPatchOperation(
                    path="budget.total",
                    value=(
                        trip_plan.budget.total_attractions
                        + trip_plan.budget.total_hotels
                        + trip_plan.budget.total_meals
                        + trip_plan.budget.total_transportation
                    ),
                )
            )
            continue
        if issue.path.endswith(".day_index"):
            day_index = extract_first_index(issue.path, "days")
            if day_index is not None:
                operations.append(TripPlanPatchOperation(path=issue.path, value=day_index))
            continue
        if ".attractions[" in issue.path:
            attraction_path = issue.path.split(".location")[0].split(".address")[0].split(".description")[0]
            attraction = get_value_by_path(serialized_trip_plan, attraction_path)
            if not isinstance(attraction, dict):
                continue
            candidate = match_candidate_for_repair(attraction=attraction, poi_candidates=poi_candidates)
            if candidate is None:
                continue
            operations.append(
                TripPlanPatchOperation(path=f"{attraction_path}.name", value=candidate.name)
            )
            operations.append(
                TripPlanPatchOperation(path=f"{attraction_path}.address", value=candidate.address)
            )
            operations.append(
                TripPlanPatchOperation(
                    path=f"{attraction_path}.location",
                    value=candidate.location.model_dump(mode="json"),
                )
            )
            operations.append(
                TripPlanPatchOperation(path=f"{attraction_path}.description", value=candidate.description)
            )
    return TripPlanPatch(operations=deduplicate_patch_operations(operations))


def filter_unresolved_issues(
    *,
    validation_issues: list[ValidationIssue],
    deterministic_patch: TripPlanPatch,
) -> list[ValidationIssue]:
    patched_paths = {operation.path for operation in deterministic_patch.operations}
    return [issue for issue in validation_issues if issue.path not in patched_paths]


def merge_patches(*patches: TripPlanPatch) -> TripPlanPatch:
    operations: list[TripPlanPatchOperation] = []
    for patch in patches:
        operations.extend(patch.operations)
    return TripPlanPatch(operations=deduplicate_patch_operations(operations))


def deduplicate_patch_operations(
    operations: list[TripPlanPatchOperation],
) -> list[TripPlanPatchOperation]:
    deduplicated: dict[str, TripPlanPatchOperation] = {}
    for operation in operations:
        deduplicated[operation.path] = operation
    return list(deduplicated.values())


def apply_trip_plan_patch(*, trip_plan: TripPlan, patch: TripPlanPatch) -> TripPlan:
    serialized_trip_plan = trip_plan.model_dump(mode="json")
    for operation in patch.operations:
        set_value_by_path(serialized_trip_plan, operation.path, operation.value)
    return TripPlan.model_validate(serialized_trip_plan)


def collect_affected_day_indexes(paths: list[str]) -> set[int]:
    indexes: set[int] = set()
    for path in paths:
        day_index = extract_first_index(path, "days")
        if day_index is not None:
            indexes.add(day_index)
    return indexes


def select_relevant_poi_candidates_for_repair(
    *,
    trip_plan: TripPlan,
    poi_candidates: list[POICandidate],
    issue_paths: list[str],
) -> list[POICandidate]:
    affected_names: set[str] = set()
    serialized_trip_plan = trip_plan.model_dump(mode="json")
    for path in issue_paths:
        if ".attractions[" not in path:
            continue
        attraction_path = path.split(".location")[0].split(".address")[0].split(".description")[0]
        attraction = get_value_by_path(serialized_trip_plan, attraction_path)
        if isinstance(attraction, dict) and attraction.get("name"):
            affected_names.add(str(attraction["name"]))
    if not affected_names:
        return poi_candidates[:8]
    matched_candidates = [
        candidate
        for candidate in poi_candidates
        if any(
            candidate.name == name
            or candidate.name in name
            or name in candidate.name
            for name in affected_names
        )
    ]
    return matched_candidates[:8] or poi_candidates[:8]


def match_candidate_for_repair(*, attraction: dict[str, Any], poi_candidates: list[POICandidate]) -> POICandidate | None:
    attraction_name = str(attraction.get("name") or "").strip()
    if not attraction_name:
        return None
    for candidate in poi_candidates:
        if candidate.name == attraction_name:
            return candidate
    for candidate in poi_candidates:
        if candidate.name in attraction_name or attraction_name in candidate.name:
            return candidate
    return None


def get_parent_context(data: dict[str, Any], path: str) -> Any:
    tokens = parse_path_tokens(path)
    if len(tokens) <= 1:
        return data
    return get_value_from_tokens(data, tokens[:-1])


def get_value_by_path(data: dict[str, Any], path: str) -> Any:
    return get_value_from_tokens(data, parse_path_tokens(path))


def get_value_from_tokens(data: Any, tokens: list[Any]) -> Any:
    current = data
    for token in tokens:
        if isinstance(token, int):
            if not isinstance(current, list) or token >= len(current):
                return None
            current = current[token]
        else:
            if not isinstance(current, dict):
                return None
            current = current.get(token)
            if current is None:
                return None
    return current


def set_value_by_path(data: dict[str, Any], path: str, value: Any) -> None:
    tokens = parse_path_tokens(path)
    current: Any = data
    for index, token in enumerate(tokens[:-1]):
        next_token = tokens[index + 1]
        if isinstance(token, int):
            while len(current) <= token:
                current.append([] if isinstance(next_token, int) else {})
            if current[token] is None:
                current[token] = [] if isinstance(next_token, int) else {}
            current = current[token]
            continue
        if token not in current or current[token] is None:
            current[token] = [] if isinstance(next_token, int) else {}
        current = current[token]
    last_token = tokens[-1]
    if isinstance(last_token, int):
        while len(current) <= last_token:
            current.append(None)
        current[last_token] = value
    else:
        current[last_token] = value


def parse_path_tokens(path: str) -> list[Any]:
    tokens: list[Any] = []
    for match in re.finditer(r"([^\.\[\]]+)|\[(\d+)\]", path):
        key, index = match.groups()
        if key is not None:
            tokens.append(key)
        elif index is not None:
            tokens.append(int(index))
    return tokens


def extract_first_index(path: str, field_name: str) -> int | None:
    match = re.search(rf"{re.escape(field_name)}\[(\d+)\]", path)
    if not match:
        return None
    return int(match.group(1))
