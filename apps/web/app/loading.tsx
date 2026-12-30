export default function Loading() {
  return (
    <main className="wrap loading-page" aria-busy="true">
      <p className="eyebrow">IntentShop</p>
      <h1 className="loading-title">Đang tải nội dung</h1>
      <p className="panel-copy" role="status" aria-live="polite">
        Vùng nội dung vẫn giữ nguyên kích thước trong khi danh mục được tải.
      </p>
      <section className="loading-grid" aria-label="Đang tải danh mục sản phẩm">
        {["a", "b", "c"].map((key) => (
          <article className="loading-card" key={key} aria-hidden="true">
            <div className="loading-art" />
            <div className="loading-line loading-line-wide" />
            <div className="loading-line loading-line-short" />
            <div className="loading-action" />
          </article>
        ))}
      </section>
    </main>
  );
}
