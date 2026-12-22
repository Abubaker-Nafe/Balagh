// Reposition the same primary action controls next to the summary on narrow screens and in the side column on wider screens.
const actions = document.querySelector("#report-primary-actions");
const summary = document.querySelector("#report-details");
const sidebar = document.querySelector("#report-action-column");
const wider = window.matchMedia("(min-width: 55.01rem)");

function arrangeActions() {
  const destination = wider.matches ? sidebar : summary.parentElement;
  if (actions.parentElement === destination) return;
  const focused = actions.contains(document.activeElement) ? document.activeElement : null;
  if (wider.matches) {
    sidebar.prepend(actions);
  } else {
    summary.after(actions);
  }
  focused?.focus({preventScroll: true});
}

arrangeActions();
wider.addEventListener("change", arrangeActions);
