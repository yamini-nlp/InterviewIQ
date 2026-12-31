"use client";
import { useRef, useState } from "react";
import { FileText, Loader2, Upload, X } from "lucide-react";
import { authorizedFetch } from "@/lib/mlim-api";

const MAX_BYTES = 4 * 1024 * 1024;

interface Props {
  onText: (text: string) => void;
  onBusy: (busy: boolean) => void;
}

export function ResumeUpload({ onText, onBusy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState("");
  const [preview, setPreview] = useState("");
  const [truncated, setTruncated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const reset = () => {
    setFileName("");
    setPreview("");
    setTruncated(false);
    setError("");
    onText("");
  };

  const upload = async (file: File) => {
    if (busy) return;
    reset();
    if (file.size > MAX_BYTES) {
      setError("Resume must be 4 MB or smaller.");
      return;
    }
    setFileName(file.name);
    setBusy(true);
    onBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await authorizedFetch("/api/proxy/api/questions/parse-resume", { method: "POST", body: form });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(typeof body.detail === "string" ? body.detail : "Your resume couldn't be read. Please try again.");
      }
      setPreview(body.text);
      setTruncated(body.truncated);
      onText(body.text);
    } catch (e) {
      setFileName("");
      setError(e instanceof Error ? e.message : "Your resume couldn't be read. Please try again.");
    } finally {
      setBusy(false);
      onBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) upload(file);
        }}
      />
      {fileName ? (
        <div className="flex items-center gap-3 rounded-xl border border-neutral-200 px-4 py-3">
          {busy ? <Loader2 size={18} className="animate-spin shrink-0" /> : <FileText size={18} className="text-accent shrink-0" />}
          <span className="flex-1 truncate text-sm" role="status">
            {busy ? `Reading ${fileName}...` : fileName}
          </span>
          {!busy && (
            <button type="button" onClick={reset} aria-label="Remove resume" className="text-neutral-500 hover:text-neutral-900">
              <X size={16} />
            </button>
          )}
        </div>
      ) : (
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const file = e.dataTransfer.files?.[0];
            if (file) upload(file);
          }}
          className="flex w-full flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-300 px-4 py-8 text-sm text-neutral-500 transition-colors hover:border-accent/60"
        >
          <Upload size={22} />
          <span className="font-medium">Click or drop your resume here</span>
          <span className="text-xs">PDF, DOCX, ODT, RTF, TXT, HTML or a photo, up to 4 MB</span>
        </button>
      )}
      {preview && (
        <details className="text-sm text-neutral-500">
          <summary className="cursor-pointer">Check what was read</summary>
          <p className="mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap rounded-xl border border-neutral-200 p-3">{preview}</p>
        </details>
      )}
      {truncated && <p className="text-xs text-neutral-500">Your resume is long, so only the first 5,000 characters will be used.</p>}
      {error && <p role="alert" className="text-sm text-error-500">{error}</p>}
    </div>
  );
}
