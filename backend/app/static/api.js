// api.js - Network & Constants
const CONFIG = {
    apiBase: `${window.location.origin}/api/v1`,
    googleBtnId: 'google-login-btn'
};

/**
 * Id for stream/grant, likes, playlists, queue. Prefer internal UUID so the backend
 * resolves the DB row by primary key. Raw YouTube search rows only have videoId (11 chars).
 */
function trackPlaybackId(track) {
    if (!track) return '';
    const raw = track.id;
    const rid = track.remote_id;
    if (track.source_type === 'local' && raw) return String(raw);
    if (typeof raw === 'string' && raw.length === 36 && raw.split('-').length === 5) {
        return raw;
    }
    return raw || rid || '';
}

const saveTokens = (access, refresh) => {
    localStorage.setItem('token', access);
    if (refresh) localStorage.setItem('refresh_token', refresh);
};

const clearTokens = () => {
    localStorage.removeItem('token');
    localStorage.removeItem('refresh_token');
};

/** Error text of an API response ({message, detail}, see error_handlers.py), or the fallback. */
const errorMessage = async (response, fallback) => {
    const body = await response.json().catch(() => null);
    return body?.detail?.message || body?.message || fallback;
};

const requestNewTokens = async () => {
    const refresh = localStorage.getItem('refresh_token');
    if (!refresh) return false;
    const res = await fetch(`${CONFIG.apiBase}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
    });
    if (res.ok) {
        const data = await res.json();
        saveTokens(data.access_token, data.refresh_token);
        return true;
    }
    // Another tab may have used this refresh token first and stored the next pair.
    if (localStorage.getItem('refresh_token') !== refresh) return true;
    // Refused, unlike a rate limit (429) or a restarting server (5xx).
    if (res.status < 500 && res.status !== 429) clearTokens();
    return false;
};

let refreshInProgress = null;

/** Renew the login. Requests that expire together share one call, because a refresh token works only once. */
const tryRefreshTokens = () => {
    refreshInProgress ??= requestNewTokens().finally(() => { refreshInProgress = null; });
    return refreshInProgress;
};

const apiFetch = async (endpoint, options = {}, retried = false) => {
    const token = localStorage.getItem('token');
    const headers = { ...options.headers };
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }

    const controller = new AbortController();
    const abort = () => controller.abort();
    const timeoutId = setTimeout(abort, options.timeout ?? 30000);
    // The caller can cancel too, for example when a newer search starts.
    if (options.signal?.aborted) abort();
    options.signal?.addEventListener('abort', abort, { once: true });

    try {
        const response = await fetch(`${CONFIG.apiBase}${endpoint}`, {
            ...options,
            headers,
            signal: controller.signal
        });
        if (response.status === 401 && !retried) {
            // A slower request may fail after another one has already renewed the login.
            const renewed = localStorage.getItem('token') !== token;
            if (renewed || await tryRefreshTokens()) return apiFetch(endpoint, options, true);
        }
        return response;
    } finally {
        clearTimeout(timeoutId);
    }
};

const API = {
    search: (query, offset, limit, options) =>
        apiFetch(`/tracks/search?q=${encodeURIComponent(query)}&offset=${offset}&limit=${limit}`, options),

    getPopular: (offset, limit, options) =>
        apiFetch(`/tracks/popular?offset=${offset}&limit=${limit}`, options),

    getTrack: (trackId) => apiFetch(`/tracks/${encodeURIComponent(trackId)}`),

    getLiked: () => apiFetch('/tracks/liked'),

    getRecent: (offset, limit, options) =>
        apiFetch(`/tracks/recent?offset=${offset}&limit=${limit}`, options),

    toggleLike: (trackId, isLiked) =>
        apiFetch(`/tracks/${trackId}/like?is_liked=${!isLiked}`, { method: 'POST' }),

    prefetch: (trackId) =>
        apiFetch(`/tracks/${encodeURIComponent(trackId)}/prefetch`, { method: 'POST' }),

    getPlaylists: () => apiFetch('/playlists'),

    getPlaylistTracks: (playlistId) => apiFetch(`/playlists/${playlistId}/tracks`),

    addTrackToPlaylist: (playlistId, trackId) => {
        const formData = new URLSearchParams();
        formData.append('track_id', trackId);
        return apiFetch(`/playlists/${playlistId}/tracks`, {
            method: 'POST',
            body: formData,
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
        });
    },

    removeTrackFromPlaylist: (playlistId, trackId) =>
        apiFetch(`/playlists/${playlistId}/tracks/${trackId}`, { method: 'DELETE' }),

    deletePlaylist: (playlistId) =>
        apiFetch(`/playlists/${playlistId}`, { method: 'DELETE' }),

    createPlaylist: (name) => {
        const formData = new URLSearchParams();
        formData.append('name', name);
        return apiFetch('/playlists', {
            method: 'POST',
            body: formData,
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
        });
    },

    getCurrentUser: () => apiFetch('/auth/me'),

    getStreamGrant: (trackId) =>
        apiFetch('/tracks/stream/grant', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ track_id: trackId }),
        }),

    logout: () => fetch(`${CONFIG.apiBase}/auth/logout`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: localStorage.getItem('refresh_token') }),
    }),

    // Plain fetch: a 401 here means wrong credentials, so it must not trigger a token refresh.
    /** Create an account. Works for the first one, or if the server allows registration. */
    register: (username, password) => fetch(`${CONFIG.apiBase}/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
    }),

    login: (username, password) => fetch(`${CONFIG.apiBase}/auth/token`, {
        method: 'POST',
        body: new URLSearchParams({ username, password }),
    }),

    /** Log in on a phone with the PIN that the desktop app shows. */
    pair: (pin) => fetch(`${CONFIG.apiBase}/auth/pair`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin }),
    }),

    getPublicConfig: () => fetch(`${CONFIG.apiBase}/config`),

    // Standalone Edition: auto-login the local single-user account (loopback-only on the backend).
    localLogin: () => fetch(`${CONFIG.apiBase}/auth/local`, { method: 'POST' }),

    // Admins only: read the music folder again, and see whether that is still running.
    startRescan: () => apiFetch('/system/index', { method: 'POST' }),

    getScan: () => apiFetch('/system/index'),

    // Desktop edition only: where the user's music is.
    getMusicFolder: () => apiFetch('/system/music-folder'),

    setMusicFolder: (path) =>
        apiFetch('/system/music-folder', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path }),
        }),

    // Desktop edition only: whether YouTube is used.
    getYoutube: () => apiFetch('/system/youtube'),

    setYoutube: (enabled) =>
        apiFetch('/system/youtube', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled }),
        }),

    // Desktop edition only: phones in the same network, and the key for hum to search.
    getPhoneAccess: () => apiFetch('/system/phone'),

    setPhoneAccess: (enabled) =>
        apiFetch('/system/phone', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled }),
        }),

    getHumKey: () => apiFetch('/system/hum-key'),

    setHumKey: (key) =>
        apiFetch('/system/hum-key', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key }),
        }),

    // Answers when the user closes the folder dialog, so give them time.
    browseMusicFolder: () => apiFetch('/system/music-folder/browse', { method: 'POST', timeout: 3600000 }),

    aiShuffle: (trackIds) =>
        apiFetch('/tracks/ai-shuffle', {
            method: 'POST',
            body: JSON.stringify({ track_ids: trackIds }),
            headers: { 'Content-Type': 'application/json' },
        }),

    // FormData body — do NOT set Content-Type; fetch sets it with the correct boundary.
    // Longer than usual, because the server tries again while Google is overloaded.
    identify: (formData) =>
        apiFetch('/ai/identify', { method: 'POST', body: formData, timeout: 60000 }),
};

// Explicit exports for global scope
window.CONFIG = CONFIG;
window.API = API;
