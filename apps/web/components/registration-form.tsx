"use client";

import { type FormEvent, useState } from "react";

type FieldErrors = { email?: string; password?: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isRegistrationResponse(value: unknown) {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value.id) &&
    typeof value.email === "string" &&
    value.role === "buyer" &&
    typeof value.created_at === "string" &&
    Number.isFinite(Date.parse(value.created_at))
  );
}

function fieldMessage(code: unknown) {
  if (code === "REQUIRED") return "Trường này là bắt buộc.";
  return "Thông tin chưa hợp lệ. Vui lòng kiểm tra lại.";
}

function readApiError(payload: unknown): { fields: FieldErrors; message: string } {
  const error = isRecord(payload) && isRecord(payload.error) ? payload.error : undefined;
  const fields: FieldErrors = {};
  if (error && Array.isArray(error.fields)) {
    for (const item of error.fields) {
      if (!isRecord(item)) continue;
      if (item.path === "/email") fields.email = fieldMessage(item.code);
      if (item.path === "/password") fields.password = fieldMessage(item.code);
    }
  }
  if (error?.code === "EMAIL_EXISTS") {
    fields.email = "Email này đã được đăng ký. Hãy dùng email khác.";
  }
  const message =
    error?.code === "DATABASE_UNAVAILABLE"
      ? "Dịch vụ đăng ký đang tạm thời không khả dụng. Hãy thử lại sau."
      : "Chưa thể tạo tài khoản. Hãy kiểm tra thông tin rồi thử lại.";
  return { fields, message };
}

export function RegistrationForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [status, setStatus] = useState("");
  const [statusIsError, setStatusIsError] = useState(false);
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFieldErrors({});
    setStatus("");
    setStatusIsError(false);
    setPending(true);
    try {
      const response = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { accept: "application/json", "content-type": "application/json" },
        body: JSON.stringify({ email, password }),
        cache: "no-store",
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const result = readApiError(payload);
        setFieldErrors(result.fields);
        setStatus(result.message);
        setStatusIsError(true);
        return;
      }
      if (response.status !== 201 || !isRegistrationResponse(payload)) {
        setStatus("Phản hồi đăng ký không hợp lệ. Email và mật khẩu vẫn được giữ để bạn thử lại.");
        setStatusIsError(true);
        return;
      }
      setCreated(true);
      setPassword("");
      setStatus("Tài khoản đã được tạo. Bạn có thể tiếp tục xem danh mục thiết bị.");
    } catch {
      setStatus("Không kết nối được dịch vụ. Email và mật khẩu vẫn được giữ để bạn thử lại.");
      setStatusIsError(true);
    } finally {
      setPending(false);
    }
  }

  return (
    <form className="account-form" onSubmit={submit} noValidate>
      <div className="account-field">
        <label htmlFor="register-email">Email</label>
        <input
          autoComplete="email"
          autoCapitalize="none"
          id="register-email"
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
          aria-describedby={fieldErrors.email ? "register-email-error" : undefined}
          disabled={pending || created}
        />
        {fieldErrors.email && (
          <p className="field-error" id="register-email-error">
            {fieldErrors.email}
          </p>
        )}
      </div>

      <div className="account-field">
        <label htmlFor="register-password">Mật khẩu</label>
        <input
          autoComplete="new-password"
          id="register-password"
          name="password"
          type="password"
          required
          value={password}
          onChange={(event) => {
            setPassword(event.target.value);
            setFieldErrors((current) => ({ ...current, password: undefined }));
          }}
          aria-invalid={Boolean(fieldErrors.password)}
          aria-describedby={fieldErrors.password ? "register-password-error" : undefined}
          disabled={pending || created}
        />
        {fieldErrors.password && (
          <p className="field-error" id="register-password-error">
            {fieldErrors.password}
          </p>
        )}
      </div>

      <button className="account-submit" type="submit" disabled={pending || created}>
        {pending ? "Đang tạo tài khoản…" : created ? "Đã tạo tài khoản" : "Tạo tài khoản"}
      </button>
      <output
        className={`account-status${statusIsError ? " account-status-error" : ""}`}
        aria-live={statusIsError ? "assertive" : "polite"}
      >
        {status}
      </output>
      {created && (
        <a className="primary-link" href="/#catalog">
          Tiếp tục xem danh mục
        </a>
      )}
    </form>
  );
}
