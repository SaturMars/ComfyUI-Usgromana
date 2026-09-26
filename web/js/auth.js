let failedAttempts = 0;
let timeoutEndTime = null;

Object.defineProperty(String.prototype, 'capitalize', {
  value: function() {
    return this.charAt(0).toUpperCase() + this.slice(1);
  },
  enumerable: false
});

if (window.location.pathname === "/register") {
  document.addEventListener("DOMContentLoaded", () => {
    const adminFields = document.getElementById("admin-fields");
    const registerLink = document.getElementById("register-link");
    const verticalDivider = document.getElementById("vertical-divider");
    const isAdminUser = document.body.dataset.adminUser === "true";

    adminFields.style.display = isAdminUser ? "none" : "block";
    registerLink.style.display = isAdminUser ? "none" : "block";
    verticalDivider.style.display = isAdminUser ? "none" : "block";
  });
}

function addToast(message, type) {
  const toasts = document.getElementById("toasts");
  const toast = document.createElement("div");

  toast.classList.add("toast", "hide", type);
  toast.textContent = message;

  toasts.appendChild(toast);

  setTimeout(() => {
    toast.classList.replace("hide", "show");
  }, 500);

  setTimeout(() => {
    toast.classList.replace("show", "hide");
  }, 4500);

  setTimeout(() => {
    toast.remove();
  }, 5500);
}

// --- API token modal -------------------------------------------------------
// alert() could not be copied from reliably; this dedicated dialog keeps the
// one-time token selectable, copyable (with an execCommand fallback for plain
// HTTP, where navigator.clipboard is unavailable) and impossible to dismiss
// by accident (no backdrop/Esc close - only the explicit Close button).

async function copyTextToClipboard(text, selectFallbackEl) {
  // Secure contexts (HTTPS / localhost): modern async clipboard API.
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      /* fall through to the legacy path */
    }
  }

  // Plain-HTTP fallback: select + execCommand.
  if (selectFallbackEl) {
    selectFallbackEl.focus();
    selectFallbackEl.select();
    try {
      return document.execCommand("copy");
    } catch (_) {
      return false;
    }
  }
  return false;
}

function showTokenModal(token, message) {
  // Never stack modals (e.g. double submit).
  const stale = document.getElementById("token-modal-overlay");
  if (stale) stale.remove();

  const overlay = document.createElement("div");
  overlay.id = "token-modal-overlay";
  overlay.className = "token-modal-overlay";

  const modal = document.createElement("div");
  modal.className = "token-modal";
  modal.setAttribute("role", "dialog");
  modal.setAttribute("aria-modal", "true");
  modal.setAttribute("aria-labelledby", "token-modal-title");

  const title = document.createElement("h2");
  title.id = "token-modal-title";
  title.className = "token-modal-title";
  title.textContent = message || "Your API token";

  const warning = document.createElement("p");
  warning.className = "token-modal-warning";
  warning.textContent =
    "Copy this token now and store it somewhere safe. " +
    "For security reasons it is shown only once and cannot be retrieved again.";

  const field = document.createElement("textarea");
  field.className = "token-modal-field";
  field.readOnly = true;
  field.spellcheck = false;
  field.autocomplete = "off";
  field.setAttribute("autocapitalize", "off");
  field.setAttribute("aria-label", "API token");
  field.value = token;
  field.rows = Math.min(Math.max(Math.ceil(token.length / 64), 3), 8);

  const copyButton = document.createElement("button");
  copyButton.type = "button";
  copyButton.className = "btn token-modal-copy";
  copyButton.textContent = "Copy to clipboard";

  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "btn token-modal-close";
  closeButton.textContent = "Close";

  copyButton.addEventListener("click", async () => {
    const ok = await copyTextToClipboard(field.value, field);
    copyButton.textContent = ok ? "\u2713 Copied!" : "Select the token and press Ctrl+C";
    copyButton.classList.toggle("copied", ok);
    copyButton.classList.toggle("failed", !ok);
    if (ok) {
      field.focus();
      field.select();
    }
    setTimeout(() => {
      copyButton.textContent = "Copy to clipboard";
      copyButton.classList.remove("copied", "failed");
    }, 2500);
  });

  closeButton.addEventListener("click", () => overlay.remove());

  const actions = document.createElement("div");
  actions.className = "token-modal-actions";
  actions.appendChild(copyButton);
  actions.appendChild(closeButton);

  modal.appendChild(title);
  modal.appendChild(warning);
  modal.appendChild(field);
  modal.appendChild(actions);
  overlay.appendChild(modal);
  document.body.appendChild(overlay);

  // Token is already selected: Ctrl+C / Cmd+C works immediately.
  field.focus();
  field.select();
}

