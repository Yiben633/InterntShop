export default function Loading() {
  return (
    <main className="wrap loading-page" id="main-content" tabIndex={-1}>
      <p className="eyebrow">IntentShop</p>
      <h1 className="loading-title">Đang tải nội dung</h1>
      <p className="panel-copy">
        <output aria-live="polite">Đang tải danh mục sản phẩm…</output>
      </p>
      <section className="loading-grid" id="catalog" aria-busy="true" aria-label="Danh mục">
        {["a", "b", "c"].map((key) => (
          <article className="loading-card" key={key} aria-hidden="true">
            <div className="loading-art" />
            <div className="loading-line loading-line-wide" />
            <div className="loading-line loading-line-short" />
            <div className="loading-action" />
          </article>
        ))}
      </section>
      <section className="info-panel" id="how-it-works" aria-busy="true">
        <h2>Cách hoạt động</h2>
        <div className="loading-line loading-line-wide" aria-hidden="true" />
      </section>
    </main>
  );
}
