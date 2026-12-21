const timer = document.querySelector(".timer");
if (timer) {
  let remaining = Number(timer.dataset.limit);
  const timerText = document.getElementById("timer");
  const interval = setInterval(() => {
    const minutes = Math.floor(remaining / 60);
    const seconds = remaining % 60;
    timerText.textContent = `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
    if (remaining <= 0) {
      clearInterval(interval);
      document.getElementById("attempt-form").submit();
    }

    const fileInput = document.querySelector('input[type="file"][name="file"]');
    const fileName = document.getElementById("file-name");
    if (fileInput && fileName) {
      fileInput.addEventListener("change", () => {
        fileName.textContent = fileInput.files[0] ? fileInput.files[0].name : "Choose a document";
      });
    }

    document.querySelectorAll("[data-loading-form]").forEach((form) => {
      form.addEventListener("submit", () => {
        const button = form.querySelector('button[type="submit"]');
        if (button) {
          button.disabled = true;
          button.classList.add("loading");
          const label = button.querySelector("span");
          if (label) label.textContent = "Please wait...";
        }
      });
    });
    remaining -= 1;
  }, 1000);
}
