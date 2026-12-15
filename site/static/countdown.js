// Countdown to each company's earliest plausible reveal (a ledger field). The only thing this
// paper computes in the browser: target instant minus your clock. It predicts and grades nothing.
const nodes = document.querySelectorAll(".countdown[data-target]");

function tick() {
  const now = Date.now();
  for (const node of nodes) {
    const left = Date.parse(node.dataset.target) - now;
    if (Number.isNaN(left)) continue;
    if (left <= 0) {
      node.textContent = "reveal window open";
      continue;
    }
    const days = Math.floor(left / 86400000);
    const hours = Math.floor((left % 86400000) / 3600000);
    node.textContent = `in ${days} day${days === 1 ? "" : "s"}, ${hours} hour${hours === 1 ? "" : "s"}`;
  }
}

tick();
setInterval(tick, 60000);
