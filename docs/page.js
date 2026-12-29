const lang = new URLSearchParams(location.search).get("lang") === "en" ? "en" : "ru"
document.documentElement.lang = lang
document.querySelector(".languages [lang=" + lang + "]").setAttribute("aria-current", "page")
if (lang === "en") {
  for (const element of document.querySelectorAll("[data-en]")) element.textContent = element.dataset.en
  document.querySelector(".guideLink").href = "https://github.com/Lev12741/WTMapFinder/blob/main/README.en.md"
}
const distance = document.getElementById("distance")
const height = document.getElementById("height")
const unit = lang === "en" ? " m" : " м"
function recalculate() {
  const d = distance.valueAsNumber, h = height.valueAsNumber
  document.getElementById("flat").value = d + unit
  document.getElementById("delta").value = (h > 0 ? "+" : "") + h + unit
  document.getElementById("range").value = Math.round(Math.hypot(d,h)) + unit
  document.getElementById("formula").textContent = "√(" + d + "² + " + Math.abs(h) + "²)"
}
distance.addEventListener("input", recalculate)
height.addEventListener("input", recalculate)
recalculate()
