"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

type Profile = { id: string; email: string; role: "buyer" | "admin" };

type ViewState = "checking" | "ready" | "error";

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

  const refreshProfile = useCallback(async () => {
    activeRequest.current?.abort();
    const request = new AbortController();
    activeRequest.current = request;
    setProfile(null);
    setMessage("");
    setAdminMessage("");
    setView("checking");
    try {
      const response = await fetch("/api/v1/me", {
        cache: "no-store",
        signal: request.signal,
      });
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (response.status === 401) {
        setView("checking");
        router.replace("/login?next=%2Faccount");
        return;
      }
      const payload: unknown = await response.json().catch(() => null);
      if (activeRequest.current !== request || request.signal.aborted) return;
      if (!response.ok || !isProfile(payload)) {
        setMessage("Chưa tải được hồ sơ. Bạn có thể thử lại.");
        setView("error");
        return;
      }
      setProfile(payload);
      setView("ready");
    } catch {
      if (activeRequest.current !== request || request.signal.aborted) return;
      setMessage("Không kết nối được dịch vụ tài khoản. Hãy thử lại.");
      setView("error");
    }
  }, [router]);

  useEffect(() => {
    const revalidate = () => void refreshProfile();
    void refreshProfile();
    window.addEventListener("pageshow", revalidate);
    window.addEventListener("popstate", revalidate);
    return () => {
      activeRequest.current?.abort();
      window.removeEventListener("pageshow", revalidate);
      window.removeEventListener("popstate", revalidate);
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
      if (response.status !== 204) {
        setMessage("Chưa thể đăng xuất. Hồ sơ vẫn được giữ; hãy thử lại.");
        return;
      }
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
    setAdminPending(true);
    setAdminMessage("");
    try {
      const response = await fetch("/api/v1/admin/access-check", { cache: "no-store" });
      const payload: unknown = await response.json().catch(() => null);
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
        setProfile(null);
        setView("checking");
        router.replace("/login?next=%2Faccount");
      } else {
        setAdminMessage("Quyền quản trị chưa được xác nhận.");
      }
    } catch {
      setAdminMessage("Không kết nối được dịch vụ quản trị.");
    } finally {
      setAdminPending(false);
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
