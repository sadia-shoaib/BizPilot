/* BizPilot API client — JWT session, JSON envelope handling, file downloads. */
(function () {
  "use strict";

  const TOKEN_KEY = "bizpilot.token";
  const USER_KEY = "bizpilot.user";

  class ApiError extends Error {
    constructor(message, status, detail) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.detail = detail;
    }
  }

  const Api = {
    getToken() {
      return localStorage.getItem(TOKEN_KEY);
    },
    getUser() {
      try {
        return JSON.parse(localStorage.getItem(USER_KEY) || "null");
      } catch (e) {
        return null;
      }
    },
    setSession(token, user) {
      localStorage.setItem(TOKEN_KEY, token);
      if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
    },
    updateUser(user) {
      if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
    },
    clearSession() {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
    },
    isAuthenticated() {
      return Boolean(this.getToken());
    },

    async request(path, options = {}) {
      const { method = "GET", body, query, headers = {}, redirectOn401 = true } = options;
      const url = new URL(path.startsWith("http") ? path : window.location.origin + path);
      if (query) {
        Object.entries(query).forEach(([key, value]) => {
          if (value !== undefined && value !== null && value !== "") {
            url.searchParams.set(key, value);
          }
        });
      }
      const opts = { method, headers: { ...headers } };
      const token = this.getToken();
      if (token) opts.headers.Authorization = "Bearer " + token;
      if (body instanceof FormData) {
        opts.body = body;
      } else if (body !== undefined) {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(body);
      }

      let res;
      try {
        res = await fetch(url.toString(), opts);
      } catch (err) {
        throw new ApiError("Network error — the BizPilot server is not reachable.", 0, null);
      }

      if (res.status === 401 && redirectOn401 && !path.includes("/api/auth/login")) {
        this.clearSession();
        window.location.replace("/login");
        throw new ApiError("Session expired. Please sign in again.", 401, null);
      }

      const contentType = res.headers.get("content-type") || "";
      if (!contentType.includes("application/json")) {
        if (!res.ok) throw new ApiError("Request failed (" + res.status + ")", res.status, null);
        return res;
      }

      let data = null;
      try {
        data = await res.json();
      } catch (err) {
        data = null;
      }

      if (!res.ok) {
        let message = "Something went wrong (" + res.status + ")";
        const detail = data ? data.detail : null;
        if (typeof detail === "string") {
          message = detail;
        } else if (detail && typeof detail === "object" && !Array.isArray(detail)) {
          message = detail.message || message;
        } else if (Array.isArray(detail)) {
          message = detail
            .map((entry) => (entry && entry.msg ? entry.msg : JSON.stringify(entry)))
            .join("; ");
        }
        throw new ApiError(message, res.status, detail);
      }
      return data;
    },

    get(path, query) {
      return this.request(path, { query });
    },
    post(path, body) {
      return this.request(path, { method: "POST", body: body === undefined ? {} : body });
    },
    patch(path, body) {
      return this.request(path, { method: "PATCH", body: body || {} });
    },
    put(path, body) {
      return this.request(path, { method: "PUT", body: body || {} });
    },
    del(path) {
      return this.request(path, { method: "DELETE" });
    },

    async download(path, fallbackName) {
      const url = new URL(window.location.origin + path);
      const token = this.getToken();
      const res = await fetch(url.toString(), {
        headers: token ? { Authorization: "Bearer " + token } : {},
      });
      if (res.status === 401) {
        this.clearSession();
        window.location.replace("/login");
        return;
      }
      if (!res.ok) {
        let message = "Download failed (" + res.status + ")";
        try {
          const data = await res.json();
          if (typeof data.detail === "string") message = data.detail;
        } catch (e) {
          /* ignore */
        }
        throw new ApiError(message, res.status, null);
      }
      let filename = fallbackName || "bizpilot-report";
      const disposition = res.headers.get("content-disposition") || "";
      const match = disposition.match(/filename="?([^";]+)"?/i);
      if (match) filename = match[1];
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
      return filename;
    },
  };

  window.BizApi = Api;
  window.BizApiError = ApiError;
})();
