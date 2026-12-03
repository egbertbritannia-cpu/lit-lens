export type StepNumber = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7;

export const PROJECT_STAGES = [
  { id: 1, label: "Search & Import", description: "Tìm kiếm & nhập paper" },
  { id: 2, label: "Screening", description: "Sàng lọc & quản lý PDF" },
  { id: 3, label: "Data Extraction", description: "Bóc tách dữ liệu" },
  { id: 4, label: "Synthesis", description: "Tổng hợp & PRISMA" },
] as const;

export function workspacePage(step: StepNumber) {
  return step === 7
    ? "home"
    : step === 6
      ? "projects"
      : step === 5
        ? "library"
        : "project";
}

export const PAGE_TITLES: Record<StepNumber, string> = {
  0: "Project Overview",
  1: "Search & Import",
  2: "Screening",
  3: "Data Extraction",
  4: "Synthesis",
  5: "Library",
  6: "Projects",
  7: "Home",
};
