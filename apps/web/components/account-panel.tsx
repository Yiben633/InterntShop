"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { announceSessionChange, SESSION_CHANGE_STORAGE_KEY } from "@/lib/session-change";

type Profile = { id: string; email: string; role: "buyer" | "admin" };

type ViewState = "checking" | "ready" | "error" | "expired";

function isProfile(value: unknown): value is Profile {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const profile = value as Record<string, unknown>;
  return (
    typeof profile.id === "string" &&
    typeof profile.email === "string" &&
    (profile.role === "buyer" || profile.role === "admin")
  );
}

export function AccountPanel() {
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [view, setView] = useState<ViewState>("checking");
  const [message, setMessage] = useState("");
  const [logoutPending, setLogoutPending] = useState(false);
  const [adminPending, setAdminPending] = useState(false);
  const [adminMessage, setAdminMessage] = useState("");
  const activeRequest = useRef<AbortController | null>(null);
  const adminRequest = useRef<AbortController | null>(null);
  const hadActiveSession = useRef(false);

  const showExpired = useCallback(
    (message = "Phiên đăng nhập đã hết hạn. Đăng nhập lại để tiếp tục.") => {
      adminRequest.current?.abort();
      adminRequest.current = null;
      setAdminPending(false);
      setProfile(null);
      setAdminMessage("");
      setMessage(message);
      setView("expired");
    },
    [],
  );

  const refreshProfile = useCallback(async () => {
    activeRequest.current?.abort();
    adminRequest.current?.abort();
    adminRequest.current = null;
    const request = new AbortController();
    activeRequest.current = request;
    setProfile(null);
    setMessage("");
    setAdminMessage("");
    setAdminPending(false);
    setView("checking");
    try {
      const response = await fetch("/api/v1/me", {
        cache: "no-store",
        signal: request.signal,
      });
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (response.status === 401) {
        if (hadActiveSession.current) {
          showExpired();
        } else {
          router.replace("/login?next=%2Faccount");
        }
        return;
      }
      const payload: unknown = await response.json().catch(() => null);
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (!response.ok || !isProfile(payload)) {
        setMessage("Chưa tải được hồ sơ. Bạn có thể thử lại.");
        setView("error");
        return;
      }
      hadActiveSession.current = true;
      setProfile(payload);
      setView("ready");
    } catch {
      if (activeRequest.current !== request || request.signal.aborted) return;
      setMessage("Không kết nối được dịch vụ tài khoản. Hãy thử lại.");
      setView("error");
    }
  }, [router, showExpired]);

  useEffect(() => {
    const revalidate = () => void refreshProfile();
    const handleSessionChange = (event: StorageEvent) => {
      if (event.key === SESSION_CHANGE_STORAGE_KEY) revalidate();
    };
    void refreshProfile();
    window.addEventListener("pageshow", revalidate);
    window.addEventListener("popstate", revalidate);
    window.addEventListener("storage", handleSessionChange);
    return () => {
      activeRequest.current?.abort();
      adminRequest.current?.abort();
      window.removeEventListener("pageshow", revalidate);
      window.removeEventListener("popstate", revalidate);
      window.removeEventListener("storage", handleSessionChange);
    };
  }, [refreshProfile]);

  async function logout() {
    setLogoutPending(true);
    setMessage("");
    try {
      const response = await fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { accept: "application/json" },
        cache: "no-store",
      });
      if (response.status === 401) {
        showExpired(
          "Phiên đăng nhập đã hết hạn. Thao tác vừa thử chưa được gửi lại. Đăng nhập lại để tiếp tục.",
        );
        return;
      }
      if (response.status !== 204) {
        setMessage("Chưa thể đăng xuất. Hồ sơ vẫn được giữ; hãy thử lại.");
        return;
      }
      announceSessionChange();
      setProfile(null);
      setView("checking");
      router.push("/login?next=%2Faccount");
    } catch {
      setMessage("Không kết nối được dịch vụ. Bạn vẫn đang đăng nhập.");
    } finally {
      setLogoutPending(false);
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
    return <output className="account-status">Đang kiểm tra phiên đăng nhập…</output>;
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
      {message && (
        <output className="account-status account-status-error" aria-live="assertive">
          {message}
        </output>
      )}
      <button className="account-submit" type="button" onClick={logout} disabled={logoutPending}>
        {logoutPending ? "Đang đăng xuất…" : "Đăng xuất"}
      </button>
    </div>
  );
}
