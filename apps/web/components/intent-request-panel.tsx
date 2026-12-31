"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import type { components } from "@/lib/api.generated";
import { ApiResponseError, createApiClient, InvalidApiResponse } from "@/lib/api-client";

type IntentResponse = components["schemas"]["IntentResponse"];

type PanelState =
  | { status: "empty" }
  | { status: "loading" }
  | { status: "ready"; result: IntentResponse }
  | { status: "error"; message: string; retryable: boolean; invalid?: boolean };

type DatabaseReadiness =
  | { status: "checking" | "ready" }
  | { status: "unavailable"; requestId?: string };

const apiClient = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_API_BASE_URL,
});

const maxLength = 600;
const timeoutMs = 40_000;

function failure(error: unknown): Extract<PanelState, { status: "error" }> {
  if (error instanceof ApiResponseError) {
    if (error.status === 422 || error.status === 400) {
      return {
        status: "error",
        retryable: false,
        invalid: true,
        message: "Hãy kiểm tra lại nội dung, số tiền và đơn vị rồi chỉnh sửa trước khi gửi.",
      };
    }
    return {
      status: "error",
      retryable: error.retryable,
      message: error.retryable
        ? "Dịch vụ đang bận. Bạn có thể thử lại sau ít phút."
        : "Chưa thể phân tích nhu cầu lúc này. Bạn vẫn có thể xem danh mục mẫu.",
    };
  }
  return {
    status: "error",
    retryable: true,
    message:
      error instanceof InvalidApiResponse
        ? "Không đọc được kết quả phân tích. Vui lòng thử lại."
        : "Chưa kết nối được với dịch vụ. Hãy kiểm tra kết nối rồi thử lại.",
  };
}

