const chatForm = document.getElementById('chat-form');
const chatInput = document.getElementById('chat-input');
const chatBox = document.getElementById('chat-box');
const clearChatBtn = document.getElementById('clear-chat-btn');
const imageBtn = document.getElementById('image-btn');
const slashMenu = document.getElementById('slash-menu');
const slashMenuList = document.getElementById('slash-menu-list');
const imagesView = document.getElementById('images-view');
const imagesGrid = document.getElementById('images-grid');
const tabChatBtn = document.getElementById('tab-chat-btn');
const tabImagesBtn = document.getElementById('tab-images-btn');
const tabMemoryBtn = document.getElementById('tab-memory-btn');
const memoryView = document.getElementById('memory-view');
const memoryStatusLine = document.getElementById('memory-status-line');
const memoryRefreshBtn = document.getElementById('memory-refresh-btn');
const memoryResetBtn = document.getElementById('memory-reset-btn');
const memoryAddType = document.getElementById('memory-add-type');
const memoryAddInput = document.getElementById('memory-add-input');
const memoryAddBtn = document.getElementById('memory-add-btn');
const memorySceneKey = document.getElementById('memory-scene-key');
const memorySceneValue = document.getElementById('memory-scene-value');
const memorySceneCustom = document.getElementById('memory-scene-custom');
const memorySceneApplyBtn = document.getElementById('memory-scene-apply-btn');
const memorySceneCurrent = document.getElementById('memory-scene-current');
const memoryStoryState = document.getElementById('memory-story-state');
const memoryPinnedInstructions = document.getElementById('memory-pinned-instructions');
const memoryPinnedPreferences = document.getElementById('memory-pinned-preferences');
const memoryPinnedFacts = document.getElementById('memory-pinned-facts');
const memorySummaryList = document.getElementById('memory-summary-list');
const imageLightbox = document.getElementById('image-lightbox');
const imageLightboxImg = document.getElementById('image-lightbox-img');
const imageLightboxClose = document.getElementById('image-lightbox-close');
const imageLightboxPrev = document.getElementById('image-lightbox-prev');
const imageLightboxNext = document.getElementById('image-lightbox-next');
const imageLightboxStatus = document.getElementById('image-lightbox-status');
const imageLightboxBackdrop = document.getElementById('image-lightbox-backdrop');
let activeImagePoll = null;
const LATEST_IMAGE_JOB_KEY = 'latest_image_job_id';
const VOICE_PLAYBACK_RATE = 0.9;
const DEFAULT_VOICE_MODE = 'mixed';
const SCROLL_BOTTOM_THRESHOLD = 140;
let activeTab = 'chat';
let activeVoiceAudio = null;
let activeVoiceButton = null;
let shouldAutoScroll = true;
let lightboxImages = [];
let lightboxIndex = -1;
let lightboxZoomed = false;
let lightboxLastTapAt = 0;
let slashMenuItems = [];
let slashMenuMatches = [];
let slashMenuActiveIndex = 0;
let memoryRefreshToken = 0;
let memoryActionPending = false;

const SCENE_MEMORY_OPTIONS = {
    full_outfit: ['robe', 'black full coat', 'pink crop top', 'dress', 'bikini', 'covered outfit'],
    top: ['pink crop top', 'black tank top', 'white shirt', 'robe', 'covered outfit'],
    bottom: ['shorts', 'skirt', 'jeans', 'bikini bottom', 'covered outfit'],
    outerwear: ['robe', 'bathrobe', 'black full coat', 'towel', 'cover-up', 'none'],
    footwear: ['barefoot', 'heels', 'boots', 'sandals', 'sneakers', 'none'],
    setting: ['hall', 'bedroom', 'living room', 'market', 'pub', 'forest', 'beach', 'bathroom', 'shower', 'car'],
    main_character: ['Keer'],
    wetness: ['mud on body', 'unclean from the market', 'wet skin', 'dry skin', 'none'],
    style: ['playful', 'elegant', 'casual', 'cinematic', 'glamorous', 'none'],
    pose: ['standing', 'kneeling', 'sitting', 'lying', 'leaning', 'chained', 'none'],
    action: ['in chains', 'kneeling in chains', 'standing in chains', 'holding drink', 'fit check pose', 'none'],
    held_object: ['iron chains', 'glass', 'book', 'phone', 'keys', 'none'],
    expression: ['playful', 'shy', 'confident', 'serious', 'smiling', 'none'],
    mood: ['playful', 'tense', 'romantic', 'dark', 'focused', 'defiant', 'none'],
    lighting: ['warm hall light', 'candlelight', 'daylight', 'moonlight', 'cinematic lighting', 'none'],
    camera: ['full body', 'portrait', 'front view', 'side view', 'over the shoulder', 'none'],
    user_pov: ['true', 'false'],
};

const SLASH_COMMANDS = [
    { label: '/help', insert: '/help', description: 'Show the full command list.' },
    { label: '/scene', insert: '/scene', description: 'Show stored scene memory and continuity state.' },
    { label: '/outfit', insert: '/outfit', description: 'Show the current stored outfit memory.' },
    { label: '/stuck', insert: '/stuck', description: 'Ask Keer to proactively move the story forward.' },
    { label: '/director', insert: '/director ', description: 'Add a hidden director note Keer should follow.' },
    { label: '/fix', insert: '/fix ', description: 'Force scene memory values, for example top=pink top; setting=room.' },
    { label: '/memory', insert: '/memory', description: 'Show pinned memory and rolling summary.' },
    { label: '/memory pin instructions:', insert: '/memory pin instructions: ', description: 'Pin a style or continuity instruction manually.' },
    { label: '/memory pin preferences:', insert: '/memory pin preferences: ', description: 'Pin a preference Keer should keep in mind.' },
    { label: '/memory pin facts:', insert: '/memory pin facts: ', description: 'Pin a durable fact, like who owns the magical book.' },
    { label: '/memory unpin facts:', insert: '/memory unpin facts: ', description: 'Remove a pinned fact by number or exact text.' },
    { label: '/memory add summary:', insert: '/memory add summary: ', description: 'Add a manual rolling summary line.' },
    { label: '/memory remove summary:', insert: '/memory remove summary: ', description: 'Remove a summary line by number or exact text.' },
    { label: '/memory clear summary', insert: '/memory clear summary', description: 'Clear the editable rolling summary lines.' },
    { label: '/memory clear pinned', insert: '/memory clear pinned', description: 'Clear manually editable pinned memory.' },
    { label: '/memory refresh', insert: '/memory refresh', description: 'Rebuild memory from saved chat history.' },
    { label: '/memory reset', insert: '/memory reset', description: 'Discard manual edits and rebuild memory automatically.' },
];

