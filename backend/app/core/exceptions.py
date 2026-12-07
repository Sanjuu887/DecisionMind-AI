class DecisionMindError(RuntimeError):
    code = "application_error"
    status_code = 500

    def __init__(self, message: str = "An application error occurred") -> None:
        super().__init__(message)
        self.message = message


class MetaAgentPlanningUnavailableError(DecisionMindError):
    code = "meta_agent_unavailable"
    status_code = 503
