/**
 * Authentication Manager for FINDINGIT ai.
 * Uses Firebase Anonymous Auth when configured; in local development (LOCAL_DEV_MODE=true)
 * uses a browser-specific signed local session token so all workflows can run locally.
 * Never bypasses production authentication.
 */
(function () {
  const cfg = window.FIREBASE_CONFIG || {};
  const isLocalDev = Boolean(window.LOCAL_DEV_MODE);
  let authInstance = null;
  let currentUser = null;
  let localToken = null;
  let readyPromise = null;

  function hasValidFirebaseConfig() {
    return Boolean(cfg.apiKey && cfg.authDomain && cfg.projectId);
  }

  function updateSessionBadge(user, mode) {
    const pill = document.getElementById("session-uid-label");
    if (!pill) return;
    if (user && user.uid) {
      const prefix = mode === "local_dev" ? "LOCAL #" : "ANON #";
      pill.textContent = prefix + user.uid.replace(/^local_/, "").slice(0, 6).toUpperCase();
    } else if (!hasValidFirebaseConfig() && !isLocalDev) {
      pill.textContent = "AUTH SETUP";
    } else {
      pill.textContent = "SIGN IN";
    }
  }

  async function initLocalDevSession(forceNew = false) {
    let savedUid = forceNew ? "" : (localStorage.getItem("findingit_local_uid") || "");
    const res = await fetch("/api/local-auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uid: savedUid }),
    });
    if (!res.ok) {
      return { configured: false, error: "Local dev session endpoint unavailable.", user: null };
    }
    const data = await res.json();
    localStorage.setItem("findingit_local_uid", data.uid);
    localToken = data.token;
    currentUser = { uid: data.uid, mode: "local_dev" };
    updateSessionBadge(currentUser, "local_dev");
    window.dispatchEvent(new CustomEvent("findingit:auth-ready", { detail: { uid: data.uid, mode: "local_dev" } }));
    return { configured: true, mode: "local_dev", user: currentUser };
  }

  function initFirebase() {
    if (readyPromise) return readyPromise;
    readyPromise = new Promise(async (resolve) => {
      if (!hasValidFirebaseConfig()) {
        if (isLocalDev) {
          try {
            const localState = await initLocalDevSession(false);
            resolve(localState);
            return;
          } catch (err) {
            resolve({ configured: false, error: err.message, user: null });
            return;
          }
        }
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
              updateSessionBadge(user, "firebase");
              window.dispatchEvent(new CustomEvent("findingit:auth-ready", { detail: { uid: user.uid } }));
              unsubscribe();
              resolve({ configured: true, mode: "firebase", user });
            } else {
              try {
                const cred = await authInstance.signInAnonymously();
                currentUser = cred.user;
                updateSessionBadge(currentUser, "firebase");
                window.dispatchEvent(new CustomEvent("findingit:auth-ready", { detail: { uid: currentUser.uid } }));
                unsubscribe();
                resolve({ configured: true, mode: "firebase", user: currentUser });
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
    if (state.mode === "local_dev") return localToken;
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
    if (isLocalDev && !hasValidFirebaseConfig()) {
      localStorage.removeItem("findingit_local_uid");
      readyPromise = null;
      return initFirebase();
    }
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