chatInput.setAttribute('aria-controls', 'slash-menu-list');
chatInput.setAttribute('aria-expanded', 'false');

function isPhoneViewport() {
    return window.matchMedia('(max-width: 768px)').matches;
}

function normalizeSlashText(text) {
    return (text || '').trim().toLowerCase();
}

function getSlashFilterText(text) {
    const value = (text || '').trimStart();
    if (!value.startsWith('/')) return '';

    const normalizedValue = value.toLowerCase();
    const inArgumentMode = SLASH_COMMANDS.some((command) => {
        const template = command.insert.toLowerCase();
        return normalizedValue.startsWith(template) && normalizedValue.length > template.length;
    });

    if (inArgumentMode) return '';
    return value.trim().toLowerCase();
}

function getSlashCommandMatches(text) {
    const filterText = getSlashFilterText(text);
    if (!filterText) return [];

    return SLASH_COMMANDS.filter((command) => {
        const haystack = `${command.label} ${command.description}`.toLowerCase();
        return haystack.includes(filterText);
    }).slice(0, 8);
}

function closeSlashMenu() {
    slashMenu.hidden = true;
    slashMenu.setAttribute('aria-hidden', 'true');
    chatInput.setAttribute('aria-expanded', 'false');
    slashMenuList.innerHTML = '';
    slashMenuItems = [];
    slashMenuMatches = [];
    slashMenuActiveIndex = 0;
}

