"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, unwrapOrThrow } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { DbInspectorModal } from "@/components/DbInspectorModal";
import { HeaderKpis } from "@/components/HeaderKpis";
import {
  DashboardOverview,
  type DashboardFilter,
} from "@/components/DashboardOverview";
import { LibraryScreen } from "@/components/LibraryScreen";
import { ProjectPicker } from "@/components/ProjectPicker";
import { ProjectModal } from "@/components/ProjectModal";
import { Sidebar } from "@/components/Sidebar";
import { workspacePage, type StepNumber } from "@/lib/navigation";
import { WorkspaceHome } from "./WorkspaceHome";
import { SearchImportScreen } from "./SearchImportScreen";
import { ScreeningScreen } from "./ScreeningScreen";
import { PaperReader, type PaperReaderTarget } from "./PaperReader";
import { StateBox } from "@/components/StateBox";
import { Step3Extraction } from "@/components/Step3Extraction";
import { Step4Synthesis } from "@/components/Step4Synthesis";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type ProjectDetail = components["schemas"]["ProjectDetail"];

interface ToastItem {
  id: number;
  message: string;
  type: "success" | "info" | "warning" | "error";
}

export function LitLensWorkspace() {
  const [activeStep, setActiveStep] = useState<StepNumber>(7);
  const [dashboardFilter, setDashboardFilter] =
    useState<DashboardFilter | null>(null);
  const [reader, setReader] = useState<PaperReaderTarget | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [activeProject, setActiveProject] = useState<ProjectDetail | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [dbModalOpen, setDbModalOpen] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const userNavigated = useRef(false);
  const projectLoadVersion = useRef(0);

  const notify = useCallback(
    (
      message: string,
      type: "success" | "info" | "warning" | "error" = "info",
    ) => {
      const id = Date.now() + Math.floor(Math.random() * 1000);
      setToasts((prev) => [...prev, { id, message, type }]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 3800);
    },
    [],
  );

  const selectProject = useCallback(
    async (
      projectId: number,
      persistSelection = false,
      isCurrent: () => boolean = () => true,
    ) => {
      const detail = unwrapOrThrow(
        await apiClient.GET("/api/v1/projects/{project_id}", {
          params: { path: { project_id: projectId } },
        }),
      );
      if (!isCurrent()) return;
      if (persistSelection) {
        unwrapOrThrow(
          await apiClient.PUT("/api/v1/workspace/active-project", {
            body: { project_id: projectId },
          }),
        );
      }
      if (isCurrent()) {
        setActiveProject(detail);
        setProjects((previous) =>
          previous.map((project) =>
            project.id === detail.id ? detail : project,
          ),
        );
      }
    },
    [],
  );

  const loadProjects = useCallback(
    async (preferredId?: number, restoreLastProject = false) => {
      const version = ++projectLoadVersion.current;
      const isCurrent = () => version === projectLoadVersion.current;
      setLoading(true);
      setError(null);
      try {
        const [projectsResult, selectionResult] = await Promise.all([
          apiClient.GET("/api/v1/projects"),
          apiClient.GET("/api/v1/workspace/active-project"),
        ]);
        const list = unwrapOrThrow(projectsResult);
        const storedId = unwrapOrThrow(selectionResult).project_id ?? undefined;
        if (!isCurrent()) return;
        setProjects(list);
        const targetId =
          preferredId && list.some((p) => p.id === preferredId)
            ? preferredId
            : storedId && list.some((p) => p.id === storedId)
              ? storedId
              : list[0]?.id;
        if (targetId !== undefined) {
          await selectProject(targetId, preferredId !== undefined, isCurrent);
          if (
            isCurrent() &&
            restoreLastProject &&
            !userNavigated.current &&
            storedId === targetId
          )
            setActiveStep(0);
        } else {
          setActiveProject(null);
        }
      } catch (err) {
        if (isCurrent())
          setError(
            err instanceof Error
              ? err.message
              : "Không thể tải danh sách dự án.",
          );
      } finally {
        if (isCurrent()) setLoading(false);
      }
    },
    [selectProject],
  );

  useEffect(() => {
    void loadProjects(undefined, true);
  }, [loadProjects]);

  const toastColor: Record<ToastItem["type"], string> = {
    success: "bg-indigo-600 text-white",
    info: "bg-slate-900 text-white",
    warning: "bg-amber-600 text-white",
    error: "bg-rose-700 text-white",
  };

  const closeMobile = useCallback(() => setMobileOpen(false), []);
  const closeReader = useCallback(() => setReader(null), []);

  function navigate(step: StepNumber, filter: DashboardFilter | null = null) {
    userNavigated.current = true;
    setReader(null);
    setDashboardFilter(filter);
    setActiveStep(
      workspacePage(step) === "project" && !activeProject ? 6 : step,
    );
    if (step === 6 || step === 7) void loadProjects();
    else if (activeProject && workspacePage(step) === "project") {
      void apiClient
        .PUT("/api/v1/workspace/active-project", {
          body: { project_id: activeProject.id },
        })
        .then(unwrapOrThrow)
        .catch((err: unknown) =>
          notify(
            err instanceof Error ? err.message : "Không thể lưu dự án đang mở.",
            "error",
          ),
        );
    }
  }

  async function openProject(id: number, overview = true) {
    userNavigated.current = true;
    const version = ++projectLoadVersion.current;
    await selectProject(id, true, () => version === projectLoadVersion.current);
    if (version !== projectLoadVersion.current) return;
    setDashboardFilter(null);
    if (overview) setActiveStep(0);
    setLoading(false);
  }

  const refreshProject = async () => {
    if (activeProject) await selectProject(activeProject.id);
  };
  const openPaper = (paperId: number) => {
    if (activeProject)
      setReader({ kind: "project", projectId: activeProject.id, paperId });
  };

  return (
    <div className={activeStep === 7 ? "workspace-home-shell" : "min-h-screen flex"}>
      <div
        aria-live="polite"
        className="fixed bottom-5 right-5 z-[70] flex flex-col gap-2 max-w-sm w-[calc(100%-40px)] pointer-events-none"
      >
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={`pointer-events-auto px-4 py-3 rounded-md shadow-lg text-xs font-medium ${toastColor[toast.type]}`}
          >
            {toast.message}
          </div>
        ))}
      </div>
      {activeStep !== 7 && <Sidebar
        activeStep={activeStep}
        onSelectStep={navigate}
        projectName={activeProject?.name ?? null}
        onOpenProjectModal={() => setProjectModalOpen(true)}
        onOpenDbModal={() => setDbModalOpen(true)}
        mobileOpen={mobileOpen}
        onCloseMobile={closeMobile}
      />}
      <div className="flex-1 flex flex-col min-w-0">
        <HeaderKpis
          onManageProject={() => setProjectModalOpen(true)}
          onOpenDb={() => setDbModalOpen(true)}
          onSelectStep={navigate}
          activeStep={activeStep}
          projectName={activeProject?.name ?? null}
          paperCount={activeProject?.paper_count ?? 0}
          includedCount={activeProject?.included_count ?? 0}
          pdfCount={activeProject?.pdf_count ?? 0}
          extractedCount={activeProject?.extracted_count ?? 0}
          onOpenMobileMenu={() => setMobileOpen(true)}
          onOpenProjects={() => navigate(6)}
          onOpenOverview={() => navigate(0)}
        />
        <main className="workspace-sheet">
          <div className="workspace-content">
            <StateBox
              loading={loading}
              error={error}
              onRetry={() => void loadProjects()}
            >
              {activeStep === 7 ? (
                <WorkspaceHome
                  projects={projects}
                  activeProjectId={activeProject?.id ?? null}
                  onOpenProject={openProject}
                  onOpenProjects={() => navigate(6)}
                  onOpenLibrary={() => navigate(5)}
                  onCreate={() => setProjectModalOpen(true)}
                />
              ) : activeStep === 6 ? (
                <ProjectPicker
                  projects={projects}
                  onManage={() => setProjectModalOpen(true)}
                  onOpen={openProject}
                />
              ) : activeStep === 5 ? (
                <section className="space-y-5">
                  <div>
                    <h2 className="text-2xl font-semibold text-slate-900">
                      Thư viện paper
                    </h2>
                    <p className="mt-2 text-sm text-slate-600">
                      Tài liệu dùng chung cho mọi dự án. Metadata và PDF được
                      lưu tại thư viện.
                    </p>
                  </div>
                  <label className="flex flex-wrap items-center gap-3 text-sm text-slate-700">
                    Dự án nhận paper
                    <select
                      aria-label="Dự án nhận paper"
                      value={activeProject?.id ?? ""}
                      onChange={(event) =>
                        void openProject(
                          Number(event.target.value),
                          false,
                        ).catch((err: unknown) =>
                          notify(
                            err instanceof Error
                              ? err.message
                              : "Không thể đổi dự án.",
                            "error",
                          ),
                        )
                      }
                      className="border border-slate-300 rounded-md bg-white p-2 min-w-0 max-w-full"
                    >
                      {!activeProject && (
                        <option value="">Chưa chọn dự án</option>
                      )}
                      {projects.map((project) => (
                        <option value={project.id} key={project.id}>
                          {project.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!projects.length && (
                    <button
                      onClick={() => setProjectModalOpen(true)}
                      className="text-sm text-indigo-700 underline"
                    >
                      Tạo dự án để nhập và thêm paper
                    </button>
                  )}
                  <LibraryScreen
                    key={`${activeProject?.id ?? "global"}:${dashboardFilter ?? "all"}`}
                    projectId={activeProject?.id ?? null}
                    initialLibrarySource={dashboardFilter === "library"}
                    initialDuplicates={dashboardFilter === "duplicates"}
                    onChanged={refreshProject}
                  />
                </section>
              ) : !activeProject ? (
                <div className="text-sm">
                  <p>Chọn dự án để bắt đầu review.</p>
                  <button
                    onClick={() => navigate(6)}
                    className="mt-3 text-indigo-700 underline"
                  >
                    Mở Projects
                  </button>
                </div>
              ) : activeStep === 0 ? (
                <DashboardOverview
                  projectId={activeProject.id}
                  onSelectStep={navigate}
                />
              ) : activeStep === 1 ? (
                <SearchImportScreen
                  key={activeProject.id}
                  projectId={activeProject.id}
                  onChanged={refreshProject}
                  onScreening={() => navigate(2)}
                  onOpenPaper={openPaper}
                  onNotify={notify}
                />
              ) : activeStep === 2 ? (
                <ScreeningScreen
                  key={`${activeProject.id}:${dashboardFilter ?? "all"}`}
                  project={activeProject}
                  filter={dashboardFilter}
                  onChanged={refreshProject}
                  onDuplicates={() => navigate(5, "duplicates")}
                  onExtraction={() => navigate(3)}
                  onOpenPaper={openPaper}
                  onNotify={notify}
                />
              ) : activeStep === 3 ? (
                <Step3Extraction
                  initialWorkFilter={
                    dashboardFilter === "extracted" ||
                    dashboardFilter === "stale_schema"
                      ? dashboardFilter
                      : undefined
                  }
                  key={`${activeProject.id}:${dashboardFilter ?? "all"}`}
                  projectId={activeProject.id}
                  extractionSchema={activeProject.extraction_schema}
                  extractionSchemaHash={activeProject.extraction_schema_hash}
                  onCountsChanged={refreshProject}
                  onGoToStep4={() => navigate(4)}
                  onOpenPaper={openPaper}
                  onNotify={notify}
                />
              ) : (
                <Step4Synthesis
                  key={activeProject.id}
                  projectId={activeProject.id}
                  onOpenPaper={openPaper}
                />
              )}
            </StateBox>
          </div>
        </main>
      </div>
      <ProjectModal
        open={projectModalOpen}
        onClose={() => setProjectModalOpen(false)}
        projects={projects}
        activeProject={activeProject}
        onSelectProject={openProject}
        onRefreshProjects={loadProjects}
        onNotify={notify}
      />
      <DbInspectorModal
        open={dbModalOpen}
        onClose={() => setDbModalOpen(false)}
        projectId={activeProject?.id ?? null}
      />
      {reader && <PaperReader target={reader} onClose={closeReader} />}
    </div>
  );
}
