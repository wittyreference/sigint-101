// ABOUTME: Focus and Escape-key handling for the NCVEC exam diagram dialog (:target overlay).
// ABOUTME: Moves focus to Close on open, closes on Escape, and returns focus to the opener.

let examFigureOpener = null;

// Remember the opener when the hash names a figure, then restore focus when it closes.
function examFigureSync() {
  const figure = document.getElementById(location.hash.slice(1));
  if (figure && figure.classList.contains("exam-figure")) {
    examFigureOpener = document.querySelector(`a[href="#${figure.id}"]`);
    figure.querySelector(".exam-figure__close").focus({ preventScroll: true });
  } else if (examFigureOpener) {
    examFigureOpener.focus({ preventScroll: true });
    examFigureOpener = null;
  }
}

// Handle keydown: when Escape is pressed while a figure is open, prevent default and clear
// location.hash so the overlay closes like the Close key. Ignore other keys and closed state.
function examFigureKeydown(event) {
  if (event.key === "Escape" && document.querySelector(".exam-figure:target")) {
    event.preventDefault();
    location.hash = "";
  }
}

window.addEventListener("hashchange", examFigureSync);
document.addEventListener("keydown", examFigureKeydown);
window.addEventListener("load", examFigureSync);
