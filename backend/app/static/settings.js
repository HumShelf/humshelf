// settings.js - Settings window of the desktop edition: phones and the key for hum to search.

const PHONE = {
    box: () => document.getElementById('phone-enabled'),

    load: async () => {
        const res = await API.getPhoneAccess().catch(() => null);
        if (res?.ok) PHONE.apply(await res.json());
    },

    apply: ({ enabled, fixed, address, pin, public_network: publicNetwork }) => {
        PHONE.box().checked = enabled;
        PHONE.box().disabled = fixed;
        PHONE.box().title = fixed ? 'The HUMSHELF_REMOTE environment variable sets this.' : '';
        document.getElementById('phone-details').hidden = !enabled;
        document.getElementById('phone-address').innerText = address || 'This computer has no network connection';
        document.getElementById('phone-pin').innerText = pin || '';
        document.getElementById('phone-public-network').hidden = !publicNetwork;
    },

    /** Used at once, without a restart. */
    change: async () => {
        const wanted = PHONE.box().checked;
        PHONE.box().disabled = true;
        const res = await API.setPhoneAccess(wanted).catch(() => null);
        if (!res?.ok) UI.showToast(res ? await errorMessage(res, 'This could not be changed') : 'Connection error. Try again.');
        PHONE.box().disabled = false;
        PHONE.box().checked = !wanted;
        await PHONE.load();
    },
};

const HUM_KEY = {
    input: () => document.getElementById('hum-key'),

    load: async () => {
        const res = await API.getHumKey().catch(() => null);
        if (res?.ok) HUM_KEY.apply(await res.json());
    },

    apply: ({ configured, fixed }) => {
        CONFIG.humSearch = configured;
        HUM_KEY.input().value = '';
        document.getElementById('hum-key-form').hidden = configured;
        document.getElementById('hum-key-ready').hidden = !configured;
        document.getElementById('hum-key-remove').hidden = fixed;
        HUM_KEY.error('');
    },

    error: (text) => { document.getElementById('hum-key-error').innerText = text; },

    /** Store a key, or remove it with null. The server asks Google whether the key is right. */
    save: async (key) => {
        const button = document.getElementById(key === null ? 'hum-key-remove' : 'hum-key-save');
        button.disabled = true;
        HUM_KEY.error('');
        const res = await API.setHumKey(key).catch(() => null);
        button.disabled = false;
        if (!res?.ok) {
            HUM_KEY.error(res ? await errorMessage(res, 'The key could not be saved') : 'Connection error. Try again.');
            return;
        }
        HUM_KEY.apply(await res.json());
        UI.showToast(key === null ? 'Key removed' : 'Hum to search is ready');
    },
};

const SETTINGS = {
    /** The settings belong to the computer that runs HumShelf, so a phone does not offer them. */
    available: () => CONFIG.isDesktop === true,

    init: () => {
        document.getElementById('btn-settings').hidden = false;
        PHONE.box().addEventListener('change', PHONE.change);
        document.getElementById('hum-key-form').addEventListener('submit', (event) => {
            event.preventDefault();
            HUM_KEY.save(HUM_KEY.input().value.trim());
        });
    },

    open: async (section) => {
        await Promise.all([PHONE.load(), CONFIG.humAvailable && HUM_KEY.load()]);
        document.getElementById('settings-modal').style.display = 'flex';
        if (section === 'hum') HUM_KEY.input().focus();
    },
};
