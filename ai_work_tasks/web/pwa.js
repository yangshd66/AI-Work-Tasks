// Register the service worker and surface an "install app" entry in the sidebar.
(function () {
  if (!('serviceWorker' in navigator)) return;
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => undefined);
  });

  let deferred = null;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    deferred = event;
    document.querySelectorAll('[data-install-app]').forEach(button => {
      button.hidden = false;
    });
  });

  document.addEventListener('click', event => {
    const button = event.target.closest('[data-install-app]');
    if (!button || !deferred) return;
    deferred.prompt();
    deferred.userChoice.then(() => { deferred = null; button.hidden = true; });
  });

  window.addEventListener('appinstalled', () => {
    deferred = null;
    document.querySelectorAll('[data-install-app]').forEach(button => { button.hidden = true; });
  });
})();
