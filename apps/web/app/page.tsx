import {
  formatGigabytes,
  formatGrams,
  formatStorageGigabytes,
  formatVnd,
} from "@/lib/formatters";
import { IntentRequestPanel } from "@/components/intent-request-panel";

export default function HomePage() {
  return (
    <main className="wrap" id="main-content" tabIndex={-1}>
      <section className="hero" aria-labelledby="page-title">
        <p className="eyebrow">Chọn máy theo cách của bạn</p>
        <h1 id="page-title">Tìm thiết bị hợp với việc bạn làm.</h1>
        <p className="lede">
          Mô tả công việc, cấu hình và ngân sách bạn mong muốn, hoặc xem
          cách đọc giá và thông số trong danh mục mẫu.
        </p>
        <a className="primary-link" href="#catalog">
          Đi đến danh mục
          <span aria-hidden="true">↓</span>
        </a>
      </section>

      <IntentRequestPanel />

      <section className="content-panel" id="catalog" aria-labelledby="catalog-title">
        <p className="eyebrow">Danh mục cửa hàng</p>
        <h2 id="catalog-title">Giá và thông số mẫu</h2>
        <p className="panel-copy">
          Các ví dụ minh họa cách trình bày giá VND và thông số khi dữ liệu có
          đủ hoặc chưa đủ.
        </p>
        <div className="format-grid">
          <article className="format-card" aria-labelledby="price-format-title">
            <h3 id="price-format-title">Giá bằng VND</h3>
            <dl className="format-list">
              <div>
                <dt>Giá có dữ liệu</dt>
                <dd>{formatVnd(19_490_000)}</dd>
              </div>
              <div>
                <dt>Giá trị bằng 0</dt>
                <dd>{formatVnd(0)}</dd>
              </div>
              <div>
                <dt>Chưa có giá</dt>
                <dd className="unknown-value">{formatVnd(null)}</dd>
              </div>
            </dl>
          </article>

          <article className="format-card" aria-labelledby="spec-format-title">
            <h3 id="spec-format-title">Đơn vị thông số</h3>
            <dl className="format-list">
              <div>
                <dt>RAM</dt>
                <dd>{formatGigabytes(16)}</dd>
              </div>
              <div>
                <dt>SSD</dt>
                <dd>{formatStorageGigabytes(1_024)}</dd>
              </div>
              <div>
                <dt>GPU rời</dt>
                <dd>{formatGigabytes(6)}</dd>
              </div>
              <div>
                <dt>Cân nặng</dt>
                <dd>{formatGrams(2_150)}</dd>
              </div>
              <div>
                <dt>Cân nặng chưa biết</dt>
                <dd className="unknown-value">{formatGrams(null)}</dd>
              </div>
            </dl>
          </article>
        </div>
        <p className="example-note">Đây là ví dụ định dạng, chưa phải danh sách sản phẩm trực tiếp.</p>
      </section>

      <section className="info-panel" id="how-it-works" aria-labelledby="how-title">
        <h2 id="how-title">Cách hoạt động</h2>
        <p className="panel-copy">
          Nhập nhu cầu rồi chọn “Phân tích nhu cầu”. Nếu còn thiếu thông tin,
          bạn có thể bổ sung vào ô nhập và gửi lại. Bạn vẫn xem được danh mục
          mẫu khi dịch vụ tạm ngừng.
        </p>
      </section>
    </main>
  );
}
