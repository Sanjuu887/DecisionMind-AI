import { apiDownload, apiRequest } from "./client";

export type DocumentCategory = "DOCUMENT" | "DATASET";
export type DocumentStatus =
  | "UPLOADED"
  | "VALIDATING"
  | "PROCESSING"
  | "READY"
  | "FAILED";

export interface KnowledgeDocument {
  id: string;
  original_filename: string;
  file_extension: string;
  mime_type: string;
  file_size_bytes: number;
  sha256: string;
  category: DocumentCategory;
  processing_status: DocumentStatus;
  processing_error: string | null;
  processing_metadata: Record<string, unknown>;
  vector_index_status: "NOT_CONFIGURED" | "PENDING" | "INDEXED" | "FAILED";
  processing_attempts: number;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
}

export interface KnowledgeDocumentList {
  items: KnowledgeDocument[];
}

export interface ProcessedDocumentChunk {
  index: number;
  text: string;
  source: Record<string, number | string>;
  start: number;
  end: number;
}

export interface DatasetColumnSummary {
  name: string;
  detected_type: "empty" | "integer" | "number" | "boolean" | "date" | "text" | "mixed";
  type_counts: Record<string, number>;
  non_empty_values: number;
  missing_values: number;
  missing_percentage: number;
  statistics: Record<string, number | string>;
}

export interface DatasetSheetSummary {
  name: string;
  row_count: number;
  column_count: number;
  columns: DatasetColumnSummary[];
}

export type DatasetMetadata =
  | {
      format: "csv";
      row_count: number;
      column_count: number;
      columns: DatasetColumnSummary[];
    }
  | {
      format: "xlsx";
      row_count: number;
      sheets: DatasetSheetSummary[];
    };

export type ProcessedDocument =
  | {
      kind: "document_chunks";
      chunks: ProcessedDocumentChunk[];
      metadata: Record<string, unknown>;
    }
  | {
      kind: "dataset_summary";
      chunks: [];
      metadata: DatasetMetadata;
    };

export const documentsApi = {
  list() {
    return apiRequest<KnowledgeDocumentList>("/knowledge-documents?page_size=100");
  },
  upload(file: File) {
    const body = new FormData();
    body.append("file", file);
    return apiRequest<KnowledgeDocument>("/knowledge-documents", {
      method: "POST",
      body,
    });
  },
  importUrl(url: string) {
    return apiRequest<KnowledgeDocument>("/knowledge-documents/from-url", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
  },
  processed(id: string) {
    return apiRequest<ProcessedDocument>(
      `/knowledge-documents/${encodeURIComponent(id)}/processed`,
    );
  },
  retry(id: string) {
    return apiRequest<KnowledgeDocument>(
      `/knowledge-documents/${encodeURIComponent(id)}/retry`,
      { method: "POST" },
    );
  },
  delete(id: string) {
    return apiRequest<void>(
      `/knowledge-documents/${encodeURIComponent(id)}`,
      { method: "DELETE" },
    );
  },
  download(id: string) {
    return apiDownload(
      `/knowledge-documents/${encodeURIComponent(id)}/download`,
    );
  },
  attachedToDecision(decisionId: string) {
    return apiRequest<KnowledgeDocumentList>(
      `/decisions/${encodeURIComponent(decisionId)}/documents`,
    );
  },
  attach(decisionId: string, documentId: string) {
    return apiRequest<KnowledgeDocument>(
      `/decisions/${encodeURIComponent(decisionId)}/documents`,
      {
        method: "POST",
        body: JSON.stringify({ document_id: documentId }),
      },
    );
  },
  detach(decisionId: string, documentId: string) {
    return apiRequest<void>(
      `/decisions/${encodeURIComponent(decisionId)}/documents/${encodeURIComponent(documentId)}`,
      { method: "DELETE" },
    );
  },
};
