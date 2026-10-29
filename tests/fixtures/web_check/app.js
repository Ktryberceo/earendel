// Fixture for the host's web check: "Aggiungi" and "Saluta" work, "Azzera" is broken (it calls
// a function that does not exist, so a person clicking it sees nothing change).
let count = 0;
const shown = document.getElementById("count");
document.getElementById("add").addEventListener("click", () => {
  count += 1;
  shown.textContent = "Clic: " + count;
});
document.getElementById("reset").addEventListener("click", () => {
  resetCounter();
  shown.textContent = "Clic: 0";
});
document.getElementById("greet").addEventListener("click", () => {
  document.getElementById("hello").textContent = "Ciao " + document.getElementById("name").value + "!";
});