function highlightSlashMenuItem(index) {
    if (!slashMenuItems.length) return;
    slashMenuActiveIndex = Math.max(0, Math.min(index, slashMenuItems.length - 1));
    slashMenuItems.forEach((item, itemIndex) => {
        const isActive = itemIndex === slashMenuActiveIndex;
        item.classList.toggle('is-active', isActive);
        item.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
    slashMenuItems[slashMenuActiveIndex].scrollIntoView({ block: 'nearest' });
}

function applySlashCommand(command) {
    if (!command) return;
    chatInput.value = command.insert;
    closeSlashMenu();
    chatInput.focus();
    const position = chatInput.value.length;
    chatInput.setSelectionRange(position, position);
}

function renderSlashMenu(matches) {
    slashMenuList.innerHTML = '';
    slashMenuItems = [];
    slashMenuMatches = matches;

    if (!matches.length) {
        const empty = document.createElement('div');
        empty.className = 'slash-menu-empty';
        empty.textContent = 'No matching commands yet.';
        slashMenuList.appendChild(empty);
        slashMenu.hidden = false;
        slashMenu.setAttribute('aria-hidden', 'false');
        chatInput.setAttribute('aria-expanded', 'true');
        return;
    }

    const fragment = document.createDocumentFragment();
    matches.forEach((command, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'slash-menu-item';
        button.setAttribute('role', 'option');
        button.setAttribute('aria-selected', index === 0 ? 'true' : 'false');
        button.innerHTML = `
            <span class="slash-menu-item-title">${escapeHtml(command.label)}</span>
            <span class="slash-menu-item-desc">${escapeHtml(command.description)}</span>
        `;
        button.addEventListener('click', () => applySlashCommand(command));
        button.addEventListener('mouseenter', () => highlightSlashMenuItem(index));
        fragment.appendChild(button);
        slashMenuItems.push(button);
    });

    slashMenuList.appendChild(fragment);
    slashMenu.hidden = false;
    slashMenu.setAttribute('aria-hidden', 'false');
    chatInput.setAttribute('aria-expanded', 'true');
    highlightSlashMenuItem(0);
}

function updateSlashMenu() {
    const matches = getSlashCommandMatches(chatInput.value);
    if (!matches.length && !getSlashFilterText(chatInput.value)) {
        closeSlashMenu();
        return;
    }
    renderSlashMenu(matches);
}

async function enterMobileImageFullscreen() {
    if (!isPhoneViewport()) return;
    if (document.fullscreenElement || typeof imageLightbox.requestFullscreen !== 'function') return;
    try {
        await imageLightbox.requestFullscreen();
    } catch (_) {
        // Mobile browsers often block or ignore fullscreen requests; CSS fallback still applies.
    }
}

async function exitMobileImageFullscreen() {
    if (document.fullscreenElement !== imageLightbox || typeof document.exitFullscreen !== 'function') return;
    try {
        await document.exitFullscreen();
    } catch (_) {
        // Ignore failed fullscreen exit; closing the lightbox still works.
    }
}

function isNearBottom() {
    return (chatBox.scrollHeight - chatBox.scrollTop - chatBox.clientHeight) <= SCROLL_BOTTOM_THRESHOLD;
}

function scrollToBottom(force = false) {
    if (force || shouldAutoScroll || isNearBottom()) {
        chatBox.scrollTop = chatBox.scrollHeight;
        shouldAutoScroll = true;
    }
}

function scrollContainerToBottom(container, force = false) {
    if (!container) return;
    if (container === chatBox) {
        scrollToBottom(force);
        return;
    }
    if (force || container.scrollHeight > container.clientHeight) {
        container.scrollTop = container.scrollHeight;
    }
}

function escapeHtml(text) {
    return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeHtmlAttr(text) {
    return escapeHtml(text).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function setMemoryStatus(text) {
    if (memoryStatusLine) {
        memoryStatusLine.textContent = text || 'Pinned facts, story state, and older conversation.';
    }
}

function summarizeMemoryMessage(text) {
    return (text || '')
        .replace(/\[[^\]\n]+\]/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
}

function formatMemoryOrigin(detail) {
    if (!detail || typeof detail !== 'object') return '';
    const origin = (detail.origin || '').toLowerCase();
    const sourceRole = (detail.source_role || '').toLowerCase();
    if (origin === 'manual') return 'Manual';
    if (sourceRole === 'user') return 'Auto from Lucky';
    if (sourceRole === 'assistant') return 'Auto from Keer';
    return origin ? origin.charAt(0).toUpperCase() + origin.slice(1) : '';
}

function renderMemoryEmpty(target, text) {
    target.innerHTML = `<div class="memory-empty">${escapeHtml(text)}</div>`;
}

function renderMemoryStoryState(storyState = {}) {
    const items = [];
    if (storyState.relationship_tone) items.push({ label: 'Relationship Tone', value: storyState.relationship_tone });
    if (storyState.active_goal) items.push({ label: 'Active Goal', value: storyState.active_goal });
    if (storyState.current_focus) items.push({ label: 'Current Focus', value: storyState.current_focus });
    for (const value of storyState.open_loops || []) {
        items.push({ label: 'Open Loop', value });
    }
    for (const value of storyState.recent_promises || []) {
        items.push({ label: 'Recent Promise', value });
    }

    if (!items.length) {
        renderMemoryEmpty(memoryStoryState, 'No strong story-state signals yet.');
        return;
    }

    memoryStoryState.innerHTML = `
        <div class="memory-story-list">
            ${items.map((item) => `
                <div class="memory-story-pill">
                    <span class="memory-story-label">${escapeHtml(item.label)}</span>
                    <span class="memory-story-value">${escapeHtml(item.value)}</span>
                </div>
            `).join('')}
        </div>
    `;
}

function populateSceneMemoryControls() {
    if (!memorySceneKey || !memorySceneValue) return;
    if (!memorySceneKey.options.length) {
        memorySceneKey.innerHTML = Object.keys(SCENE_MEMORY_OPTIONS).map((key) => (
            `<option value="${escapeHtmlAttr(key)}">${escapeHtml(key.replace(/_/g, ' '))}</option>`
        )).join('');
    }
    const selectedKey = memorySceneKey.value || Object.keys(SCENE_MEMORY_OPTIONS)[0];
    const values = SCENE_MEMORY_OPTIONS[selectedKey] || [];
    memorySceneValue.innerHTML = values.map((value) => (
        `<option value="${escapeHtmlAttr(value)}">${escapeHtml(value)}</option>`
    )).join('');
}

function renderSceneQuickState(scene = {}) {
    if (!memorySceneCurrent) return;
    const wardrobe = scene.wardrobe || {};
    const imageState = scene.image_state || {};
    const parts = [];
    if (scene.setting) parts.push(['setting', scene.setting]);
    if (scene.main_character) parts.push(['character', scene.main_character]);
    for (const key of ['full_outfit', 'top', 'bottom', 'outerwear', 'footwear', 'wetness', 'style']) {
        if (wardrobe[key]) parts.push([key.replace(/_/g, ' '), wardrobe[key]]);
    }
    for (const key of ['pose', 'action', 'held_object', 'expression', 'mood', 'lighting', 'camera']) {
        if (imageState[key]) parts.push([key.replace(/_/g, ' '), imageState[key]]);
    }
    if (typeof scene.user_pov === 'boolean') parts.push(['user pov', scene.user_pov ? 'true' : 'false']);
    if (!parts.length) {
        memorySceneCurrent.innerHTML = '<span class="memory-empty-inline">No scene values set yet.</span>';
        return;
    }
    memorySceneCurrent.innerHTML = parts.map(([label, value]) => (
        `<span class="memory-scene-chip"><strong>${escapeHtml(label)}</strong>${escapeHtml(String(value))}</span>`
    )).join('');
}

function renderMemoryItems(target, items, options = {}) {
    const { emptyText = 'Nothing saved yet.', removeAction = '', bucket = '' } = options;
    if (!items || !items.length) {
        renderMemoryEmpty(target, emptyText);
        return;
    }

    target.innerHTML = items.map((item) => {
        const detail = item.detail || {};
        const origin = formatMemoryOrigin(detail);
        const text = item.text || '';
        const removeButton = removeAction
            ? `<button type="button" class="memory-remove-btn" data-memory-action="${escapeHtmlAttr(removeAction)}"${bucket ? ` data-memory-bucket="${escapeHtmlAttr(bucket)}"` : ''} data-memory-value="${escapeHtmlAttr(text)}">Remove</button>`
            : '';
        return `
            <div class="memory-item">
                <div>
                    <div class="memory-item-text">${escapeHtml(text)}</div>
                    ${origin ? `<span class="memory-item-meta">${escapeHtml(origin)}</span>` : ''}
                </div>
                ${removeButton ? `<div class="memory-item-actions">${removeButton}</div>` : ''}
            </div>
        `;
    }).join('');
}

function renderMemoryPanel(memory) {
    const pinned = memory?.pinned_memory || {};
    const rollingSummary = memory?.rolling_summary || [];
    const storyState = memory?.story_state || {};
    const scene = memory?.scene || {};
    const ttsStorage = memory?.tts_storage || {};
    const pinnedCount = ['instructions', 'preferences', 'facts'].reduce((sum, key) => sum + ((pinned[key] || []).length), 0);
    const summaryCount = rollingSummary.length;
    const storageText = typeof ttsStorage.total_mb === 'number' ? `Voice cache ${ttsStorage.total_mb} MB` : 'Voice cache ready';
    setMemoryStatus(`${pinnedCount} pinned â€¢ ${summaryCount} summary â€¢ ${storageText}`);

    populateSceneMemoryControls();
    renderSceneQuickState(scene);
    renderMemoryStoryState(storyState);
    renderMemoryItems(memoryPinnedInstructions, pinned.instructions || [], {
        emptyText: 'No pinned instructions yet.',
        removeAction: 'unpin',
        bucket: 'instructions'
    });
    renderMemoryItems(memoryPinnedPreferences, pinned.preferences || [], {
        emptyText: 'No pinned preferences yet.',
        removeAction: 'unpin',
        bucket: 'preferences'
    });
    renderMemoryItems(memoryPinnedFacts, pinned.facts || [], {
        emptyText: 'No pinned facts yet.',
        removeAction: 'unpin',
        bucket: 'facts'
    });
    renderMemoryItems(memorySummaryList, rollingSummary, {
        emptyText: 'No rolling summary yet.',
        removeAction: 'remove'
    });
}

async function refreshMemoryPanel(options = {}) {
    const { silent = false } = options;
    const refreshToken = ++memoryRefreshToken;
    if (!silent) {
        setMemoryStatus('Refreshing memory...');
    }
    try {
        const response = await fetch('/memory_status', { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || `Memory refresh failed (${response.status})`);
        }
        if (refreshToken !== memoryRefreshToken) return;
        renderMemoryPanel(data);
    } catch (error) {
        console.error(error);
        if (!silent) {
            setMemoryStatus('Could not refresh memory right now.');
        }
    }
}

async function applyMemoryAction(payload) {
    if (memoryActionPending) return;
    memoryActionPending = true;
    setMemoryStatus('Updating memory...');
    try {
        const response = await fetch('/memory_action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || `Memory update failed (${response.status})`);
        }
        renderMemoryPanel(data.memory || {});
        const summary = summarizeMemoryMessage(data.message);
        if (summary) {
            setMemoryStatus(summary);
        }
    } catch (error) {
        console.error(error);
        setMemoryStatus('Memory update failed. Please try again.');
    } finally {
        memoryActionPending = false;
    }
}

function collectLightboxImageUrls() {
    const urls = [];
    const seen = new Set();
    const buttons = document.querySelectorAll('.image-open-btn[data-image-url]');
    for (const button of buttons) {
        if (button.closest('.image-lightbox')) continue;
        const imageUrl = (button.dataset.imageUrl || '').trim();
        if (!imageUrl || seen.has(imageUrl)) continue;
        seen.add(imageUrl);
        urls.push(imageUrl);
    }
    return urls;
}

function resetImageLightboxZoom() {
    lightboxZoomed = false;
    imageLightboxBackdrop.classList.remove('is-zoomed');
    imageLightboxImg.classList.remove('is-zoomed');
    imageLightboxImg.style.transformOrigin = 'center center';
}

function updateImageLightboxStatus() {
    const total = lightboxImages.length;
    const hasGallery = total > 1;
    imageLightboxStatus.textContent = total ? `${lightboxIndex + 1} / ${total}` : '';
    imageLightboxStatus.style.display = total ? 'block' : 'none';
    imageLightboxPrev.style.display = hasGallery ? 'grid' : 'none';
    imageLightboxNext.style.display = hasGallery ? 'grid' : 'none';
    imageLightboxPrev.disabled = !hasGallery || lightboxIndex <= 0;
    imageLightboxNext.disabled = !hasGallery || lightboxIndex >= total - 1;
}

function setLightboxImage(index) {
    if (index < 0 || index >= lightboxImages.length) return;
    lightboxIndex = index;
    imageLightboxImg.src = lightboxImages[index];
    resetImageLightboxZoom();
    updateImageLightboxStatus();
}

function showAdjacentLightboxImage(step) {
    if (!lightboxImages.length) return;
    const nextIndex = lightboxIndex + step;
    if (nextIndex < 0 || nextIndex >= lightboxImages.length) return;
    setLightboxImage(nextIndex);
}

function toggleImageLightboxZoom(clientX, clientY) {
    if (!imageLightboxImg.src) return;
    lightboxZoomed = !lightboxZoomed;
    imageLightboxBackdrop.classList.toggle('is-zoomed', lightboxZoomed);
    imageLightboxImg.classList.toggle('is-zoomed', lightboxZoomed);
    if (!lightboxZoomed) {
        imageLightboxImg.style.transformOrigin = 'center center';
        return;
    }

    const rect = imageLightboxImg.getBoundingClientRect();
    const originX = rect.width ? ((clientX - rect.left) / rect.width) * 100 : 50;
    const originY = rect.height ? ((clientY - rect.top) / rect.height) * 100 : 50;
    const clampedX = Math.max(0, Math.min(100, originX));
    const clampedY = Math.max(0, Math.min(100, originY));
    imageLightboxImg.style.transformOrigin = `${clampedX}% ${clampedY}%`;
}

function handleImageLightboxTap(clientX, clientY) {
    const now = Date.now();
    if ((now - lightboxLastTapAt) <= 280) {
        lightboxLastTapAt = 0;
        toggleImageLightboxZoom(clientX, clientY);
        return true;
    }
    lightboxLastTapAt = now;
    return false;
}

function openImageLightbox(url) {
    const galleryUrls = collectLightboxImageUrls();
    lightboxImages = galleryUrls.length ? galleryUrls : [url];
    let nextIndex = lightboxImages.indexOf(url);
    if (nextIndex === -1) {
        lightboxImages.unshift(url);
        nextIndex = 0;
    }
    imageLightbox.style.display = 'flex';
    document.body.classList.add('lightbox-open');
    setLightboxImage(nextIndex);
    enterMobileImageFullscreen();
}

function closeImageLightbox() {
    resetImageLightboxZoom();
    lightboxImages = [];
    lightboxIndex = -1;
    lightboxLastTapAt = 0;
    imageLightbox.style.display = 'none';
    imageLightboxImg.src = '';
    imageLightboxStatus.textContent = '';
    document.body.classList.remove('lightbox-open');
    exitMobileImageFullscreen();
}

function formatInlineRoleplay(text) {
    return escapeHtml(text).replace(/\*([^*]+)\*/g, '<span class="rp-action">*$1*</span>');
}

function looksLikeNarrationLine(text) {
    const trimmed = (text || '').trim();
    if (!trimmed) return false;
    if (/^\*[^*]+\*$/.test(trimmed) || /^\([^)]*\)$/.test(trimmed)) return true;
    if (/^(a|an|the|my)\s+[\w'-]+\s+(smile|grin|laugh|gasp|shiver|blush|sigh|breath|hum|voice|eyes?|hands?|fingers?|pulse)\b/i.test(trimmed)) return true;
    return /^(i|we|you|she|he|they)\s+(smiles?|laughs?|looks?|leans?|moves?|steps?|turns?|nods?|whispers?|hums?|breathes?|grins?|blushes?|sighs?|pauses?|walks?|stands?|sits?|kneels?|lies?|runs?|glances?|tilts?|bites?|touches?|reaches?|pulls?|pushes?)\b/i.test(trimmed);
}

function formatRoleplayText(text) {
    const normalized = (text || '').replace(/\r\n/g, '\n').trim();
    if (!normalized) return '<p></p>';

    const quotedPattern = /("[^"]+")/g;
    if (quotedPattern.test(normalized)) {
        const parts = normalized.split(quotedPattern).filter(Boolean);
        const html = [];

        for (const part of parts) {
            const trimmed = part.trim();
            if (!trimmed) continue;

            const isDialogue = /^"[\s\S]+"$/.test(trimmed);
            if (isDialogue) {
                html.push(`<p class="rp-dialogue">${formatInlineRoleplay(trimmed)}</p>`);
                continue;
            }

            const lines = trimmed.split(/\n+/).map(line => line.trim()).filter(Boolean);
            for (const line of lines) {
                const cls = looksLikeNarrationLine(line) ? 'rp-narration' : 'rp-dialogue';
                html.push(`<p class="${cls}">${formatInlineRoleplay(line)}</p>`);
            }
        }

        return html.join('') || `<p>${formatInlineRoleplay(normalized)}</p>`;
    }

    const paragraphs = normalized.split(/\n+/).map(line => line.trim()).filter(Boolean);
    return paragraphs.map((paragraph) => {
        const cls = looksLikeNarrationLine(paragraph) ? 'rp-narration' : 'rp-dialogue';
        return `<p class="${cls}">${formatInlineRoleplay(paragraph)}</p>`;
    }).join('');
}

function formatMessageHtml(text, isUser) {
    if (isUser) {
        return `<p>${escapeHtml(text)}</p>`;
    }
    return formatRoleplayText(text);
}

function canSpeakMessageText(text) {
    const trimmed = (text || '').trim();
    if (!trimmed) return false;
    return !/^\[(current outfit|scene corrected|current scene|story goal updated|story focus updated|generating image|image generated|image error)/i.test(trimmed);
}

function refreshVoiceButtonReadyState(button) {
    if (!button) return;
    button.classList.toggle('is-ready', Boolean(button.dataset.audioUrl));
}

function resetVoiceButton(button) {
    if (!button) return;
    button.disabled = false;
    delete button.dataset.ttsPolling;
    button.classList.remove('is-loading', 'is-playing');
    refreshVoiceButtonReadyState(button);
    button.textContent = 'Voice';
}

function setVoiceButtonLoadingState(button, label = 'Load') {
    if (!button) return;
    button.disabled = true;
    button.classList.add('is-loading');
    button.classList.remove('is-playing', 'is-ready');
    button.textContent = label;
}

function stopActiveVoicePlayback() {
    if (!activeVoiceAudio) return;
    try {
        activeVoiceAudio.pause();
        activeVoiceAudio.currentTime = 0;
    } catch (_) { /* ignore audio teardown issues */ }
    resetVoiceButton(activeVoiceButton);
    activeVoiceAudio = null;
    activeVoiceButton = null;
}

function playVoiceUrl(button, url) {
    stopActiveVoicePlayback();
    const audio = new Audio(url);
    audio.playbackRate = VOICE_PLAYBACK_RATE;
    audio.defaultPlaybackRate = VOICE_PLAYBACK_RATE;
    if ('preservesPitch' in audio) audio.preservesPitch = true;
    if ('mozPreservesPitch' in audio) audio.mozPreservesPitch = true;
    if ('webkitPreservesPitch' in audio) audio.webkitPreservesPitch = true;
    activeVoiceAudio = audio;
    activeVoiceButton = button;
    button.disabled = false;
    button.classList.remove('is-loading');
    button.classList.remove('is-ready');
    button.classList.add('is-playing');
    button.textContent = 'Stop';

    const cleanup = () => {
        if (activeVoiceButton === button) {
            resetVoiceButton(button);
            activeVoiceAudio = null;
            activeVoiceButton = null;
        }
    };

    audio.addEventListener('ended', cleanup, { once: true });
    audio.addEventListener('error', cleanup, { once: true });
    audio.play().catch(() => cleanup());
}

async function playVoiceForButton(button) {
    if (!button) return;

    if (button === activeVoiceButton && activeVoiceAudio && !activeVoiceAudio.paused) {
        stopActiveVoicePlayback();
        return;
    }

    const existingUrl = button.dataset.audioUrl;
    if (existingUrl) {
        playVoiceUrl(button, existingUrl);
        return;
    }

    if (button.dataset.ttsJobId) {
        await pollVoiceJob(button, button.dataset.ttsJobId);
        return;
    }

    const rawText = button.dataset.rawText || '';
    if (!canSpeakMessageText(rawText)) return;

    setVoiceButtonLoadingState(button, 'Prep');

    try {
        const voiceMode = button.dataset.voiceMode || DEFAULT_VOICE_MODE;
        const payload = {
            text: rawText,
            dialogue_only: voiceMode === 'dialogue',
            voice_mode: voiceMode
        };
        if (button.dataset.messageId) {
            payload.message_id = button.dataset.messageId;
        }
        const response = await fetch('/tts_jobs', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || `Voice generation failed (${response.status})`);
        }

        if (data.audio_url) {
            button.dataset.audioUrl = data.audio_url;
            delete button.dataset.ttsJobId;
            delete button.dataset.ttsPolling;
            refreshVoiceButtonReadyState(button);
            playVoiceUrl(button, data.audio_url);
            return;
        }

        button.dataset.ttsJobId = data.job_id || '';
        await pollVoiceJob(button, button.dataset.ttsJobId);
    } catch (error) {
        console.error(error);
        resetVoiceButton(button);
        button.textContent = 'Retry';
        setTimeout(() => resetVoiceButton(button), 1600);
    }
}

function getVoiceJobLabel(job) {
    const status = (job?.status || '').toLowerCase();
    if (status === 'queued') return 'Prep';
    if (status === 'loading') return 'Load';
    if (status === 'generating' || status === 'fallback') return 'Gen';
    if (status === 'ready') return 'Play';
    return 'Voice';
}

async function pollVoiceJob(button, jobId) {
    if (!button || !jobId) return;
    if (button.dataset.ttsPolling === '1') return;
    button.dataset.ttsPolling = '1';

    try {
        while (button.dataset.ttsJobId === jobId && !button.dataset.audioUrl) {
            const response = await fetch(`/tts_jobs/${encodeURIComponent(jobId)}`);
            const data = await response.json();
            if (!response.ok) {
                throw new Error(data.error || `Voice job failed (${response.status})`);
            }

            if (data.audio_url) {
                button.dataset.audioUrl = data.audio_url;
                delete button.dataset.ttsJobId;
                delete button.dataset.ttsPolling;
                refreshVoiceButtonReadyState(button);
                playVoiceUrl(button, data.audio_url);
                return;
            }

            if ((data.status || '').toLowerCase() === 'error') {
                throw new Error(data.error || 'Voice generation failed');
            }

            setVoiceButtonLoadingState(button, getVoiceJobLabel(data));
            await new Promise(resolve => setTimeout(resolve, 1200));
        }
    } catch (error) {
        console.error(error);
        delete button.dataset.ttsJobId;
        delete button.dataset.ttsPolling;
        resetVoiceButton(button);
        button.textContent = 'Retry';
        setTimeout(() => resetVoiceButton(button), 1600);
    }
}

function appendMessage(text, isUser, options = {}) {
    const msgDiv = document.createElement('div');
    msgDiv.classList.add('message', isUser ? 'user-message' : 'ai-message');
    if (options.messageId) {
        msgDiv.dataset.messageId = options.messageId;
    }
    const ttsMeta = options?.meta?.tts || null;
    const voiceMode = options.voiceMode || DEFAULT_VOICE_MODE;
    const cachedAudioUrl = ttsMeta?.voice_mode === voiceMode ? ttsMeta.audio_url : '';
    const voiceTools = !isUser && canSpeakMessageText(text) && !options.disableVoiceButton
        ? `<div class="message-tools"><button type="button" class="tts-btn${cachedAudioUrl ? ' is-ready' : ''}" data-raw-text="${escapeHtmlAttr(text)}" data-voice-mode="${escapeHtmlAttr(voiceMode)}"${options.messageId ? ` data-message-id="${escapeHtmlAttr(options.messageId)}"` : ''}${cachedAudioUrl ? ` data-audio-url="${escapeHtmlAttr(cachedAudioUrl)}"` : ''}>Voice</button></div>`
        : '';
    msgDiv.innerHTML = `<div class="message-content">${formatMessageHtml(text, isUser)}${voiceTools}</div>`;
    const targetContainer = options.container || chatBox;
    targetContainer.appendChild(msgDiv);
    scrollContainerToBottom(targetContainer, Boolean(options.forceScroll));
    return msgDiv;
}

function appendImageMessage(url, caption = 'Generated image', meta = {}) {
    const msgDiv = document.createElement('div');
    msgDiv.classList.add('message', 'ai-message');
    const regenButton = meta.final_prompt
        ? `<button type="button" class="regen-btn" data-final-prompt="${escapeHtmlAttr(meta.final_prompt)}">Regenerate</button>`
        : '';
    msgDiv.innerHTML = `
        <div class="message-content">
            <p class="ai-text">${escapeHtml(caption)}</p>
            <button type="button" class="image-open-btn ai-image-wrap" data-image-url="${escapeHtmlAttr(url)}" aria-label="Open generated image">
                <img class="ai-gen-image" src="${url}" alt="Generated Image">
            </button>
            <div class="image-actions">${regenButton}</div>
        </div>
    `;
    chatBox.appendChild(msgDiv);
    scrollToBottom();
    return msgDiv;
}

function appendImageCard(url, caption = 'Generated image', meta = {}) {
    const card = document.createElement('div');
    card.className = 'image-card';
    const regenButton = meta.final_prompt
        ? `<button type="button" class="regen-btn" data-final-prompt="${escapeHtmlAttr(meta.final_prompt)}">Regenerate</button>`
        : '';
    card.innerHTML = `
        <button type="button" class="image-open-btn image-card-open" data-image-url="${escapeHtmlAttr(url)}" aria-label="Open generated image">
            <img src="${url}" alt="Generated Image">
        </button>
        <div class="image-card-caption">${escapeHtml(caption)}</div>
        <div class="image-card-actions">${regenButton}</div>
    `;
    imagesGrid.appendChild(card);
}

function renderImagesEmptyState() {
    imagesGrid.innerHTML = `
        <div class="images-empty-state">
            <p>No images in this chat yet.</p>
            <span>Use the image button or ask for an image from the current scene.</span>
        </div>
    `;
}

function createAiResponseBlock() {
    const msgDiv = document.createElement('div');
    msgDiv.classList.add('message', 'ai-message');
    msgDiv.innerHTML = `
        <div class="message-content">
            <div class="ai-text">Thinking...</div>
            <div class="message-tools" style="display:none;">
                <button type="button" class="tts-btn" data-raw-text="" data-voice-mode="${DEFAULT_VOICE_MODE}" disabled>Voice</button>
            </div>
            <div class="progress-wrap" style="display:none;">
                <div class="progress-label">Initializing...</div>
                <div class="progress-bar-outer"><div class="progress-bar-inner" style="width:0%"></div></div>
            </div>
            <button type="button" class="image-open-btn ai-image-wrap" data-image-url="" aria-label="Open generated image" style="display:none;">
                <img class="ai-gen-image" src="" alt="Generated Image">
            </button>
        </div>
    `;
    chatBox.appendChild(msgDiv);
    scrollToBottom(true);
    return msgDiv;
}

function updateProgress(block, val, max, msg) {
    const wrap = block.querySelector('.progress-wrap');
    const label = block.querySelector('.progress-label');
    const bar = block.querySelector('.progress-bar-inner');
    wrap.style.display = 'block';
    label.textContent = msg;
    const pct = Math.round((val / max) * 100);
    bar.style.width = pct + '%';
    scrollToBottom();
}

function showImage(block, url) {
    const wrap = block.querySelector('.progress-wrap');
    const imgWrap = block.querySelector('.ai-image-wrap');
    const img = block.querySelector('.ai-gen-image');
    const text = block.querySelector('.ai-text');
    wrap.style.display = 'none';
    imgWrap.style.display = 'block';
    imgWrap.dataset.imageUrl = url;
    img.onerror = () => {
        imgWrap.style.display = 'none';
        text.textContent = `Image generated, but failed to load from ${url}`;
        scrollToBottom();
    };
    img.src = url;
    img.onload = scrollToBottom;
}

function showTypingIndicator() {
    const typingDiv = document.createElement('div');
    typingDiv.classList.add('message', 'ai-message', 'typing-element');
    typingDiv.innerHTML = `
        <div class="typing-indicator">
            <div class="typing-dot"></div>
            <div class="typing-dot"></div>
            <div class="typing-dot"></div>
        </div>
    `;
    chatBox.appendChild(typingDiv);
    scrollToBottom();
    return typingDiv;
}

function removeElement(el) {
    if (el && el.parentNode) el.parentNode.removeChild(el);
}

function setLatestImageJobId(jobId) {
    if (jobId) {
        localStorage.setItem(LATEST_IMAGE_JOB_KEY, jobId);
    } else {
        localStorage.removeItem(LATEST_IMAGE_JOB_KEY);
    }
}

async function loadCurrentSession() {
    stopActiveVoicePlayback();
    const res = await fetch('/sessions/current');
    if (!res.ok) return;
    const session = await res.json();
    chatBox.innerHTML = '';
    imagesGrid.innerHTML = '';
    let imageCount = 0;

    if (!session.messages || session.messages.length === 0) {
        appendMessage('Hi! Chat with me or request an image. I can generate images based on our conversation.', false);
        renderImagesEmptyState();
        await updateSceneInfo();
        return;
    }

    for (const msg of session.messages) {
        if (msg.role === 'user') {
            appendMessage(msg.content || '', true, { messageId: msg.id, meta: msg.meta || {} });
        } else if (msg.role === 'assistant') {
            appendMessage(msg.content || '', false, { messageId: msg.id, meta: msg.meta || {} });
        } else if (msg.role === 'image' && msg.image_url) {
            appendImageMessage(msg.image_url, msg.content || 'Generated image', msg.meta || {});
            appendImageCard(msg.image_url, msg.content || 'Generated image', msg.meta || {});
            imageCount += 1;
        }
    }

    if (imageCount === 0) {
        renderImagesEmptyState();
    }
    await updateSceneInfo();
}

function setActiveTab(tabName) {
    activeTab = tabName;
    const isChat = tabName === 'chat';
    const isImages = tabName === 'images';
    const isMemory = tabName === 'memory';
    chatBox.style.display = isChat ? 'flex' : 'none';
    imagesView.style.display = isImages ? 'block' : 'none';
    memoryView.style.display = isMemory ? 'block' : 'none';
    chatForm.style.display = 'flex';
    tabChatBtn.classList.toggle('active', isChat);
    tabImagesBtn.classList.toggle('active', isImages);
    tabMemoryBtn.classList.toggle('active', isMemory);
    if (!isChat) {
        closeSlashMenu();
    }
    if (isMemory) {
        refreshMemoryPanel({ silent: false });
    }
}

async function updateSceneInfo() {
    if (activeTab === 'memory') {
        await refreshMemoryPanel({ silent: true });
    }
}

// Update scene info every 2 seconds (disabled)
// setInterval(updateSceneInfo, 2000);

function userWantsImage(text) {
    const normalized = (text || '').trim().toLowerCase();
    if (!normalized) return false;
    if (normalized.includes('[image request]')) return true;
    if (/(?:show image|generate image|image now)\s*[.!?]*\s*$/.test(normalized)) return true;

    const bareMatch = normalized.match(/\bimage\s*[.!?]*\s*$/);
    if (!bareMatch) return false;
    const prefix = normalized.slice(0, bareMatch.index).trim();
    if (!prefix) return true;
    const prevWord = prefix.split(/\s+/).pop();
    return !new Set(['this', 'that', 'the', 'a', 'an', 'my', 'your', 'his', 'her', 'our', 'their', 'its']).has(prevWord);
}

function isCommandMessage(text) {
    const trimmed = (text || '').trim();
    if (!trimmed.startsWith('/')) return false;
    return /^\/(?:fix\b|scene\b|state\b|outfit\b|wardrobe\b|director\b|note\b|god\b|help\b|stuck\b|memory\b)/i.test(trimmed);
}

async function pollImageJob(jobId, responseBlock) {
    activeImagePoll = jobId;
    setLatestImageJobId(jobId);

    while (activeImagePoll === jobId) {
        try {
            const pollRes = await fetch(`/image_jobs/${jobId}`, { cache: 'no-store' });
            if (!pollRes.ok) {
                throw new Error(`Image job poll failed: ${pollRes.status}`);
            }

            const state = await pollRes.json();
            if (state.progress) {
                updateProgress(
                    responseBlock,
                    state.progress.val || 0,
                    state.progress.max || 100,
                    state.progress.msg || state.status || 'Running'
                );
            }

            if (state.status === 'done') {
                activeImagePoll = null;
                setLatestImageJobId(null);
                await loadCurrentSession();
                return;
            }

            if (state.status === 'error') {
                responseBlock.querySelector('.ai-text').textContent = `Image error: ${state.error || 'Unknown error'}`;
                responseBlock.querySelector('.progress-wrap').style.display = 'none';
                activeImagePoll = null;
                setLatestImageJobId(null);
                await loadCurrentSession();
                return;
            }
        } catch (_) {
            responseBlock.querySelector('.ai-text').textContent = 'Image generation is still running in the background. Reconnecting...';
        }

        await new Promise(resolve => setTimeout(resolve, 2000));
    }
}

async function startImageJob(text, responseBlock, options = {}) {
    const startRes = await fetch('/image_jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            message: text,
            persist_user_message: options.persistUserMessage !== false
        })
    });

    if (!startRes.ok) {
        throw new Error(`Image job start failed: ${startRes.status}`);
    }

    const job = await startRes.json();
    await pollImageJob(job.job_id, responseBlock);
}

async function regenerateImage(finalPrompt) {
    const responseBlock = createAiResponseBlock();
    responseBlock.querySelector('.ai-text').textContent = 'Regenerating image...';

    const startRes = await fetch('/image_jobs/regenerate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ final_prompt: finalPrompt })
    });

    if (!startRes.ok) {
        throw new Error(`Image regenerate failed: ${startRes.status}`);
    }

    const job = await startRes.json();
    await pollImageJob(job.job_id, responseBlock);
}

async function resumeLatestImageJob() {
    const jobId = localStorage.getItem(LATEST_IMAGE_JOB_KEY);
    if (!jobId || activeImagePoll) return;

    try {
        const res = await fetch(`/image_jobs/${jobId}`, { cache: 'no-store' });
        if (!res.ok) {
            setLatestImageJobId(null);
            return;
        }

        const state = await res.json();
        if (state.status === 'done' || state.status === 'error') {
            setLatestImageJobId(null);
            await loadCurrentSession();
            return;
        }

        const responseBlock = createAiResponseBlock();
        responseBlock.querySelector('.ai-text').textContent = 'Resuming image generation...';
        await pollImageJob(jobId, responseBlock);
    } catch (_) {
        // Ignore temporary network failures and try again later.
    }
}

async function sendChatMessage(text, options = {}) {
    if (!text || !text.trim()) return;

    stopActiveVoicePlayback();
    closeSlashMenu();

    const shouldEchoUserMessage = options.echoUserMessage ?? !isCommandMessage(text);
    if (shouldEchoUserMessage) {
        appendMessage(text, true, { forceScroll: true });
    }
    chatInput.value = '';

    const typingEl = showTypingIndicator();
    let responseBlock = null;

    try {
        if (userWantsImage(text)) {
            removeElement(typingEl);
            responseBlock = createAiResponseBlock();
            responseBlock.querySelector('.ai-text').textContent = 'Preparing image request...';
            await startImageJob(text, responseBlock);
            return;
        }

        const response = await fetch('/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: text })
        });

        removeElement(typingEl);
        responseBlock = createAiResponseBlock();

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop(); // keep incomplete last line

            for (const line of lines) {
                if (!line.trim()) continue;
                try {
                    const chunk = JSON.parse(line);
                    if (chunk.type === 'text') {
                        responseBlock.querySelector('.ai-text').innerHTML = formatRoleplayText(chunk.content);
                        const voiceTools = responseBlock.querySelector('.message-tools');
                        const voiceButton = responseBlock.querySelector('.tts-btn');
                        if (voiceTools && voiceButton) {
                            voiceButton.dataset.rawText = chunk.content || '';
                            if (canSpeakMessageText(chunk.content)) {
                                voiceTools.style.display = 'flex';
                                voiceButton.disabled = false;
                            } else {
                                voiceTools.style.display = 'none';
                                voiceButton.disabled = true;
                            }
                        }
                        scrollToBottom();
                    } else if (chunk.type === 'progress') {
                        updateProgress(responseBlock, chunk.val, chunk.max, chunk.msg);
                    } else if (chunk.type === 'message_meta') {
                        if (chunk.message_id) {
                            responseBlock.dataset.messageId = chunk.message_id;
                            const voiceButton = responseBlock.querySelector('.tts-btn');
                            if (voiceButton) {
                                voiceButton.dataset.messageId = chunk.message_id;
                            }
                        }
                    } else if (chunk.type === 'image') {
                        showImage(responseBlock, chunk.url);
                    } else if (chunk.type === 'error') {
                        responseBlock.querySelector('.ai-text').textContent = `Warning: ${chunk.error}`;
                        responseBlock.querySelector('.progress-wrap').style.display = 'none';
                        scrollToBottom();
                    }
                } catch (_) { /* skip malformed lines */ }
            }
        }

    } catch (err) {
        removeElement(typingEl);
        if (responseBlock) {
            responseBlock.querySelector('.ai-text').textContent = 'Connection failed. Is the server running?';
        } else {
            appendMessage('Connection failed. Is the server running?', false);
        }
    } finally {
        await updateSceneInfo();
        chatInput.focus();
    }
}

