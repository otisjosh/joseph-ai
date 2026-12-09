const installButton = document.getElementById("install-app");
const installNote = document.getElementById("install-note");
const shareUrl = document.getElementById("share-url");
const copyButton = document.getElementById("copy-link");
const shareNote = document.getElementById("share-note");
let installPrompt = null;

shareUrl.value = `${window.location.origin}/`;

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  installNote.textContent = "Your browser is ready to install JOSEPH.";
});

installButton.addEventListener("click", async () => {
  if (!installPrompt) {
    installNote.textContent = "Open your browser menu and choose “Install app” or “Add to Home Screen”.";
    return;
  }
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  installNote.textContent = "JOSEPH is installed.";
});

copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(shareUrl.value);
    shareNote.textContent = "Link copied.";
  } catch {
    shareUrl.select();
    document.execCommand("copy");
    shareNote.textContent = "Link copied.";
  }
  window.setTimeout(() => (shareNote.textContent = ""), 2400);
});

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
