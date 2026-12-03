import { expect, test } from "@playwright/test";

test.beforeEach(async ({ request }) => {
  const response = await request.put("http://localhost:8000/api/v1/workspace/active-project", { data: { project_id: null } });
  expect(response.ok()).toBeTruthy();
});

test("chọn dự án từ danh sách", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Workspace", exact: true }).getByRole("button", { name: "Projects", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Dự án nghiên cứu" })).toBeVisible();
  await page.getByLabel("Tìm dự án", { exact: true }).fill("không tồn tại");
  await expect(page.getByText("Không tìm thấy dự án phù hợp.")).toBeVisible();
  await page.getByLabel("Tìm dự án", { exact: true }).clear();
  await page.getByRole("button", { name: /Dự án mặc định/ }).last().click();
  await expect(page.getByRole("heading", { name: "Dự án mặc định" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Chờ sàng lọc/ })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Dự án mặc định" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Chờ sàng lọc/ })).toBeVisible();
  const independentContext = await browser.newContext();
  const independentPage = await independentContext.newPage();
  await independentPage.goto(page.url());
  await expect(independentPage.getByRole("heading", { name: "Dự án mặc định" })).toBeVisible();
  await expect(independentPage.getByRole("button", { name: /Chờ sàng lọc/ })).toBeVisible();
  await independentContext.close();
});

test("nhập CSV, xem Tổng quan và sàng lọc paper", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Quy trình dự án", exact: true }).getByRole("button", { name: /Search & Import/ }).click();
  await page.getByRole("button", { name: "Nhập paper", exact: true }).click();
  await page.getByRole("button", { name: "Bắt đầu nhập tệp" }).click();
  await page.locator('input[accept=".csv,.txt"]').setInputFiles({
    name: "papers.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Title,DOI,Year\nBài kiểm thử thư viện,10.1234/e2e-library,2024\n"),
  });
  await page.getByRole("button", { name: "Tiếp tục" }).click();
  await page.getByRole("button", { name: "Xem trước", exact: true }).click();
  await expect(page.getByText("Bài kiểm thử thư viện").first()).toBeVisible();
  await page.getByRole("button", { name: "Tiếp tục" }).click();
  await page.getByLabel("Thêm các bài vào dự án hiện tại để sàng lọc").check();
  await page.getByLabel("Tra cứu metadata cho DOI từ OpenAlex hoặc Semantic Scholar").uncheck();
  await page.getByRole("button", { name: "Xác nhận nhập" }).click();
  await expect(page.getByText("Đã bắt đầu lượt nhập. Xem tiến độ bên dưới.")).toBeVisible();
  await expect(page.getByText(/papers.csv · done/)).toBeVisible();
  await page.getByRole("button", { name: "Xem từng dòng", exact: true }).first().click();
  await page.getByRole("button", { name: "Xem paper", exact: true }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").getByRole("heading", { name: "Bài kiểm thử thư viện" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { name: "Lịch sử nhập" })).toBeVisible();
  await page.getByRole("button", { name: "Project Overview", exact: true }).click();
  await page.getByRole("button", { name: /Chờ sàng lọc/ }).click();
  await expect(page.getByText("Bài kiểm thử thư viện").first()).toBeVisible();
  await expect(page.getByLabel("Lọc trạng thái sàng lọc")).toHaveValue("pending");
});

