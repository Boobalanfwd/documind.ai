import { expect, test } from "@playwright/test";

test("landing and auth forms explain the workspace and validate passwords", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Your documents. Understood." }),
  ).toBeVisible();
  await expect(page.getByText("Source-backed answers")).toBeVisible();
  await page.getByRole("link", { name: "Get started" }).click();
  await expect(
    page.getByRole("heading", { name: "Create your workspace" }),
  ).toBeVisible();
  await page.getByLabel("Work email").fill("person@example.com");
  await page.getByLabel("Password").fill("short");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Password")).toHaveAttribute("minLength", "12");
});

test("signed-in user uploads a file, tracks indexing, asks a question and opens a citation", async ({
  page,
  context,
}) => {
  const workspace = { id: "workspace-1", name: "Research team", role: "owner" };
  const document = {
    id: "doc-123",
    filename: "Expense policy.pdf",
    media_type: "application/pdf",
    byte_size: 1048576,
    sha256: "abc123",
    status: "QUEUED",
    progress: 12,
    chunk_count: 1,
    created_at: new Date().toISOString(),
  };
  let hasDocument = false;
  let signedIn = false;
  let conversation: {
    id: string;
    title: string;
    created_at: string;
    updated_at: string;
  } | null = null;
  await page.route("**/api/backend/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const pathname = url.pathname.replace("/api/backend/api/v1", "");
    if (pathname === "/auth/login") {
      signedIn = true;
      await context.addCookies([
        {
          name: "dm_access",
          value: "test-token",
          domain: "127.0.0.1",
          path: "/",
          httpOnly: true,
          sameSite: "Lax",
        },
        {
          name: "dm_refresh",
          value: "test-refresh",
          domain: "127.0.0.1",
          path: "/",
          httpOnly: true,
          sameSite: "Lax",
        },
      ]);
      await route.fulfill({
        json: {
          user: { id: "user-1", email: "person@example.com", is_active: true },
          workspace,
          expires_in: 900,
        },
      });
    } else if (pathname === "/auth/me") {
      await route.fulfill(
        signedIn
          ? { json: { id: "user-1", email: "person@example.com", is_active: true } }
          : { status: 401, json: { detail: "Not authenticated" } },
      );
    } else if (pathname === "/workspaces") {
      await route.fulfill({ json: [workspace] });
    } else if (pathname === "/documents" && request.method() === "POST") {
      hasDocument = true;
      await route.fulfill({ status: 202, json: document });
    } else if (pathname === "/documents" && request.method() === "GET") {
      await route.fulfill({
        json: { items: hasDocument ? [document] : [], limit: 100, offset: 0 },
      });
    } else if (pathname === "/documents/doc-123/events") {
      document.status = "INDEXED";
      document.progress = 100;
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: `event: progress\ndata: ${JSON.stringify({ document_id: "doc-123", status: "INDEXED", progress: 100 })}\n\nevent: progress\ndata: ${JSON.stringify({ document_id: "doc-123", status: "INDEXED", progress: 100 })}\n\n`,
      });
    } else if (pathname === "/documents/doc-123/progress") {
      document.status = "INDEXED";
      document.progress = 100;
      await route.fulfill({ json: { status: "INDEXED", progress: 100 } });
    } else if (pathname === "/documents/doc-123/download") {
      await route.fulfill({
        status: 200,
        contentType: "application/pdf",
        body: "%PDF-1.4 mock",
      });
    } else if (pathname === "/conversations" && request.method() === "GET") {
      await route.fulfill({
        json: { items: conversation ? [conversation] : [], limit: 100, offset: 0 },
      });
    } else if (pathname === "/conversations" && request.method() === "POST") {
      conversation = {
        id: "conversation-1",
        title: "Expense deadline",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      await route.fulfill({ status: 201, json: conversation });
    } else if (pathname === "/rag/answer/stream") {
      const answer = {
        answer: "Expense reports are due within 30 days of purchase.",
        status: "ANSWERED",
        abstained: false,
        conversation_id: "conversation-1",
        message_id: "message-1",
        claims: [],
        citations: [
          {
            document_id: "doc-123",
            chunk_id: "chunk-1",
            filename: "Expense policy.pdf",
            page_number: 4,
            text: "Submit expense reports within 30 days of purchase.",
          },
        ],
      };
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: `event: answer\ndata: ${JSON.stringify(answer)}\n\n`,
      });
    } else if (pathname === "/messages/message-1/feedback") {
      await route.fulfill({ status: 204, body: "" });
    } else {
      await route.fulfill({ status: 200, json: { items: [] } });
    }
  });
  await page.goto("/login");
  await page.getByLabel("Work email").fill("person@example.com");
  await page.getByLabel("Password").fill("a-very-secure-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await page.locator("input[type=file]").setInputFiles({
    name: "Expense policy.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 test"),
  });
  await expect(page.getByText("Expense policy.pdf").first()).toBeVisible();
  await expect(page.locator(".document-row .status-indexed")).toContainText("Ready", {
    timeout: 5000,
  });
  await page.getByRole("link", { name: "AI workspace" }).click();
  await expect(page.getByText("Expense policy.pdf").first()).toBeVisible();
  await page.getByLabel("Ask your documents").fill("When are expense reports due?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText("Supported answer")).toBeVisible();
  await expect(
    page.getByText("Expense reports are due within 30 days of purchase."),
  ).toBeVisible();
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: "Copy" }).click();
  await expect(page.getByText("Copied", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Helpful answer", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Helpful answer", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: /Expense policy\.pdf · page 4/ }).click();
  await expect(page.getByText("Source evidence")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Expense policy.pdf" })).toBeVisible();
  await expect(page.getByText(/Page 4/)).toBeVisible();
});

