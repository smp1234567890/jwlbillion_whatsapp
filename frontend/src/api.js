import axios from "axios";

export const isNativePlatform = typeof window !== "undefined" && (
  window.Capacitor?.isNativePlatform?.() ||
  window.location?.protocol === "capacitor:" ||
  (window.location?.protocol === "https:" && window.location?.hostname === "localhost" && !window.location?.port)
);

export const renderProductionUrl = import.meta.env.VITE_API_URL || "";

export function getApiBaseUrl() {
  if (isNativePlatform) {
    const customUrl = (localStorage.getItem("mg_custom_api_url") || "").trim();
    if (customUrl && /^https:\/\//i.test(customUrl)) {
      return customUrl;
    }
    return renderProductionUrl;
  }
  return import.meta.env.VITE_API_URL || "";
}

const api = axios.create({ baseURL: getApiBaseUrl() });

export function setApiBaseUrl(url) {
  api.defaults.baseURL = url;
  axios.defaults.baseURL = url;
}

// Automatically attach Bearer token to every outbound request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Also attach to global axios instance for legacy calls
axios.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// In-flight refresh promise to prevent duplicate concurrent refresh calls
let refreshPromise = null;

export async function silentRefreshToken() {
  const currentToken = localStorage.getItem("token");
  if (!currentToken) {
    return null;
  }

  if (refreshPromise) {
    return refreshPromise;
  }

  const baseUrl = getApiBaseUrl();
  const refreshUrl = `${baseUrl.replace(/\/+$/, "")}/api/auth/refresh`;
  const storedRefreshToken = localStorage.getItem("refresh_token") || null;

  refreshPromise = axios
    .post(
      refreshUrl,
      storedRefreshToken ? { refresh_token: storedRefreshToken } : {},
      {
        withCredentials: true,
        headers: {
          Authorization: `Bearer ${currentToken}`,
        },
      }
    )
    .then((res) => {
      const newToken = res.data?.access_token;
      // If the user logged out while refresh was in flight, discard the new token
      if (!localStorage.getItem("token")) {
        return null;
      }
      if (newToken) {
        localStorage.setItem("token", newToken);
        if (res.data?.refresh_token) {
          localStorage.setItem("refresh_token", res.data.refresh_token);
        }
        api.defaults.headers.common["Authorization"] = `Bearer ${newToken}`;
        axios.defaults.headers.common["Authorization"] = `Bearer ${newToken}`;
        window.dispatchEvent(
          new CustomEvent("auth:token-updated", { detail: { token: newToken } })
        );
        return newToken;
      }
      return null;
    })
    .catch((err) => {
      // Do NOT log the user out on background refresh failures.
      // The current access_token in localStorage may still be valid.
      // Actual 401 on real API calls will be caught by handle401Response.
      return null;
    })
    .finally(() => {
      refreshPromise = null;
    });

  return refreshPromise;
}

// Proactive refresh timer: refresh every 12 minutes (720,000 ms) while logged in
if (typeof window !== "undefined") {
  setInterval(() => {
    if (localStorage.getItem("token")) {
      silentRefreshToken().catch(() => {
        // Handled in catch block of silentRefreshToken
      });
    }
  }, 12 * 60 * 1000);

  // When tab becomes visible again after sleep/background, refresh token proactively
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && localStorage.getItem("token")) {
      silentRefreshToken().catch(() => {});
    }
  });
}

function handle401Response(error, axiosInstance) {
  const originalRequest = error.config;
  if (!error.response || error.response.status !== 401 || !originalRequest) {
    return Promise.reject(error);
  }

  const url = originalRequest.url || "";
  // Do not attempt refresh on login, register, or refresh endpoints
  if (
    url.includes("/api/auth/token") ||
    url.includes("/api/auth/login") ||
    url.includes("/api/auth/register") ||
    url.includes("/api/auth/refresh")
  ) {
    return Promise.reject(error);
  }

  if (originalRequest._retry) {
    localStorage.removeItem("token");
    localStorage.removeItem("username");
    delete api.defaults.headers.common["Authorization"];
    delete axios.defaults.headers.common["Authorization"];
    window.dispatchEvent(new Event("auth:unauthorized"));
    return Promise.reject(error);
  }

  originalRequest._retry = true;

  return silentRefreshToken()
    .then((newToken) => {
      if (newToken) {
        originalRequest.headers = originalRequest.headers || {};
        originalRequest.headers.Authorization = `Bearer ${newToken}`;
        return axiosInstance(originalRequest);
      }
      localStorage.removeItem("token");
      localStorage.removeItem("username");
      delete api.defaults.headers.common["Authorization"];
      delete axios.defaults.headers.common["Authorization"];
      window.dispatchEvent(new Event("auth:unauthorized"));
      return Promise.reject(error);
    })
    .catch((refreshErr) => {
      localStorage.removeItem("token");
      localStorage.removeItem("username");
      delete api.defaults.headers.common["Authorization"];
      delete axios.defaults.headers.common["Authorization"];
      window.dispatchEvent(new Event("auth:unauthorized"));
      return Promise.reject(refreshErr);
    });
}

api.interceptors.response.use(
  (response) => response,
  (error) => handle401Response(error, api)
);

axios.interceptors.response.use(
  (response) => response,
  (error) => handle401Response(error, axios)
);

export default api;

// ── In-Memory Request Cache for Frequently-Read Metadata ──
const _apiCache = new Map();

/**
 * Perform a cached GET request.
 * If cached data exists and is fresher than ttlMs, return it immediately.
 * In-flight promises are de-duplicated so simultaneous callers share 1 network request.
 */
export async function cachedGet(url, config = {}, ttlMs = 30_000) {
  const cacheKey = typeof url === "string" ? url : JSON.stringify(url);
  const cached = _apiCache.get(cacheKey);

  if (cached && Date.now() - cached.ts < ttlMs) {
    return cached.data;
  }

  if (cached && cached.promise) {
    return cached.promise;
  }

  const reqPromise = api.get(url, config)
    .then((res) => {
      _apiCache.set(cacheKey, { data: res, ts: Date.now(), promise: null });
      return res;
    })
    .catch((err) => {
      _apiCache.delete(cacheKey);
      throw err;
    });

  _apiCache.set(cacheKey, { data: null, ts: 0, promise: reqPromise });
  return reqPromise;
}

export function invalidateCache(urlPattern) {
  if (!urlPattern) {
    _apiCache.clear();
    return;
  }
  for (const key of _apiCache.keys()) {
    if (key.includes(urlPattern)) {
      _apiCache.delete(key);
    }
  }
}
