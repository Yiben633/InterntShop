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

      <section className="content-panel" id="catalog" aria-labelledby="catalog-title">
        <p className="eyebrow">Danh mục cửa hàng</p>
        <h2 id="catalog-title">Vùng nội dung sản phẩm</h2>
        <p className="panel-copy">
          Khung danh mục đã sẵn sàng. Tìm kiếm, bộ lọc và dữ liệu sản phẩm sẽ
          được nối vào đây ở các bước giao diện tiếp theo.
        </p>
        <div className="content-placeholder" role="group" aria-label="Vùng hiển thị sản phẩm">
          <span className="placeholder-mark" aria-hidden="true">
            IS
          </span>
          <p>Nội dung danh mục sẽ hiển thị tại đây</p>
        </div>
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
