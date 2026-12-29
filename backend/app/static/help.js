// help.js - Help window. Its clips are recorded with tools/help_clips/record.py.

/** True on the computer that runs the desktop edition, but not on a phone that is connected to it. */
const isDesktop = () => SETTINGS.available();

/** What the window explains. `when` hides a topic that this edition or this user cannot use. */
const HELP_TOPICS = [
    {
        id: 'choose-music', icon: 'folder', title: 'Choose your music', when: isDesktop,
        steps: [
            'Click <strong>Music sources</strong> at the bottom of the sidebar. At the first start, the window opens by itself.',
            'Click <strong>Browse...</strong> and pick the folder with your songs, or paste its path.',
            'Click <strong>Use this folder</strong>. A large collection can take a few minutes.',
        ],
        note: 'HumShelf only reads your files. It never changes, moves or deletes them.',
    },
    {
        id: 'find-and-play', icon: 'search', title: 'Find and play',
        steps: [
            'Type a song, an artist or an album in the search box.',
            'Click a cover to play the song.',
            'Use the bar at the bottom to pause, skip, repeat or change the volume.',
        ],
        note: 'The icon on a cover shows where a song comes from. A hard drive is your own file<span class="about-youtube">, a '
            + 'cloud is YouTube. <strong>Downloaded</strong> means that a YouTube song is already stored and plays without '
            + 'YouTube</span>.',
    },
    {
        id: 'playlists', icon: 'list-music', title: 'Make a playlist',
        steps: [
            'Click <strong>Create Playlist</strong> and enter a name.',
            'Point at a song, click the plus icon and choose the playlist.',
            'Open it under <strong>Your Library</strong>.',
        ],
    },
    {
        id: 'likes', icon: 'heart', title: 'Like songs',
        steps: [
            'Point at a song and click the heart. Click it again to take the like back.',
            'Find all of them under <strong>Liked Songs</strong>.',
        ],
    },
    {
        id: 'queue', icon: 'list-start', title: 'Decide what plays next',
        steps: [
            'Point at a song. <strong>Play Next</strong> puts it first in the queue, <strong>Add to Queue</strong> puts it last.',
            'The queue opens on the right. The cross next to a song removes it.',
            'Open and close the queue with the list icon next to the volume.',
        ],
    },
    {
        id: 'hum', icon: 'mic', title: 'Hum to search', when: () => CONFIG.humAvailable,
        steps: [
            'Click the microphone in the search box, and allow HumShelf to use it.',
            'Hum or sing the melody for ten seconds.',
            'HumShelf searches for the song that it recognized.',
        ],
        note: 'This needs a Google Gemini API key. In the desktop app, enter it once under <strong>Settings</strong>. On a '
            + 'server, its owner sets it. The recording is sent to Google.',
    },
    {
        id: 'phone', icon: 'smartphone', title: 'Listen on your phone', when: isDesktop,
        steps: [
            'Click <strong>Settings</strong> at the bottom of the sidebar and tick the box under <strong>Phone</strong>.',
            'If Windows asks, allow access in private networks.',
            'Open the address in the browser of your phone, in the same Wi-Fi, and enter the PIN.',
        ],
        note: 'HumShelf has to stay open on the computer. The phone stays connected until you log out there. If it cannot '
            + 'connect, Windows may treat your network as public. <strong>Settings</strong> then shows what to do.',
    },
    {
        id: 'rescan', icon: 'refresh-cw', title: 'When a new song is missing', when: () => state.user?.role === 'admin',
        steps: [
            'New songs in your music folder usually appear by themselves.',
            'If one does not, for example on a network drive, click <strong>Rescan music</strong> at the bottom of the '
                + 'sidebar.',
        ],
    },
    {
        id: 'youtube', icon: 'cloud', title: 'Turn on YouTube', when: () => isDesktop() && CONFIG.youtubeAvailable,
        steps: [
            'Click <strong>Music sources</strong> at the bottom of the sidebar.',
            'Tick the box for YouTube. It works at once.',
            'The search now also finds music on YouTube. Untick the box to turn it off.',
        ],
        note: 'You are responsible for following YouTube\'s Terms of Service and the laws of your country.',
    },
];

const HELP = {
    open: () => {
        const topics = HELP_TOPICS.filter((topic) => !topic.when || topic.when());
        document.getElementById('help-topics').innerHTML = topics.map((topic) => `
            <button type="button" class="help-topic" data-action="show-help-topic" data-topic="${topic.id}">
                <i data-lucide="${topic.icon}"></i> ${topic.title}
            </button>
        `).join('');
        document.getElementById('help-modal').style.display = 'flex';
        HELP.show(topics[0].id);
    },

    show: (id) => {
        const topic = HELP_TOPICS.find((item) => item.id === id);
        document.querySelectorAll('.help-topic').forEach((button) => {
            if (button.dataset.topic === id) button.setAttribute('aria-current', 'true');
            else button.removeAttribute('aria-current');
        });
        document.getElementById('help-content').innerHTML = `
            <h3>${topic.title}</h3>
            <ol>${topic.steps.map((step) => `<li>${step}</li>`).join('')}</ol>
            ${topic.note ? `<p class="help-note">${topic.note}</p>` : ''}
            <button type="button" class="help-clip" data-action="toggle-help-clip" data-clip="${id}">
                <img width="960" height="640" alt="">
                <span class="help-clip-play"><i data-lucide="play"></i></span>
            </button>
        `;
        HELP.playClip(document.querySelector('.help-clip'), false);
        document.getElementById('help-content').scrollTop = 0;
        UI.initIcons();
    },

    /** Clips move only after a click, because constant movement next to a text is distracting. */
    playClip: (button, playing) => {
        const file = `${button.dataset.clip}${playing ? '' : '-still'}`;
        button.querySelector('img').src = `/static/help/${file}.webp?v=${HELP.version()}`;
        button.classList.toggle('playing', playing);
        button.setAttribute('aria-label', playing ? 'Stop the clip' : 'Play the clip');
    },

    toggleClip: (button) => HELP.playClip(button, !button.classList.contains('playing')),

    version: () => document.getElementById('app-version').textContent.slice(1),
};
