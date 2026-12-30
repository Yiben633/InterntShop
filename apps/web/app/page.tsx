import {
  formatGigabytes,
  formatGrams,
  formatStorageGigabytes,
  formatVnd,
} from "@/lib/formatters";
import { IntentRequestPanel } from "@/components/intent-request-panel";

export default function HomePage() {
  return (
    <main className="wrap" id="main-content">
      <section className="hero" aria-labelledby="page-title">
        <p className="eyebrow">Chọn máy theo cách của bạn</p>
        <h1 id="page-title">Tìm thiết bị hợp với việc bạn làm.</h1>
        <p className="lede">
          IntentShop đang được hoàn thiện. Bạn có thể xem khung danh mục và
          cách các phần chính sẽ được sắp xếp ngay trên trang này.
        </p>
        <a className="primary-link" href="#catalog">
          Đi đến danh mục
          <span aria-hidden="true">↓</span>
        </a>
      </section>

      <IntentRequestPanel />

      <section className="content-panel" id="catalog" aria-labelledby="catalog-title">
        <p className="eyebrow">Danh mục cửa hàng</p>
        <h2 id="catalog-title">Vùng nội dung sản phẩm</h2>
        <p className="panel-copy">
          Các ví dụ minh họa cách trình bày giá VND và thông số khi dữ liệu có
          đủ hoặc chưa đủ.
        </p>
        <div className="format-grid" role="group" aria-label="Ví dụ định dạng giá và thông số">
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
        <p className="eyebrow">Bắt đầu dễ dàng</p>
        <h2 id="how-title">Một nơi để chọn thiết bị phù hợp</h2>
        <p className="panel-copy">
          Bố cục co giãn theo màn hình, các phần nội dung có tiêu đề rõ ràng
          và luôn có đường dẫn quay về đầu trang.
        </p>
      </section>
    </main>
  );
}
