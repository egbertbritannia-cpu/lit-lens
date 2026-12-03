"use client";

import React, { useEffect, useRef } from "react";
import { ChevronDown, Database, Menu, X } from "lucide-react";
import { PROJECT_STAGES, type StepNumber } from "@/lib/navigation";

interface SidebarProps {
  activeStep: StepNumber;
  onSelectStep: (step: StepNumber) => void;
  projectName: string | null;
  onOpenProjectModal: () => void;
  onOpenDbModal: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({
  activeStep,
  onSelectStep,
  projectName,
  onOpenProjectModal,
  onOpenDbModal,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const asideRef = useRef<HTMLElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!mobileOpen) return;
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onCloseMobile();
      if (event.key !== "Tab") return;
      const targets = asideRef.current?.querySelectorAll<HTMLButtonElement>(
        "button:not(:disabled)",
      );
      if (!targets?.length) return;
      const first = targets[0],
        last = targets[targets.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = overflow;
      document.removeEventListener("keydown", onKeyDown);
      previous?.focus();
    };
  }, [mobileOpen, onCloseMobile]);
  function navigate(step: StepNumber) {
    onSelectStep(step);
    onCloseMobile();
  }
  return (
    <>
      {mobileOpen && (
        <div
          aria-hidden="true"
          onClick={onCloseMobile}
          className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden"
        />
      )}
      <aside
        ref={asideRef}
        id="sidebar"
        aria-label="Điều hướng LitLens"
        className={`workspace-sidebar ${mobileOpen ? "is-open" : ""}`}
      >
        <div className="flex h-20 items-center justify-between px-6">
          <button
            onClick={() => navigate(7)}
            aria-label="LitLens Home"
            className="text-left flex items-center gap-3"
          >
            <span
              aria-hidden="true"
              className="inline-block size-6 rounded-full border-[3px] border-brand-600 p-1"
            >
              <span className="block size-full rounded-full bg-brand-600" />
            </span>
            <span>
              <span className="block font-display text-2xl font-bold text-slate-900">
                Lit<span className="text-brand-600 italic">Lens</span>
              </span>
              <span className="block text-xs text-slate-600">
                Research workspace
              </span>
            </span>
          </button>
          <button
            ref={closeRef}
            onClick={onCloseMobile}
            aria-label="Đóng thanh điều hướng"
            className="lg:hidden p-2 text-slate-700"
          >
            <X size={20} />
          </button>
        </div>
        <div className="mt-4 px-3">
          <div className="px-3 mb-3 flex items-center justify-between gap-2 text-xs text-slate-600">
            <span>Dự án đang mở</span>
            <button
              onClick={onOpenProjectModal}
              aria-label="Quản lý dự án"
              className="p-1 hover:text-brand-700"
            >
              <ChevronDown size={16} />
            </button>
          </div>
          {projectName ? (
            <>
              <button
                onClick={() => navigate(0)}
                title={projectName}
                className="px-3 mb-3 text-left font-semibold text-sm text-slate-900 break-words"
              >
                {projectName}
              </button>
              <nav aria-label="Quy trình dự án" className="space-y-1">
                <button
                  onClick={() => navigate(0)}
                  aria-current={activeStep === 0 ? "page" : undefined}
                  className="workspace-nav-row"
                >
                  <span
                    aria-hidden="true"
                    className="w-[18px] text-center text-slate-500"
                  >
                    ·
                  </span>
                  <span>Project Overview</span>
                </button>
                {PROJECT_STAGES.map((stage) => (
                  <button
                    key={stage.id}
                    onClick={() => navigate(stage.id)}
                    aria-current={activeStep === stage.id ? "page" : undefined}
                    className="workspace-nav-row"
                    title={stage.description}
                  >
                    <span className="text-xs tabular-nums text-slate-500 w-[18px]">
                      0{stage.id}
                    </span>
                    <span>{stage.label}</span>
                  </button>
                ))}
              </nav>
            </>
          ) : (
            <div className="px-3 text-sm text-slate-600">
              <p>Chọn dự án để bắt đầu review.</p>
              <button
                onClick={() => navigate(6)}
                className="mt-3 text-brand-700 underline"
              >
                Mở Projects
              </button>
            </div>
          )}
        </div>
        <div className="mt-auto p-3 pt-8">
          <button onClick={onOpenDbModal} className="workspace-nav-row">
            <Database size={18} strokeWidth={1.6} />
            <span>Cơ sở dữ liệu</span>
          </button>
        </div>
      </aside>
    </>
  );
}

export function MobileMenuButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Mở thanh điều hướng"
      aria-controls="sidebar"
      className="lg:hidden p-2 border border-slate-200 rounded-md text-slate-700"
    >
      <Menu size={20} />
    </button>
  );
}