test("protected workspace pages redirect unauthenticated visitors", async ({ page }) => {
  await page.goto("/workspace/documents");
  await expect(page).toHaveURL(/\/login\?next=%2Fworkspace%2Fdocuments/);
});

test("workspace chat adapts to a narrow mobile viewport", async ({ page, context }) => {
  await context.addCookies([
    {
      name: "dm_access",
      value: "mobile-token",
      domain: "127.0.0.1",
      path: "/",
      httpOnly: true,
      sameSite: "Lax",
    },
  ]);
  await page.route("**/api/backend/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(
      "/api/backend/api/v1",
      "",
    );
    if (path === "/auth/me") {
      await route.fulfill({
        json: { id: "user-1", email: "person@example.com", is_active: true },
      });
    } else if (path === "/workspaces") {
      await route.fulfill({ json: [{ id: "workspace-1", name: "Research team" }] });
    } else {
      await route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/workspace/chat");
  await expect(page.getByRole("heading", { name: "AI workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "AI workspace" })).toBeVisible();
  const sidebarToggle = page.getByRole("button", { name: "Chats and sources" });
  await expect(sidebarToggle).toHaveAttribute("aria-expanded", "false");
  await sidebarToggle.click();
  await expect(page.getByRole("heading", { name: "Conversation history" })).toBeVisible();
  await sidebarToggle.click();
  await expect(page.getByRole("heading", { name: "Conversation history" })).toBeHidden();
  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});

test("usage page shows workspace token and latency aggregates", async ({
  page,
  context,
}) => {
  await context.addCookies([
    {
      name: "dm_access",
      value: "usage-token",
      domain: "127.0.0.1",
      path: "/",
      httpOnly: true,
      sameSite: "Lax",
    },
  ]);
  await page.route("**/api/backend/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(
      "/api/backend/api/v1",
      "",
    );
    if (path === "/auth/me") {
      await route.fulfill({
        json: { id: "user-1", email: "person@example.com", is_active: true },
      });
    } else if (path === "/workspaces") {
      await route.fulfill({ json: [{ id: "workspace-1", name: "Research team" }] });
    } else if (path === "/usage") {
      await route.fulfill({
        json: {
          request_count: 1,
          input_tokens: 2000,
          output_tokens: 500,
          embedding_tokens: 100,
          estimated_cost_usd: 0.042,
          p50_latency_ms: 120,
          p95_latency_ms: 300,
          p99_latency_ms: 450,
        },
      });
    } else {
      await route.fulfill({ json: { items: [] } });
    }
  });
  await page.goto("/workspace/usage");
  await expect(page.getByRole("heading", { name: "Usage" })).toBeVisible();
  await expect(
    page.getByText(/2,000 input · 500 output · 100 embedding tokens/),
  ).toBeVisible();
  await expect(page.getByText(/Latency p50\/p95\/p99: 120\/300\/450 ms/)).toBeVisible();
  await expect(page.getByText("Estimated cost: $0.042000")).toBeVisible();
});
