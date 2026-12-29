// main.js - Entry Point
console.log("HumShelf v2.18.5");

const state = {
    user: null,
    isPlaying: false,
    currentTrack: null,
    currentView: 'home',
    likedTrackIds: new Set(),
    queue: [],
    searchMeta: {
        query: '',
        offset: 0,
        limit: 20,
        isFetching: false,
        hasMore: true
    },
    currentTracksContext: [],
    currentTrackIndex: -1,
    currentPlaylistId: null,
    searchAbortController: null // To cancel previous search requests
};

const SHARED_TRACK_KEY = 'shared_track_id';
// These load in parts while scrolling. The other views load everything at once.
const PAGINATED_VIEWS = ['home', 'recent', 'search'];

// --- Core Logic ---
const performSearch = async (query, append = false) => {
    if (!state.user) return [];
    // Cancel any ongoing search request
    if (state.searchAbortController) {
        state.searchAbortController.abort();
    }
    state.searchAbortController = new AbortController();
    const signal = state.searchAbortController.signal;

    if (state.searchMeta.isFetching && append) return;

    if (!append) {
        state.searchMeta.offset = 0;
        state.searchMeta.hasMore = true;
        state.searchMeta.query = query;
        // Only enter "search" mode when there is a query; keep liked/playlist/library/recent
        // intact so headers (Play All, etc.) are not lost to a stale debounced search.
        if (query !== '') {
            state.currentView = 'search';
        }
    }

    state.searchMeta.isFetching = true;
    UI.setLoading(true);

    try {
        let res;
        if (state.currentView === 'home') {
            res = await API.getPopular(state.searchMeta.offset, state.searchMeta.limit, { signal });
        } else if (state.currentView === 'recent') {
            res = await API.getRecent(state.searchMeta.offset, state.searchMeta.limit, { signal });
        } else {
            res = await API.search(query, state.searchMeta.offset, state.searchMeta.limit, { signal });
        }

        // The login has ended while the page was open.
        if (res.status === 401) document.getElementById('auth-modal').style.display = 'flex';
        if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`);
        const tracks = await res.json();

        // If query cleared, and we were in search, reload home
        if (query === '' && state.currentView === 'search') {
            state.searchAbortController = null;
            return loadHome();
        }

        // The search says whether there is more. The other lists fill every page except the last one.
        const hasMoreHeader = res.headers.get('X-Has-More');
        state.searchMeta.hasMore = hasMoreHeader !== null ? hasMoreHeader === 'true' : tracks.length >= state.searchMeta.limit;

        let title = append ? null : (state.currentView === 'home' ? null : null);
        UI.renderTracks(tracks, title, append);
        state.searchMeta.offset += tracks.length;
        return tracks;
    } catch (err) {
        if (err.name === 'AbortError') {
            console.log("Search aborted");
        } else {
            console.error("Search failed:", err);
        }
        return [];
    } finally {
        state.searchMeta.isFetching = false;
        UI.setLoading(false);
        state.searchAbortController = null;
    }
};

let searchDebounceTimer = null;
const debouncedSearch = (q) => {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
        searchDebounceTimer = null;
        performSearch(q);
    }, 500);
};

const cancelPendingSearchDebounce = () => {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = null;
};

/** Log in with username and password, then reload so initApp starts with the new session. */
const submitLogin = async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    const username = form.elements.username.value.trim();
    const password = form.elements.password.value;
    try {
        if (CONFIG.setupRequired) {
            const created = await API.register(username, password);
            if (!created.ok) {
                UI.showToast(await errorMessage(created, 'The account could not be created'));
                return;
            }
            CONFIG.setupRequired = false; // If the login fails now, the next try must not register again.
        }
        const res = CONFIG.pairing ? await API.pair(password) : await API.login(username, password);
        const body = await res.json().catch(() => ({}));
        if (!res.ok) {
            UI.showToast(body.message || "Login failed, try again.");
            return;
        }
        saveTokens(body.access_token, body.refresh_token);
        window.location.reload();
    } catch (err) {
        console.error("Login failed:", err);
        UI.showToast("Connection error. Try again.");
    } finally {
        button.disabled = false;
    }
};

/** On a new server, turn the login window into one that creates the first account. */
const showSetup = () => {
    document.getElementById('auth-title').innerText = 'Create your account';
    document.getElementById('auth-text').innerText = 'This is a new HumShelf server, and the first account is yours.';
    const form = document.getElementById('login-form');
    form.elements.password.autocomplete = 'new-password';
    form.elements.password.minLength = 8;
    form.elements.password.placeholder = 'Password (at least 8 characters)';
    form.querySelector('button[type="submit"]').innerText = 'Create account';
    document.getElementById('auth-modal').style.display = 'flex';
};

/** On a phone in the network of the desktop app, turn the login window into one that asks for the PIN. */
const showPairing = () => {
    CONFIG.pairing = true;
    document.getElementById('auth-title').innerText = 'Connect to HumShelf';
    document.getElementById('auth-text').innerText = 'Enter the PIN from Settings in HumShelf on your computer.';
    const form = document.getElementById('login-form');
    form.elements.username.hidden = true;
    form.elements.username.required = false;
    form.elements.password.type = 'text';
    form.elements.password.inputMode = 'numeric';
    form.elements.password.autocomplete = 'one-time-code';
    form.elements.password.placeholder = 'PIN';
    form.querySelector('button[type="submit"]').innerText = 'Connect';
    document.getElementById('auth-modal').style.display = 'flex';
};

/** Load the logged-in user. An expired login is renewed; a rejected one is forgotten. */
const restoreSession = async () => {
    try {
        const res = await API.getCurrentUser();
        if (res.ok) {
            state.user = await res.json();
            document.getElementById('auth-modal').style.display = 'none';
        } else if (res.status === 401 && !localStorage.getItem('refresh_token')) {
            // apiFetch has already removed a refresh token that the server refuses.
            clearTokens();
        }
    } catch (e) {
        // Keep the login: the server may just be restarting.
        console.error('[Auth] Verification error:', e);
    }
};

/** End the session on the server and in this browser. */
const logout = async () => {
    try {
        await API.logout();
    } catch (e) {
        console.error('[Auth] Logout error:', e);
    }
    clearTokens();
    window.location.reload();
};

/** Reading the music folder again, for admins. New files are usually found without it. */
const LIBRARY_SCAN = {
    start: async (button) => {
        button.disabled = true;
        try {
            const res = await API.startRescan();
            if (!res.ok) {
                UI.showToast(await errorMessage(res, 'The music folder could not be read'));
                return;
            }
            UI.showToast('Reading your music...');
            await LIBRARY_SCAN.wait();
        } catch (err) {
            UI.showToast('Connection error. Try again.');
        } finally {
            button.disabled = false;
        }
    },

    /** Show the songs once the folder is read. A large folder can take minutes. */
    wait: async () => {
        let scan;
        do {
            await new Promise((resolve) => setTimeout(resolve, 1500));
            const res = await API.getScan().catch(() => null);
            if (!res?.ok) return;
            scan = await res.json();
        } while (scan.scanning);
        UI.showToast(scan.songs === 1 ? '1 song in your library' : `${scan.songs} songs in your library`);
        // Do not replace a search or a playlist that was opened in the meantime.
        if (state.currentView === 'home') await loadHome();
    },
};

// --- Music folder (desktop edition) ---
/** Switch for YouTube in the music folder window (desktop edition). */
const YOUTUBE = {
    box: () => document.getElementById('youtube-enabled'),

    load: async () => {
        const res = await API.getYoutube().catch(() => null);
        if (res?.ok) YOUTUBE.apply(await res.json());
    },

    apply: ({ enabled, fixed }) => {
        YOUTUBE.box().checked = enabled;
        YOUTUBE.box().disabled = fixed;
        YOUTUBE.box().title = fixed ? 'The YOUTUBE_ENABLED environment variable sets this.' : '';
        CONFIG.youtube = enabled;
    },

    /** Used at once, without a restart. */
    change: async () => {
        const wanted = YOUTUBE.box().checked;
        YOUTUBE.box().disabled = true;
        const res = await API.setYoutube(wanted).catch(() => null);
        if (res?.ok) {
            YOUTUBE.apply(await res.json());
            UI.showToast(wanted ? 'YouTube is on' : 'YouTube is off');
            if (state.currentView === 'home') await loadHome();
            return;
        }
        YOUTUBE.apply({ enabled: !wanted, fixed: false });
        UI.showToast(res ? await errorMessage(res, 'The choice could not be saved') : 'Connection error. Try again.');
    },
};

const MUSIC_FOLDER = {
    el: (id) => document.getElementById(`music-folder-${id}`),

    /** Offer the choice in the sidebar, and ask on the first start. */
    init: async () => {
        const res = await API.getMusicFolder();
        if (!res.ok) return;
        const folder = await res.json();
        document.getElementById('btn-music-folder').hidden = false;
        if (!folder.chosen && !folder.fixed) MUSIC_FOLDER.show(folder);
        else if (!folder.available) UI.showToast('Your music folder was not found. Is the drive connected?');
    },

    show: (folder) => {
        if (CONFIG.youtubeAvailable) YOUTUBE.load();
        MUSIC_FOLDER.el('title').innerText = folder.chosen || folder.fixed ? 'Music sources' : 'Where is your music?';
        MUSIC_FOLDER.el('path').value = folder.is_own && !folder.fixed ? '' : folder.path;
        MUSIC_FOLDER.el('path').disabled = folder.fixed;
        MUSIC_FOLDER.el('browse').hidden = !folder.can_browse || folder.fixed;
        MUSIC_FOLDER.el('buttons').hidden = folder.fixed;
        MUSIC_FOLDER.el('own').title = folder.own_path;
        MUSIC_FOLDER.error(folder.fixed ? 'The MUSIC_PATH environment variable sets this folder.' : '');
        document.getElementById('music-folder-modal').style.display = 'flex';
    },

    error: (text) => { MUSIC_FOLDER.el('error').innerText = text; },

    open: async () => {
        const res = await API.getMusicFolder();
        if (res.ok) MUSIC_FOLDER.show(await res.json());
        else UI.showToast(await errorMessage(res, 'The music folder is not available'));
    },

    browse: async () => {
        const button = MUSIC_FOLDER.el('browse');
        button.disabled = true;
        MUSIC_FOLDER.error('');
        try {
            const res = await API.browseMusicFolder();
            if (!res.ok) MUSIC_FOLDER.error(await errorMessage(res, 'The folder window could not be opened'));
            else MUSIC_FOLDER.el('path').value = (await res.json()).path || MUSIC_FOLDER.el('path').value;
        } catch (err) {
            MUSIC_FOLDER.error('The folder window could not be opened');
        } finally {
            button.disabled = false;
        }
    },

    save: async (path) => {
        MUSIC_FOLDER.error('');
        try {
            const res = await API.setMusicFolder(path);
            if (!res.ok) {
                MUSIC_FOLDER.error(await errorMessage(res, 'The folder could not be used'));
                return;
            }
        } catch (err) {
            MUSIC_FOLDER.error('Connection error. Try again.');
            return;
        }
        document.getElementById('music-folder-modal').style.display = 'none';
        UI.showToast('Reading your music...');
        await LIBRARY_SCAN.wait();
    },
};

// --- Initialization ---
const initApp = async () => {
    captureSharedTrack();
    // Bound before any await so an early submit never falls back to a native form post.
    document.getElementById('login-form')?.addEventListener('submit', submitLogin);

    // Auth Check
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    if (window.location.hash) {
        // Remove tokens from the address bar and the browser history immediately.
        window.history.replaceState(null, null, window.location.pathname);
    }
    if (hashParams.get('login_error')) UI.showToast(hashParams.get('login_error'));
    // Security trade-off: tokens stored in localStorage are accessible to any JS on this
    // origin (XSS risk). For a self-hosted instance this is acceptable; the alternative is
    // HttpOnly cookies with SameSite=Strict.
    if (localStorage.getItem('token')) await restoreSession();
    // An existing login wins, so that a prepared link cannot switch the account.
    if (!state.user && hashParams.get('access_token')) {
        saveTokens(hashParams.get('access_token'), hashParams.get('refresh_token'));
        await restoreSession();
    }

    // Fetch system configuration (Google Client ID, etc.)
    try {
        console.log('[App] Fetching system config...');
        const configRes = await API.getPublicConfig();
        if (configRes.ok) {
            const sysConfig = await configRes.json();
            CONFIG.googleClientId = sysConfig.google_client_id;
            CONFIG.authMode = sysConfig.auth_mode;
            CONFIG.profile = sysConfig.profile;
            CONFIG.youtube = sysConfig.youtube_enabled;
            CONFIG.youtubeAvailable = sysConfig.youtube_available;
            document.body.classList.toggle('without-youtube', !sysConfig.youtube_available);
            CONFIG.humAvailable = sysConfig.hum_search_available;
            document.body.classList.toggle('without-hum', !sysConfig.hum_search_available);
            CONFIG.setupRequired = sysConfig.setup_required;
            CONFIG.isDesktop = sysConfig.is_desktop;
            CONFIG.humSearch = sysConfig.hum_search_enabled;
            CONFIG.aiRadio = sysConfig.ai_radio_enabled;
            document.body.classList.toggle('with-ai-radio', sysConfig.ai_radio_enabled);
            CONFIG.pairingEnabled = sysConfig.pairing_enabled;
            console.log('[App] System config loaded. Profile:', sysConfig.profile, 'auth:', sysConfig.auth_mode);
        } else {
            console.warn('[App] Failed to fetch system config:', configRes.status);
        }
    } catch (e) {
        console.error('[App] Error during system config fetch:', e);
    }

    // Standalone Edition: silently auto-login the local single-user account (no login screen).
    if (!state.user && CONFIG.authMode === 'local') {
        try {
            const res = await API.localLogin();
            if (res.ok) {
                const data = await res.json();
                saveTokens(data.access_token, data.refresh_token);
                state.user = data.user || (await (await API.getCurrentUser()).json());
                document.getElementById('auth-modal').style.display = 'none';
                console.log('[Auth] Local auto-login as', state.user?.username);
            } else {
                // Only the computer itself logs in without a PIN.
                console.warn('[Auth] Local login failed:', res.status);
                if (res.status === 403 && CONFIG.pairingEnabled) showPairing();
            }
        } catch (e) {
            console.error('[Auth] Local login error:', e);
        }
    }

    // Without a login there is nothing to see.
    if (state.user) await loadHome().catch((e) => console.error('[App] Failed to load home tracks:', e));
    else document.getElementById('auth-modal').style.display = 'flex';

    // Google is only contacted if its login is configured.
    if (!state.user && CONFIG.googleClientId) initGoogleLogin();
    if (!state.user && CONFIG.setupRequired) showSetup();

    // The desktop edition logs in by itself, so logging out only makes sense on a phone that is connected to it.
    document.getElementById('btn-logout').hidden = !state.user || (CONFIG.authMode === 'local' && SETTINGS.available());
    document.getElementById('btn-rescan').hidden = state.user?.role !== 'admin';
    document.getElementById('music-folder-form').addEventListener('submit', (event) => {
        event.preventDefault();
        MUSIC_FOLDER.save(MUSIC_FOLDER.el('path').value);
    });
    document.getElementById('new-playlist-form').addEventListener('submit', submitNewPlaylist);
    YOUTUBE.box().addEventListener('change', YOUTUBE.change);
    if (state.user && SETTINGS.available()) {
        SETTINGS.init();
        MUSIC_FOLDER.init().catch((err) => console.error('[App] Music folder check failed:', err));
    }

    PLAYER.init();
    initEventListeners();
    initInfiniteScroll();
    
    console.log('[App] Initialization complete.');
    UI.setLoading(false);

    await openSharedTrack();
};

const initGoogleLogin = () => {
    document.getElementById('google-login').hidden = false;
    const script = document.createElement('script');
    script.src = 'https://accounts.google.com/gsi/client';
    script.async = true;
    document.head.append(script);
    const checkGoogle = setInterval(() => {
        if (window.google?.accounts) {
            clearInterval(checkGoogle);
            window.google.accounts.id.initialize({
                client_id: CONFIG.googleClientId,
                ux_mode: 'redirect',
                login_uri: `${CONFIG.apiBase}/auth/google/login`
            });
            const btn = document.getElementById(CONFIG.googleBtnId);
            if (btn) window.google.accounts.id.renderButton(btn, { theme: 'outline', size: 'large' });
        }
    }, 100);
};

const initEventListeners = () => {
    // Search
    const searchInput = document.getElementById('main-search');
    const clearBtn = document.getElementById('btn-clear-search');

    searchInput?.addEventListener('input', (e) => {
        const query = e.target.value;
        if (clearBtn) clearBtn.classList.toggle('visible', query.length > 0);
        debouncedSearch(query);
    });

    searchInput?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            const query = e.target.value;
            performSearch(query);
        }
    });

    clearBtn?.addEventListener('click', () => {
        if (searchInput) {
            searchInput.value = '';
            searchInput.focus();
            clearBtn.classList.remove('visible');
            loadHome();
        }
    });

    // Navigation
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', () => {
            const view = item.dataset.view;
            document.querySelectorAll('.nav-item').forEach(i => i.classList.remove('active'));
            item.classList.add('active');

            // Clear search on any navigation (and drop stale debounced performSearch)
            cancelPendingSearchDebounce();
            if (state.searchAbortController) {
                state.searchAbortController.abort();
                state.searchAbortController = null;
            }
            if (searchInput) {
                searchInput.value = '';
                if (clearBtn) clearBtn.classList.remove('visible');
            }

            if (view === 'search') {
                const scrollContainer = document.querySelector('.main-content');
                if (scrollContainer) scrollContainer.scrollTop = 0;
                if (searchInput) {
                    searchInput.focus();
                }
                loadHome(); // Alias for search home
            } else if (view === 'home') loadHome();
            else if (view === 'recent') loadRecentSongs();
            else if (view === 'liked') loadLikedSongs();
            else if (view === 'library') loadLibrary();
        });
    });

    // Hum-to-search
    document.getElementById('btn-hum-search')?.addEventListener('click', triggerHumToSearch);

    // Player Buttons
    document.getElementById('btn-play')?.addEventListener('click', async () => {
        const audio = document.getElementById('main-audio');
        if (!audio) return;
        if (audio.paused) {
            // Re-grant if the signed URL has expired (TTL 10 min; user may have been away longer)
            const expired = state.streamUrlExpiresAt && Date.now() >= state.streamUrlExpiresAt;
            if (expired && state.currentTrack) {
                const t = state.currentTrack;
                await playTrack(t.id, t.title, t.artist, t.thumbnail);
                return;
            }
            try {
                await audio.play();
            } catch (_) {
                // play() rejected (e.g. URL expired mid-session) — re-grant and restart
                if (state.currentTrack) {
                    const t = state.currentTrack;
                    await playTrack(t.id, t.title, t.artist, t.thumbnail);
                    return;
                }
            }
        } else {
            audio.pause();
        }
        UI.initIcons();
    });
    document.getElementById('btn-next')?.addEventListener('click', playNext);
    document.getElementById('btn-prev')?.addEventListener('click', playPrevious);
    document.getElementById('btn-ai-shuffle')?.addEventListener('click', triggerAiShuffle);
    document.getElementById('btn-repeat')?.addEventListener('click', PLAYER.cycleRepeat);
    document.getElementById('btn-like')?.addEventListener('click', () => {
        if (state.currentTrack) toggleLike(state.currentTrack.id);
    });
    document.getElementById('btn-share')?.addEventListener('click', () => {
        if (state.currentTrack) shareItem(state.currentTrack.id, 'track');
    });
};

const initInfiniteScroll = () => {
    const trigger = document.getElementById('infinite-scroll-trigger');
    const scrollContainer = document.querySelector('.main-content');

    if (!trigger || !scrollContainer) {
        console.warn('[InfiniteScroll] Required elements not found:', { trigger: !!trigger, scrollContainer: !!scrollContainer });
        return;
    }

    const observer = new IntersectionObserver((entries) => {
        const entry = entries[0];
        if (entry.isIntersecting && state.searchMeta.hasMore && !state.searchMeta.isFetching) {
            console.log('[InfiniteScroll] Triggering loadMore');
            loadMore();
        }
    }, {
        root: scrollContainer,
        threshold: 0.01,
        rootMargin: '100px'
    });

    observer.observe(trigger);
    console.log('[InfiniteScroll] Observer attached to trigger');
};

// --- View Loaders ---
window.loadHome = async () => {
    state.currentView = 'home';
    state.currentPlaylistId = null;
    return loadHomeTracks(false);
};

window.loadRecentSongs = async () => {
    state.currentView = 'recent';
    state.currentPlaylistId = null;
    return loadHomeTracks(false);
};

window.loadMore = async () => {
    // Liked / playlist / library load full lists in one shot — do not paginate or the
    // append path calls renderTracks(..., null, true) which hides the view header (Play All, etc.).
    if (!PAGINATED_VIEWS.includes(state.currentView)) {
        return;
    }
    if (state.searchMeta.query) {
        return performSearch(state.searchMeta.query, true);
    } else {
        return loadHomeTracks(true);
    }
};

window.loadHomeTracks = async (append = false) => {
    return performSearch('', append);
};

window.loadLikedSongs = async () => {
    state.currentView = 'liked';
    state.currentPlaylistId = null;
    state.searchMeta.hasMore = false;
    UI.setLoading(false);
    try {
        const res = await API.getLiked();
        if (res.status === 401) {
            UI.showToast("Log in to see your liked songs!");
            document.getElementById('auth-modal').style.display = 'flex';
            // Show empty state for liked songs
            document.getElementById('track-list').innerHTML = `
                <div class="empty-state animate-fade">
                    <i data-lucide="heart" style="width: 48px; height: 48px; color: var(--primary); margin-bottom: 20px;"></i>
                    <h2>Favorites Locked</h2>
                    <p>Log in to keep track of your favorite songs across devices.</p>
                </div>
            `;
            UI.initIcons();
            return;
        }
        if (res.ok) {
            const tracks = await res.json();
            state.currentView = 'liked';
            UI.renderTracks(tracks, "Liked Songs");
        }
    } catch (err) {
        console.error("Liked songs load failed:", err);
    }
};

window.loadPlaylist = async (playlistId, name = "Playlist") => {
    cancelPendingSearchDebounce();
    if (state.searchAbortController) {
        state.searchAbortController.abort();
        state.searchAbortController = null;
    }
    state.currentView = 'playlist';
    state.currentPlaylistId = playlistId;
    state.searchMeta.hasMore = false;
    UI.setLoading(true);
    try {
        const res = await API.getPlaylistTracks(playlistId);
        if (res.status === 401) {
            UI.showToast("Log in to see your playlists!");
            document.getElementById('auth-modal').style.display = 'flex';
            return;
        }
        if (res.ok) {
            const tracks = await res.json();
            state.currentView = 'playlist';
            UI.renderTracks(tracks, name);
        }
    } catch (err) {
        console.error("Playlist load failed:", err);
    } finally {
        UI.setLoading(false);
    }
};

window.loadLibrary = async () => {
    state.currentView = 'library';
    state.currentPlaylistId = null;
    UI.setLoading(false);
    const trackList = document.getElementById('track-list');
    const viewTitle = document.querySelector('#content-view h1');

    if (viewTitle) {
        viewTitle.style.display = 'block';
        viewTitle.innerText = "Your Library";
    }

    trackList.innerHTML = '<div class="loading-spinner"></div>';

    try {
        const res = await API.getPlaylists();
        if (res.status === 401) {
            trackList.innerHTML = `
                <div class="empty-state animate-fade">
                    <i data-lucide="lock" style="width: 48px; height: 48px; color: var(--primary); margin-bottom: 20px;"></i>
                    <h2>Library Locked</h2>
                    <p>Please log in to view and manage your personal playlists.</p>
                    <button class="btn-primary" data-action="show-modal" data-modal="auth-modal" style="margin-top: 20px;">
                        Sign In with Google
                    </button>
                </div>
            `;
            UI.initIcons();
            return;
        }

        const playlists = await res.json();
        if (!Array.isArray(playlists) || playlists.length === 0) {
            trackList.innerHTML = `
                <div class="empty-state animate-fade">
                    <i data-lucide="music" style="width: 48px; height: 48px; color: var(--text-muted); margin-bottom: 20px;"></i>
                    <h2>No Playlists Yet</h2>
                    <p>Create your first playlist to start building your library.</p>
                    <button class="btn-primary" data-action="create-playlist" style="margin-top: 20px; width: auto; padding: 12px 24px;">
                        Create Playlist
                    </button>
                </div>
            `;
            UI.initIcons();
            return;
        }

        trackList.innerHTML = playlists.map(p => `
            <div class="track-card animate-fade" data-action="open-playlist" data-playlist-id="${escapeHtml(p.id)}" data-playlist-name="${escapeHtml(p.name)}">
                <div class="card-image-container">
                    <div class="track-image" style="background: var(--bg-glass); display: flex; align-items: center; justify-content: center; height: 100%;">
                        <i data-lucide="music" style="width: 48px; height: 48px; color: var(--primary);"></i>
                    </div>
                </div>
                <div class="track-info">
                    <div class="title">${escapeHtml(p.name)}</div>
                    <div class="artist">Playlist</div>
                </div>
            </div>
        `).join('');
        UI.initIcons();
    } catch (err) {
        console.error("Library load failed:", err);
        trackList.innerHTML = '<p>Error loading library. Please try again later.</p>';
    }
};

/** Record a like under every id the track is known by (internal UUID and YouTube video id). */
const setLikeState = (ids, isLiked) => {
    ids.filter(Boolean).forEach((id) => {
        if (isLiked) state.likedTrackIds.add(id); else state.likedTrackIds.delete(id);
    });
};

/** Adopt the server's is_liked flag for a track; responses without the flag change nothing. */
window.rememberLikeState = (track) => {
    if (typeof track.is_liked !== 'boolean') return;
    setLikeState([trackPlaybackId(track), track.remote_id], track.is_liked);
};

window.toggleLike = async (trackId) => {
    // Guard: show login modal immediately without a network round-trip
    if (!state.user) {
        UI.showToast("Login required to like tracks!");
        document.getElementById('auth-modal').style.display = 'flex';
        return;
    }
    const isLiked = state.likedTrackIds.has(trackId);
    try {
        const res = await API.toggleLike(trackId, isLiked);
        if (res.status === 401) {
            UI.showToast("Login required to like tracks!");
            document.getElementById('auth-modal').style.display = 'flex';
            return;
        }
        if (res.ok) {
            const { track_id: internalId, remote_id: remoteId } = await res.json();
            setLikeState([trackId, internalId, remoteId], !isLiked);
            UI.syncLikeButtons();
        } else {
            UI.showToast("Could not update like, try again.");
        }
    } catch (err) {
        console.error("Toggle like failed:", err);
        UI.showToast("Connection error. Try again.");
    }
};

window.shareItem = async (id, type) => {
    const url = `${window.location.origin}/?${type}=${encodeURIComponent(id)}`;
    try {
        await navigator.clipboard.writeText(url);
        UI.showToast("Copied to clipboard!");
    } catch (err) {
        console.error("Copy share link failed:", err);
        UI.showToast("Could not copy the link");
    }
};

/**
 * Remember a /?track=<id> share link before initApp clears the URL. Kept in
 * sessionStorage so it survives the redirect through Google login.
 */
const captureSharedTrack = () => {
    const url = new URL(window.location.href);
    const trackId = url.searchParams.get('track');
    if (!trackId) return;
    sessionStorage.setItem(SHARED_TRACK_KEY, trackId);
    url.searchParams.delete('track');
    window.history.replaceState(null, '', url);
};

/** Play the track from a share link, asking for login first when needed. */
const openSharedTrack = async () => {
    const trackId = sessionStorage.getItem(SHARED_TRACK_KEY);
    if (!trackId) return;
    if (!state.user) {
        UI.showToast("Log in to play the shared track");
        document.getElementById('auth-modal').style.display = 'flex';
        return;
    }
    sessionStorage.removeItem(SHARED_TRACK_KEY);
    try {
        const res = await API.getTrack(trackId);
        if (!res.ok) {
            UI.showToast(res.status === 404 ? "Shared track not found" : "Could not open the shared track");
            return;
        }
        const track = await res.json();
        rememberLikeState(track);
        await playTrack(trackPlaybackId(track), track.title, track.artist, track.thumbnail);
    } catch (err) {
        console.error("Open shared track failed:", err);
        UI.showToast("Could not open the shared track");
    }
};

window.createNewPlaylist = () => {
    if (!state.user) {
        UI.showToast("Please login to create playlists!");
        document.getElementById('auth-modal').style.display = 'flex';
        return;
    }

    document.getElementById('new-playlist-form').reset();
    document.getElementById('new-playlist-modal').style.display = 'flex';
    document.getElementById('new-playlist-name').focus();
};

const submitNewPlaylist = async (event) => {
    event.preventDefault();
    const name = document.getElementById('new-playlist-name').value.trim();
    if (!name) return;
    document.getElementById('new-playlist-modal').style.display = 'none';

    try {
        const res = await API.createPlaylist(name);
        if (res.ok) {
            UI.showToast(`Playlist "${name}" created!`);
            if (state.currentView === 'library') {
                loadLibrary();
            }
        } else {
            UI.showToast(await errorMessage(res, 'Failed to create playlist'));
        }
    } catch (err) {
        console.error("Create playlist failed:", err);
        UI.showToast("Connection error. Try again.");
    }
};

window.removeFromPlaylist = async (trackId) => {
    if (!state.currentPlaylistId) return;

    try {
        const res = await API.removeTrackFromPlaylist(state.currentPlaylistId, trackId);
        if (res.ok) {
            UI.showToast("Track removed from playlist");
            // Reload the current playlist view
            const viewTitle = document.querySelector('#content-view h1');
            const playlistName = viewTitle ? viewTitle.innerText.split(' Play All')[0].trim() : "Playlist";
            loadPlaylist(state.currentPlaylistId, playlistName);
        } else {
            UI.showToast(await errorMessage(res, 'Failed to remove track'));
        }
    } catch (err) {
        console.error("Remove track failed:", err);
        UI.showToast("Connection error. Try again.");
    }
};

window.triggerAiShuffle = async () => {
    if (!state.user) {
        UI.showToast("Log in to use AI Shuffle");
        document.getElementById('auth-modal').style.display = 'flex';
        return;
    }
    const contextIds = (state.currentTracksContext || []).map(t => trackPlaybackId(t)).filter(Boolean);
    if (contextIds.length === 0 && !state.currentTrack) {
        UI.showToast("Play something first to use AI Shuffle");
        return;
    }
    // Include current track if context is empty (single-track scenario)
    const ids = contextIds.length > 0 ? contextIds : [trackPlaybackId(state.currentTrack)].filter(Boolean);

    UI.showToast("AI is curating your next tracks...");
    try {
        const res = await API.aiShuffle(ids);
        if (!res.ok) {
            UI.showToast(await errorMessage(res, "AI shuffle failed, try again."));
            return;
        }
        const tracks = await res.json();
        if (!tracks.length) {
            UI.showToast(CONFIG.youtube
                ? "AI returned no suggestions — try again."
                : "None of the songs that the AI suggested are in your library.");
            return;
        }
        tracks.forEach((t) => {
            rememberLikeState(t);
            state.queue.push(t);
        });
        UI.renderQueue();
        // Start immediately when called at end-of-context: audio.ended is true
        // but state.isPlaying hasn't been reset yet. Also handle the paused/idle case.
        const audio = document.getElementById('main-audio');
        const audioIdle = !audio || audio.paused || audio.ended;
        if (!state.isPlaying || audioIdle) {
            const first = state.queue.shift();
            UI.renderQueue();
            playTrack(trackPlaybackId(first), first.title, first.artist, first.thumbnail);
        } else {
            UI.showToast(`Added ${tracks.length} tracks to queue`);
        }
    } catch (err) {
        console.error("AI shuffle error:", err);
        UI.showToast("AI shuffle failed — check your connection.");
    }
};

window.triggerHumToSearch = async () => {
    if (!state.user) {
        UI.showToast("Log in to use hum-to-search");
        document.getElementById('auth-modal').style.display = 'flex';
        return;
    }

    if (!CONFIG.humSearch) {
        if (SETTINGS.available()) SETTINGS.open('hum');
        else UI.showToast("Hum to search is not set up on this HumShelf yet");
        return;
    }

    if (!navigator.mediaDevices?.getUserMedia) {
        // Browsers offer the microphone only to pages with HTTPS and to this computer itself.
        UI.showToast(window.isSecureContext ? "Microphone not supported in this browser" : "The microphone needs an HTTPS address");
        return;
    }

    let stream;
    try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
    } catch {
        UI.showToast("Microphone access denied");
        return;
    }

    const modal = document.getElementById('hum-modal');
    const recordingState = document.getElementById('hum-recording-state');
    const identifyingState = document.getElementById('hum-identifying-state');
    const countdownEl = document.getElementById('hum-countdown');

    // Reset to recording state
    recordingState.style.display = 'block';
    identifyingState.style.display = 'none';
    const DURATION = 10;
    countdownEl.textContent = DURATION;
    modal.style.display = 'flex';

    const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : 'audio/webm';
    const recorder = new MediaRecorder(stream, { mimeType });
    const chunks = [];
    recorder.ondataavailable = e => { if (e.data.size > 0) chunks.push(e.data); };

    let cancelled = false;
    let ticker = null;

    const stopAll = () => {
        clearInterval(ticker);
        recorder.state !== 'inactive' && recorder.stop();
        stream.getTracks().forEach(t => t.stop());
    };

    document.getElementById('btn-hum-cancel').onclick = () => {
        cancelled = true;
        stopAll();
        modal.style.display = 'none';
    };

    let remaining = DURATION;
    ticker = setInterval(() => {
        remaining--;
        countdownEl.textContent = remaining;
        if (remaining <= 0) stopAll();
    }, 1000);

    recorder.start();

    recorder.onstop = async () => {
        clearInterval(ticker);
        if (cancelled) return;

        recordingState.style.display = 'none';
        identifyingState.style.display = 'block';

        const blob = new Blob(chunks, { type: mimeType });
        const formData = new FormData();
        formData.append('audio', blob, 'hum.webm');

        try {
            const res = await API.identify(formData);
            modal.style.display = 'none';

            if (!res.ok) {
                UI.showToast(await errorMessage(res, "Could not identify the melody"));
                return;
            }

            const data = await res.json();
            const query = `${data.artist} - ${data.title}`;
            const searchInput = document.getElementById('main-search');
            const clearBtn = document.getElementById('btn-clear-search');
            searchInput.value = query;
            clearBtn.classList.add('visible');
            performSearch(query);
        } catch (err) {
            modal.style.display = 'none';
            if (err.name === 'AbortError') {
                UI.showToast("Request timed out — check your connection");
            } else {
                UI.showToast("Connection error — try again");
            }
            console.error("Hum-to-search error:", err);
        }
    };
};

document.addEventListener('DOMContentLoaded', initApp);
