import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ConversationComposer } from "../components/conversation-composer";

function ComposerHarness({ onSend }: { onSend: () => void }) {
  const [value, setValue] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  return (
    <ConversationComposer
      value={value}
      onChange={setValue}
      files={files}
      onFilesChange={setFiles}
      onSend={onSend}
      label="Describe your task"
      placeholder="Write a message"
      sendLabel="Send"
      isSending={false}
    />
  );
}

describe("ConversationComposer", () => {
  it("sends on Enter but preserves multiline input on Shift+Enter", () => {
    const onSend = vi.fn();
    render(<ComposerHarness onSend={onSend} />);
    const input = screen.getByRole("textbox", { name: "Describe your task" });

    fireEvent.change(input, { target: { value: "Compare two careers" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("validates attachments and lets users remove a selected file", () => {
    render(<ComposerHarness onSend={vi.fn()} />);
    const filePicker = screen.getByLabelText("Choose attachments");

    fireEvent.change(filePicker, {
      target: {
        files: [new File(["bad"], "script.exe", { type: "application/octet-stream" })],
      },
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "script.exe is not a supported file type.",
    );

    fireEvent.change(filePicker, {
      target: {
        files: [new File(["report"], "report.pdf", { type: "application/pdf" })],
      },
    });
    expect(screen.getByText("report.pdf")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove report.pdf" }));
    expect(screen.queryByText("report.pdf")).not.toBeInTheDocument();
  });
});
