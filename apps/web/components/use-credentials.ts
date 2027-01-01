"use client";

import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { onSessionChange } from "@/lib/session-change";

type FieldErrors = { email?: string; password?: string };

export function isAuthUnavailable(code: unknown) {
  return (
    code === "DEPENDENCY_UNAVAILABLE" ||
    code === "DATABASE_UNAVAILABLE" ||
    code === "SERVICE_UNAVAILABLE"
  );
}

export function useCredentials() {
  const [ready, setReady] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    // Clear the DOM before a history snapshot can retain filled fields.
    const reset = () => {
      request.current?.abort();
      request.current = null;
      flushSync(() => {
        setEmail("");
        setPassword("");
        setFieldErrors({});
        setStatus("");
        setPending(false);
        setCreated(false);
      });
    };
    const unsubscribe = onSessionChange(reset);
    window.addEventListener("pagehide", reset);
    setReady(true);
    return () => {
      request.current?.abort();
      unsubscribe();
      window.removeEventListener("pagehide", reset);
    };
  }, []);

  async function submitCredentials(
    operation: "register" | "login",
    handleResponse: (response: Response, payload: unknown) => void,
  ) {
    if (!ready || created || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setStatus("");
    setFieldErrors({});
    try {
      const response = await fetch(`/api/v1/auth/${operation}`, {
        method: "POST",
        headers: { accept: "application/json", "content-type": "application/json" },
        body: JSON.stringify({ email, password }),
        cache: "no-store",
        signal: controller.signal,
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!controller.signal.aborted) handleResponse(response, payload);
    } catch {
      if (!controller.signal.aborted) {
        setStatus("Không kết nối được dịch vụ. Email và mật khẩu vẫn được giữ để bạn thử lại.");
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPending(false);
      }
    }
  }

  return {
    email,
    setEmail,
    password,
    setPassword,
    fieldErrors,
    setFieldErrors,
    status,
    setStatus,
    pending,
    created,
    setCreated,
    disabled: !ready || pending || created,
    submitCredentials,
  };
}
