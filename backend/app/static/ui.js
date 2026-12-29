// ui.js - DOM & Rendering
const FALLBACK_THUMBNAIL = '/static/assets/no-cover.png';

/**
 * Escape text for use in an HTML template, both between tags and inside quoted attributes.
 * Everything from the API must go through this: titles, names and thumbnails come from outside.
 */
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"'`]/g, (c) => `&#${c.charCodeAt(0)};`);

/** Thumbnail URL of a track, or the default picture (older rows can hold the text "null"). */
const thumbnailUrl = (track) =>
    (track.thumbnail && track.thumbnail !== 'null' && track.thumbnail !== 'undefined')
        ? track.thumbnail
        : FALLBACK_THUMBNAIL;

/**
 * Click actions, named by data-action attributes. Inline onclick handlers are not possible: the
 * Content-Security-Policy blocks them, so that text from outside can never run as code.
 * Track cards carry only an id; the track itself is looked up in state.
 */
const cardTrack = (el) => {
    const id = el.closest('.track-card')?.dataset.trackId;
    return state.currentTracksContext.find((t) => trackPlaybackId(t) === id);
};

const queueCardTrack = (el, top) => {
    const track = cardTrack(el);
    if (track) addToQueue(trackPlaybackId(track), track.title, track.artist, thumbnailUrl(track), top);
};

const ACTIONS = {
    'play-track': (el) => {
        const track = cardTrack(el);
        if (track) playTrack(trackPlaybackId(track), track.title, track.artist, thumbnailUrl(track));
    },
    'share-track': (el) => shareItem(el.closest('.track-card').dataset.trackId, 'track'),
    'queue-track': (el) => queueCardTrack(el, false),
    'queue-track-next': (el) => queueCardTrack(el, true),
    'remove-from-playlist': (el) => removeFromPlaylist(el.closest('.track-card').dataset.trackId),
    'select-playlist': (el) => showPlaylistSelector(el.closest('.track-card').dataset.trackId),
    'like-track': (el) => toggleLike(el.closest('.track-card').dataset.trackId),
    'add-to-playlist': (el) => addTrackToPlaylist(el.dataset.playlistId, el.dataset.trackId),
    'open-playlist': (el) => loadPlaylist(el.dataset.playlistId, el.dataset.playlistName),
    'create-playlist': () => createNewPlaylist(),
    'delete-playlist': () => deleteCurrentPlaylist(),
    'play-all': () => playAll(),
    'play-random': () => playRandom(),
    'load-more': () => loadMore(),
    'toggle-queue': () => toggleQueue(),
    'remove-from-queue': (el) => removeFromQueue(Number(el.dataset.index)),
    'show-modal': (el) => { document.getElementById(el.dataset.modal).style.display = 'flex'; },
    'logout': () => logout(),
    'open-settings': () => SETTINGS.open(),
    'remove-hum-key': () => HUM_KEY.save(null),
    'open-help': () => HELP.open(),
    'show-help-topic': (el) => HELP.show(el.dataset.topic),
    'toggle-help-clip': (el) => HELP.toggleClip(el),
    'rescan-music': (el) => LIBRARY_SCAN.start(el),
    'open-music-folder': () => MUSIC_FOLDER.open(),
    'browse-music-folder': () => MUSIC_FOLDER.browse(),
    'use-own-folder': () => MUSIC_FOLDER.save(null),
    'hide-modal': (el) => { document.getElementById(el.dataset.modal).style.display = 'none'; },
};

document.addEventListener('click', (event) => {
    const el = event.target.closest('[data-action]');
    if (!el || !ACTIONS[el.dataset.action]) return;
    event.preventDefault();
    ACTIONS[el.dataset.action](el);
});

// Image errors do not bubble, so listen in the capture phase.
document.addEventListener('error', (event) => {
    const img = event.target;
    // Compare the attribute, because img.src is always a full URL. Without this check, a missing picture loops forever.
    if (img instanceof HTMLImageElement && img.getAttribute('src') !== FALLBACK_THUMBNAIL) img.src = FALLBACK_THUMBNAIL;
}, true);

