(() => {
  const form = document.getElementById("change-password");
  const scope = form || document.querySelector("form");
  for (const button of scope.querySelectorAll("button[aria-controls]")) {
    const input = document.getElementById(button.getAttribute("aria-controls"));
    function reveal(visible) {
      input.type = visible ? "text" : "password";
      button.textContent = visible ? "Hide" : "Show";
      button.setAttribute("aria-label", button.textContent + " " + input.labels[0].textContent.toLowerCase());
    }
    const hide = () => reveal(false);
    hide();
    button.onclick = () => reveal(input.type === "password");
    scope.addEventListener("submit", hide, true);
    scope.addEventListener("reset", hide);
    scope.querySelectorAll("[data-action]").forEach(link => link.addEventListener("click", hide));
    document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
  }
  if (!form) return;
  const status = form.querySelector('[role="status"]');
  const save = form.querySelector('[type="submit"]');
  form.parentElement.addEventListener("toggle", () => {
    if (!form.parentElement.open) {
      form.reset();
      status.textContent = "";
    }
  });
  form.onsubmit = async event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    if (data.new !== data.confirm) {
      status.textContent = "New passwords do not match.";
      return;
    }
    save.disabled = true;
    status.textContent = "Saving…";
    try {
      const response = await fetch("/api/change-password", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-Desk-Tab": window.deskTab},
        body: JSON.stringify(data)
      });
      const result = await response.json();
      if (response.ok) form.reset();
      status.textContent = result.message || result.error;
    } catch {
      status.textContent = "Unable to confirm the change. Check your connection.";
    } finally {
      save.disabled = false;
    }
  };
})();
