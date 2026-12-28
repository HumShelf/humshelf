// player.js - Audio Logic & Media Session
const REPEAT_MODES = ['off', 'all', 'one'];

const PLAYER = {
    init: () => {
        const audio = document.getElementById('main-audio');
        if (!audio) return;

        audio.addEventListener('error', () => {
            const err = audio.error;
            console.warn(
                '[Player] <audio> error:',
                err ? `code=${err.code} ${err.message || ''}` : 'unknown',
                'src=',
                audio.currentSrc || audio.src,
                'networkState=',
                audio.networkState,
            );
        });

        audio.addEventListener('timeupdate', () => {
            const d = audio.duration;
            const hasFiniteDuration = Number.isFinite(d) && d > 0;
            // Chunked streams (e.g. YouTube proxy) often have no Content-Length → duration is Infinity/NaN
            const percent = hasFiniteDuration ? (audio.currentTime / d) * 100 : 0;
            const seekFill = document.getElementById('seek-fill');
            const currentTimeEl = document.getElementById('current-time');
            const totalTimeEl = document.getElementById('total-time');

            if (seekFill) seekFill.style.width = `${hasFiniteDuration ? percent : 0}%`;
            if (currentTimeEl) currentTimeEl.innerText = PLAYER.formatTime(audio.currentTime);
            if (totalTimeEl) totalTimeEl.innerText = PLAYER.formatTime(d);
        });

        audio.addEventListener('ended', () => {
            if (PLAYER.repeatMode === 'one' && state.currentTrack) {
                // Replay through playTrack: the signed stream URL may have expired by now.
                const t = state.currentTrack;
                playTrack(t.id, t.title, t.artist, t.thumbnail);
                return;
            }
            console.log("[Player] Track ended, jumping to next.");
            playNext();
        });

        // Keep the on-screen "now playing" highlight in sync with real playback
        // state, regardless of how play/pause was triggered (button, media keys…).
        audio.addEventListener('play', () => {
            state.isPlaying = true;
            if (typeof UI !== 'undefined' && UI.markNowPlaying) UI.markNowPlaying();
        });
        // 'playing' (not 'play') so the loading spinner stays until sound actually starts.
        audio.addEventListener('playing', PLAYER.syncPlayButton);
        audio.addEventListener('pause', () => {
            PLAYER.syncPlayButton();
            state.isPlaying = false;
            if (typeof UI !== 'undefined' && UI.markNowPlaying) UI.markNowPlaying();
        });

        PLAYER.syncRepeatButton();

        // Volume Control Init
        audio.volume = 0.8;

        // Seeker Interaction — supports both click and pointer-drag (touch + mouse).
        const seekBar = document.getElementById('seek-bar');
        if (seekBar) {
            let seekDragging = false;
            const applySeeek = (e) => {
                const rect = seekBar.getBoundingClientRect();
                const percent = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
                const d = audio.duration;
                if (Number.isFinite(d) && d > 0) {
                    audio.currentTime = percent * d;
                }
            };
            seekBar.addEventListener('pointerdown', (e) => {
                seekDragging = true;
                seekBar.setPointerCapture(e.pointerId);
                applySeeek(e);
            });
            seekBar.addEventListener('pointermove', (e) => {
                if (!seekDragging) return;
                applySeeek(e);
            });
            seekBar.addEventListener('pointerup', () => { seekDragging = false; });
            seekBar.addEventListener('pointercancel', () => { seekDragging = false; });
        }

        // Volume Interaction — supports both click and pointer-drag (touch + mouse).
        const volumeSlider = document.getElementById('volume-slider');
        if (volumeSlider) {
            let volDragging = false;
            const applyVolume = (e) => {
                const rect = volumeSlider.getBoundingClientRect();
                const percent = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
                audio.volume = percent;
                const volumeFill = document.getElementById('volume-fill');
                if (volumeFill) volumeFill.style.width = `${percent * 100}%`;
            };
            volumeSlider.addEventListener('pointerdown', (e) => {
                volDragging = true;
                volumeSlider.setPointerCapture(e.pointerId);
                applyVolume(e);
            });
            volumeSlider.addEventListener('pointermove', (e) => {
                if (!volDragging) return;
                applyVolume(e);
            });
            volumeSlider.addEventListener('pointerup', () => { volDragging = false; });
            volumeSlider.addEventListener('pointercancel', () => { volDragging = false; });
        }
    },

    repeatMode: REPEAT_MODES.includes(localStorage.getItem('repeat_mode'))
        ? localStorage.getItem('repeat_mode')
        : 'off',

    /** Step through repeat off -> all -> one and remember the choice. */
    cycleRepeat: () => {
        const next = (REPEAT_MODES.indexOf(PLAYER.repeatMode) + 1) % REPEAT_MODES.length;
        PLAYER.repeatMode = REPEAT_MODES[next];
        localStorage.setItem('repeat_mode', PLAYER.repeatMode);
        PLAYER.syncRepeatButton();
    },

    syncRepeatButton: () => {
        const btn = document.getElementById('btn-repeat');
        if (!btn) return;
        const mode = PLAYER.repeatMode;
        btn.classList.toggle('repeat-on', mode !== 'off');
        btn.title = `Repeat: ${mode}`;
        btn.innerHTML = `<i data-lucide="${mode === 'one' ? 'repeat-1' : 'repeat'}"></i>`;
        UI.initIcons();
    },

    /** Show the play or pause icon matching the audio element (also clears the loading spinner). */
    syncPlayButton: () => {
        const audio = document.getElementById('main-audio');
        const btn = document.getElementById('btn-play');
        if (!audio || !btn) return;
        btn.innerHTML = `<i data-lucide="${audio.paused ? 'play' : 'pause'}"></i>`;
        UI.initIcons();
    },

    formatTime: (seconds) => {
        // Infinity/NaN: streamed audio without known length (no Content-Length); not "invalid" time
        if (!Number.isFinite(seconds) || seconds < 0) return '--:--';
        const mins = Math.floor(seconds / 60);
        const secs = Math.floor(seconds % 60);
        return `${mins}:${secs.toString().padStart(2, '0')}`;
    },

    updateMediaSession: (track) => {
        if (!('mediaSession' in navigator)) return;
        navigator.mediaSession.metadata = new MediaMetadata({
            title: track.title,
            artist: track.artist,
            artwork: [{ src: track.thumbnail, sizes: '512x512', type: 'image/png' }]
        });
    }
};

