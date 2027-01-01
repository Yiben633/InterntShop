import { AccountPanel } from "@/components/account-panel";

export const dynamic = "force-dynamic";

export default function AccountPage() {
  return (
    <main className="wrap account-page" id="main-content" tabIndex={-1}>
      <section className="content-panel account-panel" aria-labelledby="account-title">
        <p className="eyebrow">Màn hình tài khoản</p>
        <h1 id="account-title">Hồ sơ của bạn</h1>
        <AccountPanel />
      </section>
    </main>
  );
}