test("sửa DOI lỗi và thử lại lượt nhập", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Nhập paper", exact: true }).click();
  await page.getByRole("button", { name: "Bắt đầu nhập tệp" }).click();
  await page.locator('input[accept=".csv,.txt"]').setInputFiles({
    name: "loi.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Title,DOI\nPaper sửa DOI,invalid-doi\n"),
  });
  await page.getByRole("button", { name: "Tiếp tục" }).click();
  await page.getByRole("button", { name: "Xem trước", exact: true }).click();
  await page.getByRole("button", { name: "Tiếp tục" }).click();
  await page.getByLabel("Tra cứu metadata cho DOI từ OpenAlex hoặc Semantic Scholar").uncheck();
  await page.getByRole("button", { name: "Xác nhận nhập" }).click();
  await expect(page.getByText(/loi.csv · failed/)).toBeVisible();
  await page.getByLabel("DOI", { exact: true }).fill("10.1234/fixed-e2e");
  await page.getByRole("button", { name: "Thử lại dòng lỗi" }).click();
  await expect(page.getByText(/loi.csv · done · 1\/1 dòng · 0 lỗi/)).toBeVisible();
  const historyEntry = page.getByText(/loi.csv · done · 1\/1 dòng · 0 lỗi/).locator("..");
  await historyEntry.getByRole("button", { name: "Xem từng dòng" }).click();
  await expect(historyEntry.getByText(/Dòng 1 · Đã tạo · Paper sửa DOI/)).toBeVisible();
  await historyEntry.getByText("Dữ liệu gốc").click();
  await expect(historyEntry.getByText(/invalid-doi/)).toBeVisible();
  await historyEntry.getByRole("button", { name: "Xem paper" }).click();
  await expect(page.getByRole("heading", { name: "Paper sửa DOI" })).toBeVisible();
  await expect(page.getByLabel("DOI", { exact: true })).toHaveValue("10.1234/fixed-e2e");
});

test("hủy wizard sau khi ánh xạ và xem trước không thay đổi thư viện", async ({ page, request }) => {
  const before = (await (await request.get("http://localhost:8000/api/v1/library/search")).json()).total;
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Nhập paper", exact: true }).click();
  await page.getByRole("button", { name: "Bắt đầu nhập tệp" }).click();
  const wizard = page.getByRole("dialog", { name: "Nhập paper từ tệp" });
  await wizard.getByLabel("Tệp CSV hoặc danh sách DOI").setInputFiles({
    name: "preview.csv", mimeType: "text/csv", buffer: Buffer.from("Custom,DOI\nNghiên cứu A,10.1234/new\nBài lỗi,wrong\n"),
  });
  await wizard.getByRole("button", { name: "Tiếp tục" }).click();
  await wizard.getByLabel("Ánh xạ Custom").selectOption("title");
  await wizard.getByRole("button", { name: "Xem trước" }).click();
  await wizard.getByRole("button", { name: "Lỗi (1)" }).click();
  await expect(wizard.getByText(/Bài lỗi/)).toBeVisible();
  await expect(wizard.getByText(/Nghiên cứu A/)).toHaveCount(0);
  await wizard.getByRole("button", { name: "Hủy nhập" }).click();
  await expect(wizard).toHaveCount(0);
  expect((await (await request.get("http://localhost:8000/api/v1/library/search")).json()).total).toBe(before);
});

test("nhập danh sách DOI có dòng lỗi rồi sửa lại", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Nhập paper", exact: true }).click();
  await page.getByRole("button", { name: "Bắt đầu nhập tệp" }).click();
  const wizard = page.getByRole("dialog", { name: "Nhập paper từ tệp" });
  await wizard.getByLabel("Tệp CSV hoặc danh sách DOI").setInputFiles({
    name: "mixed-dois.txt", mimeType: "text/plain", buffer: Buffer.from("10.2345/one\ninvalid-doi\n10.2345/three\n"),
  });
  await wizard.getByRole("button", { name: "Tiếp tục" }).click();
  await wizard.getByRole("button", { name: "Xem trước" }).click();
  await expect(wizard.getByRole("button", { name: "Lỗi (1)" })).toBeVisible();
  await wizard.getByRole("button", { name: "Tiếp tục" }).click();
  await wizard.getByLabel("Tra cứu metadata cho DOI từ OpenAlex hoặc Semantic Scholar").uncheck();
  await wizard.getByRole("button", { name: "Xác nhận nhập" }).click();
  await expect(page.getByText(/mixed-dois.txt · partial · 3\/3 dòng · 1 lỗi/)).toBeVisible();
  const batch = page.getByText(/mixed-dois.txt · partial/).locator("..");
  await batch.getByLabel("DOI", { exact: true }).fill("10.2345/two");
  await batch.getByRole("button", { name: "Thử lại dòng lỗi" }).click();
  await expect(page.getByText(/mixed-dois.txt · done · 3\/3 dòng · 0 lỗi/)).toBeVisible();
});