window.PLAYER = PLAYER;

/**
 * Feature 2 (prefetch): warm the server-side cache for whatever the user is most
 * likely to hit next. Scheduled shortly after a track starts so it doesn't fight
 * the live playback's warm-up; superseded on every new playTrack() call.
 *
 * _leadDelayMs controls the prefetch lead time: a smaller value starts warming the
 * next track sooner (more time to fully cache it before it's needed). 1.5s lets the
 * current track establish its own buffer first, then begins warming the next one.
 */
const PREFETCH = {
    _timer: null,
    _inFlight: null,
    _leadDelayMs: 1500,

    _predictNextId() {
        if (state?.queue?.length > 0) {
            return trackPlaybackId(state.queue[0]);
        }
        const ctx = state?.currentTracksContext || [];
        if (ctx.length === 0) return null;
        let nextIndex = (state.currentTrackIndex ?? -1) + 1;
        if (nextIndex >= ctx.length) nextIndex = 0;
        const next = ctx[nextIndex];
        if (!next) return null;
        const id = trackPlaybackId(next);
        return id === trackPlaybackId(state.currentTrack) ? null : id;
    },

    cancel() {
        if (this._timer) {
            clearTimeout(this._timer);
            this._timer = null;
        }
        if (this._inFlight) {
            try { this._inFlight.abort(); } catch (_) { /* ignore */ }
            this._inFlight = null;
        }
    },

    schedule() {
        this.cancel();
        if (typeof API === 'undefined' || !API.prefetch) return;
        // navigator.connection is not on all browsers; bail out on "save data" when present.
        const conn = navigator.connection;
        if (conn && conn.saveData) return;

        this._timer = setTimeout(() => {
            this._timer = null;
            const nextId = this._predictNextId();
            if (!nextId) return;
            API.prefetch(nextId).then((res) => {
                if (res && res.ok) {
                    res.json().then((body) => {
                        if (body && body.status) {
                            console.log('[Prefetch]', nextId, '→', body.status);
                        }
                    }).catch(() => { /* ignore */ });
                }
            }).catch(() => { /* ignore network errors, best-effort */ });
        }, this._leadDelayMs);
    },
};

