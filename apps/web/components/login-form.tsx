"use client";

import type { FormEvent } from "react";
import { useCredentials } from "@/components/use-credentials";
import { announceSessionChange } from "@/lib/session-change";

type FieldErrors = { email?: string; password?: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readError(payload: unknown): { fields: FieldErrors; message: string } {
  const error = isRecord(payload) && isRecord(payload.error) ? payload.error : undefined;
  const fields: FieldErrors = {};
  if (error && Array.isArray(error.fields)) {
    for (const item of error.fields) {
      if (!isRecord(item)) continue;
      if (item.path === "/email") fields.email = "Email chưa hợp lệ.";
      if (item.path === "/password") fields.password = "Mật khẩu chưa hợp lệ.";
    }
  }

  if (error?.code === "INVALID_CREDENTIALS") {
    return { fields, message: "Email hoặc mật khẩu chưa đúng." };
  }
  if (error?.code === "RATE_LIMITED") {
    return { fields, message: "Bạn đã thử đăng nhập nhiều lần. Hãy đợi rồi thử lại." };
  }
  if (error?.code === "DATABASE_UNAVAILABLE" || error?.code === "SERVICE_UNAVAILABLE") {
    return { fields, message: "Dịch vụ đăng nhập đang tạm thời không khả dụng. Hãy thử lại sau." };
  }
  return { fields, message: "Chưa thể đăng nhập. Hãy kiểm tra thông tin rồi thử lại." };
}

export function LoginForm({ redirectTo }: { redirectTo: string }) {
  const {
    email,
    setEmail,
    password,
    setPassword,
    fieldErrors,
    setFieldErrors,
    status,
    setStatus,
    pending,
    disabled,
    submitCredentials,
  } = useCredentials();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitCredentials("login", (response, payload) => {
      if (!response.ok) {
        const result = readError(payload);
        setFieldErrors(result.fields);
        setStatus(result.message);
        return;
      }
      if (response.status !== 200 || !isRecord(payload) || payload.authenticated !== true) {
        setStatus("Phản hồi đăng nhập không hợp lệ. Hãy thử lại.");
        return;
      }
      setEmail("");
      setPassword("");
      announceSessionChange();
      window.location.replace(redirectTo);
    });
  }

  return (
    <form className="account-form" method="post" onSubmit={submit} noValidate>
      <noscript>Bật JavaScript để đăng nhập.</noscript>
      <div className="account-field">
        <label htmlFor="login-email">Email</label>
        <input
          autoComplete="username"
          autoCapitalize="none"
          id="login-email"
          name="email"
          type="email"
          inputMode="email"
          maxLength={254}
          required
          value={email}
          onChange={(event) => {
            setEmail(event.target.value);
            setFieldErrors((current) => ({ ...current, email: undefined }));
          }}
          aria-invalid={Boolean(fieldErrors.email)}
          aria-describedby={fieldErrors.email ? "login-email-error" : undefined}
          disabled={disabled}
        />
        {fieldErrors.email && (
          <p className="field-error" id="login-email-error">
            {fieldErrors.email}
          </p>
        )}
      </div>

      <div className="account-field">
        <label htmlFor="login-password">Mật khẩu</label>
        <input
          autoComplete="current-password"
          id="login-password"
          name="password"
          type="password"
          required
          value={password}
          onChange={(event) => {
            setPassword(event.target.value);
            setFieldErrors((current) => ({ ...current, password: undefined }));
          }}
          aria-invalid={Boolean(fieldErrors.password)}
          aria-describedby={fieldErrors.password ? "login-password-error" : undefined}
          disabled={disabled}
        />
        {fieldErrors.password && (
          <p className="field-error" id="login-password-error">
            {fieldErrors.password}
          </p>
        )}
      </div>

      <button className="account-submit" type="submit" disabled={disabled}>
        {pending ? "Đang đăng nhập…" : "Đăng nhập"}
      </button>
      <output
        className={`account-status${status ? " account-status-error" : ""}`}
        aria-live={status ? "assertive" : "polite"}
      >
        {status}
      </output>
      <p className="account-switch">
        Chưa có tài khoản? <a href="/register">Tạo tài khoản</a>
      </p>
    </form>
  );
}
