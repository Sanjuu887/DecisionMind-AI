from app.core.exceptions import DecisionMindError


class DecisionNotFoundError(DecisionMindError):
    code = "decision_not_found"
    status_code = 404


class DecisionStateError(DecisionMindError):
    code = "invalid_decision_state"
    status_code = 409


class UnderstandingNotFoundError(DecisionMindError):
    code = "understanding_not_found"
    status_code = 404


class UnderstandingStateError(DecisionMindError):
    code = "invalid_understanding_state"
    status_code = 409


class KnowledgeDocumentNotFoundError(DecisionMindError):
    code = "knowledge_document_not_found"
    status_code = 404


class KnowledgeDocumentConflictError(DecisionMindError):
    code = "knowledge_document_conflict"
    status_code = 409


class KnowledgeDocumentProcessingError(DecisionMindError):
    code = "knowledge_document_processing_error"
    status_code = 422


class KnowledgeDocumentStorageError(DecisionMindError):
    code = "knowledge_document_storage_error"
    status_code = 500


class UploadTooLargeError(DecisionMindError):
    code = "upload_too_large"
    status_code = 413
