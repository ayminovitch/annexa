document.addEventListener("DOMContentLoaded", () => {
  const scroller = document.querySelector(".ruler-scroll");
  const today = document.getElementById("ruler-today");
  if (!scroller || !today || scroller.scrollWidth <= scroller.clientWidth) return;
  scroller.scrollLeft = today.offsetLeft - scroller.clientWidth * 0.35;
});
