document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-toggle-password]");
  if (!button) return;

  const input = document.getElementById(button.dataset.togglePassword);
  if (!input) return;

  const show = input.type === "password";
  input.type = show ? "text" : "password";
  button.classList.toggle("is-visible", show);
  button.setAttribute("aria-label", `${show ? "Hide" : "Show"} password`);
  button.setAttribute("aria-pressed", String(show));
});
