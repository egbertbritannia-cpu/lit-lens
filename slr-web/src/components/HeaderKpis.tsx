"use client";

import React from "react";
import { BookOpen, ChevronRight, FolderOpen, Home, Database, Settings2 } from "lucide-react";
import { PAGE_TITLES, workspacePage, type StepNumber } from "@/lib/navigation";
import { MobileMenuButton } from "./Sidebar";

interface HeaderKpisProps {
  activeStep: StepNumber;
  onManageProject: () => void;
  onOpenDb: () => void;
  projectName: string | null;
  paperCount: number;
  includedCount: number;
  pdfCount: number;
  extractedCount: number;
  onSelectStep: (step: StepNumber) => void;
  onOpenMobileMenu: () => void;
  onOpenProjects: () => void;
  onOpenOverview: () => void;
}

export function HeaderKpis({
  activeStep,
  onManageProject,
  onOpenDb,
  projectName,
  paperCount,
  includedCount,
  pdfCount,
  extractedCount,
  onSelectStep,
  onOpenMobileMenu,
  onOpenProjects,
  onOpenOverview,
}: HeaderKpisProps) {
  const page = workspacePage(activeStep);
  const inProject = page === "project";
  return (
    <header className="workspace-header">
      {page === "home" && <button onClick={() => onSelectStep(7)} aria-label="LitLens Home" className="home-wordmark">Lit<span>Lens</span></button>}
      <nav aria-label="Workspace" className="workspace-top-nav">
        {(
          [
            { id: 7, label: "Home", icon: Home, page: "home" },
            { id: 6, label: "Projects", icon: FolderOpen, page: "projects" },
            { id: 5, label: "Library", icon: BookOpen, page: "library" },
          ] as const
        ).map(({ id, label, icon: Icon, page: destination }) => (
          <button
            key={id}
            onClick={() => onSelectStep(id)}
            aria-current={
              page === destination || (destination === "projects" && inProject)
                ? "page"
                : undefined
            }
            className="workspace-top-link"
          >
            <Icon size={18} strokeWidth={1.6} />
            <span>{label}</span>
          </button>
        ))}
      </nav>
      {page === "home" && <div className="home-header-tools"><button onClick={onManageProject} aria-label="Quản lý dự án" title="Quản lý dự án"><Settings2 size={18} /></button><button onClick={onOpenDb} aria-label="Cơ sở dữ liệu" title="Cơ sở dữ liệu"><Database size={18} /></button></div>}
      {page !== "home" && <div className="workspace-header-context">
        <div className="flex min-w-0 items-center gap-3">
          <MobileMenuButton onClick={onOpenMobileMenu} />
          <div className="min-w-0">
            {inProject && (
              <nav
                aria-label="Đường dẫn"
                className="flex min-w-0 items-center gap-2 text-xs text-slate-600 mb-1"
              >
                <button
                  onClick={onOpenProjects}
                  className="hover:text-brand-700"
                >
                  Projects
                </button>
                <ChevronRight size={12} />
                <button
                  onClick={onOpenOverview}
                  className="truncate max-w-40 sm:max-w-64 hover:text-brand-700"
                >
                  {projectName}
                </button>
              </nav>
            )}
            <h1 className="text-lg font-semibold text-slate-900">
              {PAGE_TITLES[activeStep]}
            </h1>
          </div>
        </div>
        {inProject ? (
          <dl className="flex gap-4 sm:gap-6 text-xs text-slate-600">
            <div>
              <dt>Paper</dt>
              <dd
                data-testid="kpi-total"
                className="text-sm text-slate-900 tabular-nums"
              >
                {paperCount}
              </dd>
            </div>
            <div>
              <dt>PDF / Giữ</dt>
              <dd
                data-testid="kpi-pdfs"
                className="text-sm text-slate-900 tabular-nums"
              >
                {pdfCount}/{includedCount}
              </dd>
            </div>
            <div>
              <dt>JSON / PDF</dt>
              <dd
                data-testid="kpi-json"
                className="text-sm text-slate-900 tabular-nums"
              >
                {extractedCount}/{pdfCount}
              </dd>
            </div>
          </dl>
        ) : (
          <span className="hidden sm:block text-xs text-slate-600">
            LitLens Workspace
          </span>
        )}
      </div>}
    </header>
  );
}
