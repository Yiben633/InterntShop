import { RegistrationForm } from "@/components/registration-form";

export default function RegisterPage() {
  return (
    <main className="wrap account-page" id="main-content" tabIndex={-1}>
      <section className="content-panel account-panel" aria-labelledby="register-title">
        <p className="eyebrow">Màn hình tài khoản</p>
        <h1 id="register-title">Tạo tài khoản IntentShop</h1>
        <p className="panel-copy">
          Dùng email của bạn để tạo tài khoản mua sắm. Tài khoản đăng ký mới có quyền người mua.
        </p>
        <RegistrationForm />
      </section>
    </main>
  );
}
