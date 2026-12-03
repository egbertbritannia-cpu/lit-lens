"use client";

import React from "react";
import { Modal } from "@/components/Modal";
import type { components } from "@/lib/api/schema";

type SchemaField = components["schemas"]["SchemaField"];

interface SchemaPreviewModalProps {
  open: boolean;
  onClose: () => void;
  fields: SchemaField[];
  schemaHash: string;
}

export function SchemaPreviewModal({
  open,
  onClose,
  fields,
  schemaHash,
}: SchemaPreviewModalProps) {
  const pyType = (t: SchemaField["type"]) => {
    if (t === "string[]") return "list[str]";
    if (t === "number") return "float";
    if (t === "boolean") return "bool";
    return "str";
  };

  const lines = [
    "from pydantic import BaseModel, Field",
    "",
    "class DynamicPaperExtraction(BaseModel):",
    ...fields.map((f) => {
      const baseType = pyType(f.type ?? "string");
      const ann = f.required ? baseType : `${baseType} | None = None`;
      const desc = (f.description || f.label).replace(/"/g, '\\"');
      const def = f.required ? "..." : "None";
      return `    ${f.key}: ${ann.split(" = ")[0]} = Field(${def}, description="${desc}")`;
    }),
  ].join("\n");

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Dynamic Pydantic Extraction Schema"
      subtitle={`Hash hiện tại: ${schemaHash.slice(0, 12)} · ${fields.length} trường`}
      maxWidthClass="max-w-2xl"
    >
      <div className="p-5 space-y-3">
        <pre className="p-4 rounded-[4px] bg-slate-950 text-white font-mono text-xs overflow-x-auto leading-relaxed">
          {lines}
        </pre>
        <p className="text-xs text-slate-600">
          Schema này được sinh động từ cấu hình Dự án (Module 0) và truyền làm{" "}
          <code>response_schema</code> cho Gemini 2.5 Flash.
        </p>
      </div>
    </Modal>
  );
}
