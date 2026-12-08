/**
 * Firebase Anonymous Authentication Manager for FINDINGIT ai.
 * Persists browser-specific anonymous sessions and supplies verified ID tokens to Flask APIs.
 * Never bypasses production authentication.
 */
(function () {
  const cfg = window.FIREBASE_CONFIG || {};
  let authInstance = null;
  let currentUser = null;
  let readyPromise = null;

  function hasValidFirebaseConfig() {
    return Boolean(cfg.apiKey && cfg.authDomain && cfg.projectId);
  }

  function updateSessionBadge(user) {
    const pill = document.getElementById("session-uid-label");
    if (!pill) return;
    if (user && user.uid) {
      pill.textContent = "ANON #" + user.uid.slice(0, 6).toUpperCase();
    } else if (!hasValidFirebaseConfig()) {
      pill.textContent = "AUTH SETUP";
    } else {
      pill.textContent = "SIGN IN";
    }
  }

  function initFirebase() {
    if (readyPromise) return readyPromise;
    readyPromise = new Promise((resolve) => {
      if (!hasValidFirebaseConfig()) {
        updateSessionBadge(null);
        resolve({ configured: false, user: null });
        return;
      }
      if (!window.firebase || !window.firebase.auth) {
        updateSessionBadge(null);
        resolve({ configured: false, error: "Firebase SDK failed to load.", user: null });
        return;
      }

      try {
        if (!window.firebase.apps.length) {
          window.firebase.initializeApp(cfg);
        }
        authInstance = window.firebase.auth();
        authInstance.setPersistence(window.firebase.auth.Auth.Persistence.LOCAL).catch(() => {});

        const unsubscribe = authInstance.onAuthStateChanged(
          async (user) => {
            if (user) {
              currentUser = user;
              updateSessionBadge(user);
              window.dispatchEvent(new CustomEvent("findingit:auth-ready", { detail: { uid: user.uid } }));
              unsubscribe();
              resolve({ configured: true, user });
            } else {
              try {
                const cred = await authInstance.signInAnonymously();
                currentUser = cred.user;
                updateSessionBadge(currentUser);
                window.dispatchEvent(new CustomEvent("findingit:auth-ready", { detail: { uid: currentUser.uid } }));
                unsubscribe();
                resolve({ configured: true, user: currentUser });
              } catch (err) {
                updateSessionBadge(null);
                unsubscribe();
                resolve({ configured: true, error: err.message || "Anonymous sign-in failed.", user: null });
              }
            }
          },
          (err) => {
            updateSessionBadge(null);
            resolve({ configured: true, error: err.message, user: null });
          }
        );
      } catch (err) {
        resolve({ configured: true, error: err.message, user: null });
      }
    });
    return readyPromise;
  }

  async function getIdToken(forceRefresh = false) {
    const state = await initFirebase();
    if (!state.user) return null;
    try {
      return await state.user.getIdToken(forceRefresh);
    } catch (_e) {
      return null;
    }
  }

  async function signInAnonymouslyExplicit() {
    readyPromise = null;
    return initFirebase();
  }

  async function resetAnonymousSession() {
    if (!authInstance) await initFirebase();
    if (!authInstance) return null;
    await authInstance.signOut();
    readyPromise = null;
    return initFirebase();
  }

  window.FindingAuth = {
    hasValidFirebaseConfig,
    initFirebase,
    getIdToken,
    signInAnonymouslyExplicit,
    resetAnonymousSession,
    getCurrentUid: () => (currentUser ? currentUser.uid : null),
  };

  document.addEventListener("DOMContentLoaded", () => {
    initFirebase();
  });
})();