window.PREFETCH = PREFETCH;

/** After a failed <audio> load, fetch the same signed URL once to read the error text (503). */
async function fetchStreamErrorDetail(url) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 12000);
    try {
        const r = await fetch(url, { signal: ctrl.signal });
        if (!r.ok) return await errorMessage(r, null);
        ctrl.abort(); // It works now; do not download the whole track here.
    } catch (_) { /* network / abort */ } finally {
        clearTimeout(timer);
    }
    return null;
}

/** Grant URLs must be https when the app runs on https (mixed content blocks <audio src=http>). */
function coerceStreamUrlToPageHttps(url) {
    if (!url || typeof url !== 'string' || window.location.protocol !== 'https:') return url;
    try {
        const u = new URL(url, window.location.href);
        if (u.protocol === 'http:') {
            u.protocol = 'https:';
            return u.href;
        }
    } catch (_) { /* ignore */ }
    return url;
}

window.playTrack = async (trackId, title, artist, thumbnail) => {
    const track = { id: trackId, title, artist, thumbnail };
    state.currentTrack = track;
    state.isPlaying = true;
    if (typeof UI !== 'undefined' && UI.markNowPlaying) UI.markNowPlaying();

    const playerMetadata = document.getElementById('player-metadata');
    if (playerMetadata) playerMetadata.style.visibility = 'visible';

    const audio = document.getElementById('main-audio');
    const playBtn = document.getElementById('btn-play');

    state.currentTrackIndex = state.currentTracksContext.findIndex(
        (t) => trackPlaybackId(t) === trackId
    );

    document.getElementById('player-title').innerText = title || "Unknown Title";
    document.getElementById('player-artist').innerText = artist || "Unknown Artist";

    const validThumb = (thumbnail && thumbnail !== 'null') ? thumbnail : 'https://images.unsplash.com/photo-1493225255756-d9584f8606e9?w=300&q=80';
    document.getElementById('player-img').src = validThumb;

    UI.syncLikeButtons();

    if (audio) {
        if (playBtn) {
            playBtn.innerHTML = '<span class="btn-spinner"></span>';
        }

        const stop = (message, needsLogin = false) => {
            UI.showToast(message);
            if (needsLogin) document.getElementById('auth-modal').style.display = 'flex';
            state.isPlaying = false;
            PLAYER.syncPlayButton();
        };
        if (!localStorage.getItem('token')) {
            stop('Log in to play music', true);
            return;
        }
        let grantRes;
        try {
            grantRes = await API.getStreamGrant(trackId);
        } catch (err) {
            console.warn('[Player] stream/grant failed:', err);
            if (state.currentTrack === track) stop('Connection error. Try again.');
            return;
        }
        // Another track was started while waiting; it now owns the player.
        if (state.currentTrack !== track) return;
        if (grantRes.status === 401) {
            stop('Session expired; please log in again', true);
            return;
        }
        if (!grantRes.ok) {
            stop(await errorMessage(grantRes, 'Could not start the track'));
            return;
        }
        const grantJson = await grantRes.json();
        state.streamUrlExpiresAt = grantJson.expires_at
            ? new Date(grantJson.expires_at).getTime()
            : Date.now() + 600_000;
        let streamUrl = grantJson.stream_url;
        if (!streamUrl) {
            stop('Could not get playback URL');
            return;
        }
        streamUrl = coerceStreamUrlToPageHttps(streamUrl);
        console.log("[Player] Setting audio source (signed URL)");
        audio.src = streamUrl;
        PREFETCH.cancel();
        const onStarted = () => {
            if (state.currentTrack !== track) return;
            if (trackId && typeof apiFetch === 'function') {
                apiFetch(`/tracks/${encodeURIComponent(trackId)}/play`, {
                    method: 'POST',
                }).catch(() => {});
            }
            PLAYER.updateMediaSession(track);
            PREFETCH.schedule();
        };
        try {
            await audio.play();
            onStarted();
        } catch (err) {
            // Superseded by another playTrack(), which now owns the player UI.
            if (state.currentTrack !== track) return;
            PLAYER.syncPlayButton();
            if (err.name === 'NotAllowedError') {
                // Autoplay blocked (e.g. opened from a share link): wait for the user to press play.
                state.isPlaying = false;
                audio.addEventListener('play', onStarted, { once: true });
                UI.showToast('Press play to start the track');
                UI.markNowPlaying();
                return;
            }
            const code = audio.error ? audio.error.code : '';
            console.warn("[Player] Playback failed:", err.message, 'mediaError=', code);
            let toastMsg = 'Playback failed — try another track or check server logs';
            if (code === 4) {
                const detail = await fetchStreamErrorDetail(streamUrl);
                toastMsg =
                    detail ||
                    'Stream failed (open Network → /tracks/stream for HTTP status; 503 = YouTube/yt-dlp on server).';
            }
            if (toastMsg.length > 320) toastMsg = `${toastMsg.slice(0, 317)}…`;
            if (typeof UI !== 'undefined' && UI.showToast) UI.showToast(toastMsg);
            state.isPlaying = false;
        }
    }
    UI.initIcons();
};

