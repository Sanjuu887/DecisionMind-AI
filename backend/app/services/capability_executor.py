from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID, NAMESPACE_URL, uuid5

from app.core.workflow_exceptions import (
    CapabilityContractError,
    CapabilityHandlerError,
    CapabilityNotConfiguredError,
    TransientCapabilityHandlerError,
)
from app.schemas.agents import (
    CapabilityDefinition,
    DataContract,
    ResolvedAgentConfiguration,
)
from app.services.capability_registry import CapabilityRegistry

logger = logging.getLogger("decisionmind.capability")


@dataclass(frozen=True)
class CapabilityExecutionContext:
    workflow_run_id: UUID
    workflow_task_id: UUID
    owner_id: UUID
    decision_id: UUID | None
    general_task_id: UUID | None
    agent_id: str
    capability_id: str
    attempt: int
    idempotency_key: UUID
    allowed_evidence_references: frozenset[str]


@dataclass(frozen=True)
class CapabilityHandlerResult:
    output: dict[str, object]
    evidence_references: tuple[str, ...] = ()


class CapabilityHandler(Protocol):
    def __call__(
        self,
        payload: dict[str, object],
        context: CapabilityExecutionContext,
    ) -> Awaitable[CapabilityHandlerResult]: ...


class CapabilityHandlerRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, CapabilityHandler] = {}

    def register(self, capability_id: str, handler: CapabilityHandler) -> None:
        if capability_id in self._handlers:
            raise ValueError("A handler for this capability is already registered")
        self._handlers[capability_id] = handler

    def get(self, capability_id: str) -> CapabilityHandler | None:
        return self._handlers.get(capability_id)


class CapabilityExecutor:
    def __init__(
        self,
        capability_registry: CapabilityRegistry,
        handler_registry: CapabilityHandlerRegistry,
    ) -> None:
        self._capability_registry = capability_registry
        self._handler_registry = handler_registry

    async def execute_agent(
        self,
        configuration: ResolvedAgentConfiguration,
        payload: dict[str, object],
        context: CapabilityExecutionContext,
        granted_permissions: frozenset[str],
        heartbeat: Callable[[], None] | None = None,
    ) -> CapabilityHandlerResult:
        specification = configuration.specification
        if not specification.required_capabilities:
            raise CapabilityNotConfiguredError(
                "This agent has no executable capabilities configured"
            )

        resolved_by_id = {
            capability.capability_id: capability
            for capability in configuration.resolved_capabilities
        }
        if set(resolved_by_id) != set(specification.required_capabilities):
            raise CapabilityContractError(
                "The stored capability configuration does not match the agent specification"
            )
        executable_capabilities: list[
            tuple[CapabilityDefinition, CapabilityHandler]
        ] = []
        for capability_id in specification.required_capabilities:
            capability = self._capability_registry.get(capability_id)
            capability_snapshot = resolved_by_id.get(capability_id)
            if capability_snapshot is None:
                raise CapabilityContractError(
                    "The stored capability configuration is incomplete"
                )
            if (
                capability.version != capability_snapshot.version
                or capability.input_schema != capability_snapshot.input_schema
                or capability.output_schema != capability_snapshot.output_schema
            ):
                raise CapabilityContractError(
                    "The capability contract changed after workflow creation"
                )
            if capability.availability_status != "available":
                raise CapabilityNotConfiguredError(
                    "The requested capability is no longer available"
                )
            handler = self._handler_registry.get(capability_id)
            if capability.execution_status != "implemented" or handler is None:
                raise CapabilityNotConfiguredError(
                    "The requested capability has no registered executable implementation"
                )
            required_permissions = set(capability.permission_requirements)
            requested_permissions = set(
                specification.permission_boundaries.allowed_permissions
            )
            if (
                required_permissions - requested_permissions
                or required_permissions - granted_permissions
            ):
                raise CapabilityContractError(
                    "The capability permission boundary is not authorized"
                )
            executable_capabilities.append((capability, handler))

        validate_contract(
            specification.input_contract,
            payload,
            specification.resource_constraints.max_input_tokens,
            "agent input",
        )
        combined_output: dict[str, object] = {}
        evidence_references: list[str] = []
        for capability, handler in executable_capabilities:
            capability_id = capability.capability_id
            validate_contract(
                capability.input_schema,
                payload,
                specification.resource_constraints.max_input_tokens,
                "capability input",
            )
            capability_context = CapabilityExecutionContext(
                workflow_run_id=context.workflow_run_id,
                workflow_task_id=context.workflow_task_id,
                owner_id=context.owner_id,
                decision_id=context.decision_id,
                general_task_id=context.general_task_id,
                agent_id=context.agent_id,
                capability_id=capability_id,
                attempt=context.attempt,
                idempotency_key=uuid5(
                    NAMESPACE_URL,
                    f"{context.workflow_run_id}:{context.workflow_task_id}:{capability_id}",
                ),
                allowed_evidence_references=context.allowed_evidence_references,
            )
            if heartbeat is not None:
                heartbeat()
            try:
                result = await asyncio.wait_for(
                    handler(payload, capability_context),
                    timeout=specification.resource_constraints.timeout_seconds,
                )
            except TimeoutError as exc:
                raise TransientCapabilityHandlerError(
                    "The capability execution timed out"
                ) from exc
            except TransientCapabilityHandlerError:
                raise
            except CapabilityHandlerError:
                raise
            except Exception as exc:
                logger.exception(
                    "Unhandled capability handler exception",
                    extra={"capability_id": capability_id},
                )
                raise CapabilityHandlerError(
                    "The capability handler failed"
                ) from exc

            if not isinstance(result, CapabilityHandlerResult):
                raise CapabilityContractError(
                    "The capability handler returned an invalid result"
                )
            validate_contract(
                capability.output_schema,
                result.output,
                specification.resource_constraints.max_output_tokens,
                "capability output",
            )
            unapproved_references = [
                reference
                for reference in result.evidence_references
                if reference not in context.allowed_evidence_references
                and not (
                    capability_id == "evidence_retrieval"
                    and _matches_retrieved_url_evidence(result.output, reference)
                )
            ]
            if unapproved_references:
                raise CapabilityContractError(
                    "The capability returned an unapproved evidence reference: "
                    + ", ".join(sorted(set(unapproved_references)))
                )
            overlapping_keys = combined_output.keys() & result.output.keys()
            if overlapping_keys:
                raise CapabilityContractError(
                    "Capability outputs contain duplicate field names"
                )
            combined_output.update(result.output)
            evidence_references.extend(result.evidence_references)

        validate_contract(
            specification.output_contract,
            combined_output,
            specification.resource_constraints.max_output_tokens,
            "agent output",
        )
        return CapabilityHandlerResult(
            output=combined_output,
            evidence_references=tuple(dict.fromkeys(evidence_references)),
        )