export function IntentRequestPanel() {
  const [text, setText] = useState("");
  const [state, setState] = useState<PanelState>({ status: "empty" });
  const [databaseReadiness, setDatabaseReadiness] = useState<DatabaseReadiness>({
    status: "checking",
  });
  const input = useRef<HTMLTextAreaElement>(null);
  const activeController = useRef<AbortController | null>(null);
  const length = Array.from(text).length;
  const tooLong = length > maxLength;
  const loading = state.status === "loading";
  const failed = state.status === "error";
  const hasQuestion = Boolean(text.trim()) && !tooLong;
  const canSubmit = hasQuestion && !loading && (!failed || state.retryable);

  useEffect(() => {
    let stopped = false;
    let active: AbortController | null = null;

    async function checkReadiness() {
      if (active) return;
      const controller = new AbortController();
      active = controller;
      const timer = window.setTimeout(() => controller.abort(), 7_000);
      try {
        const response = await fetch("/api/v1/health/ready", {
          cache: "no-store",
          signal: controller.signal,
        });
        const payload: unknown = await response.json();
        const ready =
          typeof payload === "object" &&
          payload !== null &&
          "ready" in payload &&
          payload.ready === true;
        const requestId =
          typeof payload === "object" &&
          payload !== null &&
          "request_id" in payload &&
          typeof payload.request_id === "string" &&
          /^[0-9a-f]{32}$/i.test(payload.request_id)
            ? payload.request_id.toLowerCase()
            : undefined;
        if (!stopped && !controller.signal.aborted) {
          setDatabaseReadiness(
            response.ok && ready ? { status: "ready" } : { status: "unavailable", requestId },
          );
        }
      } catch {
        if (!stopped && !controller.signal.aborted) setDatabaseReadiness({ status: "unavailable" });
      } finally {
        window.clearTimeout(timer);
        if (active === controller) active = null;
      }
    }

    void checkReadiness();
    const interval = window.setInterval(() => void checkReadiness(), 5_000);
    return () => {
      stopped = true;
      window.clearInterval(interval);
      active?.abort();
    };
  }, []);

  useEffect(() => {
    function leavePage() {
      if (!activeController.current) return;
      activeController.current.abort();
      activeController.current = null;
      setState({ status: "empty" });
    }
    window.addEventListener("pagehide", leavePage);
    return () => {
      window.removeEventListener("pagehide", leavePage);
      activeController.current?.abort();
    };
  }, []);

  function editQuestion(value: string) {
    activeController.current?.abort();
    activeController.current = null;
    setText(value);
    setState({ status: "empty" });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit || activeController.current) return;

    const form = event.currentTarget;
    const controller = new AbortController();
    activeController.current = controller;
    setState({ status: "loading" });
    const timer = window.setTimeout(() => {
      if (activeController.current !== controller || controller.signal.aborted) return;
      controller.abort();
      activeController.current = null;
      setState({
        status: "error",
        retryable: true,
        message: "Phân tích mất quá lâu. Bạn có thể thử lại.",
      });
    }, timeoutMs);
    controller.signal.addEventListener("abort", () => window.clearTimeout(timer), { once: true });

    try {
      const result = await apiClient.parseIntent({ text: text.trim() }, controller.signal);
      if (!controller.signal.aborted && activeController.current === controller) {
        setState({ status: "ready", result });
      }
    } catch (error) {
      if (!controller.signal.aborted && activeController.current === controller) {
        const problem = failure(error);
        setState(problem);
        // Do not steal focus if the user has already moved away from this form.
        if (problem.invalid && form.contains(document.activeElement)) input.current?.focus();
      }
    } finally {
      window.clearTimeout(timer);
      if (activeController.current === controller) activeController.current = null;
    }
  }

  return (
    <section className="content-panel intent-panel" aria-labelledby="intent-title">
      <h2 id="intent-title">Bạn đang tìm thiết bị nào?</h2>
      <p className="panel-copy" id="intent-help">
        Bạn có thể viết “Laptop học lập trình, RAM 16 GB, giá dưới 20 triệu”.
      </p>
      <div className="db-readiness" aria-live="polite" aria-atomic="true">
        <span>Trạng thái cơ sở dữ liệu: </span>
        <strong>
          {databaseReadiness.status === "checking"
            ? "Đang kiểm tra"
            : databaseReadiness.status === "ready"
              ? "Sẵn sàng"
              : "Tạm thời không kết nối"}
        </strong>
        {databaseReadiness.status === "unavailable" && (
          <span>
            {databaseReadiness.requestId && (
              <>
                {" · Mã tra cứu: "}
                <code>{databaseReadiness.requestId}</code>.
              </>
            )}{" "}
            Danh mục mẫu vẫn dùng được. Trang sẽ tự kiểm tra lại.
          </span>
        )}
      </div>

      <form className="intent-form" onSubmit={handleSubmit}>
        <div className="intent-label">
          <label htmlFor="intent-text">Nhu cầu của bạn</label>
          <span id="intent-count">
            {length}/{maxLength} ký tự
          </span>
        </div>
        <textarea
          ref={input}
          autoComplete="off"
          className="intent-input"
          id="intent-text"
          onChange={(event) => editQuestion(event.currentTarget.value)}
          placeholder="Mô tả loại máy, mục đích và ngân sách nếu có"
          rows={3}
          aria-describedby="intent-help intent-count intent-error"
          aria-invalid={tooLong || (failed && state.invalid)}
          value={text}
        />
        <div className="intent-actions">
          <button
            className="intent-submit"
            disabled={!hasQuestion}
            aria-disabled={!canSubmit}
            onKeyDown={(event) => {
              if (event.repeat && event.key === "Enter") event.preventDefault();
            }}
            type="submit"
          >
            {loading ? "Đang gửi…" : failed && state.retryable ? "Thử lại" : "Phân tích nhu cầu"}
          </button>
        </div>
      </form>

      <output className="intent-status" htmlFor="intent-text" aria-live="polite" aria-atomic="true">
        {state.status === "empty" &&
          !text.trim() &&
          !tooLong &&
          "Chưa có yêu cầu nào. Nhập nhu cầu ở trên để bắt đầu."}
        {loading && "Đang phân tích nhu cầu của bạn…"}
        {state.status === "ready" && (
          <>
            <strong>Đã nhận nhu cầu.</strong>
            {state.result.question && <span>{state.result.question}</span>}
            {state.result.warning && (
              <span>Đang dùng phân tích cơ bản. Hãy kiểm tra lại các điều kiện.</span>
            )}
          </>
        )}
      </output>
      <div className="intent-status intent-status-error" id="intent-error" role="alert">
        {tooLong
          ? "Nội dung vượt quá 600 ký tự. Hãy rút gọn trước khi gửi."
          : failed && state.message}
      </div>
    </section>
  );
}
