import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Upload } from "lucide-react";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import {
  documentsApi,
  type DatasetColumnSummary,
  type DatasetMetadata,
  type KnowledgeDocument,
} from "../api/documents";
import { intelligenceApi } from "../api/intelligence";

const supportedFiles = ".pdf,.docx,.txt,.md,.csv,.xlsx";
const supportedExtensions = new Set(supportedFiles.split(","));
const maxFileSizeBytes = 52_428_800;
const processedDocumentQueryKey = (id: string | null) =>
  ["knowledge-document", id, "processed"] as const;

export function KnowledgeBasePage() {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [dragging, setDragging] = useState(false);
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(
    null,
  );
  const queryClient = useQueryClient();
  const documentsQuery = useQuery({
    queryKey: ["knowledge-documents"],
    queryFn: documentsApi.list,
  });
  const filteredDocuments = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (documentsQuery.data?.items ?? []).filter((document) =>
      document.original_filename.toLowerCase().includes(needle),
    );
  }, [documentsQuery.data?.items, search]);
  const processedQuery = useQuery({
    queryKey: processedDocumentQueryKey(selectedDocumentId),
    queryFn: () => documentsApi.processed(selectedDocumentId!),
    enabled: Boolean(selectedDocumentId),
  });

  const uploadMutation = useMutation({
    mutationFn: documentsApi.upload,
    onSuccess: async (document) => {
      setSelectedFile(null);
      setError(
        document.processing_status === "FAILED"
          ? document.processing_error ?? "The uploaded file could not be processed."
          : "",
      );
      await queryClient.invalidateQueries({ queryKey: ["knowledge-documents"] });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The file could not be uploaded.");
    },
  });
  const retryMutation = useMutation({
    mutationFn: documentsApi.retry,
    onSuccess: async (document) => {
      setError(document.processing_error ?? "");
      await queryClient.invalidateQueries({ queryKey: ["knowledge-documents"] });
      await queryClient.invalidateQueries({
        queryKey: processedDocumentQueryKey(document.id),
      });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "Processing could not be retried.");
    },
  });
  const deleteMutation = useMutation({
    mutationFn: documentsApi.delete,
    onSuccess: async (_, id) => {
      if (selectedDocumentId === id) setSelectedDocumentId(null);
      setError("");
      await queryClient.invalidateQueries({ queryKey: ["knowledge-documents"] });
      queryClient.removeQueries({
        queryKey: processedDocumentQueryKey(id),
        exact: true,
      });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The document could not be deleted.");
    },
  });
  const indexMutation = useMutation({
    mutationFn: intelligenceApi.indexDocument,
    onSuccess: async (result) => {
      setError(
        result.status === "INDEXED"
          ? ""
          : result.reason ?? "Evidence indexing did not complete.",
      );
      await queryClient.invalidateQueries({ queryKey: ["knowledge-documents"] });
    },
    onError: (caught) => {
      setError(
        caught instanceof Error
          ? caught.message
          : "The document could not be indexed for evidence retrieval.",
      );
    },
  });

  function uploadSelectedFile() {
    if (!selectedFile) return;
    setError("");
    const extension = selectedFile.name
      .slice(selectedFile.name.lastIndexOf("."))
      .toLowerCase();
    if (!supportedExtensions.has(extension)) {
      setError("Choose a PDF, DOCX, TXT, MD, CSV, or XLSX file.");
      return;
    }
    if (selectedFile.size > maxFileSizeBytes) {
      setError("The maximum supported file size is 50 MB.");
      return;
    }
    uploadMutation.mutate(selectedFile);
  }

  function confirmDelete(document: KnowledgeDocument) {
    if (
      window.confirm(
        `Delete "${document.original_filename}" from your Knowledge Base?`,
      )
    ) {
      deleteMutation.mutate(document.id);
    }
  }

  function download(document: KnowledgeDocument) {
    void documentsApi.download(document.id).then(
      (blob) => {
        const url = URL.createObjectURL(blob);
        const anchor = window.document.createElement("a");
        anchor.href = url;
        anchor.download = document.original_filename;
        window.document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      (caught: unknown) => {
        setError(
          caught instanceof Error ? caught.message : "The file could not be downloaded.",
        );
      },
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-7">
      <header data-tour="research-evidence" className="rounded-2xl border border-white/[0.09] bg-gradient-to-br from-[#121820] to-[#0d1117] p-6 shadow-xl shadow-black/15 sm:p-8">
        <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
          Your materials
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-[#f5f2eb]">
          Knowledge Base
        </h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-[#9ca6b5]">
          Keep documents and datasets available to add to your conversations.
          Supported formats: PDF, DOCX, TXT, MD, CSV, and XLSX.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(280px,0.8fr)_minmax(0,1.2fr)] lg:items-start">
        <div className="space-y-4 lg:sticky lg:top-24">
          <Card
            className={`space-y-4 rounded-2xl border border-white/[0.08] bg-[#10141b] p-5 sm:p-6 ${dragging ? "border-teal-300/50 bg-teal-400/[0.05]" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                setDragging(false);
              }
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              setSelectedFile(event.dataTransfer.files?.[0] ?? null);
              setError("");
            }}
          >
            <div className="flex items-start gap-3">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-teal-300/15 bg-teal-300/[0.07] text-teal-200">
                <Upload aria-hidden="true" size={18} />
              </span>
              <div>
                <h2 className="font-semibold text-[#f5f2eb]">Add a file</h2>
                <p className="mt-1 text-sm leading-5 text-[#9ca6b5]">
                  Drop it here or choose a supported document or dataset.
                </p>
              </div>
            </div>
            <input
              aria-label="Choose a document or dataset"
              type="file"
              accept={supportedFiles}
              onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
              className="block w-full text-sm text-[#9ca6b5] file:mr-3 file:rounded-lg file:border file:border-white/10 file:bg-[#080b0f] file:px-3 file:py-2 file:text-sm file:font-semibold file:text-[#c2c9d1] hover:file:border-teal-300/30 hover:file:bg-[#111820]"
            />
            {selectedFile && (
              <p className="rounded-xl border border-white/[0.08] bg-[#080b0f] px-3 py-2 text-sm text-[#c2c9d1]">
                {selectedFile.name} · {formatBytes(selectedFile.size)}
              </p>
            )}
            <Button
              disabled={!selectedFile || uploadMutation.isPending}
              onClick={uploadSelectedFile}
              className="w-full bg-[#0d9488] text-[#041111] hover:bg-teal-300 sm:w-auto"
            >
              {uploadMutation.isPending ? "Uploading and processing…" : "Upload file"}
            </Button>
            <p className="text-xs leading-5 text-[#74808e]">
              Files up to 50 MB · PDF, DOCX, TXT, MD, CSV, XLSX
            </p>
          </Card>
          {error && (
            <p role="alert" className="rounded-xl border border-rose-300/20 bg-rose-300/[0.07] p-3 text-sm text-rose-100">
              {error}
            </p>
          )}
        </div>

        <section className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-[#f5f2eb]">Your files</h2>
              <p className="mt-1 text-sm text-[#74808e]">
                {documentsQuery.data?.items.length ?? 0} files
              </p>
            </div>
            {(documentsQuery.data?.items.length ?? 0) > 0 && (
              <label className="relative block w-full sm:max-w-xs">
                <span className="sr-only">Search files</span>
                <Search
                  aria-hidden="true"
                  size={16}
                  className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#74808e]"
                />
                <input
                  type="search"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search files"
                  className="h-10 w-full rounded-xl border border-white/10 bg-[#080b0f] pl-9 pr-3 text-sm text-[#f5f2eb] outline-none focus:border-teal-400 focus:ring-4 focus:ring-teal-500/10"
                />
              </label>
            )}
          </div>
        {documentsQuery.isPending && <p role="status">Loading files...</p>}
        {documentsQuery.isError && (
          <p role="alert" className="text-sm text-rose-200">
            {documentsQuery.error.message}
          </p>
        )}
        {documentsQuery.data?.items.length === 0 && (
          <Card className="border-white/[0.08] bg-[#10141b] p-5 text-sm text-[#9ca6b5]">
            No files have been uploaded yet.
          </Card>
        )}
        {documentsQuery.data && documentsQuery.data.items.length > 0 && filteredDocuments.length === 0 && (
          <p className="text-sm text-[#9ca6b5]">No files match that search.</p>
        )}
        {filteredDocuments.map((document) => (
          <Card key={document.id} className="space-y-3 rounded-2xl border-white/[0.08] bg-[#10141b] p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h3 className="font-medium">{document.original_filename}</h3>
                <p className="mt-1 text-sm text-[#9ca6b5]">
                  {document.category === "DATASET" ? "Dataset" : "Document"} ·{" "}
                  {formatBytes(document.file_size_bytes)} ·{" "}
                  {document.processing_status.toLowerCase()}
                </p>
                {document.category === "DOCUMENT" && (
                  <p className="mt-1 text-sm text-[#9ca6b5]">
                    Evidence indexing:{" "}
                    {document.vector_index_status === "INDEXED"
                      ? "ready"
                      : document.vector_index_status.toLowerCase().replaceAll("_", " ")}
                  </p>
                )}
                {document.processing_error && (
                  <p className="mt-1 text-sm text-rose-200">
                    {document.processing_error}
                  </p>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {document.processing_status === "READY" && (
                  <>
                    {document.category === "DOCUMENT" &&
                      document.vector_index_status !== "INDEXED" && (
                        <Button
                          disabled={indexMutation.isPending}
                          onClick={() => indexMutation.mutate(document.id)}
                        >
                          {indexMutation.isPending
                            ? "Indexing evidence..."
                            : "Index for evidence"}
                        </Button>
                      )}
                    <Button
                      className="border border-white/10 bg-[#171d26] text-[#c2c9d1] hover:bg-[#202833]"
                      onClick={() => setSelectedDocumentId(document.id)}
                    >
                      View processed details
                    </Button>
                    <Button
                      className="border border-white/10 bg-[#171d26] text-[#c2c9d1] hover:bg-[#202833]"
                      onClick={() => download(document)}
                    >
                      Download original
                    </Button>
                  </>
                )}
                {document.processing_status === "FAILED" && (
                  <Button
                    disabled={retryMutation.isPending}
                    onClick={() => retryMutation.mutate(document.id)}
                  >
                    Retry processing
                  </Button>
                )}
                <Button
                  className="border border-rose-300/20 bg-rose-300/[0.05] text-rose-200 hover:bg-rose-300/[0.12]"
                  disabled={deleteMutation.isPending}
                onClick={() => confirmDelete(document)}
                >
                  Delete
                </Button>
              </div>
            </div>
            {selectedDocumentId === document.id && (
              <ProcessedDetails
                isPending={processedQuery.isPending}
                isError={processedQuery.isError}
                error={processedQuery.error}
                data={processedQuery.data}
              />
            )}
          </Card>
        ))}
        </section>
      </div>
    </div>
  );
}

function ProcessedDetails({
  isPending,
  isError,
  error,
  data,
}: {
  isPending: boolean;
  isError: boolean;
  error: Error | null;
  data: Awaited<ReturnType<typeof documentsApi.processed>> | undefined;
}) {
  if (isPending) return <p role="status">Loading processed details...</p>;
  if (isError) return <p role="alert">{error?.message ?? "Processed details are unavailable."}</p>;
  if (!data) return null;
  if (data.kind === "dataset_summary") {
    return <DatasetDetails metadata={data.metadata} />;
  }
  return (
    <div className="max-h-96 space-y-3 overflow-auto border-t border-white/10 pt-4">
      <h4 className="font-medium">
        Extracted text · {data.chunks.length} provenance-aware chunks
      </h4>
      {data.chunks.map((chunk) => (
        <article         key={chunk.index} className="rounded-lg border border-white/[0.08] bg-[#080b0f] p-3">
        <p className="mb-2 text-xs text-[#74808e]">
            Chunk {chunk.index + 1} · {JSON.stringify(chunk.source)}
          </p>
          <p className="whitespace-pre-wrap text-sm leading-6 text-[#c2c9d1]">{chunk.text}</p>
        </article>
      ))}
    </div>
  );
}

function DatasetDetails({ metadata }: { metadata: DatasetMetadata }) {
  if (metadata.format === "csv") {
    return (
      <div className="space-y-3 border-t border-white/10 pt-4">
        <h4 className="font-medium">
          CSV summary · {metadata.row_count} rows · {metadata.column_count} columns
        </h4>
        <DatasetColumns columns={metadata.columns} />
      </div>
    );
  }
  return (
    <div className="space-y-4 border-t border-white/10 pt-4">
      <h4 className="font-medium">XLSX summary · {metadata.row_count} data rows</h4>
      {metadata.sheets.map((sheet) => (
        <section key={sheet.name} className="space-y-2">
          <h5 className="text-sm font-medium">
            {sheet.name} · {sheet.row_count} rows · {sheet.column_count} columns
          </h5>
          <DatasetColumns columns={sheet.columns} />
        </section>
      ))}
    </div>
  );
}

function DatasetColumns({ columns }: { columns: DatasetColumnSummary[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr className="border-b border-white/10 text-xs text-[#9ca6b5]">
            <th className="p-2">Column</th>
            <th className="p-2">Type</th>
            <th className="p-2">Non-empty</th>
            <th className="p-2">Missing</th>
            <th className="p-2">Missing %</th>
            <th className="p-2">Statistics</th>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <tr key={column.name} className="border-b border-white/[0.06] align-top">
              <td className="p-2 font-medium">{column.name}</td>
              <td className="p-2">{column.detected_type}</td>
              <td className="p-2">{column.non_empty_values}</td>
              <td className="p-2">{column.missing_values}</td>
              <td className="p-2">{column.missing_percentage}%</td>
              <td className="p-2 text-xs text-[#9ca6b5]">
                {JSON.stringify(column.statistics)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