def _matches_retrieved_url_evidence(
    output: dict[str, object],
    reference: str,
) -> bool:
    if not reference.startswith("url:"):
        return False
    url = reference.removeprefix("url:")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    expected_port = 443 if parsed.scheme == "https" else 80
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port not in {None, expected_port}
    ):
        return False
    evidence_value = output.get("evidence")
    if not isinstance(evidence_value, str):
        return False
    try:
        evidence = json.loads(evidence_value)
    except json.JSONDecodeError:
        return False
    items = evidence.get("items") if isinstance(evidence, dict) else None
    return isinstance(items, list) and any(
        isinstance(item, dict)
        and item.get("reference") == reference
        and item.get("url") == url
        and isinstance(item.get("text"), str)
        and bool(item["text"].strip())
        for item in items
    )


def validate_contract(
    contract: DataContract,
    value: object,
    max_tokens: int,
    label: str,
) -> None:
    if not isinstance(value, dict):
        raise CapabilityContractError(f"The {label} must be a JSON object")
    field_map = {field.name: field for field in contract.fields}
    unknown_fields = set(value) - field_map.keys()
    if unknown_fields and not contract.additional_properties:
        raise CapabilityContractError(f"The {label} contains undeclared fields")
    for field in contract.fields:
        if field.name not in value:
            if field.required:
                raise CapabilityContractError(
                    f"The {label} is missing a required field"
                )
            continue
        if not _matches_type(value[field.name], field.type, field.item_type):
            raise CapabilityContractError(
                f"The {label} contains a field with an invalid type"
            )
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CapabilityContractError(
            f"The {label} is not valid JSON data"
        ) from exc
    if len(encoded) > max_tokens * 4:
        raise CapabilityContractError(f"The {label} exceeds its configured size limit")


def _matches_type(value: object, field_type: str, item_type: str | None) -> bool:
    if field_type == "string":
        return isinstance(value, str)
    if field_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and (not isinstance(value, float) or math.isfinite(value))
        )
    if field_type == "boolean":
        return isinstance(value, bool)
    if field_type == "array":
        return isinstance(value, list) and all(
            _matches_type(item, item_type or "", None) for item in value
        )
    return False
