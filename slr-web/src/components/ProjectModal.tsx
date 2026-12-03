"use client";

import React, { useEffect, useState } from "react";
import { Copy, FolderPlus, Pencil, Plus, Save, Trash2 } from "lucide-react";
import { Modal } from "@/components/Modal";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type ProjectDetail = components["schemas"]["ProjectDetail"];
type SchemaField = components["schemas"]["SchemaField"];

interface ProjectModalProps {
  open: boolean;
  onClose: () => void;
  projects: ProjectSummary[];
  activeProject: ProjectDetail | null;
  onSelectProject: (projectId: number) => Promise<void>;
  onRefreshProjects: (preferredId?: number) => Promise<void>;
  onNotify: (message: string, type?: "success" | "info" | "warning" | "error") => void;
}

export function ProjectModal({
  open,
  onClose,
  projects,
  activeProject,
  onSelectProject,
  onRefreshProjects,
  onNotify,
}: ProjectModalProps) {
  const [tab, setTab] = useState<"list" | "config">("list");
  const [projectSearch, setProjectSearch] = useState("");
  const [projectSort, setProjectSort] = useState<"activity" | "name">("activity");
  const [newName, setNewName] = useState("");
  const [renameId, setRenameId] = useState<number | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  const [rq, setRq] = useState("");
  const [inc, setInc] = useState("");
  const [exc, setExc] = useState("");
  const [schemaFields, setSchemaFields] = useState<SchemaField[]>([]);

  useEffect(() => {
    if (activeProject) {
      setRq(activeProject.research_question ?? "");
      setInc(activeProject.inclusion_criteria ?? "");
      setExc(activeProject.exclusion_criteria ?? "");
      setSchemaFields(
        activeProject.extraction_schema.map((f) => ({ ...f }))
      );
    }
  }, [activeProject, open]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed) {
      onNotify("Nhập tên dự án mới.", "warning");
      return;
    }
    setBusy(true);
    try {
      const created = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects", {
          body: { name: trimmed },
        })
      );
      setNewName("");
      await onRefreshProjects(created.id);
      onNotify(`Đã tạo dự án: ${created.name}`, "success");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Lỗi tạo dự án.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleRename(projectId: number) {
    const trimmed = renameValue.trim();
    if (!trimmed) return;
    setBusy(true);
    try {
      unwrapOrThrow(
        await apiClient.PATCH("/api/v1/projects/{project_id}", {
          params: { path: { project_id: projectId } },
          body: { name: trimmed },
        })
      );
      setRenameId(null);
      await onRefreshProjects(activeProject?.id);
      onNotify("Đã đổi tên dự án.", "success");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Lỗi đổi tên.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleDuplicate(projectId: number) {
    setBusy(true);
    try {
      const dup = unwrapOrThrow(
        await apiClient.POST("/api/v1/projects/{project_id}/duplicate", {
          params: { path: { project_id: projectId } },
          body: { include_papers: true },
        })
      );
      await onRefreshProjects(dup.id);
      onNotify(`Đã nhân bản thành: ${dup.name}`, "success");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Lỗi nhân bản.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(projectId: number) {
    if (confirmDeleteId !== projectId) {
      setConfirmDeleteId(projectId);
      return;
    }
    setBusy(true);
    try {
      const res = await apiClient.DELETE("/api/v1/projects/{project_id}", {
        params: { path: { project_id: projectId } },
      });
      if (!res.response.ok) {
        unwrapOrThrow({ error: res.error, response: res.response });
      }
      setConfirmDeleteId(null);
      const fallback = projects.find((p) => p.id !== projectId)?.id;
      await onRefreshProjects(
        activeProject?.id === projectId ? fallback : activeProject?.id
      );
      onNotify("Đã xóa dự án.", "info");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Không thể xóa dự án.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveConfig(e: React.FormEvent) {
    e.preventDefault();
    if (!activeProject) return;
    setBusy(true);
    try {
      unwrapOrThrow(
        await apiClient.PATCH("/api/v1/projects/{project_id}", {
          params: { path: { project_id: activeProject.id } },
          body: {
            research_question: rq.trim() || null,
            inclusion_criteria: inc.trim() || null,
            exclusion_criteria: exc.trim() || null,
            extraction_schema: schemaFields,
          },
        })
      );
      await onRefreshProjects(activeProject.id);
      onNotify("Đã lưu cấu hình RQ/PICO & Schema bóc tách.", "success");
    } catch (err) {
      onNotify(
        err instanceof Error ? err.message : "Schema hoặc cấu hình không hợp lệ.",
        "error"
      );
    } finally {
      setBusy(false);
    }
  }

  function addSchemaField() {
    const idx = schemaFields.length + 1;
    setSchemaFields((prev) => [
      ...prev,
      {
        key: `custom_field_${idx}`,
        label: `Trường ${idx}`,
        type: "string",
        required: false,
        description: "",
      },
    ]);
  }

  function updateField(index: number, patch: Partial<SchemaField>) {
    setSchemaFields((prev) =>
      prev.map((f, i) => (i === index ? { ...f, ...patch } : f))
    );
  }

  function removeField(index: number) {
    if (schemaFields.length <= 1) {
      onNotify("Schema phải có tối thiểu 1 trường.", "warning");
      return;
    }
    setSchemaFields((prev) => prev.filter((_, i) => i !== index));
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Quản lý Dự án & Schema JSON"
      subtitle="Chọn dự án hoặc điều chỉnh câu hỏi nghiên cứu và schema."
      maxWidthClass="max-w-3xl"
    >
      <div className="border-b border-slate-200 px-5 flex gap-4 bg-slate-50/70">
        <button
          type="button"
          onClick={() => setTab("list")}
          className={`py-2.5 text-xs font-semibold border-b-2 transition ${
            tab === "list"
              ? "border-indigo-600 text-indigo-700"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          Danh sách dự án ({projects.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("config")}
          className={`py-2.5 text-xs font-semibold border-b-2 transition ${
            tab === "config"
              ? "border-indigo-600 text-indigo-700"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          RQ/PICO & Dynamic JSON Schema
        </button>
      </div>

      {tab === "list" ? (
        <div>
          <form
            onSubmit={(e) => void handleCreate(e)}
            className="p-4 border-b border-slate-200 flex gap-2 bg-white"
          >
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              maxLength={120}
              placeholder="Tên dự án mới (VD: Sepsis ICU 2026)"
              aria-label="Tên dự án mới"
              className="flex-1 px-3 py-2 rounded-[4px] border border-slate-200 text-sm focus:border-indigo-500"
            />
            <button
              type="submit"
              disabled={busy}
              className="editorial-btn-primary inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold"
            >
              <FolderPlus className="w-3.5 h-3.5" />
              Tạo
            </button>
          </form>

          <div className="flex gap-2 p-4">
            <input aria-label="Tìm dự án" placeholder="Tìm dự án" value={projectSearch} onChange={(e) => setProjectSearch(e.target.value)} className="flex-1 border px-3 py-2 text-sm" />
            <select aria-label="Sắp xếp dự án" value={projectSort} onChange={(e) => setProjectSort(e.target.value as "activity" | "name")} className="border px-3 py-2 text-sm">
              <option value="activity">Hoạt động gần nhất</option>
              <option value="name">Tên dự án</option>
            </select>
          </div>
          <div className="divide-y divide-slate-200">
            {projects.filter((p) => p.name.toLocaleLowerCase().includes(projectSearch.trim().toLocaleLowerCase())).slice().sort((a, b) => projectSort === "name" ? a.name.localeCompare(b.name, "vi") : Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at)).map((p) => {
              const isAct = p.id === activeProject?.id;
              return (
                <div
                  key={p.id}
                  className={`p-4 ${isAct ? "bg-indigo-50/60" : "bg-white"}`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      {renameId === p.id ? (
                        <div className="flex items-center gap-2">
                          <input
                            type="text"
                            value={renameValue}
                            onChange={(e) => setRenameValue(e.target.value)}
                            maxLength={120}
                            aria-label="Tên mới của dự án"
                            className="flex-1 px-2.5 py-1 rounded-[4px] border border-slate-300 text-sm"
                          />
                          <button
                            type="button"
                            onClick={() => void handleRename(p.id)}
                            className="px-2.5 py-1 rounded-[4px] bg-indigo-600 text-white text-xs font-semibold"
                          >
                            Lưu tên
                          </button>
                        </div>
                      ) : (
                        <div className="font-display font-bold text-slate-900 truncate">
                          {p.name}
                          {isAct ? (
                            <span className="ml-2 font-sans font-semibold text-[11px] text-indigo-700">
                              đang mở
                            </span>
                          ) : null}
                        </div>
                      )}
                      <div className="text-xs text-slate-500 mt-0.5">
                        {p.paper_count} bài · {p.included_count} giữ · {p.pdf_count} PDF ·{" "}
                        {p.extracted_count} JSON
                      </div>
                      <p className="text-xs text-slate-600 mt-2">{p.research_question || "Chưa có câu hỏi nghiên cứu"}</p>
                    </div>

                    {!isAct ? (
                      <button
                        type="button"
                        onClick={() => {
                          void onSelectProject(p.id).then(() => onClose());
                        }}
                        className="px-3 py-1.5 rounded-[4px] bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
                      >
                        Mở
                      </button>
                    ) : null}
                  </div>

                  <div className="flex flex-wrap gap-1.5 mt-2.5">
                    <button
                      type="button"
                      onClick={() => {
                        setRenameId(p.id);
                        setRenameValue(p.name);
                        setConfirmDeleteId(null);
                      }}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] border border-slate-200 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Pencil className="w-3 h-3" />
                      Đổi tên
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDuplicate(p.id)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] border border-slate-200 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Copy className="w-3 h-3" />
                      Nhân bản
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDelete(p.id)}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] border text-[11px] font-semibold ${
                        confirmDeleteId === p.id
                          ? "border-rose-400 text-slate-800 bg-rose-50"
                          : "border-slate-200 text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <Trash2 className="w-3 h-3" />
                      {confirmDeleteId === p.id ? "Xác nhận xóa" : "Xóa"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <form onSubmit={(e) => void handleSaveConfig(e)} className="p-5 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Câu hỏi nghiên cứu (RQ / PICO)
            </label>
            <textarea
              rows={2}
              aria-label="Câu hỏi nghiên cứu (RQ / PICO)"
              value={rq}
              onChange={(e) => setRq(e.target.value)}
              placeholder="VD: P: ICU patients, I: Multimodal ML, C: SOFA score, O: Early sepsis AUROC"
              className="w-full p-2.5 rounded-[4px] border border-slate-200 text-xs"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Tiêu chí chọn (Inclusion Criteria)
              </label>
              <textarea
                rows={2}
                aria-label="Tiêu chí chọn (Inclusion Criteria)"
                value={inc}
                onChange={(e) => setInc(e.target.value)}
                className="w-full p-2.5 rounded-[4px] border border-slate-200 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Tiêu chí loại (Exclusion Criteria)
              </label>
              <textarea
                rows={2}
                aria-label="Tiêu chí loại (Exclusion Criteria)"
                value={exc}
                onChange={(e) => setExc(e.target.value)}
                className="w-full p-2.5 rounded-[4px] border border-slate-200 text-xs"
              />
            </div>
          </div>

          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700 uppercase tracking-wider">
                Dynamic Extraction Schema ({schemaFields.length} trường)
              </span>
              <button
                type="button"
                onClick={addSchemaField}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[4px] bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-semibold hover:bg-indigo-100"
              >
                <Plus className="w-3.5 h-3.5" />
                Thêm trường
              </button>
            </div>

            <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
              {schemaFields.map((field, idx) => (
                <div
                  key={idx}
                  className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-2.5 rounded-[4px] bg-slate-50 border border-slate-200 items-center"
                >
                  <input
                    type="text"
                    value={field.key}
                    onChange={(e) => updateField(idx, { key: e.target.value })}
                    placeholder="field_key"
                    aria-label={`Key trường ${idx + 1}`}
                    className="sm:col-span-3 px-2 py-1.5 rounded-[3px] border border-slate-200 font-mono text-xs bg-white"
                  />
                  <input
                    type="text"
                    value={field.label}
                    onChange={(e) => updateField(idx, { label: e.target.value })}
                    placeholder="Nhãn hiển thị"
                    aria-label={`Nhãn trường ${idx + 1}`}
                    className="sm:col-span-3 px-2 py-1.5 rounded-[3px] border border-slate-200 text-xs bg-white"
                  />
                  <select
                    value={field.type ?? "string"}
                    onChange={(e) =>
                      updateField(idx, {
                        type: e.target.value as SchemaField["type"],
                      })
                    }
                    aria-label={`Kiểu trường ${idx + 1}`}
                    className="sm:col-span-2 px-2 py-1.5 rounded-[3px] border border-slate-200 text-xs bg-white"
                  >
                    <option value="string">string</option>
                    <option value="string[]">string[]</option>
                    <option value="number">number</option>
                    <option value="boolean">boolean</option>
                  </select>
                  <input
                    type="text"
                    value={field.description ?? ""}
                    onChange={(e) =>
                      updateField(idx, { description: e.target.value })
                    }
                    placeholder="Mô tả cho AI"
                    aria-label={`Mô tả trường ${idx + 1}`}
                    className="sm:col-span-2 px-2 py-1.5 rounded-[3px] border border-slate-200 text-xs bg-white"
                  />
                  <label className="sm:col-span-1 flex items-center gap-1 text-[11px] text-slate-700">
                    <input
                      type="checkbox"
                      checked={field.required ?? true}
                      onChange={(e) =>
                        updateField(idx, { required: e.target.checked })
                      }
                    />
                    Req
                  </label>
                  <button
                    type="button"
                    onClick={() => removeField(idx)}
                    aria-label={`Xóa trường ${field.key}`}
                    className="sm:col-span-1 p-1.5 rounded-[3px] text-slate-500 hover:text-slate-800 hover:bg-rose-50 justify-self-end"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="pt-3 border-t border-slate-200 flex justify-end">
            <button
              type="submit"
              disabled={busy}
              className="editorial-btn-primary inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold"
            >
              <Save className="w-3.5 h-3.5" />
              Lưu cấu hình dự án
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
