from app.core.exceptions import DecisionMindError


class AgentSpecificationRejectedError(DecisionMindError):
    code = "invalid_agent_specification"
    status_code = 422


class UnknownCapabilityRequestError(DecisionMindError):
    code = "unknown_capability"
    status_code = 422


class CapabilityUnavailableError(DecisionMindError):
    code = "capability_unavailable"
    status_code = 422


class CapabilityNotFoundError(DecisionMindError):
    code = "capability_not_found"
    status_code = 404


class AgentPermissionDeniedError(DecisionMindError):
    code = "agent_permission_denied"
    status_code = 403
