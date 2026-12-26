// Embedded in each local report. Preserve the original order for equal values.
const collator = new Intl.Collator("en", { numeric: true });
for (const table of document.querySelectorAll("table")) {
  const body = table.tBodies[0];
  const rows = Array.from(body.rows);
  const headers = table.tHead.rows[0].cells;
  if (rows.length < 2) continue;

  for (const header of headers) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = header.textContent;
    header.replaceChildren(button);
    header.addEventListener("click", () => {
      const ascending = header.getAttribute("aria-sort") !== "ascending";
      const entries = rows.map(row => {
        const cell = row.cells[header.cellIndex];
        const raw = cell.dataset.sort;
        const key = raw === undefined ? cell.textContent : raw === "" ? null : Number(raw);
        return { row, key };
      });
      entries.sort(({ key: a }, { key: b }) => {
        if (a === null || b === null) return (a === null) - (b === null);
        const delta = typeof a === "number" ? a - b : collator.compare(a, b);
        return ascending ? delta : -delta;
      });
      body.append(...entries.map(entry => entry.row));
      for (const other of headers) other.removeAttribute("aria-sort");
      header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
    });
  }
}