test("gộp paper nghi trùng và khôi phục bài đã gỡ", async ({ page, request }) => {
  const api = "http://localhost:8000/api/v1";
  const projects = await (await request.get(`${api}/projects`)).json();
  const projectId = projects[0].id;
  const upload = await request.post(`${api}/projects/${projectId}/imports/upload`, {
    multipart: {
      file: { name: "duplicates.csv", mimeType: "text/csv", buffer: Buffer.from("Title\nClinical review of patient outcomes\nClinical review of patient outcome\n") },
      add_to_project: "true",
      enrich: "false",
    },
  });
  expect(upload.ok()).toBeTruthy();
  await page.goto("/");
  await page.getByRole("button", { name: "Project Overview", exact: true }).click();
  await page.getByRole("button", { name: /Cặp nghi trùng trong thư viện/ }).click();
  await expect(page.getByText("Clinical review of patient outcomes").first()).toBeVisible();
  await page.getByRole("button", { name: "Gộp vào bài đầu" }).first().click();
  await expect(page.getByText("Đã gộp hai hồ sơ.")).toBeVisible();
  const search = await (await request.get(`${api}/library/search?q=Clinical%20review%20of%20patient%20outcomes`)).json();
  const recordId = search.items[0].id;
  const papers = await (await request.get(`${api}/projects/${projectId}/papers?search=Clinical%20review%20of%20patient%20outcomes`)).json();
  expect(papers.total).toBe(1);
  expect((await request.delete(`${api}/projects/${projectId}/papers/${papers.items[0].id}`)).ok()).toBeTruthy();
  await page.getByRole("button", { name: "Thư viện", exact: true }).click();
  await page.getByLabel("Tìm paper").fill("Clinical review of patient outcomes");
  await page.getByRole("checkbox", { name: "Chọn Clinical review of patient outcomes" }).check();
  await page.getByRole("button", { name: /Thêm vào dự án/ }).click();
  await expect(page.getByText("Bài đã gỡ khỏi dự án")).toBeVisible();
  await page.getByRole("button", { name: "Khôi phục các bài này" }).click();
  await expect(page.getByText("Đã khôi phục 1 bài.")).toBeVisible();
  const detail = await (await request.get(`${api}/library/${recordId}`)).json();
  expect(detail.project_links[0].deleted_at).toBeNull();
});

test("chỉnh paper và gắn PDF vào thư viện", async ({ page, request }) => {
  const api = "http://localhost:8000/api/v1";
  const project = (await (await request.get(`${api}/projects`)).json())[0];
  const uploaded = await request.post(`${api}/projects/${project.id}/imports/upload`, {
    multipart: { file: { name: "placeholder.csv", mimeType: "text/csv", buffer: Buffer.from("Title\nPDF placeholder example\n") }, add_to_project: "false", enrich: "false" },
  });
  expect(uploaded.ok()).toBeTruthy();
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByLabel("Tìm paper").fill("PDF placeholder example");
  await page.getByRole("button", { name: "PDF placeholder example", exact: true }).click();
  await page.getByLabel("Tiêu đề", { exact: true }).fill("Corrected PDF paper");
  await page.getByLabel("DOI", { exact: true }).fill("10.1234/pdf-e2e");
  await page.getByRole("button", { name: "Lưu thông tin" }).click();
  await expect(page.getByText("Đã cập nhật thông tin paper.")).toBeVisible();
  await page.getByLabel("Gắn PDF vào bài này").setInputFiles({
    name: "sample.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\ntest pdf"),
  });
  await page.getByRole("button", { name: "Gắn PDF", exact: true }).click();
  const link = page.getByRole("link", { name: "Mở phiên bản 1" });
  await expect(link).toBeVisible();
  const href = await link.getAttribute("href");
  const pdf = await request.get(href!);
  expect(pdf.ok()).toBeTruthy();
  expect(await pdf.body()).toEqual(Buffer.from("%PDF-1.4\ntest pdf"));
});

