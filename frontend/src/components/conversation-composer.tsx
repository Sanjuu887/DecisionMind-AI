import { useEffect, useRef, useState } from "react";
import { ArrowUp, Paperclip, X } from "lucide-react";
import { Button } from "./ui/button";

const ACCEPTED_EXTENSIONS = new Set([
  ".pdf",
  ".docx",
  ".txt",
  ".md",
  ".csv",
  ".xlsx",
]);
const MAX_FILE_SIZE_BYTES = 52_428_800;
const ACCEPTED_FILE_TYPES = ".pdf,.docx,.txt,.md,.csv,.xlsx";
const MAX_COMPOSER_HEIGHT = 176;

interface ConversationComposerProps {
  value: string;
  onChange: (value: string) => void;
  files: File[];
  onFilesChange: (files: File[]) => void;
  onSend: () => void;
  label: string;
  placeholder: string;
  sendLabel: string;
  isSending: boolean;
  disabled?: boolean;
  canSend?: boolean;
  maxLength?: number;
}

export function ConversationComposer({
  value,
  onChange,
  files,
  onFilesChange,
  onSend,
  label,
  placeholder,
  sendLabel,
  isSending,
  disabled = false,
  canSend = true,
  maxLength = 8000,
}: ConversationComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [fileError, setFileError] = useState("");
  const [isDragging, setIsDragging] = useState(false);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    const height = Math.min(textarea.scrollHeight, MAX_COMPOSER_HEIGHT);
    textarea.style.height = `${height}px`;
    textarea.style.overflowY =
      textarea.scrollHeight > MAX_COMPOSER_HEIGHT ? "auto" : "hidden";
  }, [value]);

  function addFiles(fileList: FileList | null) {
    if (!fileList) return;
    const incoming = Array.from(fileList);
    const invalid = incoming.find((file) => {
      const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      return (
        !ACCEPTED_EXTENSIONS.has(extension) || file.size > MAX_FILE_SIZE_BYTES
      );
    });
    if (invalid) {
      const extension = invalid.name
        .slice(invalid.name.lastIndexOf("."))
        .toLowerCase();
      setFileError(
        !ACCEPTED_EXTENSIONS.has(extension)
          ? `${invalid.name} is not a supported file type.`
          : `${invalid.name} exceeds the 50 MB file limit.`,
      );
      return;
    }

    setFileError("");
    const unique = new Map(
      [...files, ...incoming].map((file) => [
        `${file.name}:${file.size}:${file.lastModified}`,
        file,
      ]),
    );
    onFilesChange(Array.from(unique.values()));
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (
      disabled ||
      isSending ||
      !canSend ||
      (!value.trim() && files.length === 0)
    ) {
      return;
    }
    onSend();
  }

  return (
    <form
      data-tour="composer"
      aria-label={`${label} composer`}
      className={`rounded-2xl border bg-[#10141b] p-3 shadow-[0_14px_38px_-28px_rgba(0,0,0,0.8)] transition-colors focus-within:border-teal-400 ${
        isDragging
          ? "border-teal-400 bg-teal-400/[0.05]"
          : "border-white/10"
      }`}
      onDragOver={(event) => {
        event.preventDefault();
        setIsDragging(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setIsDragging(false);
        }
      }}
      onDrop={(event) => {
        event.preventDefault();
        setIsDragging(false);
        addFiles(event.dataTransfer.files);
      }}
      onSubmit={submit}
    >
      {files.length > 0 && (
        <ul aria-label="Attachments" className="mb-2 flex flex-wrap gap-2">
          {files.map((file) => (
            <li
              key={`${file.name}:${file.size}:${file.lastModified}`}
              className="flex max-w-full items-center gap-2 rounded-lg border border-white/10 bg-[#090b0f] px-2.5 py-1.5 text-xs text-[#c2c9d1]"
            >
              <span className="max-w-56 truncate">{file.name}</span>
              <span className="shrink-0 text-[#74808e]">
                {formatBytes(file.size)}
              </span>
              <button
                type="button"
                aria-label={`Remove ${file.name}`}
                className="rounded p-0.5 text-[#74808e] hover:bg-white/10 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-400"
                disabled={isSending}
                onClick={() =>
                  onFilesChange(files.filter((item) => item !== file))
                }
              >
                <X aria-hidden="true" size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <label className="sr-only" htmlFor="conversation-composer-input">
        {label}
      </label>
      <textarea
        ref={textareaRef}
        id="conversation-composer-input"
        aria-label={label}
        autoComplete="off"
        className="block min-h-12 max-h-44 w-full resize-none overflow-y-hidden bg-transparent px-2 py-3 text-sm leading-6 text-[#f5f2eb] outline-none placeholder:text-[#74808e] focus-visible:ring-0"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (
            event.key === "Enter" &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing
          ) {
            event.preventDefault();
            if (
              !disabled &&
              !isSending &&
              canSend &&
              (value.trim() || files.length > 0)
            ) {
              onSend();
            }
          }
        }}
        placeholder={placeholder}
        maxLength={maxLength}
        disabled={disabled || isSending}
      />
      {fileError && (
        <p role="alert" className="px-2 pb-2 text-xs text-rose-300">
          {fileError}
        </p>
      )}
      <div className="flex items-center justify-between gap-3 px-1 pt-1">
        <div className="flex items-center gap-2">
          <input
            ref={fileInputRef}
            className="sr-only"
            type="file"
            multiple
            accept={ACCEPTED_FILE_TYPES}
            aria-label="Choose attachments"
            disabled={disabled || isSending}
            onChange={(event) => {
              addFiles(event.currentTarget.files);
              event.currentTarget.value = "";
            }}
          />
          <Button
            type="button"
            data-tour="attachment"
            aria-label="Attach files"
            title="Attach files"
            className="size-9 rounded-full bg-transparent p-0 text-[#9ca6b5] hover:bg-white/[0.07] hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-400"
            disabled={disabled || isSending}
            onClick={() => fileInputRef.current?.click()}
          >
            <Paperclip aria-hidden="true" size={17} />
          </Button>
          <span className="hidden text-xs text-[#74808e] sm:inline">
            Add files or drop them here · up to 50 MB
          </span>
        </div>
        <Button
          type="submit"
          aria-label={isSending ? "Sending message" : sendLabel}
          className="size-9 rounded-full bg-[#14b8a6] p-0 text-[#041111] hover:bg-[#5eead4] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
          disabled={
            disabled ||
            isSending ||
            !canSend ||
            (!value.trim() && files.length === 0)
          }
        >
          {isSending ? (
            <span className="size-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
          ) : (
            <ArrowUp aria-hidden="true" size={18} />
          )}
        </Button>
      </div>
    </form>
  );
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
