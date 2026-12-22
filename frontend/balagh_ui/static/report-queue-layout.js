// Measure rendered category-card heights and pack the grid efficiently as screen or card sizes change.
const queue = document.querySelector(".report-queue-grid");
const cards = [...queue.querySelectorAll(":scope > .category-card")];

function packCards() {
  if (cards.length < 2) return;
  const multipleColumns = queue.clientWidth - cards[0].getBoundingClientRect().width > 24;
  queue.toggleAttribute("data-packed", multipleColumns);
  if (!multipleColumns) return;
  // Fit the next card underneath the shorter column, using each actual
  // rendered height so long descriptions and empty categories pack correctly.
  for (const card of cards) {
    const rows = Math.ceil((card.getBoundingClientRect().height + 14) / 4);
    card.style.setProperty("--report-card-span", rows);
  }
}

if (cards.length > 1 && "ResizeObserver" in window) {
  let scheduled = false;
  const observer = new ResizeObserver(() => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      packCards();
    });
  });
  for (const card of cards) observer.observe(card);
  packCards();
}
