// Keep the staff navigation open at desktop widths and collapsible on smaller screens.
const menu = document.querySelector("#workspace-menu");
const desktop = window.matchMedia("(min-width: 68rem)");

function setMenuForViewport() {
  menu.open = desktop.matches;
}

setMenuForViewport();
desktop.addEventListener("change", setMenuForViewport);