async function handleMemoryAdd() {
    const rawValue = (memoryAddInput.value || '').trim();
    if (!rawValue) {
        setMemoryStatus('Type something to save first.');
        memoryAddInput.focus();
        return;
    }
    const [action, bucket] = String(memoryAddType.value || '').split(':');
    const payload = { action, value: rawValue };
    if (bucket) {
        payload.bucket = bucket;
    }
    await applyMemoryAction(payload);
    memoryAddInput.value = '';
    memoryAddInput.focus();
}

async function handleSceneQuickSet() {
    const key = (memorySceneKey?.value || '').trim();
    const selectedValue = (memorySceneValue?.value || '').trim();
    const customValue = (memorySceneCustom?.value || '').trim();
    const value = customValue || selectedValue;
    if (!key || !value) {
        setMemoryStatus('Choose a scene key and value first.');
        return;
    }
    await applyMemoryAction({ action: 'scene_set', key, value });
    if (memorySceneCustom) {
        memorySceneCustom.value = '';
    }
}

chatForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    await sendChatMessage(text);
});

imageBtn.addEventListener('click', async () => {
    stopActiveVoicePlayback();
    closeSlashMenu();
    const responseBlock = createAiResponseBlock();
    responseBlock.querySelector('.ai-text').textContent = 'Preparing image request...';
    try {
        await startImageJob('image', responseBlock, { persistUserMessage: false });
        chatInput.focus();
    } catch (_) {
        responseBlock.querySelector('.ai-text').textContent = 'Image request failed. Please try again.';
        responseBlock.querySelector('.progress-wrap').style.display = 'none';
    }
});

