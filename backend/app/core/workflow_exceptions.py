from app.core.exceptions import DecisionMindError


class WorkflowNotFoundError(DecisionMindError):
    code = "workflow_not_found"
    status_code = 404


class WorkflowEligibilityError(DecisionMindError):
    code = "workflow_not_eligible"
    status_code = 409


class WorkflowAlreadyRunningError(DecisionMindError):
    code = "workflow_already_running"
    status_code = 409


class WorkflowConflictError(DecisionMindError):
    code = "workflow_conflict"
    status_code = 409


class WorkflowConfigurationError(DecisionMindError):
    code = "workflow_configuration_error"
    status_code = 422


class CapabilityNotConfiguredError(RuntimeError):
    code = "not_configured"


class CapabilityContractError(RuntimeError):
    code = "invalid_capability_contract"


class CapabilityHandlerError(RuntimeError):
    code = "capability_execution_failed"


class TransientCapabilityHandlerError(CapabilityHandlerError):
    code = "transient_capability_failure"