function validateRegisterForm() {
  const usernameField = document.getElementById("new_user_username");
  const passwordField = document.getElementById("new_user_password");
  const newUsername = usernameField.value;
  const newPassword = passwordField.value;

  usernameField.classList.remove("error");
  passwordField.classList.remove("error");

  if (/[^a-zA-Z0-9_]/.test(newUsername) || /\s/.test(newUsername)) {
    addToast(
      "Username can only contain letters, numbers, and underscores",
      "error"
    );
    usernameField.classList.add("error");
    return false;
  }

  if (!newUsername.trim() || newUsername.trim().length < 3) {
    addToast("Username must be at least 3 characters", "error");
    usernameField.classList.add("error");
    return false;
  }

  if (!newPassword.trim() || /\s/.test(newPassword)) {
    addToast("Password cannot contain spaces", "error");
    passwordField.classList.add("error");
    return false;
  }

  if (
    newPassword.trim().length < 8 ||
    !/\d/.test(newPassword) ||
    !/[!@#$%^&*()_+\-=\[\]{};':"\\|,.<>?/`~]/.test(newPassword)
  ) {
    addToast(
      "Password must be at least 8 characters, include a number, and a special character",
      "error"
    );
    passwordField.classList.add("error");
    return false;
  }

  return true;
}

function validateGenerateForm() {
  const usernameField = document.getElementById("username");
  const passwordField = document.getElementById("password");
  const expireField = document.getElementById("expire_hours");
  const expire_hours = expireField.value;

  usernameField.classList.remove("error");
  passwordField.classList.remove("error");
  expireField.classList.remove("error");

  if (/[^0-9]/.test(expire_hours) || /\s/.test(expire_hours)) {
    addToast(
      "Expiration can only contain numbers",
      "error"
    );
    expireField.classList.add("error");
    return false;
  }

  return true;
}

function disableForm(duration, action) {
  const form = document.getElementById(`${action}-form`);
  const button = form.querySelector("button[type='submit']");
  button.disabled = true;

  // const fields = form.querySelectorAll("input, button");
  // fields.forEach((field) => (field.disabled = true));

  let remainingTime = duration;

  if (remainingTime > 0) {
    const countdownInterval = setInterval(() => {
      const minutes = Math.floor(remainingTime / 60);
      const seconds = remainingTime % 60;
      const remainingTimeMessage =
        remainingTime > 60 ? `${minutes}min ${seconds}s` : `${remainingTime}s`;

      button.textContent = `Wait ${remainingTimeMessage}`;
      remainingTime--;

      if (remainingTime <= 0) {
        clearInterval(countdownInterval);
        button.disabled = false;
        button.textContent = action.capitalize();
        // fields.forEach((field) => (field.disabled = false));
      }
    }, 1000);
  } else {
    button.disabled = false;
    button.textContent = action.capitalize();
  }
}

function loadTimeoutFromStorage(action) {
  const savedFailedAttempts =
    parseInt(localStorage.getItem("failedAttempts"), 10) || 0;
  const savedLockoutEndTime =
    parseInt(localStorage.getItem("timeoutEndTime"), 10) || null;

  failedAttempts = savedFailedAttempts;
  timeoutEndTime = savedLockoutEndTime;

  const currentTime = Date.now();
  const remainingTime = Math.round(
    timeoutEndTime ? Math.max(0, (timeoutEndTime - currentTime) / 1000) : 0
  );

  if (remainingTime !== 0) {
    disableForm(remainingTime, action);
  }
}

function setTimeoutFromServer(
  serverFailedAttempts,
  serverRemainingSeconds,
  action
) {
  const currentTime = Date.now();

  localStorage.setItem("failedAttempts", serverFailedAttempts);
  localStorage.setItem(
    "timeoutEndTime",
    currentTime + serverRemainingSeconds * 1000
  );

  loadTimeoutFromStorage(action);
}

function updateFailedAttempts(responseStatus, result, action) {
  if (![200, 400, 401, 403].includes(responseStatus)) {
    return;
  }

  if (result.failed_attempts && result.remaining_seconds) {
    setTimeoutFromServer(
      result.failed_attempts,
      result.remaining_seconds,
      action
    );
    return;
  }

  if (responseStatus === 200) {
    localStorage.removeItem("failedAttempts");
    localStorage.removeItem("timeoutEndTime");
    failedAttempts = 0;
    timeoutEndTime = null;
  }

  if (![200, 400].includes(responseStatus)) {
    failedAttempts++;
  }

  localStorage.setItem("failedAttempts", failedAttempts);

  let timeoutDuration = 0;
  if (failedAttempts >= 9) {
    timeoutDuration = 300;
  } else if (failedAttempts >= 6) {
    timeoutDuration = 90;
  } else if (failedAttempts >= 3) {
    timeoutDuration = 60;
  }

  const currentTime = Date.now();
  timeoutEndTime = currentTime + timeoutDuration * 1000;
  localStorage.setItem("timeoutEndTime", timeoutEndTime);

  disableForm(timeoutDuration, action);
}

function isTimedOut() {
  const currentTime = Date.now();
  if (timeoutEndTime && currentTime < timeoutEndTime) {
    const remainingTimeInSeconds = Math.round(
      (timeoutEndTime - currentTime) / 1000
    );
    const minutes = Math.floor(remainingTimeInSeconds / 60);
    const seconds = remainingTimeInSeconds % 60;
    const remainingTimeMessage =
      remainingTimeInSeconds > 60
        ? `${minutes} minute${minutes > 1 ? "s" : ""} and ${seconds} second${
            seconds > 1 ? "s" : ""
          }`
        : `${remainingTimeInSeconds} second${
            remainingTimeInSeconds > 1 ? "s" : ""
          }`;

    addToast(
      `Too many failed attempts. Please wait ${remainingTimeMessage}`,
      "error"
    );
    return true;
  }
  return false;
}

async function login(event) {
  event.preventDefault();

  if (!isTimedOut()) {
    const button = event.submitter || document.querySelector("#login-form button[type='submit']");
    const form = document.getElementById("login-form");
    const formData = new FormData(form);
    const usernameField = document.getElementById("username");
    const passwordField = document.getElementById("password");

    try {
      usernameField.classList.remove("error");
      passwordField.classList.remove("error");
      button.disabled = true;
      button.textContent = "Sending...";

      const response = await fetch("/login", {
        method: "POST",
        body: formData,
      });

      const result = await response.json();

      if (response.ok) {
        // backend should return { message, token } (and optionally jwt_token)
        const token = result.token || result.jwt_token;
        if (!token) {
          addToast("Login succeeded but no token was returned", "error");
        } else {
          let cookieString = `jwt_token=${token}; path=/; HttpOnly; SameSite=Strict`;

          if (window.location.protocol === "https:") {
            cookieString += "; Secure";
          }

          document.cookie = cookieString;
        }

        addToast(result.message || "Login successful", "success");
        window.location.href = "/";
      } else {
        usernameField.classList.add("error");
        passwordField.classList.add("error");
        addToast(result.error || result.message || "Login failed", "error");
      }
      updateFailedAttempts(response.status, result, "login");
    } catch (error) {
      addToast("An error occurred: " + error.message, "error");
      button.disabled = false;
      button.textContent = "Login";
    }
  }
}

async function guestLogin(event) {
  event.preventDefault();

  if (isTimedOut()) {
    return;
  }

  const form = document.getElementById("login-form");
  const guestFlag = document.getElementById("guest_login_flag");
  const loginButton = form.querySelector("button[type='submit']");
  const guestButton = event.target;

  // Guest login disabled server-side (the button is rendered hidden).
  if (guestButton && guestButton.hidden) {
    addToast("Guest login is disabled on this server", "error");
    return;
  }

  // ensure flag exists / set to true
  if (guestFlag) {
    guestFlag.value = "true";
  }

  // clear username/password; backend ignores them on guest path anyway
  const usernameField = document.getElementById("username");
  const passwordField = document.getElementById("password");
  if (usernameField) usernameField.value = "";
  if (passwordField) passwordField.value = "";

  try {
    guestButton.disabled = true;
    guestButton.textContent = "Signing in as guest...";
    if (loginButton) loginButton.disabled = true;

    const formData = new FormData(form);

    const response = await fetch("/login", {
      method: "POST",
      body: formData,
    });

    const result = await response.json();

    if (response.ok) {
      const token = result.token || result.jwt_token;
      if (token) {
        let cookieString = `jwt_token=${token}; path=/; HttpOnly; SameSite=Strict`;
        if (window.location.protocol === "https:") {
          cookieString += "; Secure";
        }
        document.cookie = cookieString;
      }

      addToast(result.message || "Guest login successful", "success");
      window.location.href = "/";
    } else {
      addToast(result.error || result.message || "Guest login failed", "error");
    }

    updateFailedAttempts(response.status, result, "login");
  } catch (error) {
    addToast("An error occurred: " + error.message, "error");
  } finally {
    guestButton.disabled = false;
    guestButton.textContent = "Guest Login";
    if (loginButton) {
      loginButton.disabled = false;
      loginButton.textContent = "Login";
    }
    // reset flag so normal login stays normal
    if (guestFlag) guestFlag.value = "false";
  }
}

async function register(event) {
  event.preventDefault();

  if (validateRegisterForm() && !isTimedOut()) {
    const button = event.submitter;
    const form = document.getElementById("register-form");
    const formData = new FormData(form);

    try {
      button.disabled = true;
      button.textContent = "Sending...";

      const response = await fetch("/register", {
        method: "POST",
        body: formData,
      });

      const result = await response.json();

      if (response.ok) {
        addToast(result.message, "success");
        updateFailedAttempts(response.status, result, "register");

        const isAdminUser = document.body.dataset.adminUser === "true";
        if (isAdminUser) {
          window.location.href = "/login";
        }

        form.reset();
      } else {
        addToast(
          result.error || result.message || "Registration failed",
          "error"
        );
      }
      updateFailedAttempts(response.status, result, "register");
    } catch (error) {
      addToast("An error occurred: " + error.message, "error");
      button.disabled = false;
      button.textContent = "Register";
    }
  }
}

async function generate(event) {
  event.preventDefault();

  if (validateGenerateForm() && !isTimedOut()) {
    const button = event.submitter;
    const form = document.getElementById("generate-form");
    const formData = new FormData(form);

    try {
      button.disabled = true;
      button.textContent = "Sending...";

      const response = await fetch("/generate_token", {
        method: "POST",
        body: formData,
      });

      const result = await response.json();

      if (response.ok) {
        addToast(result.message, "success");
        updateFailedAttempts(response.status, result, "generate");

        form.reset();

        if (result.jwt_token) {
          showTokenModal(result.jwt_token, result.message);
        } else {
          addToast("Token was generated but not returned by the server", "error");
        }
      } else {
        addToast(
          result.error || result.message || "Generation failed",
          "error"
        );
      }
      updateFailedAttempts(response.status, result, "generate");
    } catch (error) {
      addToast("An error occurred: " + error.message, "error");
      button.disabled = false;
      button.textContent = "Generate";
    }
  }
}

(function () {
  const page = window.location.pathname.replace(/^\//, "").split("/").pop();
  const action = page === "generate_token" ? "generate" : page.split("_")[0];
  loadTimeoutFromStorage(action);
})();