window.playNext = () => {
    if (state.queue.length > 0) {
        const next = state.queue.shift();
        playTrack(trackPlaybackId(next), next.title, next.artist, next.thumbnail);
        return;
    }
    if (state.currentTracksContext.length > 0) {
        let nextIndex = state.currentTrackIndex + 1;
        if (nextIndex >= state.currentTracksContext.length && PLAYER.repeatMode === 'all') {
            nextIndex = 0;
        }
        if (nextIndex >= state.currentTracksContext.length) {
            // End of context — hand off to AI shuffle (Radio Mode, logged-in users only)
            if (state.user && typeof window.triggerAiShuffle === 'function') {
                window.triggerAiShuffle();
            }
            return;
        }
        const next = state.currentTracksContext[nextIndex];
        playTrack(trackPlaybackId(next), next.title, next.artist, next.thumbnail);
    }
};

window.playPrevious = () => {
    if (state.currentTracksContext.length > 0) {
        let prevIndex = state.currentTrackIndex - 1;
        if (prevIndex < 0) prevIndex = state.currentTracksContext.length - 1;
        const prev = state.currentTracksContext[prevIndex];
        playTrack(trackPlaybackId(prev), prev.title, prev.artist, prev.thumbnail);
    }
};

window.addToQueue = (id, title, artist, thumbnail, top = false) => {
    const track = { id, title, artist, thumbnail: thumbnail || 'https://images.unsplash.com/photo-1493225255756-d9584f8606e9?w=300&q=80' };
    if (top) state.queue.unshift(track);
    else state.queue.push(track);

    UI.renderQueue();
    UI.showToast("Added to queue");

    // Auto-open sidebar if it's closed
    const sidebar = document.getElementById('queue-sidebar');
    if (sidebar && !sidebar.classList.contains('active')) {
        UI.toggleQueue();
    }
};

window.playAll = () => {
    if (state.currentTracksContext.length > 0) {
        state.queue = []; // Clear queue when playing context
        const first = state.currentTracksContext[0];
        playTrack(trackPlaybackId(first), first.title, first.artist, first.thumbnail);
    }
};

window.playRandom = async () => {
    if (state.currentTracksContext.length > 0) {
        state.queue = [];
        // Fisher-Yates Shuffle
        const shuffled = [...state.currentTracksContext];
        for (let i = shuffled.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
        }
        state.currentTracksContext = shuffled;
        const first = shuffled[0];
        UI.showToast("Shuffling playback");
        await playTrack(trackPlaybackId(first), first.title, first.artist, first.thumbnail);
    }
};

window.removeFromQueue = (index) => {
    state.queue.splice(index, 1);
    UI.renderQueue();
};

window.showPlaylistSelector = (trackId) => UI.showPlaylistSelector(trackId);

window.addTrackToPlaylist = async (playlistId, trackId) => {
    const res = await API.addTrackToPlaylist(playlistId, trackId);
    if (!res.ok) {
        UI.showToast(await errorMessage(res, 'Failed to add the track'));
        return;
    }
    const { status } = await res.json();
    UI.showToast(status === 'exists' ? 'Already in this playlist' : 'Added to playlist');
    document.getElementById('playlist-modal').style.display = 'none';
};
