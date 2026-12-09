const form = document.getElementById("login-form");
const input = document.getElementById("access-code");
const note = document.getElementById("login-note");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  note.textContent = "Checking…";
  form.querySelector("button").disabled = true;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: input.value }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      note.textContent = data.detail || "That access code was not accepted.";
      input.select();
      return;
    }
    const next = new URLSearchParams(window.location.search).get("next") || "/";
    window.location.href = next.startsWith("/") && !next.startsWith("//") ? next : "/";
  } catch {
    note.textContent = "The server could not be reached.";
  } finally {
    form.querySelector("button").disabled = false;
  }
});
