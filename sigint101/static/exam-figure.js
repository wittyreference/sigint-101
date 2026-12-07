// ABOUTME: Focus and Escape-key handling for the NCVEC exam diagram dialog (:target overlay).
// ABOUTME: Moves focus to Close on open, closes on Escape, and returns focus to the opener.

// Check location.hash: when it names an .exam-figure overlay, remember it and focus its
// .exam-figure__close key; when the hash clears after a figure was open, return focus to
// that figure's opener (a[href="#<id>"]). Green wires this to hashchange and runs it on load.
function examFigureSync() {
  throw new Error("not implemented");
}

// Handle keydown: when Escape is pressed while a figure is open, prevent default and clear
// location.hash so the overlay closes like the Close key. Ignore other keys and closed state.
function examFigureKeydown(event) {
  throw new Error("not implemented");
}
