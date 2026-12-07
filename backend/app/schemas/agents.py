import math
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AGENT_ID_PATTERN = r"^[a-z][a-z0-9_-]{1,63}$"
PERMISSION_ID_PATTERN = r"^[a-z][a-z0-9_.-]{1,63}$"
FIELD_NAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,63}$"
METADATA_KEY_PATTERN = r"^[a-z][a-z0-9_.-]{0,63}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ContractField(StrictModel):
    name: str = Field(min_length=1, max_length=64, pattern=FIELD_NAME_PATTERN)
    type: Literal["string", "integer", "number", "boolean", "array"]
    description: str = Field(min_length=1, max_length=300)
    required: bool = True
    item_type: Literal["string", "integer", "number", "boolean"] | None = None

    @field_validator("name", "description")
    @classmethod
    def trim_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Contract field text must not be blank")
        return cleaned

    @model_validator(mode="after")
    def validate_array_item_type(self) -> "ContractField":
        if self.type == "array" and self.item_type is None:
            raise ValueError("Array contract fields require an item_type")
        if self.type != "array" and self.item_type is not None:
            raise ValueError("Only array contract fields may define an item_type")
        return self


class DataContract(StrictModel):
    fields: list[ContractField] = Field(min_length=1, max_length=64)
    additional_properties: Literal[False] = False

    @field_validator("fields")
    @classmethod
    def require_unique_field_names(
        cls, fields: list[ContractField]
    ) -> list[ContractField]:
        names = [field.name for field in fields]
        if len(names) != len(set(names)):
            raise ValueError("Contract field names must be unique")
        return fields


class PermissionBoundaries(StrictModel):
    allowed_permissions: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("allowed_permissions")
    @classmethod
    def validate_permission_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Permission boundaries must be unique")
        if any(not re.fullmatch(PERMISSION_ID_PATTERN, value) for value in values):
            raise ValueError("Permission identifiers must use the supported format")
        return values


class ResourceConstraints(StrictModel):
    max_input_tokens: int = Field(default=8192, ge=1, le=128_000)
    max_output_tokens: int = Field(default=2048, ge=1, le=32_000)
    timeout_seconds: int = Field(default=120, ge=1, le=900)


class AgentSpecification(StrictModel):
    agent_id: str = Field(min_length=2, max_length=64, pattern=AGENT_ID_PATTERN)
    display_name: str = Field(min_length=2, max_length=120)
    professional_role: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=1, max_length=2000)
    responsibility: str = Field(min_length=1, max_length=2000)
    objective: str = Field(min_length=1, max_length=2000)
    task_scope: list[str] = Field(min_length=1, max_length=16)
    required_capabilities: list[str] = Field(default_factory=list, max_length=20)
    input_contract: DataContract
    output_contract: DataContract
    dependencies: list[str] = Field(default_factory=list, max_length=50)
    execution_priority: int = Field(default=50, ge=1, le=100)
    resource_constraints: ResourceConstraints = Field(
        default_factory=ResourceConstraints
    )
    permission_boundaries: PermissionBoundaries = Field(
        default_factory=PermissionBoundaries
    )
    configuration_metadata: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict,
        max_length=32,
    )

    @field_validator(
        "display_name",
        "professional_role",
        "description",
        "responsibility",
        "objective",
    )
    @classmethod
    def trim_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Agent descriptions and names must not be blank")
        return cleaned

    @field_validator("task_scope")
    @classmethod
    def validate_task_scope(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 500 for value in cleaned):
            raise ValueError("Task scope entries must contain 1 to 500 characters")
        return cleaned

    @field_validator("required_capabilities", "dependencies")
    @classmethod
    def require_unique_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Identifiers must be unique")
        if any(not re.fullmatch(AGENT_ID_PATTERN, value) for value in values):
            raise ValueError("Identifiers must use the supported format")
        return values

    @field_validator("configuration_metadata")
    @classmethod
    def validate_metadata(
        cls, values: dict[str, str | int | float | bool | None]
    ) -> dict[str, str | int | float | bool | None]:
        for key, value in values.items():
            if not re.fullmatch(METADATA_KEY_PATTERN, key):
                raise ValueError("Configuration metadata keys use an unsupported format")
            if isinstance(value, str) and len(value) > 500:
                raise ValueError("Configuration metadata string values are too long")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Configuration metadata numbers must be finite")
        return values


class AgentTeamSpecification(StrictModel):
    team_name: str | None = Field(default=None, min_length=2, max_length=120)
    agents: list[AgentSpecification] = Field(min_length=1, max_length=50)

    @field_validator("team_name")
    @classmethod
    def trim_team_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Team name must not be blank")
        return cleaned


class CapabilityDefinition(StrictModel):
    capability_id: str = Field(min_length=2, max_length=64, pattern=AGENT_ID_PATTERN)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=1, max_length=1000)
    category: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_-]*$",
    )
    input_schema: DataContract
    output_schema: DataContract
    permission_requirements: list[str] = Field(default_factory=list, max_length=8)
    execution_restrictions: list[str] = Field(min_length=1, max_length=16)
    availability_status: Literal["available", "disabled"]
    execution_status: Literal[
        "implemented", "configuration_only", "not_implemented"
    ]
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")

    @field_validator("name", "description")
    @classmethod
    def trim_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Capability names and descriptions must not be blank")
        return cleaned

    @field_validator("permission_requirements")
    @classmethod
    def validate_permission_requirements(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Capability permission requirements must be unique")
        if any(not re.fullmatch(PERMISSION_ID_PATTERN, value) for value in values):
            raise ValueError("Permission identifiers must use the supported format")
        return values

    @field_validator("execution_restrictions")
    @classmethod
    def validate_execution_restrictions(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 300 for value in cleaned):
            raise ValueError("Execution restrictions must contain 1 to 300 characters")
        return cleaned

    @model_validator(mode="after")
    def validate_availability(self) -> "CapabilityDefinition":
        if (
            self.availability_status == "available"
            and self.execution_status == "not_implemented"
        ):
            raise ValueError(
                "Unimplemented capabilities cannot be marked available"
            )
        return self


class ResolvedAgentConfiguration(StrictModel):
    specification: AgentSpecification
    resolved_capabilities: list[CapabilityDefinition]


class ValidatedAgentTeam(StrictModel):
    team_name: str | None
    agents: list[ResolvedAgentConfiguration]
    execution_order: list[str]
    execution_status: Literal["configuration_only"] = "configuration_only"


class AgentTeamConfiguration(ValidatedAgentTeam):
    configuration_id: UUID