const UI = {
    initIcons: () => {
        if (window.lucide) {
            window.lucide.createIcons();
        }
    },

    showToast: (message) => {
        const toast = document.getElementById('toast');
        if (!toast) return;
        toast.innerText = message;
        toast.classList.add('show');
        clearTimeout(UI._toastTimer);
        UI._toastTimer = setTimeout(() => toast.classList.remove('show'), Math.max(3000, message.length * 70));
    },

    /**
     * Highlight the track card matching state.currentTrack as "now playing".
     * Toggles the accent border/title (.now-playing) and freezes the equalizer
     * animation while paused (.paused). Safe to call on every render and on
     * every play/pause; matches by the data-track-id set in renderTracks.
     */
    markNowPlaying: () => {
        const activeId = state.currentTrack ? state.currentTrack.id : null;
        document.querySelectorAll('.track-card').forEach((card) => {
            const isActive = !!activeId && card.dataset.trackId === activeId;
            card.classList.toggle('now-playing', isActive);
            card.classList.toggle('paused', isActive && !state.isPlaying);
        });
    },

    /** Update the player-bar heart and every visible card heart from state.likedTrackIds. */
    syncLikeButtons: () => {
        const paint = (btn, isLiked) => {
            if (!btn) return;
            btn.classList.toggle('active', isLiked);
            btn.querySelector('i, svg')?.setAttribute('fill', isLiked ? 'currentColor' : 'none');
        };
        const current = state.currentTrack;
        paint(document.getElementById('btn-like'), !!current && state.likedTrackIds.has(current.id));
        document.querySelectorAll('.track-card').forEach((card) => {
            paint(card.querySelector('.card-like-btn'), state.likedTrackIds.has(card.dataset.trackId));
        });
    },

    renderTracks: (tracks, title = null, append = false) => {
        if (!tracks || !Array.isArray(tracks)) {
            console.error("[UI] Invalid tracks data provided to renderTracks:", tracks);
            if (!append) document.getElementById('track-list').innerHTML = '';
            return;
        }
        console.log(`[UI] Rendering ${tracks.length} tracks for: ${title || 'Current View'} (append=${append})`);
        const list = document.getElementById('track-list');
        const viewTitle = document.querySelector('#content-view h1');
        if (!list) return;

        if (viewTitle) {
            if (title) {
                viewTitle.style.display = 'block';
                if (state.currentView === 'playlist' || state.currentView === 'liked') {
                    viewTitle.style.display = 'flex';
                    viewTitle.style.alignItems = 'center';
                    viewTitle.style.gap = '16px';
                    viewTitle.style.flexWrap = 'wrap';
                    viewTitle.innerHTML = `
                        <span style="flex-shrink: 0;">${escapeHtml(title)}</span>
                        <div style="display: flex; gap: 12px; align-items: center;">
                            <button class="btn-primary header-btn" style="width: auto; position: relative; z-index: 10;" data-action="play-all">
                                <i data-lucide="play" style="width: 16px; height: 16px; margin-right: 8px;"></i> Play All
                            </button>
                            <button class="btn-primary header-btn" style="width: auto; background: var(--bg-glass); border: 1px solid var(--primary); position: relative; z-index: 10;" data-action="play-random">
                                <i data-lucide="shuffle" style="width: 16px; height: 16px; margin-right: 8px;"></i> Play Random
                            </button>
                            ${state.currentView === 'playlist' ? `
                                <button class="btn-primary header-btn" style="width: auto; background: #ef444422; border: 1px solid #ef4444; color: #ef4444; position: relative; z-index: 10;" data-action="delete-playlist">
                                    <i data-lucide="trash-2" style="width: 16px; height: 16px; margin-right: 8px;"></i> Delete
                                </button>
                            ` : ''}
                        </div>`;
                } else {
                    viewTitle.style.display = 'block';
                    viewTitle.innerText = title;
                }
            } else if (!append) {
                // When appending pages, title is intentionally null — keep the existing header.
                viewTitle.style.display = 'none';
            }
        }

        if (!append && (!tracks || tracks.length === 0)) {
            const view = state.currentView;
            const query = state.searchMeta && state.searchMeta.query;
            let icon, heading, sub;
            if (view === 'search' && query) {
                icon = 'search-x'; heading = `No results for &ldquo;${escapeHtml(query)}&rdquo;`; sub = 'Try a different term<span class="about-hum"> or hum the melody</span>.';
            } else if (view === 'liked') {
                icon = 'heart'; heading = 'No liked tracks yet'; sub = 'Tap ♥ on any track to save it here.';
            } else if (view === 'recent') {
                icon = 'clock'; heading = 'Nothing added recently'; sub = 'Tracks you add or index will appear here.';
            } else {
                icon = 'music-2'; heading = 'No tracks found'; sub = 'Add music to your library to get started.';
            }
            list.innerHTML = `<div class="empty-state animate-fade" style="grid-column: 1/-1;">
                <i data-lucide="${icon}" style="width: 48px; height: 48px; color: var(--text-muted); margin-bottom: 20px;"></i>
                <h2>${heading}</h2>
                <p>${sub}</p>
            </div>`;
            UI.initIcons();
            return;
        }

        const html = tracks.map(track => {
            const id = trackPlaybackId(track);
            rememberLikeState(track);
            const isLiked = state.likedTrackIds.has(id);

            const isOwnFile = track.source_type === 'local';
            const sourceIcon = isOwnFile ? 'hard-drive' : 'cloud';
            const sourceTitle = isOwnFile ? 'Your own file' : 'From YouTube';
            // The user's own files are always there, so only YouTube songs get the label.
            const storedOn = SETTINGS.available() ? 'on this computer' : 'on the server';
            const cacheBadge = track.is_cached && !isOwnFile
                ? `<span class="badge-cached" title="Stored ${storedOn}, plays without YouTube"><i data-lucide="check-circle" style="width: 10px; height: 10px;"></i> Downloaded</span>`
                : "";

            return `
                <div class="track-card animate-fade" data-track-id="${escapeHtml(id)}">
                    <div class="card-image-container" data-action="play-track">
                        <img src="${escapeHtml(thumbnailUrl(track))}" class="track-image">
                        <div class="source-indicator" title="${sourceTitle}">
                            <i data-lucide="${sourceIcon}"></i>
                        </div>
                        ${cacheBadge}
                        <div class="card-play-overlay">
                            <i data-lucide="play-circle"></i>
                        </div>
                        <div class="now-playing-eq" aria-hidden="true"><span></span><span></span><span></span><span></span></div>
                    </div>
                    <div class="card-actions">
                        <button class="card-action-btn" title="Share" data-action="share-track">
                            <i data-lucide="share-2"></i>
                        </button>
                        <button class="card-action-btn" title="Add to Queue" data-action="queue-track">
                            <i data-lucide="list-plus"></i>
                        </button>
                        <button class="card-action-btn" title="Play Next" data-action="queue-track-next">
                            <i data-lucide="list-start"></i>
                        </button>
                        ${state.currentView === 'playlist' ? `
                            <button class="card-action-btn" title="Remove from Playlist" data-action="remove-from-playlist">
                                <i data-lucide="minus-square"></i>
                            </button>
                        ` : `
                            <button class="card-action-btn" title="Add to Playlist" data-action="select-playlist">
                                <i data-lucide="plus-square"></i>
                            </button>
                        `}
                        <button class="card-action-btn card-like-btn ${isLiked ? 'active' : ''}" title="Like" data-action="like-track">
                            <i data-lucide="heart" ${isLiked ? 'fill="currentColor"' : ''}></i>
                        </button>
                    </div>
                    <div class="track-info">
                        <div class="title">${escapeHtml(track.title || "Unknown Title")}</div>
                        <div class="artist">${escapeHtml(track.artist || "Unknown Artist")}</div>
                    </div>
                </div>
            `;
        }).join('');

        if (append) {
            list.insertAdjacentHTML('beforeend', html);
            state.currentTracksContext = [...state.currentTracksContext, ...tracks];
        } else {
            list.innerHTML = html;
            state.currentTracksContext = tracks;
            // Reset scroll on NEW view
            const scrollContainer = document.querySelector('.main-content');
            if (scrollContainer) scrollContainer.scrollTop = 0;
        }
        UI.initIcons();
        UI.markNowPlaying();
        UI.syncLikeButtons();
    },

    /** Show below the list that songs are loading, or offer more if there are any. */
    setLoading: (isLoading) => {
        const trigger = document.getElementById('infinite-scroll-trigger');
        if (trigger) {
            const hasMore = state.user && state.searchMeta.hasMore && PAGINATED_VIEWS.includes(state.currentView);
            if (isLoading) {
                trigger.innerHTML = '<div class="spinner"></div><span>Loading more songs...</span>';
            } else if (hasMore) {
                // Scrolling loads more by itself. The button helps if that failed or the list is shorter than the window.
                trigger.innerHTML = `
                    <button class="btn-primary" data-action="load-more" style="width: auto; padding: 8px 16px; font-size: 13px;">
                        Load more
                    </button>
                `;
            }
            trigger.style.display = isLoading || hasMore ? 'flex' : 'none';
        }
    },

    toggleSidebar: () => {
        const sidebar = document.querySelector('.sidebar');
        const overlay = document.getElementById('sidebar-overlay');
        if (!sidebar) return;

        if (window.innerWidth <= 768) {
            const isExpanded = sidebar.classList.toggle('expanded');
            overlay?.classList.toggle('active', isExpanded);
        } else {
            sidebar.classList.toggle('collapsed');
        }
    },

    showPlaylistSelector: async (trackId) => {
        const modal = document.getElementById('playlist-modal');
        const list = document.getElementById('playlist-selector-list');
        if (!modal || !list) return;

        modal.style.display = 'flex';
        list.innerHTML = '<div style="padding: 20px; text-align: center; color: var(--text-muted);">Loading...</div>';

        try {
            const res = await API.getPlaylists();
            const playlists = await res.json();
            list.innerHTML = playlists.map(p => `
                <div class="playlist-item" data-action="add-to-playlist" data-playlist-id="${escapeHtml(p.id)}" data-track-id="${escapeHtml(trackId)}">
                    <i data-lucide="music"></i>
                    <div class="playlist-info">
                        <strong>${escapeHtml(p.name)}</strong>
                    </div>
                </div>
            `).join('');
            UI.initIcons();
        } catch (e) {
            list.innerHTML = 'Failed to load playlists.';
        }
    },

    renderQueue: () => {
        const list = document.getElementById('queue-list');
        if (!list) return;
        if (state.queue.length === 0) {
            list.innerHTML = '<div class="empty-queue">Queue is empty</div>';
            return;
        }
        list.innerHTML = state.queue.map((track, index) => {
            return `
                <div class="queue-item">
                    <img src="${escapeHtml(thumbnailUrl(track))}" class="queue-img">
                    <div class="queue-info">
                        <div class="q-title">${escapeHtml(track.title)}</div>
                        <div class="q-artist">${escapeHtml(track.artist)}</div>
                    </div>
                    <button data-action="remove-from-queue" data-index="${index}"><i data-lucide="x"></i></button>
                </div>
            `;
        }).join('');
        UI.initIcons();
    },

    toggleQueue: () => {
        const sidebar = document.getElementById('queue-sidebar');
        const overlay = document.getElementById('sidebar-overlay');
        if (!sidebar) return;

        const isActive = sidebar.classList.toggle('active');
        if (overlay) overlay.classList.toggle('active', isActive);

        if (isActive) UI.renderQueue();
    },

    deleteCurrentPlaylist: async () => {
        if (!state.currentPlaylistId) return;

        const confirmDelete = window.confirm("Are you sure you want to delete this playlist? This action cannot be undone.");
        if (!confirmDelete) return;

        try {
            const res = await API.deletePlaylist(state.currentPlaylistId);
            if (res.ok) {
                UI.showToast("Playlist deleted successfully");
                // Navigate back to library
                const navLibrary = document.querySelector('.nav-item[data-view="library"]');
                if (navLibrary) navLibrary.click();
            } else {
                UI.showToast(await errorMessage(res, "Failed to delete"));
            }
        } catch (e) {
            UI.showToast("Connection error");
        }
    }
};

window.UI = UI;
window.toggleQueue = UI.toggleQueue;
window.deleteCurrentPlaylist = UI.deleteCurrentPlaylist;
window.playRandom = window.playRandom || (() => console.warn("playRandom not loaded"));
