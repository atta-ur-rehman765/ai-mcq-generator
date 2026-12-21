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
    remaining -= 1;
  }, 1000);
}
