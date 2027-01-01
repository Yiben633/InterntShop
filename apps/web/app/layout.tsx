import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "IntentShop · Chọn máy hợp nhu cầu",
  description: "Khung mua sắm IntentShop giúp bạn tìm thiết bị phù hợp với nhu cầu.",
};

export const viewport: Viewport = {
  themeColor: "#f5f7f4",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: ReactNode;
}>) {
  return (
    <html lang="vi">
      <body>
        <a className="skip-link" href="#main-content">
          Bỏ qua điều hướng
        </a>

        <header className="topbar" id="top">
          <div className="wrap topbar-inner">
            <a className="brand" href="#top" aria-label="IntentShop, về đầu trang">
              Intent<span>Shop</span>
            </a>
            <nav className="main-nav" aria-label="Điều hướng chính">
              <a href="/#catalog">Danh mục</a>
              <a href="/#how-it-works">Cách hoạt động</a>
              <a href="/account">Tài khoản</a>
              <a href="/login">Đăng nhập</a>
              <a href="/register">Tạo tài khoản</a>
            </nav>
          </div>
        </header>

        {children}

        <footer className="site-footer">
          <div className="wrap footer-inner">
            <span>IntentShop</span>
            <a href="#top">Về đầu trang ↑</a>
          </div>
        </footer>
      </body>
    </html>
  );
}
