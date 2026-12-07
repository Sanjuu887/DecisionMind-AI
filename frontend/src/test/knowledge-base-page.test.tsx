import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  documentsApi,
  type DatasetMetadata,
  type KnowledgeDocument,
} from "../api/documents";
import { intelligenceApi } from "../api/intelligence";
import { KnowledgeBasePage } from "../pages/knowledge-base-page";

vi.mock("../api/documents", () => ({
  documentsApi: {
    list: vi.fn(),
    upload: vi.fn(),
    processed: vi.fn(),
    retry: vi.fn(),
    delete: vi.fn(),
    download: vi.fn(),
    attachedToDecision: vi.fn(),
    attach: vi.fn(),
    detach: vi.fn(),
  },
}));

vi.mock("../api/intelligence", () => ({
  intelligenceApi: {
    indexDocument: vi.fn(),
  },
}));

const readyDocument: KnowledgeDocument = {
  id: "document-1",
  original_filename: "market-notes.txt",
  file_extension: ".txt",
  mime_type: "text/plain",
  file_size_bytes: 32,
  sha256: "a".repeat(64),
  category: "DOCUMENT",
  processing_status: "READY",
  processing_error: null,
  processing_metadata: { chunk_count: 1 },
  vector_index_status: "NOT_CONFIGURED",
  processing_attempts: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  processed_at: "2026-01-01T00:00:00Z",
};

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <KnowledgeBasePage />
    </QueryClientProvider>,
  );
}

describe("knowledge base page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(documentsApi.list).mockResolvedValue({ items: [readyDocument] });
  });

  it("uploads a selected file and refreshes the saved list", async () => {
    vi.mocked(documentsApi.upload).mockResolvedValue(readyDocument);
    renderPage();

    expect(await screen.findByText("market-notes.txt")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Choose a document or dataset"), {
      target: {
        files: [new File(["evidence"], "evidence.txt", { type: "text/plain" })],
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Upload file" }));

    await waitFor(() => {
      expect(documentsApi.upload).toHaveBeenCalledWith(
        expect.objectContaining({ name: "evidence.txt" }),
        expect.anything(),
      );
    });
    expect(await screen.findByText("market-notes.txt")).toBeInTheDocument();
  });

  it("shows extracted provenance-aware chunks", async () => {
    vi.mocked(documentsApi.processed).mockResolvedValue({
      kind: "document_chunks",
      metadata: {},
      chunks: [
        {
          index: 0,
          text: "Evidence with page provenance",
          source: { source: "pdf_page", page: 1 },
          start: 0,
          end: 29,
        },
      ],
    });

    renderPage();
    fireEvent.click(
      await screen.findByRole("button", { name: "View processed details" }),
    );

    expect(await screen.findByText("Evidence with page provenance")).toBeInTheDocument();
    expect(screen.getByText(/pdf_page/)).toBeInTheDocument();
  });

  it("indexes a processed document for evidence retrieval", async () => {
    vi.mocked(intelligenceApi.indexDocument).mockResolvedValue({
      status: "INDEXED",
      indexed_chunks: 2,
    });
    renderPage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Index for evidence" }),
    );

    await waitFor(() => {
      expect(intelligenceApi.indexDocument).toHaveBeenCalledWith(
        "document-1",
        expect.anything(),
      );
    });
  });

  it("shows CSV column types, missing values, and statistics", async () => {
    const dataset: KnowledgeDocument = {
      ...readyDocument,
      original_filename: "metrics.csv",
      file_extension: ".csv",
      category: "DATASET",
    };
    const metadata: DatasetMetadata = {
      format: "csv",
      row_count: 3,
      column_count: 2,
      columns: [
        {
          name: "quantity",
          detected_type: "integer",
          type_counts: { integer: 3 },
          non_empty_values: 3,
          missing_values: 0,
          missing_percentage: 0,
          statistics: { mean: 20 },
        },
        {
          name: "rate",
          detected_type: "number",
          type_counts: { number: 2 },
          non_empty_values: 2,
          missing_values: 1,
          missing_percentage: 33.33,
          statistics: { mean: 1 },
        },
      ],
    };
    vi.mocked(documentsApi.list).mockResolvedValue({ items: [dataset] });
    vi.mocked(documentsApi.processed).mockResolvedValue({
      kind: "dataset_summary",
      chunks: [],
      metadata,
    });
    renderPage();
    fireEvent.click(
      await screen.findByRole("button", { name: "View processed details" }),
    );

    expect(await screen.findByText("CSV summary · 3 rows · 2 columns")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /quantity integer 3 0 0%/ })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /rate number 2 1 33.33%/ })).toBeInTheDocument();
    expect(screen.getByText('{"mean":1}')).toBeInTheDocument();
  });

  it("shows each XLSX sheet separately", async () => {
    const dataset: KnowledgeDocument = {
      ...readyDocument,
      original_filename: "planning.xlsx",
      file_extension: ".xlsx",
      category: "DATASET",
    };
    const metadata: DatasetMetadata = {
      format: "xlsx",
      row_count: 4,
      sheets: [
        {
          name: "Financials",
          row_count: 2,
          column_count: 1,
          columns: [
            {
              name: "budget",
              detected_type: "integer",
              type_counts: { integer: 2 },
              non_empty_values: 2,
              missing_values: 0,
              missing_percentage: 0,
              statistics: { mean: 1075 },
            },
          ],
        },
        {
          name: "Schedule",
          row_count: 2,
          column_count: 1,
          columns: [
            {
              name: "due_date",
              detected_type: "date",
              type_counts: { date: 2 },
              non_empty_values: 2,
              missing_values: 0,
              missing_percentage: 0,
              statistics: { min: "2026-02-01T00:00:00" },
            },
          ],
        },
      ],
    };
    vi.mocked(documentsApi.list).mockResolvedValue({ items: [dataset] });
    vi.mocked(documentsApi.processed).mockResolvedValue({
      kind: "dataset_summary",
      chunks: [],
      metadata,
    });
    renderPage();
    fireEvent.click(
      await screen.findByRole("button", { name: "View processed details" }),
    );

    expect(await screen.findByText("XLSX summary · 4 data rows")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Financials · 2 rows · 1 columns" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Schedule · 2 rows · 1 columns" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /budget integer/ })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /due_date date/ })).toBeInTheDocument();
  });

  it("does not refetch processed details when deleting the selected file", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    vi.mocked(documentsApi.processed).mockResolvedValue({
      kind: "document_chunks",
      metadata: {},
      chunks: [],
    });
    vi.mocked(documentsApi.delete).mockResolvedValue(undefined);
    renderPage();
    fireEvent.click(
      await screen.findByRole("button", { name: "View processed details" }),
    );
    await waitFor(() => {
      expect(documentsApi.processed).toHaveBeenCalledTimes(1);
    });

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => {
      expect(documentsApi.delete).toHaveBeenCalledWith(
        "document-1",
        expect.anything(),
      );
    });
    await waitFor(() => {
      expect(documentsApi.list).toHaveBeenCalledTimes(2);
      expect(documentsApi.processed).toHaveBeenCalledTimes(1);
    });
  });
});
