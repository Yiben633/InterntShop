"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { announceSessionChange, onSessionChange } from "@/lib/session-change";

type Profile = { id: string; email: string; role: "buyer" | "admin" };

type ViewState = "checking" | "ready" | "error" | "expired";

function isProfile(value: unknown): value is Profile {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const profile = value as Record<string, unknown>;
  return (
    typeof profile.id === "string" &&
    /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(profile.id) &&
    typeof profile.email === "string" &&
    profile.email.trim().length > 0 &&
    (profile.role === "buyer" || profile.role === "admin")
  );
}

export function AccountPanel() {
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [view, setView] = useState<ViewState>("checking");
  const [message, setMessage] = useState("");
  const [adminPending, setAdminPending] = useState(false);
  const [adminMessage, setAdminMessage] = useState("");
  const activeRequest = useRef<AbortController | null>(null);
  const adminRequest = useRef<AbortController | null>(null);
  const logoutRequest = useRef<AbortController | null>(null);
  const lastSession = useRef<Profile["role"] | "invalidated" | null>(null);

  const invalidateSession = useCallback(() => {
    if (lastSession.current === "admin" || lastSession.current === "buyer") {
      announceSessionChange();
    }
    lastSession.current = "invalidated";
  }, []);

  const clearProfile = useCallback(() => {
    activeRequest.current?.abort();
    adminRequest.current?.abort();
    adminRequest.current = null;
    setAdminPending(false);
    setProfile(null);
    setAdminMessage("");
    setMessage("");
    setView("checking");
  }, []);

  const showExpired = useCallback(
    (message = "Phiên đăng nhập đã hết hạn. Đăng nhập lại để tiếp tục.") => {
      clearProfile();
      invalidateSession();
      setMessage(message);
      setView("expired");
    },
    [clearProfile, invalidateSession],
  );

  const refreshProfile = useCallback(async () => {
    if (logoutRequest.current) return;
    clearProfile();
    // A background tab may receive session changes after visibilitychange cleared it.
    // Wait for the foreground event before reading any private data again.
    if (document.hidden) return;
    const request = new AbortController();
    activeRequest.current = request;
    try {
      const response = await fetch("/api/v1/me", {
        cache: "no-store",
        signal: request.signal,
      });
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (response.status === 401) {
        if (lastSession.current !== null) {
          showExpired();
        } else {
          router.replace("/login?next=%2Faccount");
        }
        return;
      }
      const payload: unknown = await response.json().catch(() => null);
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (response.status !== 200 || !isProfile(payload)) {
        setMessage("Chưa tải được hồ sơ. Bạn có thể thử lại.");
        setView("error");
        return;
      }
      if (lastSession.current !== payload.role) invalidateSession();
      lastSession.current = payload.role;
      setProfile(payload);
      setView("ready");
    } catch {
      if (activeRequest.current !== request || request.signal.aborted) return;
      setMessage("Không kết nối được dịch vụ tài khoản. Hãy thử lại.");
      setView("error");
    }
  }, [clearProfile, invalidateSession, router, showExpired]);

  useEffect(() => {
    const revalidate = () => flushSync(() => void refreshProfile());
    const restore = (event: PageTransitionEvent) => {
      if (event.persisted) revalidate();
    };
    const hide = () => flushSync(clearProfile);
    const visibilityChanged = () => {
      if (document.hidden) hide();
      else revalidate();
    };
    const unsubscribe = onSessionChange(() => {
      logoutRequest.current?.abort();
      logoutRequest.current = null;
      // Remember the signal even if this tab defers its read until it becomes visible.
      if (lastSession.current !== null) lastSession.current = "invalidated";
      revalidate();
    });
    void refreshProfile();
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", restore);
    document.addEventListener("visibilitychange", visibilityChanged);
    window.addEventListener("popstate", revalidate);
    return () => {
      activeRequest.current?.abort();
      adminRequest.current?.abort();
      logoutRequest.current?.abort();
      unsubscribe();
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", restore);
      document.removeEventListener("visibilitychange", visibilityChanged);
      window.removeEventListener("popstate", revalidate);
    };
  }, [clearProfile, refreshProfile]);

  async function logout() {
    if (logoutRequest.current) return;
    const request = new AbortController();
    logoutRequest.current = request;
    clearProfile();
    setMessage("Đang đăng xuất…");
    try {
      const response = await fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { accept: "application/json" },
        cache: "no-store",
        signal: request.signal,
      });
      if (request.signal.aborted) return;
      if (response.status === 401) {
        showExpired(
          "Phiên đăng nhập đã hết hạn. Thao tác vừa thử chưa được gửi lại. Đăng nhập lại để tiếp tục.",
        );
        return;
      }
      if (response.status !== 204) {
        setMessage("Chưa thể đăng xuất. Hãy kiểm tra lại phiên đăng nhập.");
        setView("error");
        return;
      }
      announceSessionChange();
      lastSession.current = null;
      router.push("/login?next=%2Faccount");
    } catch {
      if (request.signal.aborted) return;
      setMessage("Chưa xác nhận được việc đăng xuất. Hãy kiểm tra lại phiên đăng nhập.");
      setView("error");
    } finally {
      if (logoutRequest.current === request) logoutRequest.current = null;
    }
  }

  async function checkAdminAccess() {
    adminRequest.current?.abort();
    const request = new AbortController();
    adminRequest.current = request;
    setAdminPending(true);
    setAdminMessage("");
    try {
      const response = await fetch("/api/v1/admin/access-check", {
        cache: "no-store",
        signal: request.signal,
      });
      if (adminRequest.current !== request || request.signal.aborted) return;
      const payload: unknown = await response.json().catch(() => null);
      if (adminRequest.current !== request || request.signal.aborted) return;
      if (
        response.status === 200 &&
        typeof payload === "object" &&
        payload !== null &&
        "authorized" in payload &&
        payload.authorized === true &&
        "role" in payload &&
        payload.role === "admin"
      ) {
        setAdminMessage("Quyền quản trị đã được xác nhận.");
      } else if (response.status === 401) {
        showExpired();
      } else if (response.status === 403) {
        invalidateSession();
        void refreshProfile();
      } else {
        setAdminMessage("Quyền quản trị chưa được xác nhận.");
      }
    } catch {
      if (adminRequest.current === request && !request.signal.aborted) {
        setAdminMessage("Không kết nối được dịch vụ quản trị.");
      }
    } finally {
      if (adminRequest.current === request) {
        adminRequest.current = null;
        setAdminPending(false);
      }
    }
  }

  if (view === "checking") {
    return (
      <output className="account-status">{message || "Đang kiểm tra phiên đăng nhập…"}</output>
    );
  }

  if (view === "error") {
    return (
      <div className="account-form">
        <output className="account-status account-status-error" aria-live="assertive">
          {message}
        </output>
        <button className="account-submit" type="button" onClick={() => void refreshProfile()}>
          Thử lại
        </button>
      </div>
    );
  }

  if (view === "expired") {
    return (
      <div className="account-form">
        <output className="account-status account-status-error" aria-live="assertive">
          {message || "Phiên đăng nhập đã hết hạn. Đăng nhập lại để tiếp tục."}
        </output>
        <p className="panel-copy">
          Sau khi đăng nhập lại, bạn có thể tự thực hiện thao tác nếu cần.
        </p>
        <a className="primary-link" href="/login?next=%2Faccount">
          Đăng nhập lại
        </a>
      </div>
    );
  }

  if (!profile) return null;

  return (
    <div className="account-profile">
      <dl className="profile-details">
        <div>
          <dt>Email</dt>
          <dd>{profile.email}</dd>
        </div>
        <div>
          <dt>Vai trò</dt>
          <dd>{profile.role === "admin" ? "Quản trị viên" : "Người mua"}</dd>
        </div>
      </dl>

      <nav className="account-menu" aria-label="Menu tài khoản">
        <a className="account-menu-link" href="/#catalog">
          Danh mục thiết bị
        </a>
        {profile.role === "admin" && (
          <button
            className="account-menu-button"
            type="button"
            onClick={checkAdminAccess}
            disabled={adminPending}
          >
            {adminPending ? "Đang kiểm tra…" : "Kiểm tra quyền quản trị"}
          </button>
        )}
      </nav>
      {adminMessage && <output className="account-status">{adminMessage}</output>}
      <button className="account-submit" type="button" onClick={logout}>
        Đăng xuất
      </button>
    </div>
  );
}