clearChatBtn.addEventListener('click', async () => {
    const res = await fetch('/sessions', { method: 'POST' });
    if (!res.ok) return;
    activeImagePoll = null;
    setLatestImageJobId(null);
    await loadCurrentSession();
    setActiveTab('chat');
    closeSlashMenu();
    chatInput.focus();
});

tabChatBtn.addEventListener('click', () => {
    setActiveTab('chat');
});

tabImagesBtn.addEventListener('click', () => {
    setActiveTab('images');
});

tabMemoryBtn.addEventListener('click', () => {
    setActiveTab('memory');
});

memoryRefreshBtn.addEventListener('click', async () => {
    await applyMemoryAction({ action: 'refresh' });
});

memoryResetBtn.addEventListener('click', async () => {
    await applyMemoryAction({ action: 'reset' });
});

memoryAddBtn.addEventListener('click', handleMemoryAdd);

memorySceneKey?.addEventListener('change', populateSceneMemoryControls);
memorySceneApplyBtn?.addEventListener('click', handleSceneQuickSet);
memorySceneCustom?.addEventListener('keydown', async (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    await handleSceneQuickSet();
});

memoryAddInput.addEventListener('keydown', async (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    await handleMemoryAdd();
});

imageLightboxClose.addEventListener('click', closeImageLightbox);
imageLightboxPrev.addEventListener('click', () => {
    showAdjacentLightboxImage(-1);
});
imageLightboxNext.addEventListener('click', () => {
    showAdjacentLightboxImage(1);
});
imageLightboxBackdrop.addEventListener('click', (event) => {
    if (event.target === imageLightboxBackdrop) {
        closeImageLightbox();
    }
});
imageLightboxImg.addEventListener('dblclick', (event) => {
    event.preventDefault();
    toggleImageLightboxZoom(event.clientX, event.clientY);
});
imageLightboxImg.addEventListener('touchend', (event) => {
    if (event.changedTouches.length !== 1) return;
    const touch = event.changedTouches[0];
    if (handleImageLightboxTap(touch.clientX, touch.clientY)) {
        event.preventDefault();
    }
}, { passive: false });
chatInput.addEventListener('input', updateSlashMenu);
chatInput.addEventListener('focus', updateSlashMenu);
chatInput.addEventListener('keydown', (event) => {
    if (slashMenu.hidden || !slashMenuItems.length) return;
    if (event.key === 'ArrowDown') {
        event.preventDefault();
        highlightSlashMenuItem(slashMenuActiveIndex + 1);
        return;
    }
    if (event.key === 'ArrowUp') {
        event.preventDefault();
        highlightSlashMenuItem(slashMenuActiveIndex - 1);
        return;
    }
    if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault();
        applySlashCommand(slashMenuMatches[slashMenuActiveIndex]);
        return;
    }
    if (event.key === 'Escape') {
        event.preventDefault();
        closeSlashMenu();
    }
});
document.addEventListener('keydown', (event) => {
    if (imageLightbox.style.display === 'none') return;
    if (event.key === 'Escape') {
        closeImageLightbox();
        return;
    }
    if (event.key === 'ArrowLeft') {
        showAdjacentLightboxImage(-1);
        return;
    }
    if (event.key === 'ArrowRight') {
        showAdjacentLightboxImage(1);
    }
});
document.addEventListener('click', async (event) => {
    if (!event.target.closest('.input-area')) {
        closeSlashMenu();
    }

    const ttsButton = event.target.closest('.tts-btn');
    if (ttsButton) {
        await playVoiceForButton(ttsButton);
        return;
    }

    const memoryRemoveButton = event.target.closest('.memory-remove-btn');
    if (memoryRemoveButton) {
        const action = memoryRemoveButton.dataset.memoryAction;
        const bucket = memoryRemoveButton.dataset.memoryBucket;
        const value = memoryRemoveButton.dataset.memoryValue;
        const payload = { action, value };
        if (bucket) payload.bucket = bucket;
        await applyMemoryAction(payload);
        return;
    }

    const button = event.target.closest('.regen-btn');
    if (button) {
        const finalPrompt = button.dataset.finalPrompt;
        if (!finalPrompt) {
            appendMessage('This image does not have a saved prompt yet, so it cannot be regenerated.', false);
            return;
        }
        try {
            await regenerateImage(finalPrompt);
            setActiveTab('chat');
        } catch (_) {
            appendMessage('Regenerate failed. Please try again.', false);
        }
        return;
    }

    const imageButton = event.target.closest('.image-open-btn');
    if (imageButton) {
        const imageUrl = imageButton.dataset.imageUrl;
        if (imageUrl) {
            openImageLightbox(imageUrl);
        }
    }
});

chatBox.addEventListener('scroll', () => {
    shouldAutoScroll = isNearBottom();
});

loadCurrentSession();
setActiveTab('chat');
resumeLatestImageJob();
closeSlashMenu();
document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
        loadCurrentSession().then(() => scrollToBottom());
        resumeLatestImageJob();
    }
});


