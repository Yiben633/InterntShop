"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiResponseError, createApiClient } from "@/lib/api-client";
import type { components } from "@/lib/api.generated";

type IntentResponse = components["schemas"]["IntentResponse"];

type PanelState =
  | { status: "empty" }
  | { status: "loading" }
  | { status: "ready"; result: IntentResponse }
  | { status: "error"; message: string };

const apiClient = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_API_BASE_URL,
});

function errorMessage(error: unknown): string {
  if (error instanceof ApiResponseError) {
    const payload = error.payload as { error?: { message?: unknown } } | null;
    if (typeof payload?.error?.message === "string") {
      return payload.error.message;
    }
    return `Máy chủ trả về lỗi ${error.status}. Bạn có thể thử lại.`;
  }
  return "Chưa kết nối được với dịch vụ. Hãy kiểm tra kết nối rồi thử lại.";
}

export function IntentRequestPanel() {
  const [text, setText] = useState("");
  const [state, setState] = useState<PanelState>({ status: "empty" });
  const activeController = useRef<AbortController | null>(null);
  const requestInFlight = useRef(false);

  useEffect(() => {
    return () => activeController.current?.abort();
  }, []);

  async function submitRequest(value: string) {
    const question = value.trim();
    if (!question) {
      setState({ status: "empty" });
      return;
    }
    if (requestInFlight.current) {
      return;
    }

    const controller = new AbortController();
    activeController.current = controller;
    requestInFlight.current = true;
    setState({ status: "loading" });

    try {
      const result = await apiClient.parseIntent({ text: question }, controller.signal);
      if (!controller.signal.aborted && activeController.current === controller) {
        setState({ status: "ready", result });
      }
    } catch (error) {
      if (!controller.signal.aborted && activeController.current === controller) {
        setState({ status: "error", message: errorMessage(error) });
      }
    } finally {
      if (activeController.current === controller) {
        activeController.current = null;
        requestInFlight.current = false;
      }
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitRequest(text);
  }

  return (
    <section className="content-panel intent-panel" aria-labelledby="intent-title">
      <p className="eyebrow">Thử hiểu nhu cầu</p>
      <h2 id="intent-title">Bạn đang tìm thiết bị nào?</h2>
      <p className="panel-copy" id="intent-help">
        Viết nhu cầu bằng tiếng Việt. Ví dụ: laptop học lập trình, RAM 16 GB, giá dưới 20 triệu.
      </p>

      <form className="intent-form" onSubmit={handleSubmit}>
        <label className="intent-label" htmlFor="intent-text">
          Nhu cầu của bạn
        </label>
        <textarea
          autoComplete="off"
          className="intent-input"
          id="intent-text"
          maxLength={600}
          onChange={(event) => setText(event.currentTarget.value)}
          placeholder="Mô tả loại máy, mục đích và ngân sách nếu có"
          rows={3}
          aria-describedby="intent-help"
          value={text}
        />
        <div className="intent-actions">
          <button className="intent-submit" disabled={!text.trim() || state.status === "loading"} type="submit">
            {state.status === "loading" ? "Đang gửi…" : "Phân tích nhu cầu"}
          </button>
        </div>
      </form>

      {state.status === "empty" && (
        <p className="intent-status" role="status" aria-live="polite">
          Chưa có yêu cầu nào. Nhập nhu cầu ở trên để bắt đầu.
        </p>
      )}

      {state.status === "loading" && (
        <p className="intent-status" role="status" aria-live="polite">
          Đang phân tích nhu cầu của bạn…
        </p>
      )}

      {state.status === "ready" && (
        <div className="intent-status intent-status-ready" role="status" aria-live="polite">
          <strong>Đã nhận nhu cầu.</strong>
          <span> Chế độ xử lý: {state.result.mode}.</span>
          {state.result.question && <p>{state.result.question}</p>}
          {state.result.warning && <p>{state.result.warning}</p>}
        </div>
      )}

      {state.status === "error" && (
        <div className="intent-status intent-status-error" role="alert" aria-live="assertive">
          <p>{state.message}</p>
          <button
            className="retry-button"
            onClick={() => void submitRequest(text)}
            type="button"
          >
            Thử lại
          </button>
        </div>
      )}
    </section>
  );
}
