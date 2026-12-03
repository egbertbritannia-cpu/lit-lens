import fs from "node:fs";
import { expect, test } from "@playwright/test";

function buildValidTextPdfBuffer(lines: string[]): Buffer {
  const escaped = lines.map((line) =>
    line.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)")
  );
  const streamOps = [
    "BT",
    "/F1 11 Tf",
    "72 720 Td",
    "15 TL",
    ...escaped.map((line) => `(${line}) Tj T*`),
    "ET",
  ].join("\n");
  const objects = [
    "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
    "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
    "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
    `4 0 obj\n<< /Length ${Buffer.byteLength(streamOps, "utf8")} >>\nstream\n${streamOps}\nendstream\nendobj\n`,
    "5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
  ];
  let pdf = "%PDF-1.4\n";
  const offsets: number[] = [0];
  for (const obj of objects) {
    offsets.push(Buffer.byteLength(pdf, "utf8"));
    pdf += obj;
  }
  const xrefPos = Buffer.byteLength(pdf, "utf8");
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (let i = 1; i < offsets.length; i += 1) {
    pdf += `${String(offsets[i]).padStart(10, "0")} 00000 n \n`;
  }
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;
  return Buffer.from(pdf, "utf8");
}

test("Full 5-module pipeline persists across reload in SQLite", async ({
  page,
  request,
}) => {
  const apiBase = process.env.PLAYWRIGHT_API_URL || "http://localhost:8000";

  // 0. Verify API healthy
  const health = await request.get(`${apiBase}/health`);
  expect(health.ok()).toBeTruthy();

  // 1. Module 0: Create project + configure RQ/PICO + custom dynamic schema field
  await page.goto("/");
  await page.getByRole("button", { name: /Quản lý dự án/i }).click();
  await page.getByLabel("Tên dự án mới").fill("E2E Test Project");
  await page.getByRole("button", { name: /^Tạo$/ }).click();
  await expect(page.getByText("E2E Test Project").first()).toBeVisible();

  await page.getByRole("button", { name: /RQ\/PICO & Dynamic JSON Schema/i }).click();
  await page
    .getByLabel("Câu hỏi nghiên cứu (RQ / PICO)")
    .fill("P: ICU adults, I: Multimodal ML, O: Early sepsis AUROC");
  await page
    .getByLabel("Tiêu chí chọn (Inclusion Criteria)")
    .fill("Peer-reviewed adult ICU cohort studies");
  await page
    .getByLabel("Tiêu chí loại (Exclusion Criteria)")
    .fill("Animal or pediatric studies");

  await page.getByRole("button", { name: /Thêm trường/i }).click();
  await page.locator('input[placeholder="field_key"]').last().fill("sample_size");
  await page.locator('input[placeholder="Nhãn hiển thị"]').last().fill("Cỡ mẫu");
  await page.getByRole("button", { name: /Lưu cấu hình dự án/i }).click();
  await expect(page.getByText(/Đã lưu cấu hình RQ\/PICO/i)).toBeVisible();
  await page.keyboard.press("Escape");

  // 2. Module 1: Criteria banner visible, query validation, AI expand, scrape, screening
  await page.getByRole("navigation", { name: "Quy trình dự án", exact: true }).getByRole("button", { name: /Screening/ }).click();
  const criteriaBanner = page.getByTestId("screening-criteria-banner");
  await expect(criteriaBanner).toBeVisible();
  await expect(criteriaBanner).toContainText("Peer-reviewed adult ICU cohort studies");
  await expect(criteriaBanner).toContainText("Animal or pediatric studies");
  await page.getByRole("navigation", { name: "Quy trình dự án", exact: true }).getByRole("button", { name: /Search & Import/ }).click();

  const booleanInput = page.getByLabel("Boolean query");
  await booleanInput.fill("sepsis AND");
  await expect(page.locator('p[role="alert"]')).toContainText(
    "Thiếu toán hạng sau toán tử AND"
  );
  await expect(page.getByRole("button", { name: /Cào dữ liệu/i })).toBeDisabled();

  await page.getByLabel(/Từ khóa/i).fill("sepsis machine learning");
  await page.getByRole("button", { name: /Mở rộng/i }).click();
  await expect(booleanInput).toHaveValue(
    '("sepsis" OR "septic shock") AND "machine learning"'
  );
  await expect(page.getByRole("button", { name: /Cào dữ liệu/i })).toBeEnabled();

  await page.getByRole("button", { name: /Cào dữ liệu/i }).click();

  await expect(page.getByText("E2E Included Sepsis Transformer")).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByText("E2E Excluded Animal Study")).toBeVisible();

  // Verify RunHistoryPanel shows timestamp and Chạy lại button
  await expect(page.getByRole("button", { name: /Chạy lại/i })).toBeVisible();
  await expect(page.locator("time").first()).toBeVisible();

  await page.getByRole("navigation", { name: "Quy trình dự án", exact: true }).getByRole("button", { name: /Screening/ }).click();

  await page.getByRole("button", { name: "E2E Included Sepsis Transformer", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");

  // Screen Include & Exclude
  const incRow = page.locator("tr", { hasText: "E2E Included Sepsis Transformer" });
  await incRow.getByRole("button", { name: /Giữ \(Include\)/i }).click();

  const excRow = page.locator("tr", { hasText: "E2E Excluded Animal Study" });
  await excRow
    .getByLabel("Lý do sàng lọc cho E2E Excluded Animal Study")
    .fill("Animal model");
  await excRow.getByRole("button", { name: /Loại \(Exclude\)/i }).click();

  const goStep2Btn = page.getByRole("button", { name: /Quản lý PDF \(1 bài Giữ\)/i });
  await expect(goStep2Btn).toBeEnabled();
  await goStep2Btn.click();

  // 3. Module 2: Upload real valid .pdf
  await expect(page.getByTestId("m2-kpi-total")).toHaveText("1");
  await expect(page.getByTestId("m2-kpi-haspdf")).toHaveText("0");

  const pdfBuffer = buildValidTextPdfBuffer([
    "Multimodal Transformer for Early Sepsis Detection in ICU Cohorts",
    "We evaluated 68,420 ICU stays across MIMIC-IV and eICU cohorts.",
    "The proposed transformer achieved AUROC 0.914 six hours before clinical onset.",
    "Limitations include retrospective EHR bias and lack of prospective validation.",
    "Future work will investigate real-time bedside deployment and calibration.",
  ]);
  const fileInput = page.getByLabel(
    "Tải PDF lên cho E2E Included Sepsis Transformer"
  );
  await fileInput.setInputFiles({
    name: "sepsis_e2e.pdf",
    mimeType: "application/pdf",
    buffer: pdfBuffer,
  });

  await expect(page.getByTestId("m2-kpi-haspdf")).toHaveText("1");
  const goStep3Btn = page.getByRole("button", { name: /Sang Bước 3 \(1 PDF\)/i });
  await expect(goStep3Btn).toBeEnabled();
  await goStep3Btn.click();

  // 4. Module 3: Single-paper extraction + Markdown check + manual JSON edit
  await page.getByRole("button", { name: /Bóc tách JSON ngay/i }).click();
  await expect(page.getByText("68,420 ICU stays")).toBeVisible({
    timeout: 15_000,
  });

  await page.getByRole("button", { name: "Markdown", exact: true }).click();
  await expect(page.getByText(/68,420 ICU stays across MIMIC-IV/i)).toBeVisible();
  await page.getByRole("button", { name: "JSON", exact: true }).click();

  await page.getByRole("button", { name: /^Chỉnh sửa$/i }).click();
  const editor = page.getByLabel("Chỉnh sửa JSON bóc tách");
  await expect(editor).toHaveValue(/68,420 ICU stays/);
  const currentJson = JSON.parse(await editor.inputValue()) as Record<string, unknown>;
  currentJson.sample_size = "99,999 ICU stays (edited)";
  await editor.fill(JSON.stringify(currentJson, null, 2));
  await page.getByRole("button", { name: /Lưu JSON/i }).click();

  await expect(page.getByText("99,999 ICU stays (edited)")).toBeVisible();
  await expect(page.getByText("Đã chỉnh sửa tay")).toBeVisible();

  const goStep4Btn = page.getByRole("button", { name: /Sang Bước 4 \(1 JSON\)/i });
  await expect(goStep4Btn).toBeEnabled();
  await goStep4Btn.click();

  // 5. Module 4: PRISMA counts + Dynamic Synthesis Matrix + CSV download + Phase 2 gate
  await expect(page.getByText(/Thống kê PRISMA 2020/i)).toBeVisible();
  await expect(
    page.getByText(/Trùng đã gộp: 1 · Duy nhất sàng lọc: 2/)
  ).toBeVisible();
  await expect(page.getByText("1 Giữ").first()).toBeVisible();
  await expect(page.getByText("Animal model: 1")).toBeVisible();
  await expect(page.getByText("1 JSON").first()).toBeVisible();

  await expect(page.getByRole("columnheader", { name: /Cỡ mẫu/ })).toBeVisible();
  await expect(page.getByText("99,999 ICU stays (edited)")).toBeVisible();

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: /Xuất CSV/i }).click(),
  ]);
  const downloadedPath = await download.path();
  expect(downloadedPath).toBeTruthy();
  const csvBytes = fs.readFileSync(downloadedPath!);
  expect(csvBytes.subarray(0, 3)).toEqual(Buffer.from([0xef, 0xbb, 0xbf]));
  const csvText = csvBytes.toString("utf8");
  expect(csvText).toContain("Cỡ mẫu (sample_size)");
  expect(csvText).toContain("99,999 ICU stays (edited)");

  await page.getByRole("button", { name: /Phân tích/i }).click();
  await expect(page.getByText(/Phase 2 — Chưa kích hoạt/i)).toBeVisible();
  await page.getByRole("button", { name: "Ma trận", exact: true }).click();

  await page.getByRole("button", { name: "E2E Included Sepsis Transformer", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("tab", { name: "Dữ liệu bóc tách", exact: true }).click();
  await expect(page.getByRole("dialog").getByText(/99,999 ICU stays/)).toBeVisible();
  await page.keyboard.press("Escape");

  // 6. Reload persistence (F5) in SQLite
  await page.reload();
  await expect(page.getByText("E2E Test Project").first()).toBeVisible();
  await expect(page.getByTestId("kpi-total")).toHaveText("2");
  await expect(page.getByTestId("kpi-pdfs")).toHaveText("1/1");
  await expect(page.getByTestId("kpi-json")).toHaveText("1/1");
  await page.getByRole("navigation", { name: "Quy trình dự án", exact: true }).getByRole("button", { name: /Screening/ }).click();
  await expect(page.getByTestId("screening-criteria-banner")).toContainText(
    "Peer-reviewed adult ICU cohort studies"
  );

  await page.getByRole("button", { name: /Synthesis/i }).click();
  await expect(page.getByText("99,999 ICU stays (edited)")).toBeVisible();
});
