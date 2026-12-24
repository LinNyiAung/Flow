{{flutter_js}}
{{flutter_build_config}}

// Our own start script, in place of the one Flutter makes. The default one first sets up a helper (a service
// worker) and holds the app back for up to 4 seconds while it does. This one opens the app straight away: the
// server already makes the browser keep its copy of the files and check for a newer one on each visit.
_flutter.loader.load();

// Browsers that opened the site before still have the helper and its saved files: remove both. Such a browser gets
// this script through an update of the helper, so flutter_service_worker.js, which the build still makes, has to
// stay on the server. Without it they would keep opening the old version.
(async () => {
  try {
    if ('serviceWorker' in navigator) {
      const helpers = await navigator.serviceWorker.getRegistrations();
      await Promise.all(helpers.map((helper) => helper.unregister()));
    }
    if ('caches' in window) {
      const saved = ['flutter-app-cache', 'flutter-temp-cache', 'flutter-app-manifest'];
      await Promise.all(saved.map((name) => caches.delete(name)));
    }
  } catch (error) {
    console.debug('The old helper was not removed; the next visit tries again.', error);
  }
})();
