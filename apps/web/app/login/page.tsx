import { LoginForm } from "@/components/login-form";
import { safeReturnTo } from "@/lib/safe-return-to";

type LoginSearchParams = Promise<{ next?: string | string[] }>;

export default async function LoginPage({ searchParams }: { searchParams: LoginSearchParams }) {
  const params = await searchParams;
  const redirectTo = safeReturnTo(params.next);

  return (
    <main className="wrap account-page" id="main-content" tabIndex={-1}>
      <section className="content-panel account-panel" aria-labelledby="login-title">
        <p className="eyebrow">Màn hình tài khoản</p>
        <h1 id="login-title">Đăng nhập IntentShop</h1>
        <p className="panel-copy">Đăng nhập để tiếp tục đến trang bạn vừa mở.</p>
        <LoginForm redirectTo={redirectTo} />
      </section>
    </main>
  );
}