test("lưu PDF rời rồi thêm vào dự án", async ({ page, request }) => {
  const api = "http://localhost:8000/api/v1";
  const project = await (await request.post(`${api}/projects`, { data: { name: "PDF riêng" } })).json();
  await page.goto("/");
  await page.getByRole("button", { name: "Projects", exact: true }).click();
  await page.getByRole("button", { name: /PDF riêng/ }).last().click();
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Nhập paper", exact: true }).click();
  await page.locator('input[accept=".pdf,application/pdf"]').first().setInputFiles({
    name: "loose-e2e.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\nloose"),
  });
  await page.getByRole("button", { name: "Nhập PDF", exact: true }).click();
  await expect(page.getByText("Đã nhập PDF vào thư viện.")).toBeVisible();
  expect((await (await request.get(`${api}/projects/${project.id}/papers`)).json()).total).toBe(0);
  await page.getByRole("button", { name: "Thư viện", exact: true }).click();
  await page.getByLabel("Tìm paper").fill("loose e2e");
  await page.getByRole("checkbox", { name: "Chọn loose e2e" }).check();
  await page.getByRole("button", { name: /Thêm vào dự án/ }).click();
  await expect(page.getByText("loose e2e · Đã thêm")).toBeVisible();
  const papers = await (await request.get(`${api}/projects/${project.id}/papers`)).json();
  expect(papers.total).toBe(1);
  expect(papers.items[0].pdf_path).toBeTruthy();
});

test("kết quả tìm kiếm cũ không ghi đè truy vấn mới", async ({ page }) => {
  let releaseOld!: () => void;
  let oldStarted!: () => void;
  const oldArrived = new Promise<void>((resolve) => { oldStarted = resolve; });
  const oldReleased = new Promise<void>((resolve) => { releaseOld = resolve; });
  await page.route("**/api/v1/library/search**", async (route) => {
    const query = new URL(route.request().url()).searchParams.get("q");
    if (query !== "old-query" && query !== "new-query") {
      await route.continue();
      return;
    }
    if (query === "old-query") {
      oldStarted();
      await oldReleased;
    }
    await route.fulfill({ json: {
      items: [{ id: query === "old-query" ? 101 : 102, title: query,
        doi: null, year: null, authors: [], venue: null, citations: 0,
        is_open_access: false, created_at: "2026-01-01T00:00:00Z",
        has_pdf: false, project_count: 0, pdf_version_count: 0 }],
      total: 1, page: 1, page_size: 50,
    } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  const input = page.getByLabel("Tìm paper");
  await input.fill("old-query");
  await oldArrived;
  await input.fill("new-query");
  await expect(page.getByRole("button", { name: "new-query" })).toBeVisible();
  const oldResponse = page.waitForResponse((response) => new URL(response.url()).searchParams.get("q") === "old-query");
  releaseOld();
  await oldResponse;
  await expect(page.getByRole("button", { name: "old-query" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "new-query" })).toBeVisible();
});

test("chọn danh sách dự án không bị khôi phục chậm ghi đè", async ({ page, request }) => {
  const project = (await (await request.get("http://localhost:8000/api/v1/projects")).json())[0];
  await request.put("http://localhost:8000/api/v1/workspace/active-project", { data: { project_id: project.id } });
  let release!: () => void;
  let initialArrived!: () => void;
  const waiting = new Promise<void>((resolve) => { release = resolve; });
  const arrived = new Promise<void>((resolve) => { initialArrived = resolve; });
  let calls = 0;
  await page.route("**/api/v1/workspace/active-project", async (route) => {
    if (route.request().method() === "GET" && ++calls === 1) {
      initialArrived();
      await waiting;
    }
    await route.continue();
  });
  await page.goto("/");
  await arrived;
  await page.getByRole("button", { name: "Projects", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Dự án nghiên cứu" })).toBeVisible();
  const originalResponse = page.waitForResponse((response) => response.url().endsWith("/api/v1/workspace/active-project") && response.request().method() === "GET");
  release();
  await originalResponse;
  await expect(page.getByRole("heading", { name: "Dự án nghiên cứu" })).toBeVisible();
});
