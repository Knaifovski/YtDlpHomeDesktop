(() => {
  "use strict";

  // ---------------------------------------------------------------------
  // Constants and tiny helpers
  // ---------------------------------------------------------------------
  const THEME_KEY = "ytdlp.theme";
  const DEFAULT_THEME = "pixel";
  const POLL_INTERVAL_MS = 1000;
  const HISTORY_PAGE = 50;
  const MAX_IMAGE_BYTES = 50 * 1024 * 1024;
  const QUEUE_FADE_MS = 10000;
  const QUEUE_FADE_ANIM_MS = 560;
  const ALLOWED_MODES = ["video", "audio", "image"];
  const ALLOWED_HEIGHTS = ["360", "480", "720", "1080", "1440", "2160"];

  const THEMES = [
    {
      id: "macos",
      name: "macOS · Светлая",
      hint: "Светлая, полупрозрачные панели",
      swatches: ["#f7f8fc", "#ffffff", "#0a7cff", "#6e5cf6"],
    },
    {
      id: "macos-dark",
      name: "macOS · Тёмная",
      hint: "Графит и мягкое свечение",
      swatches: ["#0b0b10", "#2e2e38", "#3b9dff", "#bf5af2"],
    },
    {
      id: "mint",
      name: "Мята",
      hint: "Свежая зелёно-бирюзовая",
      swatches: ["#e6f6ef", "#ffffff", "#128f66", "#0e9599"],
    },
    {
      id: "sunset",
      name: "Закат",
      hint: "Тёплый персик и лаванда",
      swatches: ["#fff0e6", "#ffd9c2", "#f05d58", "#7c5cff"],
    },
    {
      id: "pixel",
      name: "Пиксель (ретро)",
      hint: "8-битная игра: пиксели и неон",
      swatches: ["#0f0e24", "#1b1a3a", "#7bf1a8", "#ffe66d"],
    },
  ];

  const IMAGE_FORMATS = {
    png: { mime: "image/png", label: "PNG" },
    jpg: { mime: "image/jpeg", label: "JPEG" },
    gif: { mime: "image/gif", label: "GIF" },
    webp: { mime: "image/webp", label: "WebP" },
  };

  const STATUS_LABELS = {
    queued: "В очереди",
    downloading: "Скачивается",
    processing: "Обрабатывается",
    done: "Готово",
    error: "Ошибка",
    cancelled: "Отменено",
  };
  const ACTIVE_STATUSES = new Set(["queued", "downloading", "processing"]);
  const RETRYABLE_STATUSES = new Set(["error", "cancelled"]);

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => {
      switch (ch) {
        case "&":
          return "&amp;";
        case "<":
          return "&lt;";
        case ">":
          return "&gt;";
        case '"':
          return "&quot;";
        case "'":
          return "&#39;";
        default:
          return ch;
      }
    });
  }

  function icon(name, extraClass = "") {
    const cls = extraClass ? `icon ${extraClass}` : "icon";
    return `<svg class="${cls}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
  }

  function formatPath(relPath) {
    if (!relPath) return "Хранилище";
    return "Хранилище / " + relPath.split("/").join(" / ");
  }

  function plural(n, one, few, many) {
    const mod10 = n % 10;
    const mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }

  function formatBytes(size) {
    if (typeof size !== "number" || !Number.isFinite(size) || size < 0) return "";
    if (size < 1024) return `${Math.round(size)} Б`;
    const units = ["КБ", "МБ", "ГБ"];
    let value = size / 1024;
    let index = 0;
    while (value >= 1024 && index < units.length - 1) {
      value /= 1024;
      index += 1;
    }
    return `${value.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ${units[index]}`;
  }

  function formatBytesPerSecond(speed) {
    if (typeof speed !== "number" || !Number.isFinite(speed) || speed <= 0) return null;
    const units = ["Б/с", "КБ/с", "МБ/с", "ГБ/с"];
    let value = speed;
    let index = 0;
    while (value >= 1024 && index < units.length - 1) {
      value /= 1024;
      index += 1;
    }
    return `${value.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ${units[index]}`;
  }

  function formatEta(eta) {
    if (typeof eta !== "number" || !Number.isFinite(eta) || eta < 0) return null;
    const total = Math.round(eta);
    if (total < 60) return `${total} с`;
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    if (minutes < 60) return `${minutes} мин ${String(seconds).padStart(2, "0")} с`;
    const hours = Math.floor(minutes / 60);
    return `${hours} ч ${String(minutes % 60).padStart(2, "0")} мин`;
  }

  function formatDateTime(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function parseFinishedAt(job) {
    const value = Date.parse((job && job.finished_at) || "");
    return Number.isFinite(value) ? value : 0;
  }

  function compareFinishedDesc(a, b) {
    const diff = parseFinishedAt(b) - parseFinishedAt(a);
    return diff !== 0 ? diff : (b.id || 0) - (a.id || 0);
  }

  function sniffImageBytes(bytes) {
    if (
      bytes.length >= 8 &&
      bytes[0] === 0x89 &&
      bytes[1] === 0x50 &&
      bytes[2] === 0x4e &&
      bytes[3] === 0x47 &&
      bytes[4] === 0x0d &&
      bytes[5] === 0x0a &&
      bytes[6] === 0x1a &&
      bytes[7] === 0x0a
    ) {
      return "png";
    }
    if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
      return "jpg";
    }
    if (bytes.length >= 6) {
      const signature = String.fromCharCode(...bytes.slice(0, 6));
      if (signature === "GIF87a" || signature === "GIF89a") return "gif";
    }
    if (bytes.length >= 12) {
      const riff = String.fromCharCode(...bytes.slice(0, 4));
      const webp = String.fromCharCode(...bytes.slice(8, 12));
      if (riff === "RIFF" && webp === "WEBP") return "webp";
    }
    return null;
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || "");
        const comma = result.indexOf(",");
        resolve(comma >= 0 ? result.slice(comma + 1) : result);
      };
      reader.onerror = () => reject(new Error("Не удалось прочитать картинку."));
      reader.readAsDataURL(blob);
    });
  }

  function getImageDimensions(url) {
    return new Promise((resolve) => {
      const image = new Image();
      image.onload = () => resolve({ width: image.naturalWidth, height: image.naturalHeight });
      image.onerror = () => resolve(null);
      image.src = url;
    });
  }

  function validateFilenameClient(raw, mode) {
    const value = raw.trim();
    if (!value) return null;
    if (value.startsWith(".")) return "Имя файла не может начинаться с точки.";
    if (value.includes("/") || value.includes("\\")) {
      return "Имя файла не должно содержать «/» или «\\».";
    }
    if (/[\u0000-\u001f\u007f]/.test(value)) return "Имя файла содержит недопустимые символы.";
    const extensionRe =
      mode === "image"
        ? /\.(png|jpe?g|webp|gif)$/i
        : /\.(mp4|mkv|webm|mov|m4v|avi|flv|ts|3gp|mp3|m4a|opus|ogg|wav|aac)$/i;
    const base = value.replace(extensionRe, "").replace(/[ .]+$/g, "");
    if (!base) return "Введите имя файла или оставьте поле пустым.";
    if (base.startsWith(".")) return "Имя файла не может начинаться с точки.";
    if ([...base].length > 120 || new TextEncoder().encode(base).length > 200) {
      return "Имя файла слишком длинное (до 120 символов).";
    }
    return null;
  }

  function revealElement(element) {
    if (!element) return;
    try {
      const reduce =
        window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      element.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
    } catch {
      try {
        element.scrollIntoView();
      } catch {
        /* ignore */
      }
    }
  }

  class ApiError extends Error {
    constructor(message, status = 0, code = null, detail = null) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.code = code;
      this.detail = detail;
    }
  }

  async function api(path, options = {}) {
    const method = options.method || "GET";
    const fetchOptions = {
      method,
      headers: { Accept: "application/json", ...(options.headers || {}) },
    };
    if (options.body !== undefined) {
      fetchOptions.headers["Content-Type"] = "application/json";
      fetchOptions.body = JSON.stringify(options.body);
    }
    let response;
    try {
      response = await fetch(path, fetchOptions);
    } catch {
      throw new ApiError("Не удалось связаться с сервером. Проверьте, что приложение запущено.");
    }
    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      try {
        data = await response.json();
      } catch {
        data = null;
      }
    }
    if (!response.ok) {
      let message = `Ошибка сервера (${response.status}).`;
      let code = null;
      let detail = null;
      if (data && typeof data.detail === "string") {
        message = data.detail;
      } else if (data && data.detail && typeof data.detail === "object" && !Array.isArray(data.detail)) {
        detail = data.detail;
        code = detail.code || null;
        if (typeof detail.message === "string" && detail.message) message = detail.message;
      } else if (data && Array.isArray(data.detail)) {
        const parts = data.detail.map((item) => item && item.msg).filter(Boolean);
        if (parts.length) message = parts.join("; ");
      }
      throw new ApiError(message, response.status, code, detail);
    }
    return data;
  }

  // ---------------------------------------------------------------------
  // Element references
  // ---------------------------------------------------------------------
  const els = {
    appShell: $("#appShell"),
    themeTrigger: $("#themeTrigger"),
    themeTriggerDot: $("#themeTriggerDot"),
    themeTriggerName: $("#themeTriggerName"),
    themeMenu: $("#themeMenu"),
    desktopFolderBtn: $("#desktopFolderBtn"),
    desktopPrefsBtn: $("#desktopPrefsBtn"),
    desktopPrefsModal: $("#desktopPrefsModal"),
    desktopTrayRow: $("#desktopTrayRow"),
    desktopTrayToggle: $("#desktopTrayToggle"),
    desktopAutostartRow: $("#desktopAutostartRow"),
    desktopAutostartToggle: $("#desktopAutostartToggle"),
    desktopAutostartHint: $("#desktopAutostartHint"),
    desktopCookiesSection: $("#desktopCookiesSection"),
    cookiesSourceNone: $("#cookiesSourceNone"),
    cookiesSourceBrowser: $("#cookiesSourceBrowser"),
    cookiesSourceFile: $("#cookiesSourceFile"),
    cookieWarning: $("#cookieWarning"),
    cookieBrowserPanel: $("#cookieBrowserPanel"),
    cookieBrowserSelect: $("#cookieBrowserSelect"),
    cookieProfileInput: $("#cookieProfileInput"),
    cookieBrowserApplyBtn: $("#cookieBrowserApplyBtn"),
    cookieFilePanel: $("#cookieFilePanel"),
    cookieFileStatus: $("#cookieFileStatus"),
    cookieFileChooseBtn: $("#cookieFileChooseBtn"),
    cookieFileDeleteBtn: $("#cookieFileDeleteBtn"),
    desktopPrefsError: $("#desktopPrefsError"),
    desktopPrefsCloseBtn: $("#desktopPrefsCloseBtn"),
    desktopPrefsDoneBtn: $("#desktopPrefsDoneBtn"),
    urlField: $("#urlField"),
    urlInput: $("#urlInput"),
    urlError: $("#urlError"),
    imageField: $("#imageField"),
    imageDrop: $("#imageDrop"),
    imageEmpty: $("#imageEmpty"),
    imagePreview: $("#imagePreview"),
    imageThumb: $("#imageThumb"),
    imageMeta: $("#imageMeta"),
    imageDims: $("#imageDims"),
    imageClearBtn: $("#imageClearBtn"),
    imageError: $("#imageError"),
    imageResult: $("#imageResult"),
    modeToggle: $("#modeToggle"),
    resolutionField: $("#resolutionField"),
    resolutionSelect: $("#resolutionSelect"),
    filenameField: $("#filenameField"),
    filenameInput: $("#filenameInput"),
    filenameHint: $("#filenameHint"),
    filenameHintTrigger: $("#filenameHintTrigger"),
    filenameError: $("#filenameError"),
    formatHint: $("#formatHint"),
    locationsGrid: $("#locationsGrid"),
    locationsError: $("#locationsError"),
    editToggle: $("#editToggle"),
    newLocationBtn: $("#newLocationBtn"),
    historyList: $("#historyList"),
    historyEmpty: $("#historyEmpty"),
    loadMoreBtn: $("#loadMoreBtn"),
    historyCount: $("#historyCount"),
    queueError: $("#queueError"),
    queueWidget: $("#queueWidget"),
    queueDot: $("#queueDot"),
    queueCount: $("#queueCount"),
    queueList: $("#queueList"),
    locationModal: $("#locationModal"),
    locationForm: $("#locationForm"),
    locationModalTitle: $("#locationModalTitle"),
    locationName: $("#locationName"),
    locationPathDisplay: $("#locationPathDisplay"),
    browseBtn: $("#browseBtn"),
    locationError: $("#locationError"),
    deleteLocationBtn: $("#deleteLocationBtn"),
    cancelLocationBtn: $("#cancelLocationBtn"),
    saveLocationBtn: $("#saveLocationBtn"),
    locationCloseBtn: $("#locationCloseBtn"),
    browseModal: $("#browseModal"),
    browseCloseBtn: $("#browseCloseBtn"),
    browseBreadcrumbs: $("#browseBreadcrumbs"),
    browseUpBtn: $("#browseUpBtn"),
    browseStatus: $("#browseStatus"),
    browseList: $("#browseList"),
    browseError: $("#browseError"),
    mkdirForm: $("#mkdirForm"),
    mkdirInput: $("#mkdirInput"),
    mkdirBtn: $("#mkdirBtn"),
    mkdirError: $("#mkdirError"),
    browseHint: $("#browseHint"),
    browseCancelBtn: $("#browseCancelBtn"),
    browseSelectBtn: $("#browseSelectBtn"),
    confirmModal: $("#confirmModal"),
    confirmTitle: $("#confirmTitle"),
    confirmText: $("#confirmText"),
    confirmCancelBtn: $("#confirmCancelBtn"),
    confirmDeleteBtn: $("#confirmDeleteBtn"),
    conflictModal: $("#conflictModal"),
    conflictText: $("#conflictText"),
    conflictCancelBtn: $("#conflictCancelBtn"),
    conflictRenameBtn: $("#conflictRenameBtn"),
    conflictOverwriteBtn: $("#conflictOverwriteBtn"),
    desktopSetupModal: $("#desktopSetupModal"),
    desktopSetupPath: $("#desktopSetupPath"),
    desktopSetupChooseBtn: $("#desktopSetupChooseBtn"),
    desktopSetupContinueBtn: $("#desktopSetupContinueBtn"),
    desktopSetupError: $("#desktopSetupError"),
    desktopFolderModal: $("#desktopFolderModal"),
    desktopFolderPath: $("#desktopFolderPath"),
    desktopFolderChooseBtn: $("#desktopFolderChooseBtn"),
    desktopFolderSaveBtn: $("#desktopFolderSaveBtn"),
    desktopFolderCancelBtn: $("#desktopFolderCancelBtn"),
    desktopFolderCloseBtn: $("#desktopFolderCloseBtn"),
    desktopFolderError: $("#desktopFolderError"),
    toast: $("#toast"),
  };

  // ---------------------------------------------------------------------
  // Application state
  // ---------------------------------------------------------------------
  const state = {
    theme: DEFAULT_THEME,
    themeMenuOpen: false,
    mode: "video",
    resolution: "max",
    stagedImage: null,
    imageStageToken: 0,
    imageSaving: false,
    locations: [],
    locationsLoaded: false,
    locationsError: null,
    editing: false,
    locationModal: { mode: "create", id: null, selectedPath: null, saving: false },
    browse: { path: "", data: null, loading: false, error: null, requestId: 0, parent: null },
    pendingDelete: null,
    deleting: false,
    pendingConflict: null,
    active: [],
    unresolvedErrors: [],
    finished: [],
    finishedTotal: 0,
    historyExtended: false,
    jobsLoaded: false,
    jobsError: null,
    pollTimer: null,
    pollBusy: false,
    loadMoreBusy: false,
    queueGhosts: new Map(),
    queueRecent: new Map(),
    queueTimers: new Map(),
    queueFading: new Set(),
    queueAnimating: 0,
    queueActionIds: new Set(),
    urlSubmitting: false,
    toastTimer: null,
    desktop: {
      enabled: false,
      configured: true,
      downloadsRoot: "",
      defaultRoot: "",
      trayEnabled: true,
      autostart: { supported: false, enabled: false },
      cookies: {
        source: "none",
        browser: "chrome",
        profile: "",
        fileExists: false,
        fileSize: null,
        fileUpdatedAt: null,
      },
    },
    desktopSetup: { selectedPath: null, busy: false },
    desktopFolder: { selectedPath: null, busy: false },
    desktopPrefs: { trayBusy: false, autostartBusy: false, cookiesBusy: false, cookiePanel: null },
  };

  // ---------------------------------------------------------------------
  // Toast and inline errors
  // ---------------------------------------------------------------------
  function showToast(message, kind = "info") {
    window.clearTimeout(state.toastTimer);
    els.toast.textContent = message;
    els.toast.className =
      "toast" + (kind === "error" ? " is-error" : kind === "success" ? " is-success" : "");
    els.toast.hidden = false;
    state.toastTimer = window.setTimeout(
      () => {
        els.toast.hidden = true;
      },
      kind === "error" ? 5200 : 3400
    );
  }

  function setError(element, message) {
    if (!element) return;
    element.textContent = message || "";
    element.hidden = !message;
  }

  // ---------------------------------------------------------------------
  // Theme picker
  // ---------------------------------------------------------------------
  function getStoredTheme() {
    try {
      const saved = window.localStorage.getItem(THEME_KEY);
      if (saved && THEMES.some((theme) => theme.id === saved)) return saved;
    } catch {
      /* localStorage may be blocked */
    }
    return DEFAULT_THEME;
  }

  function buildThemeMenu() {
    els.themeMenu.innerHTML = THEMES.map(
      (theme) => `
        <button type="button" class="theme-option" role="option" aria-selected="false" tabindex="-1" data-theme="${esc(theme.id)}">
          <span class="theme-option-swatches" aria-hidden="true">${theme.swatches
            .map((color) => `<span class="swatch" style="background:${esc(color)}"></span>`)
            .join("")}</span>
          <span class="theme-option-text">
            <span class="theme-option-name">${esc(theme.name)}</span>
            <span class="theme-option-hint">${esc(theme.hint)}</span>
          </span>
          ${icon("check", "theme-option-check")}
        </button>`
    ).join("");
  }

  function applyTheme(themeId, { persist = true } = {}) {
    const theme =
      THEMES.find((item) => item.id === themeId) ||
      THEMES.find((item) => item.id === DEFAULT_THEME) ||
      THEMES[0];
    state.theme = theme.id;
    document.documentElement.setAttribute("data-theme", theme.id);
    if (persist) {
      try {
        window.localStorage.setItem(THEME_KEY, theme.id);
      } catch {
        /* ignore */
      }
    }
    els.themeTriggerName.textContent = theme.name;
    const stops = theme.swatches;
    els.themeTriggerDot.style.background = `conic-gradient(from 210deg, ${stops[0]} 0 25%, ${stops[1]} 0 50%, ${stops[2]} 0 75%, ${stops[3]} 0)`;
    $$(".theme-option", els.themeMenu).forEach((option) => {
      option.setAttribute("aria-selected", String(option.dataset.theme === theme.id));
    });
  }

  function themeOptions() {
    return $$(".theme-option", els.themeMenu);
  }

  function openThemeMenu() {
    state.themeMenuOpen = true;
    els.themeMenu.hidden = false;
    els.themeTrigger.setAttribute("aria-expanded", "true");
    const options = themeOptions();
    const selected = options.find((option) => option.getAttribute("aria-selected") === "true") || options[0];
    if (selected) selected.focus();
  }

  function closeThemeMenu({ focusTrigger = false } = {}) {
    if (!state.themeMenuOpen) return;
    state.themeMenuOpen = false;
    els.themeMenu.hidden = true;
    els.themeTrigger.setAttribute("aria-expanded", "false");
    if (focusTrigger) els.themeTrigger.focus();
  }

  function initTheme() {
    buildThemeMenu();
    applyTheme(getStoredTheme(), { persist: false });
  }

  // ---------------------------------------------------------------------
  // Modal stack: focus trap, Escape, backdrop, focus restore
  // ---------------------------------------------------------------------
  const modalStack = [];

  function getFocusable(root) {
    const selector = [
      "a[href]",
      "button:not([disabled])",
      "input:not([disabled])",
      "select:not([disabled])",
      "textarea:not([disabled])",
      '[tabindex]:not([tabindex="-1"])',
    ].join(",");
    return $$(selector, root).filter(
      (element) => !element.closest("[hidden]") && element.getClientRects().length > 0
    );
  }

  function openModal(backdrop, initialFocus = null) {
    if (modalStack.some((entry) => entry.backdrop === backdrop)) return;
    closeThemeMenu();
    const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    backdrop.hidden = false;
    const dialog = $("[data-modal-dialog]", backdrop);
    if (dialog && !dialog.hasAttribute("tabindex")) dialog.setAttribute("tabindex", "-1");
    modalStack.push({ backdrop, prevFocus });
    document.body.classList.add("modal-open");
    if (els.appShell) els.appShell.inert = true;
    if (els.queueWidget) els.queueWidget.inert = true;
    const focusable = getFocusable(backdrop);
    const target =
      initialFocus && focusable.includes(initialFocus)
        ? initialFocus
        : focusable[0] || dialog;
    if (target) {
      try {
        target.focus({ preventScroll: true });
      } catch {
        target.focus();
      }
    }
  }

  function closeModal(backdrop) {
    const index = modalStack.findIndex((entry) => entry.backdrop === backdrop);
    if (index === -1) return;
    const [entry] = modalStack.splice(index, 1);
    backdrop.hidden = true;
    if (!modalStack.length) {
      document.body.classList.remove("modal-open");
      if (els.appShell) els.appShell.inert = false;
      if (els.queueWidget) els.queueWidget.inert = false;
    }
    if (entry.prevFocus && document.contains(entry.prevFocus)) {
      try {
        entry.prevFocus.focus({ preventScroll: true });
      } catch {
        /* ignore */
      }
    }
  }

  function topModal() {
    return modalStack.length ? modalStack[modalStack.length - 1] : null;
  }

  function tryCloseModal(backdrop) {
    if (backdrop === els.locationModal && state.locationModal.saving) return;
    if (backdrop === els.confirmModal) state.pendingDelete = null;
    if (backdrop === els.conflictModal) state.pendingConflict = null;
    if (backdrop === els.browseModal) state.browse.requestId += 1;
    if (backdrop === els.desktopSetupModal) return;
    if (backdrop === els.desktopFolderModal && state.desktopFolder.busy) return;
    if (
      backdrop === els.desktopPrefsModal &&
      (state.desktopPrefs.trayBusy ||
        state.desktopPrefs.autostartBusy ||
        state.desktopPrefs.cookiesBusy)
    ) {
      return;
    }
    closeModal(backdrop);
  }

  document.addEventListener("keydown", (event) => {
    const top = topModal();
    if (!top) return;
    if (event.key === "Escape") {
      event.preventDefault();
      tryCloseModal(top.backdrop);
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = getFocusable(top.backdrop);
    if (!focusable.length) {
      event.preventDefault();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !top.backdrop.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !top.backdrop.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  });

  for (const backdrop of [
    els.locationModal,
    els.browseModal,
    els.confirmModal,
    els.conflictModal,
    els.desktopFolderModal,
    els.desktopPrefsModal,
  ]) {
    backdrop.addEventListener("mousedown", (event) => {
      if (event.target === backdrop) tryCloseModal(backdrop);
    });
  }

  // ---------------------------------------------------------------------
  // Format, resolution and image mode
  // ---------------------------------------------------------------------
  const FILENAME_COPY = {
    video: {
      placeholder: "Например, отпуск",
      hint: "Необязательно · без расширения · пусто — имя ролика",
    },
    audio: {
      placeholder: "Например, отпуск",
      hint: "Необязательно · без расширения · пусто — имя ролика",
    },
    image: {
      placeholder: "Например, screenshot",
      hint: "Необязательно · без расширения · пусто — автоимя",
    },
  };

  function updateFilenameUi() {
    const copy = FILENAME_COPY[state.mode] || FILENAME_COPY.video;
    els.filenameInput.placeholder = copy.placeholder;
    els.filenameHint.textContent = copy.hint;
    const hidden = state.mode === "image" && !state.stagedImage;
    els.filenameField.hidden = hidden;
    els.filenameHintTrigger.hidden = hidden;
  }

  function setMode(mode, { focus = false } = {}) {
    if (!ALLOWED_MODES.includes(mode)) return;
    state.mode = mode;
    $$(".segment", els.modeToggle).forEach((button) => {
      const active = button.dataset.mode === mode;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-checked", String(active));
      button.tabIndex = active ? 0 : -1;
      if (active && focus) button.focus();
    });
    const isImage = mode === "image";
    els.urlField.hidden = isImage;
    els.imageField.hidden = !isImage;
    els.resolutionField.hidden = mode !== "video";
    setError(els.filenameError, null);
    updateFilenameUi();
    if (mode === "audio") {
      els.formatHint.textContent = "Звук в MP3 192 кбит/с · разрешение не используется.";
    } else if (isImage) {
      els.formatHint.textContent =
        "PNG, JPEG, WebP, GIF до 50 МБ · нажмите кнопку локации.";
    } else {
      els.formatHint.textContent =
        "Максимум качества; при равенстве — H.264/AAC (MP4).";
    }
    if (isImage) {
      setError(els.urlError, null);
    } else {
      setError(els.imageError, null);
      els.imageResult.hidden = true;
    }
  }

  function validateUrlClient(raw) {
    const value = raw.trim();
    if (!value) return "Вставьте ссылку.";
    if (/\s/.test(value)) return "Ссылка не должна содержать пробелы.";
    let parsed;
    try {
      parsed = new URL(value);
    } catch {
      return "Некорректная ссылка. Нужна ссылка, начинающаяся с http:// или https://.";
    }
    if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname) {
      return "Ссылка должна начинаться с http:// или https://.";
    }
    return null;
  }

  // ---------------------------------------------------------------------
  // Staged image
  // ---------------------------------------------------------------------
  function renderStagedImage() {
    const staged = state.stagedImage;
    if (staged) {
      els.imageEmpty.hidden = true;
      els.imagePreview.hidden = false;
      els.imageDrop.classList.add("has-image");
      els.imageThumb.src = staged.previewUrl;
      els.imageMeta.textContent = staged.metaText;
      els.imageDims.textContent = staged.dimsText || "";
      els.imageDims.hidden = !staged.dimsText;
    } else {
      els.imageEmpty.hidden = false;
      els.imagePreview.hidden = true;
      els.imageDrop.classList.remove("has-image");
      els.imageThumb.removeAttribute("src");
    }
    updateFilenameUi();
  }

  function clearStagedImage({ keepResult = false } = {}) {
    state.imageStageToken += 1;
    if (state.stagedImage && state.stagedImage.previewUrl) {
      try {
        URL.revokeObjectURL(state.stagedImage.previewUrl);
      } catch {
        /* ignore */
      }
    }
    state.stagedImage = null;
    if (state.mode === "image") els.filenameInput.value = "";
    setError(els.filenameError, null);
    setError(els.imageError, null);
    if (!keepResult) {
      els.imageResult.hidden = true;
      els.imageResult.textContent = "";
    }
    renderStagedImage();
  }

  async function stageImageFile(file) {
    const token = ++state.imageStageToken;
    if (!file) {
      setError(els.imageError, "В буфере нет картинки.");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setError(
        els.imageError,
        `Картинка больше допустимого размера (${formatBytes(MAX_IMAGE_BYTES)}).`
      );
      return;
    }
    let bytes;
    try {
      bytes = new Uint8Array(await file.arrayBuffer());
    } catch {
      if (token === state.imageStageToken) {
        setError(els.imageError, "Не удалось прочитать картинку из буфера.");
      }
      return;
    }
    if (token !== state.imageStageToken) return;
    if (!bytes.length) {
      setError(els.imageError, "Пустые данные картинки.");
      return;
    }
    if (bytes.length > MAX_IMAGE_BYTES) {
      setError(
        els.imageError,
        `Картинка больше допустимого размера (${formatBytes(MAX_IMAGE_BYTES)}).`
      );
      return;
    }
    const extension = sniffImageBytes(bytes);
    if (!extension) {
      setError(
        els.imageError,
        "Формат картинки не поддерживается. Допустимы PNG, JPEG, WebP и GIF."
      );
      return;
    }
    let base64;
    try {
      base64 = await blobToBase64(new Blob([bytes]));
    } catch {
      if (token === state.imageStageToken) {
        setError(els.imageError, "Не удалось прочитать картинку из буфера.");
      }
      return;
    }
    if (token !== state.imageStageToken) return;
    const format = IMAGE_FORMATS[extension];
    let previewUrl;
    try {
      previewUrl = URL.createObjectURL(new Blob([bytes], { type: format.mime }));
    } catch {
      setError(els.imageError, "Не удалось подготовить превью картинки.");
      return;
    }
    const dimensions = await getImageDimensions(previewUrl);
    if (token !== state.imageStageToken) {
      try {
        URL.revokeObjectURL(previewUrl);
      } catch {
        /* ignore */
      }
      return;
    }
    if (state.stagedImage && state.stagedImage.previewUrl) {
      try {
        URL.revokeObjectURL(state.stagedImage.previewUrl);
      } catch {
        /* ignore */
      }
    }
    const dimsText =
      dimensions && dimensions.width && dimensions.height
        ? `${dimensions.width} × ${dimensions.height} px`
        : "";
    state.stagedImage = {
      bytes,
      base64,
      extension,
      mime: format.mime,
      size: bytes.length,
      previewUrl,
      metaText: `${format.label} · ${formatBytes(bytes.length)}`,
      dimsText,
    };
    els.filenameInput.value = "";
    setError(els.filenameError, null);
    setError(els.imageError, null);
    els.imageResult.hidden = true;
    closeThemeMenu();
    setMode("image");
    renderStagedImage();
    els.imageDrop.focus({ preventScroll: true });
    revealElement(els.imageDrop);
  }

  function clipboardImageFile(clipboardData) {
    if (!clipboardData) return null;
    const items = clipboardData.items ? Array.from(clipboardData.items) : [];
    for (const item of items) {
      if (item.kind === "file" && item.type && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) return file;
      }
    }
    const files = clipboardData.files ? Array.from(clipboardData.files) : [];
    for (const file of files) {
      if (file && file.type && file.type.startsWith("image/")) return file;
    }
    return null;
  }

  function handleDocumentPaste(event) {
    if (topModal()) return;
    const clipboard = event.clipboardData;
    if (!clipboard) return;
    const file = clipboardImageFile(clipboard);
    const target = event.target;
    const editable =
      target instanceof HTMLElement &&
      Boolean(target.closest("input, textarea, select, [contenteditable='true']"));
    if (file) {
      const allowed = state.mode === "image" || target === els.urlInput || !editable;
      if (!allowed) return;
      event.preventDefault();
      stageImageFile(file);
      return;
    }
    if (editable) return;
    const text = String(clipboard.getData("text/plain") || "").trim();
    if (text) {
      event.preventDefault();
      if (state.mode === "image") setMode("video");
      els.urlInput.value = text;
      setError(els.urlError, null);
      els.urlInput.focus({ preventScroll: true });
      els.urlInput.setSelectionRange(text.length, text.length);
      revealElement(els.urlInput);
      return;
    }
    if (state.mode === "image") {
      setError(
        els.imageError,
        "В буфере нет картинки. Скопируйте изображение (PNG, JPEG, WebP или GIF)."
      );
    }
  }

  async function handleImageSave(location, button, { onConflict = null } = {}) {
    if (state.imageSaving) return;
    if (!state.stagedImage) {
      setError(
        els.imageError,
        "Сначала вставьте картинку из буфера (Ctrl+V / ⌘V)."
      );
      els.imageDrop.focus();
      return;
    }
    const filenameRaw = els.filenameInput.value.trim();
    const nameError = validateFilenameClient(filenameRaw, "image");
    if (nameError) {
      setError(els.filenameError, nameError);
      els.filenameInput.focus();
      return;
    }
    setError(els.filenameError, null);
    setError(els.imageError, null);
    els.imageResult.hidden = true;
    const staged = state.stagedImage;
    state.imageSaving = true;
    if (button) button.disabled = true;
    try {
      const body = { location_id: location.id, data_base64: staged.base64 };
      if (filenameRaw) body.filename = filenameRaw;
      if (onConflict) body.on_conflict = onConflict;
      const saved = await api("/api/images", { method: "POST", body });
      clearStagedImage({ keepResult: true });
      els.imageResult.textContent = `Сохранено: ${saved.location_name} · ${saved.output_file}`;
      els.imageResult.hidden = false;
      showToast(`Картинка сохранена: ${saved.filename}`, "success");
      els.imageDrop.focus({ preventScroll: true });
    } catch (error) {
      if (error instanceof ApiError && error.code === "file_exists" && error.detail) {
        openConflictModal("image", location, error.detail);
      } else if (
        error instanceof ApiError &&
        error.status === 422 &&
        filenameRaw &&
        /имя файла/i.test(error.message || "")
      ) {
        setError(els.filenameError, error.message || "Некорректное имя файла.");
        els.filenameInput.focus();
      } else {
        setError(els.imageError, error.message || "Не удалось сохранить картинку.");
      }
    } finally {
      state.imageSaving = false;
      if (button && document.contains(button)) button.disabled = false;
    }
  }

  // ---------------------------------------------------------------------
  // Locations
  // ---------------------------------------------------------------------
  function renderLocations() {
    setError(els.locationsError, state.locationsError);
    els.editToggle.hidden = !state.locations.length;
    els.editToggle.setAttribute("aria-pressed", String(state.editing));
    els.editToggle.classList.toggle("is-active", state.editing);
    els.editToggle.innerHTML = `${icon("pencil")}<span>${state.editing ? "Готово" : "Редактировать"}</span>`;
    els.locationsGrid.classList.toggle("is-editing", state.editing);

    if (!state.locationsLoaded) {
      els.locationsGrid.innerHTML = `<p class="loading-note">Загружаем локации…</p>`;
      return;
    }
    if (!state.locations.length) {
      els.locationsGrid.innerHTML = state.locationsError
        ? ""
        : `<div class="empty-state"><strong>Пока нет локаций</strong>Создайте первую кнопку: выберите название и папку на сервере через «Обзор».</div>`;
      return;
    }
    els.locationsGrid.innerHTML = state.locations
      .map((loc) => {
        const name = esc(loc.name);
        const path = esc(formatPath(loc.rel_path));
        const actionLabel = state.editing ? "Редактировать локацию" : "Сохранить в локацию";
        const editButton = state.editing
          ? `<button type="button" class="location-edit-btn" data-edit-location="${loc.id}" aria-label="Редактировать локацию ${name}" title="Редактировать">${icon("pencil")}</button>`
          : "";
        return `
          <div class="location-item">
            <button type="button" class="location-btn" data-location-id="${loc.id}" aria-label="${actionLabel} ${name}">
              <span class="loc-icon" aria-hidden="true">${icon("folder")}</span>
              <span class="loc-text">
                <span class="loc-name">${name}</span>
                <span class="loc-path">${path}</span>
              </span>
            </button>
            ${editButton}
          </div>`;
      })
      .join("");
  }

  async function loadLocations() {
    if (!state.locationsLoaded) renderLocations();
    try {
      const data = await api("/api/locations");
      state.locations = Array.isArray(data) ? data : [];
      state.locationsLoaded = true;
      state.locationsError = null;
      if (!state.locations.length) state.editing = false;
    } catch (error) {
      state.locationsError = error.message || "Не удалось загрузить локации.";
      state.locationsLoaded = true;
      if (!state.locations.length) state.editing = false;
    } finally {
      renderLocations();
    }
  }

  function findLocation(id) {
    return state.locations.find((loc) => loc.id === Number(id)) || null;
  }

  async function handleDownloadClick(location, button, { onConflict = null } = {}) {
    if (state.urlSubmitting) return;
    if (state.mode === "image") {
      await handleImageSave(location, button, { onConflict });
      return;
    }
    const validation = validateUrlClient(els.urlInput.value);
    if (validation) {
      setError(els.urlError, validation);
      els.urlInput.focus();
      return;
    }
    const filenameRaw = els.filenameInput.value.trim();
    const nameError = validateFilenameClient(filenameRaw, state.mode);
    if (nameError) {
      setError(els.filenameError, nameError);
      els.filenameInput.focus();
      return;
    }
    setError(els.urlError, null);
    setError(els.filenameError, null);
    const url = els.urlInput.value.trim();
    const mode = state.mode;
    const maxHeight =
      mode === "video" && state.resolution !== "max" ? Number(state.resolution) : null;
    const body = { url, mode, location_id: location.id, max_height: maxHeight };
    if (filenameRaw) body.filename = filenameRaw;
    if (onConflict) body.on_conflict = onConflict;
    state.urlSubmitting = true;
    if (button) button.disabled = true;
    try {
      await api("/api/downloads", { method: "POST", body });
      els.urlInput.value = "";
      els.filenameInput.value = "";
      els.urlInput.focus();
      showToast(`Добавлено в очередь: «${location.name}»`, "success");
      await refreshJobs();
    } catch (error) {
      if (error instanceof ApiError && error.code === "file_exists" && error.detail) {
        openConflictModal("download", location, error.detail);
      } else if (
        error instanceof ApiError &&
        error.status === 422 &&
        /имя файла/i.test(error.message || "")
      ) {
        setError(els.filenameError, error.message);
        els.filenameInput.focus();
      } else if (error instanceof ApiError && error.status === 422) {
        setError(els.urlError, error.message);
        els.urlInput.focus();
      } else {
        showToast(error.message || "Не удалось поставить загрузку в очередь.", "error");
      }
    } finally {
      state.urlSubmitting = false;
      if (button && document.contains(button)) button.disabled = false;
    }
  }

  // ---------------------------------------------------------------------
  // File name conflict dialog
  // ---------------------------------------------------------------------
  function openConflictModal(kind, location, detail) {
    const existing = detail.existing || "";
    const suggested = detail.suggested || "";
    state.pendingConflict = { kind, location, detail };
    els.conflictText.textContent = `Файл «${existing}» уже существует в локации «${location.name}».`;
    els.conflictRenameBtn.textContent = suggested
      ? `Переименовать в «${suggested}»`
      : "Переименовать";
    els.conflictRenameBtn.disabled = false;
    els.conflictOverwriteBtn.disabled = false;
    openModal(els.conflictModal, els.conflictCancelBtn);
  }

  function cancelConflict() {
    state.pendingConflict = null;
    closeModal(els.conflictModal);
    els.filenameInput.focus({ preventScroll: true });
    els.filenameInput.select();
  }

  async function resolveConflict(policy) {
    const pending = state.pendingConflict;
    if (!pending || state.urlSubmitting || state.imageSaving) return;
    state.pendingConflict = null;
    els.conflictRenameBtn.disabled = true;
    els.conflictOverwriteBtn.disabled = true;
    closeModal(els.conflictModal);
    const location = pending.location;
    const button = $(`[data-location-id="${location.id}"]`, els.locationsGrid);
    if (pending.kind === "image") {
      await handleImageSave(location, button, { onConflict: policy });
    } else {
      await handleDownloadClick(location, button, { onConflict: policy });
    }
  }

  // ---------------------------------------------------------------------
  // Location modal
  // ---------------------------------------------------------------------
  function updateLocationPathDisplay() {
    const selected = state.locationModal.selectedPath;
    if (selected === null) {
      els.locationPathDisplay.textContent = "Папка не выбрана";
      els.locationPathDisplay.classList.add("is-empty");
      els.locationPathDisplay.classList.remove("is-selected");
    } else {
      els.locationPathDisplay.textContent = formatPath(selected);
      els.locationPathDisplay.classList.remove("is-empty");
      els.locationPathDisplay.classList.add("is-selected");
    }
  }

  function setLocationBusy(busy) {
    els.saveLocationBtn.disabled = busy;
    els.cancelLocationBtn.disabled = busy;
    els.deleteLocationBtn.disabled = busy;
    els.browseBtn.disabled = busy;
    els.locationCloseBtn.disabled = busy;
    els.locationName.disabled = busy;
    els.saveLocationBtn.textContent = busy ? "Сохраняем…" : "Сохранить";
  }

  function openLocationModal(mode, location = null) {
    state.locationModal = {
      mode,
      id: location ? location.id : null,
      selectedPath: location ? location.rel_path : null,
      saving: false,
    };
    els.locationModalTitle.textContent = mode === "edit" ? "Редактировать локацию" : "Новая локация";
    els.locationName.value = location ? location.name : "";
    els.deleteLocationBtn.hidden = mode !== "edit";
    setError(els.locationError, null);
    setLocationBusy(false);
    updateLocationPathDisplay();
    openModal(els.locationModal, els.locationName);
    if (mode === "edit") els.locationName.select();
  }

  function focusLocationButton(locationId) {
    if (locationId === null || locationId === undefined) {
      els.newLocationBtn.focus();
      return;
    }
    const button = $(`[data-location-id="${locationId}"]`, els.locationsGrid);
    if (button) button.focus();
    else els.newLocationBtn.focus();
  }

  async function saveLocation() {
    if (state.locationModal.saving) return;
    setError(els.locationError, null);
    const name = els.locationName.value.trim();
    if (!name) {
      setError(els.locationError, "Введите название кнопки.");
      els.locationName.focus();
      return;
    }
    if (name.length > 60) {
      setError(els.locationError, "Название не должно превышать 60 символов.");
      els.locationName.focus();
      return;
    }
    if (state.locationModal.selectedPath === null) {
      setError(els.locationError, "Выберите папку назначения через «Обзор».");
      els.browseBtn.focus();
      return;
    }
    const isEdit = state.locationModal.mode === "edit";
    const locationId = state.locationModal.id;
    state.locationModal.saving = true;
    setLocationBusy(true);
    try {
      const payload = { name, rel_path: state.locationModal.selectedPath };
      let saved;
      if (isEdit) {
        saved = await api(`/api/locations/${locationId}`, { method: "PUT", body: payload });
        showToast("Локация обновлена.", "success");
      } else {
        saved = await api("/api/locations", { method: "POST", body: payload });
        showToast(`Локация «${name}» создана.`, "success");
      }
      state.locationModal.saving = false;
      setLocationBusy(false);
      closeModal(els.locationModal);
      await loadLocations();
      focusLocationButton(saved ? saved.id : locationId);
    } catch (error) {
      state.locationModal.saving = false;
      setLocationBusy(false);
      setError(els.locationError, error.message || "Не удалось сохранить локацию.");
    }
  }

  function openDeleteConfirm() {
    const location = findLocation(state.locationModal.id);
    if (!location) {
      setError(els.locationError, "Локация не найдена — возможно, она уже удалена.");
      return;
    }
    state.pendingDelete = location;
    els.confirmText.textContent = `Локация «${location.name}» будет удалена.`;
    els.confirmDeleteBtn.disabled = false;
    els.confirmDeleteBtn.textContent = "Удалить";
    openModal(els.confirmModal, els.confirmCancelBtn);
  }

  async function confirmDelete() {
    const location = state.pendingDelete;
    if (!location || state.deleting) return;
    state.deleting = true;
    els.confirmDeleteBtn.disabled = true;
    els.confirmDeleteBtn.textContent = "Удаляем…";
    try {
      await api(`/api/locations/${location.id}`, { method: "DELETE" });
      state.deleting = false;
      state.pendingDelete = null;
      closeModal(els.confirmModal);
      closeModal(els.locationModal);
      showToast(`Локация «${location.name}» удалена.`, "success");
      await loadLocations();
    } catch (error) {
      state.deleting = false;
      els.confirmDeleteBtn.disabled = false;
      els.confirmDeleteBtn.textContent = "Удалить";
      state.pendingDelete = null;
      closeModal(els.confirmModal);
      setError(els.locationError, error.message || "Не удалось удалить локацию.");
    }
  }

  // ---------------------------------------------------------------------
  // Folder browser
  // ---------------------------------------------------------------------
  function openBrowser(startPath) {
    state.browse = {
      path: startPath || "",
      data: null,
      loading: true,
      error: null,
      requestId: 0,
      parent: null,
    };
    els.mkdirInput.value = "";
    setError(els.browseError, null);
    setError(els.mkdirError, null);
    openModal(els.browseModal, els.browseCloseBtn);
    renderBrowser();
    loadBrowse(state.browse.path, { focusAfter: true });
  }

  async function loadBrowse(path, { focusAfter = false } = {}) {
    const requestId = ++state.browse.requestId;
    state.browse.loading = true;
    state.browse.error = null;
    setError(els.browseError, null);
    setError(els.mkdirError, null);
    renderBrowser();
    try {
      const data = await api(`/api/fs?path=${encodeURIComponent(path)}`);
      if (requestId !== state.browse.requestId) return;
      state.browse.data = data;
      state.browse.path = data.path;
      state.browse.parent = data.parent;
      state.browse.loading = false;
      state.browse.error = null;
    } catch (error) {
      if (requestId !== state.browse.requestId) return;
      state.browse.loading = false;
      state.browse.error = error.message || "Не удалось открыть папку.";
      state.browse.data = null;
      state.browse.parent = null;
    }
    renderBrowser();
    if (focusAfter) focusBrowseAfterLoad();
  }

  function focusBrowseAfterLoad() {
    if (state.browse.loading) return;
    const firstEntry = $(".browse-entry", els.browseList);
    if (firstEntry) {
      firstEntry.focus();
    } else if (!els.browseSelectBtn.disabled) {
      els.browseSelectBtn.focus();
    } else if (!els.browseUpBtn.disabled) {
      els.browseUpBtn.focus();
    }
  }

  function renderBrowser() {
    const data = state.browse.data;
    const loading = state.browse.loading;
    const error = state.browse.error;

    if (loading) {
      els.browseList.innerHTML = `<div class="browse-loading"><span class="spinner" aria-hidden="true"></span><span>Загружаем папку…</span></div>`;
    } else if (error || !data) {
      els.browseList.innerHTML = `<div class="browse-empty">Не удалось открыть папку.<br><button type="button" class="btn btn-small" data-browse-root style="margin-top:10px">Перейти в корень</button></div>`;
    } else if (!data.dirs.length) {
      els.browseList.innerHTML = `<div class="browse-empty">Подпапок нет. Можно выбрать эту папку.</div>`;
    } else {
      els.browseList.innerHTML = data.dirs
        .map(
          (dir) => `
            <button type="button" class="browse-entry" data-browse-path="${esc(dir.path)}">
              ${icon("folder")}<span class="browse-entry-name">${esc(dir.name)}</span>
            </button>`
        )
        .join("");
    }

    if (data) {
      els.browseBreadcrumbs.innerHTML = data.breadcrumbs
        .map((crumb, index) => {
          const isLast = index === data.breadcrumbs.length - 1;
          const separator = index > 0 ? `<span class="crumb-sep" aria-hidden="true">/</span>` : "";
          if (isLast) {
            return `${separator}<span class="crumb is-current" aria-current="page">${esc(crumb.name)}</span>`;
          }
          return `${separator}<button type="button" class="crumb" data-browse-path="${esc(crumb.path)}">${esc(crumb.name)}</button>`;
        })
        .join("");
    } else {
      els.browseBreadcrumbs.innerHTML = `<span class="crumb is-current">Хранилище</span>`;
    }

    els.browseUpBtn.disabled = loading || !data || data.parent === null || data.parent === undefined;

    if (loading) {
      els.browseStatus.textContent = "Загрузка…";
      els.browseStatus.className = "browse-status";
    } else if (error || !data) {
      els.browseStatus.textContent = "";
      els.browseStatus.className = "browse-status";
    } else if (data.writable) {
      els.browseStatus.textContent = "Сюда можно сохранять файлы";
      els.browseStatus.className = "browse-status is-ok";
    } else {
      els.browseStatus.textContent = "Запись в эту папку недоступна";
      els.browseStatus.className = "browse-status is-bad";
    }

    setError(els.browseError, error);
    els.browseSelectBtn.disabled = loading || !data || !data.writable;
    els.browseSelectBtn.title = data && !data.writable ? "В эту папку нельзя записывать файлы" : "";
    const mkdirDisabled = loading || !data || !data.writable;
    els.mkdirInput.disabled = mkdirDisabled;
    els.mkdirBtn.disabled = mkdirDisabled;
    els.browseHint.textContent =
      data && !data.writable && !loading
        ? "В этой папке нельзя создавать файлы — выберите другую или поднимитесь выше."
        : "Можно выбрать текущую папку или создать в ней подпапку.";
  }

  async function submitMkdir(event) {
    event.preventDefault();
    setError(els.mkdirError, null);
    const name = els.mkdirInput.value.trim();
    if (!name) {
      setError(els.mkdirError, "Введите имя новой папки.");
      els.mkdirInput.focus();
      return;
    }
    const data = state.browse.data;
    if (!data || !data.writable || state.browse.loading) {
      setError(els.mkdirError, "В текущую папку нельзя добавлять подпапки.");
      return;
    }
    els.mkdirBtn.disabled = true;
    els.mkdirInput.disabled = true;
    try {
      const created = await api("/api/fs/mkdir", {
        method: "POST",
        body: { path: state.browse.path, name },
      });
      state.browse.requestId += 1;
      state.browse.data = created;
      state.browse.path = created.path;
      state.browse.parent = created.parent;
      state.browse.loading = false;
      state.browse.error = null;
      els.mkdirInput.value = "";
      renderBrowser();
      focusBrowseAfterLoad();
    } catch (error) {
      setError(els.mkdirError, error.message || "Не удалось создать папку.");
      els.mkdirBtn.disabled = !(state.browse.data && state.browse.data.writable);
      els.mkdirInput.disabled = !(state.browse.data && state.browse.data.writable);
      els.mkdirInput.focus();
    }
  }

  function selectCurrentFolder() {
    const data = state.browse.data;
    if (!data || !data.writable) return;
    state.locationModal.selectedPath = data.path;
    updateLocationPathDisplay();
    setError(els.locationError, null);
    closeModal(els.browseModal);
  }

  // ---------------------------------------------------------------------
  // History (finished jobs, unlimited)
  // ---------------------------------------------------------------------
  function resolutionLabel(job) {
    if (job.mode === "audio") return "Аудио · MP3";
    return job.max_height ? `Видео · до ${job.max_height}p` : "Видео · максимальное";
  }

  function historyJobCard(job) {
    const status = job.status;
    const title = job.title || job.url;
    const feedIcon = job.mode === "audio" ? "audio" : "video";
    const destinationPath = job.rel_path ? ` · ${formatPath(job.rel_path)}` : "";
    const retryButton = RETRYABLE_STATUSES.has(status)
      ? `<button type="button" class="btn btn-ghost btn-small" data-job-action="retry" data-job-id="${job.id}">${icon("retry")}<span>Повторить</span></button>`
      : "";

    let resultHtml = "";
    if (status === "done") {
      if (job.output_file) {
        resultHtml += `<p class="job-result"><span class="job-result-label">Файл:</span><span class="job-result-path">${esc(job.output_file)}</span></p>`;
      }
      if (job.already_existed) {
        resultHtml += `<p class="job-note">Файл уже существовал, не перезаписан.</p>`;
      }
    }
    const errorHtml =
      status === "error"
        ? `<p class="job-error">${esc(job.error || "Загрузка завершилась с ошибкой.")}</p>`
        : "";
    const finishedChip = job.finished_at
      ? `<span class="chip">${esc(formatDateTime(job.finished_at))}</span>`
      : "";

    return `
      <article class="job job--${esc(status)}" data-job-id="${job.id}">
        <div class="job-main">
          <span class="job-icon" aria-hidden="true">${icon(feedIcon)}</span>
          <div class="job-body">
            <div class="job-top">
              <h3 class="job-title" title="${esc(title)}">${esc(title)}</h3>
              <span class="badge badge--${esc(status)}">${esc(STATUS_LABELS[status] || status)}</span>
            </div>
            ${job.title ? `<p class="job-url" title="${esc(job.url)}">${esc(job.url)}</p>` : ""}
            <div class="job-meta">
              <span class="chip">${esc(resolutionLabel(job))}</span>
              <span class="chip">${icon("folder")}${esc(job.location_name)}${esc(destinationPath)}</span>
              ${finishedChip}
            </div>
            ${resultHtml}
            ${errorHtml}
          </div>
          ${retryButton ? `<div class="job-actions">${retryButton}</div>` : ""}
        </div>
      </article>`;
  }

  function dedupeSortFinished(jobs) {
    const byId = new Map();
    for (const job of jobs) byId.set(job.id, job);
    return Array.from(byId.values()).sort(compareFinishedDesc);
  }

  function renderHistory() {
    setError(els.queueError, state.jobsError);
    els.loadMoreBtn.hidden = true;
    els.historyEmpty.hidden = true;
    els.historyCount.textContent = "";

    if (!state.jobsLoaded) {
      els.historyList.innerHTML = `<p class="loading-note">Загружаем историю…</p>`;
      return;
    }

    els.historyList.innerHTML = state.finished.map((job) => historyJobCard(job)).join("");
    if (state.finishedTotal > 0) {
      els.historyCount.textContent = `${state.finishedTotal} ${plural(
        state.finishedTotal,
        "запись",
        "записи",
        "записей"
      )}`;
    }
    const showEmpty = state.finished.length === 0 && !state.jobsError;
    els.historyEmpty.hidden = !showEmpty;
    const hasMore = state.finished.length < state.finishedTotal;
    els.loadMoreBtn.hidden = !hasMore;
    els.loadMoreBtn.disabled = state.loadMoreBusy;
    els.loadMoreBtn.textContent = state.loadMoreBusy ? "Загружаем…" : "Показать ещё";
  }

  // ---------------------------------------------------------------------
  // Floating queue widget
  // ---------------------------------------------------------------------
  function queueProgressHtml(job) {
    if (job.status === "downloading") {
      const hasPercent = typeof job.progress === "number" && Number.isFinite(job.progress);
      const percent = hasPercent ? Math.max(0, Math.min(100, job.progress)) : null;
      const speed = formatBytesPerSecond(job.speed);
      const eta = formatEta(job.eta);
      const details = [speed || null, eta ? `осталось ${eta}` : null].filter(Boolean).join(" · ");
      const aria =
        percent !== null
          ? `role="progressbar" aria-label="Прогресс загрузки" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(percent)}"`
          : `role="progressbar" aria-label="Прогресс загрузки" aria-valuetext="Размер неизвестен"`;
      return `
        <div class="job-progress" ${aria}>
          <div class="progress-track">
            <div class="progress-fill${percent === null ? " is-indeterminate" : ""}"${percent !== null ? ` style="width:${percent.toFixed(1)}%"` : ""}></div>
          </div>
          <div class="progress-meta">
            <span>${percent !== null ? `${Math.round(percent)}%` : "Скачивается…"}</span>
            <span>${esc(details)}</span>
          </div>
        </div>`;
    }
    if (job.status === "processing") {
      return `
        <div class="job-progress" role="progressbar" aria-label="Обработка загрузки" aria-valuetext="Обработка">
          <div class="progress-track"><div class="progress-fill is-indeterminate"></div></div>
          <div class="progress-meta"><span>Обработка…</span><span>склейка или конвертация</span></div>
        </div>`;
    }
    if (job.status === "queued") {
      return `<div class="progress-meta"><span>В очереди</span><span>ждёт своей очереди</span></div>`;
    }
    if (job.status === "done") {
      const fileName = job.output_file ? job.output_file.split("/").pop() : "";
      return `
        <div class="job-progress" role="progressbar" aria-label="Загрузка завершена" aria-valuemin="0" aria-valuemax="100" aria-valuenow="100">
          <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>
          <div class="progress-meta"><span>100%</span><span title="${esc(job.output_file || "")}">${esc(fileName || "Готово")}</span></div>
        </div>`;
    }
    if (job.status === "cancelled") {
      return `<div class="progress-meta"><span>Отменено</span><span>${esc(formatDateTime(job.finished_at))}</span></div>`;
    }
    return "";
  }

  function queueItemHtml(entry) {
    const { job, kind, ghost = false } = entry;
    const status = job.status;
    const title = job.title || job.url;
    const busy = state.queueActionIds.has(job.id);
    const isError = kind === "error";
    const isActive = kind === "active";
    const clickable = isActive || ghost ? false : true;

    let bodyHtml = "";
    if (isError) {
      bodyHtml += `<p class="job-error">${esc(job.error || "Загрузка завершилась с ошибкой.")}</p>`;
      if (job.title) {
        bodyHtml += `<p class="queue-url" title="${esc(job.url)}">${esc(job.url)}</p>`;
      }
    } else {
      bodyHtml += queueProgressHtml(job);
    }

    const mainAttrs = clickable
      ? `type="button" class="queue-main" data-queue-open="${job.id}"${busy ? " disabled" : ""}`
      : `class="queue-main"`;
    const mainTag = clickable ? "button" : "div";
    const mainHtml = `<${mainTag} ${mainAttrs}>
        <span class="queue-top">
          <span class="queue-title">${esc(title)}</span>
          <span class="badge badge--${esc(status)}">${esc(STATUS_LABELS[status] || status)}</span>
        </span>
        ${bodyHtml}
      </${mainTag}>`;

    let actionsHtml = "";
    if (isActive) {
      actionsHtml = `<div class="queue-actions">
          <button type="button" class="btn btn-ghost btn-small" data-queue-action="cancel" data-job-id="${job.id}"${busy ? " disabled" : ""}>${icon("close")}<span>Отменить</span></button>
        </div>`;
    } else if (isError && !ghost) {
      actionsHtml = `<div class="queue-actions">
          <button type="button" class="btn btn-primary btn-small" data-queue-action="retry" data-job-id="${job.id}"${busy ? " disabled" : ""}>${icon("retry")}<span>Повторить</span></button>
          <button type="button" class="btn btn-ghost btn-small" data-queue-action="dismiss" data-job-id="${job.id}"${busy ? " disabled" : ""}>${icon("close")}<span>Закрыть</span></button>
        </div>`;
    }

    return `<article class="queue-item queue-item--${esc(status)}${ghost ? " is-ghost" : ""}" data-queue-id="${job.id}">
        ${mainHtml}
        ${actionsHtml}
      </article>`;
  }

  function currentQueueEntries() {
    const ghostIds = new Set();
    const errorEntries = [];
    for (const [id, ghost] of state.queueGhosts.entries()) {
      ghostIds.add(id);
      errorEntries.push({ job: ghost.job, kind: "error", ghost: true });
    }
    for (const job of state.unresolvedErrors) {
      if (!ghostIds.has(job.id)) {
        errorEntries.push({ job, kind: "error", ghost: false });
      }
    }
    errorEntries.sort((a, b) => compareFinishedDesc(a.job, b.job));
    const recentEntries = Array.from(state.queueRecent.values())
      .map((entry) => ({ job: entry.job, kind: "recent", ghost: false }))
      .sort((a, b) => compareFinishedDesc(a.job, b.job));
    return {
      active: state.active.map((job) => ({ job, kind: "active", ghost: false })),
      errors: errorEntries,
      recent: recentEntries,
    };
  }

  function clearQueueTimers() {
    for (const timer of state.queueTimers.values()) window.clearTimeout(timer);
    state.queueTimers.clear();
  }

  function startQueueFade(jobId, kind) {
    const element = els.queueList.querySelector(`.queue-item[data-queue-id="${jobId}"]`);
    if (!element) {
      if (kind === "ghost") state.queueGhosts.delete(jobId);
      else state.queueRecent.delete(jobId);
      if (state.queueAnimating === 0) renderQueueWidget();
      return;
    }
    if (state.queueFading.has(jobId)) return;
    state.queueFading.add(jobId);
    state.queueAnimating += 1;
    element.classList.add("is-leaving");
    window.setTimeout(() => {
      state.queueFading.delete(jobId);
      if (kind === "ghost") state.queueGhosts.delete(jobId);
      else state.queueRecent.delete(jobId);
      state.queueAnimating = Math.max(0, state.queueAnimating - 1);
      if (state.queueAnimating === 0) renderQueueWidget();
    }, QUEUE_FADE_ANIM_MS);
  }

  function renderQueueWidget() {
    if (state.queueAnimating > 0) return;
    const { active, errors, recent } = currentQueueEntries();
    const total = active.length + errors.length + recent.length;
    if (total === 0) {
      els.queueWidget.hidden = true;
      els.queueList.innerHTML = "";
      els.queueCount.textContent = "";
      els.queueDot.hidden = true;
      clearQueueTimers();
      return;
    }
    els.queueWidget.hidden = false;
    els.queueDot.hidden = active.length === 0;
    const parts = [];
    if (active.length) parts.push(`активных: ${active.length}`);
    if (errors.length) parts.push(`ошибок: ${errors.length}`);
    els.queueCount.textContent = parts.length ? parts.join(" · ") : "завершено";

    const html = [];
    for (const entry of active) html.push(queueItemHtml(entry));
    for (const entry of errors) html.push(queueItemHtml(entry));
    for (const entry of recent) html.push(queueItemHtml(entry));
    els.queueList.innerHTML = html.join("");

    const wanted = new Map();
    for (const [id, ghost] of state.queueGhosts.entries()) {
      wanted.set(`ghost:${id}`, { id, deadline: ghost.deadline, kind: "ghost" });
    }
    for (const [id, entry] of state.queueRecent.entries()) {
      wanted.set(`recent:${id}`, { id, deadline: entry.deadline, kind: "recent" });
    }
    for (const [key, timer] of Array.from(state.queueTimers.entries())) {
      if (!wanted.has(key)) {
        window.clearTimeout(timer);
        state.queueTimers.delete(key);
      }
    }
    for (const [key, info] of wanted.entries()) {
      if (state.queueTimers.has(key)) continue;
      const delay = Math.max(0, info.deadline - Date.now());
      const timer = window.setTimeout(() => {
        state.queueTimers.delete(key);
        startQueueFade(info.id, info.kind);
      }, delay);
      state.queueTimers.set(key, timer);
    }
  }

  function syncRecentQueueFromFinished() {
    const now = Date.now();
    for (const job of state.finished) {
      if (job.status !== "done" && job.status !== "cancelled") continue;
      if (state.queueRecent.has(job.id) || state.queueGhosts.has(job.id)) continue;
      const deadline = parseFinishedAt(job) + QUEUE_FADE_MS;
      if (deadline > now) state.queueRecent.set(job.id, { job, deadline });
    }
  }

  function findQueueJob(jobId) {
    const id = Number(jobId);
    for (const list of [state.active, state.unresolvedErrors, state.finished]) {
      const job = list.find((item) => item.id === id);
      if (job) return job;
    }
    const ghost = state.queueGhosts.get(id);
    return ghost ? ghost.job : null;
  }

  function fillUrlFromJob(job) {
    const mode = job.mode === "audio" ? "audio" : "video";
    setMode(mode);
    const height =
      mode === "video" && job.max_height && ALLOWED_HEIGHTS.includes(String(job.max_height))
        ? String(job.max_height)
        : "max";
    els.resolutionSelect.value = height;
    state.resolution = els.resolutionSelect.value;
    els.urlInput.value = job.url;
    setError(els.urlError, null);
    els.urlInput.focus({ preventScroll: true });
    revealElement(els.urlInput);
  }

  async function acknowledgeQueueError(job) {
    if (state.queueActionIds.has(job.id)) return;
    fillUrlFromJob(job);
    showToast("Ссылка подставлена в поле ввода.", "success");
    state.queueActionIds.add(job.id);
    renderQueueWidget();
    try {
      await api(`/api/downloads/${job.id}/dismiss`, { method: "POST" });
      state.unresolvedErrors = state.unresolvedErrors.filter((item) => item.id !== job.id);
      state.queueGhosts.set(job.id, { job, deadline: Date.now() + QUEUE_FADE_MS });
    } catch (error) {
      showToast(error.message || "Не удалось обработать задачу.", "error");
    } finally {
      state.queueActionIds.delete(job.id);
      renderQueueWidget();
    }
  }

  async function dismissQueueError(jobId) {
    if (state.queueActionIds.has(jobId)) return;
    state.queueActionIds.add(jobId);
    renderQueueWidget();
    try {
      await api(`/api/downloads/${jobId}/dismiss`, { method: "POST" });
      state.unresolvedErrors = state.unresolvedErrors.filter((item) => item.id !== jobId);
      state.queueGhosts.delete(jobId);
      await refreshJobs();
    } catch (error) {
      showToast(error.message || "Не удалось закрыть уведомление.", "error");
    } finally {
      state.queueActionIds.delete(jobId);
      renderQueueWidget();
    }
  }

  async function retryQueueError(jobId) {
    if (state.queueActionIds.has(jobId)) return;
    state.queueActionIds.add(jobId);
    renderQueueWidget();
    try {
      await api(`/api/downloads/${jobId}/retry`, { method: "POST" });
      state.unresolvedErrors = state.unresolvedErrors.filter((item) => item.id !== jobId);
      state.queueGhosts.delete(jobId);
      showToast("Задача снова в очереди.", "success");
      await refreshJobs();
    } catch (error) {
      showToast(error.message || "Не удалось повторить задачу.", "error");
      await refreshJobs();
    } finally {
      state.queueActionIds.delete(jobId);
      renderQueueWidget();
    }
  }

  async function cancelQueueJob(jobId) {
    if (state.queueActionIds.has(jobId)) return;
    state.queueActionIds.add(jobId);
    renderQueueWidget();
    try {
      await api(`/api/downloads/${jobId}/cancel`, { method: "POST" });
      showToast("Задача отменяется…", "info");
      await refreshJobs();
    } catch (error) {
      showToast(error.message || "Не удалось отменить задачу.", "error");
      await refreshJobs();
    } finally {
      state.queueActionIds.delete(jobId);
      renderQueueWidget();
    }
  }

  function handleQueueClick(event) {
    const actionButton = event.target.closest("[data-queue-action]");
    if (actionButton) {
      const action = actionButton.dataset.queueAction;
      const jobId = Number(actionButton.dataset.jobId);
      if (!jobId) return;
      if (action === "cancel") cancelQueueJob(jobId);
      else if (action === "retry") retryQueueError(jobId);
      else if (action === "dismiss") dismissQueueError(jobId);
      return;
    }
    const openButton = event.target.closest("[data-queue-open]");
    if (!openButton) return;
    const job = findQueueJob(openButton.dataset.queueOpen);
    if (!job) return;
    if (job.status === "error") {
      acknowledgeQueueError(job);
    } else {
      fillUrlFromJob(job);
    }
  }

  // ---------------------------------------------------------------------
  // Polling, refresh and actions
  // ---------------------------------------------------------------------
  function updatePolling() {
    const shouldPoll = state.jobsLoaded && state.active.length > 0;
    if (shouldPoll && !state.pollTimer) {
      state.pollTimer = window.setInterval(() => {
        if (document.hidden) return;
        refreshJobs({ fromPoll: true });
      }, POLL_INTERVAL_MS);
    } else if (!shouldPoll && state.pollTimer) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function refreshJobs({ resetHistory = false, fromPoll = false } = {}) {
    if (fromPoll && state.pollBusy) return;
    state.pollBusy = true;
    try {
      const data = await api(`/api/downloads?limit=${HISTORY_PAGE}&offset=0`);
      state.jobsError = null;
      state.jobsLoaded = true;
      state.active = Array.isArray(data.active) ? data.active : [];
      state.unresolvedErrors = Array.isArray(data.unresolved_errors)
        ? data.unresolved_errors
        : [];
      state.finishedTotal = Number(data.finished_total) || 0;
      const firstPage = Array.isArray(data.finished) ? data.finished : [];
      if (resetHistory || !state.historyExtended) {
        state.finished = firstPage;
        if (resetHistory) state.historyExtended = false;
      } else {
        state.finished = dedupeSortFinished([...firstPage, ...state.finished]);
      }
      syncRecentQueueFromFinished();
    } catch (error) {
      state.jobsError = error.message || "Не удалось получить список загрузок.";
      state.jobsLoaded = true;
      if (!state.active.length && !state.finished.length) {
        state.finishedTotal = 0;
        state.unresolvedErrors = [];
      }
    } finally {
      state.pollBusy = false;
      updatePolling();
      renderHistory();
      renderQueueWidget();
    }
  }

  async function loadMoreHistory() {
    if (state.loadMoreBusy) return;
    state.loadMoreBusy = true;
    renderHistory();
    try {
      const data = await api(
        `/api/downloads?limit=${HISTORY_PAGE}&offset=${state.finished.length}`
      );
      state.historyExtended = true;
      state.jobsError = null;
      state.finishedTotal = Number(data.finished_total) || state.finishedTotal;
      state.finished = dedupeSortFinished([
        ...state.finished,
        ...(Array.isArray(data.finished) ? data.finished : []),
      ]);
    } catch (error) {
      state.jobsError = error.message || "Не удалось загрузить историю.";
    } finally {
      state.loadMoreBusy = false;
      renderHistory();
    }
  }

  async function handleHistoryRetry(button) {
    const jobId = Number(button.dataset.jobId);
    if (!jobId) return;
    button.disabled = true;
    try {
      await api(`/api/downloads/${jobId}/retry`, { method: "POST" });
      showToast("Задача снова в очереди.", "success");
      await refreshJobs();
    } catch (error) {
      showToast(error.message || "Не удалось повторить задачу.", "error");
      button.disabled = false;
      await refreshJobs();
    }
  }

  // ---------------------------------------------------------------------
  // Desktop (YtDlpHomeDesktop) integration
  // ---------------------------------------------------------------------
  function applyDesktopState(data) {
    if (!data || !data.enabled) return;
    const cookies = data.cookies || {};
    const cookieSource = ["none", "browser", "file"].includes(cookies.source)
      ? cookies.source
      : "none";
    state.desktop = {
      enabled: true,
      configured: Boolean(data.configured),
      downloadsRoot: data.downloads_root || "",
      defaultRoot: data.default_root || state.desktop.defaultRoot,
      trayEnabled: data.tray_enabled !== false,
      autostart: data.autostart || state.desktop.autostart || { supported: false, enabled: false },
      cookies: {
        source: cookieSource,
        browser: cookies.browser || "chrome",
        profile: typeof cookies.profile === "string" ? cookies.profile : "",
        fileExists: Boolean(cookies.file_exists),
        fileSize: typeof cookies.file_size === "number" ? cookies.file_size : null,
        fileUpdatedAt: cookies.file_updated_at || null,
      },
    };
    if (els.desktopFolderBtn) els.desktopFolderBtn.hidden = false;
    if (els.desktopPrefsBtn) els.desktopPrefsBtn.hidden = false;
  }

  async function loadDesktopState() {
    try {
      const data = await api("/api/desktop");
      if (!data || !data.enabled) return;
      applyDesktopState(data);
      if (!state.desktop.configured) openDesktopSetupModal();
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return;
      /* Desktop integration is optional; never block the main UI on it. */
    }
  }

  function waitForPywebview(timeoutMs = 3000) {
    if (window.pywebview && window.pywebview.api) {
      return Promise.resolve(window.pywebview.api);
    }
    return new Promise((resolve) => {
      let finished = false;
      const done = () => {
        if (finished) return;
        finished = true;
        resolve(
          window.pywebview && typeof window.pywebview.api === "object"
            ? window.pywebview.api
            : null
        );
      };
      window.addEventListener("pywebviewready", done, { once: true });
      window.setTimeout(done, timeoutMs);
    });
  }

  async function chooseNativeFolder(currentPath) {
    const bridge = await waitForPywebview();
    if (!bridge || typeof bridge.choose_folder !== "function") {
      throw new Error("Системный выбор папки доступен только в настольном приложении.");
    }
    const picked = await bridge.choose_folder(currentPath || "");
    if (typeof picked !== "string" || !picked.trim()) return null;
    return picked;
  }

  async function chooseNativeFile(currentPath = "") {
    const bridge = await waitForPywebview();
    if (!bridge || typeof bridge.choose_file !== "function") {
      throw new Error("Системный выбор файла доступен только в настольном приложении.");
    }
    const picked = await bridge.choose_file(currentPath || "");
    if (typeof picked !== "string" || !picked.trim()) return null;
    return picked;
  }

  function openDesktopSetupModal() {
    state.desktopSetup = {
      selectedPath: state.desktop.defaultRoot || state.desktop.downloadsRoot || "",
      busy: false,
    };
    els.desktopSetupPath.textContent = state.desktopSetup.selectedPath || "—";
    els.desktopSetupChooseBtn.disabled = false;
    els.desktopSetupContinueBtn.disabled = false;
    setError(els.desktopSetupError, null);
    openModal(els.desktopSetupModal, els.desktopSetupContinueBtn);
  }

  async function chooseDesktopPath(kind) {
    const isSetup = kind === "setup";
    const stateKey = isSetup ? state.desktopSetup : state.desktopFolder;
    if (stateKey.busy) return;
    const errorEl = isSetup ? els.desktopSetupError : els.desktopFolderError;
    try {
      const picked = await chooseNativeFolder(stateKey.selectedPath || "");
      if (!picked) return;
      stateKey.selectedPath = picked;
      setError(errorEl, null);
      if (isSetup) {
        els.desktopSetupPath.textContent = picked;
      } else {
        syncDesktopFolderModal();
      }
    } catch (error) {
      setError(errorEl, error.message || "Не удалось открыть выбор папки.");
    }
  }

  async function continueDesktopSetup() {
    if (state.desktopSetup.busy) return;
    const target = state.desktopSetup.selectedPath || state.desktop.defaultRoot;
    state.desktopSetup.busy = true;
    els.desktopSetupChooseBtn.disabled = true;
    els.desktopSetupContinueBtn.disabled = true;
    setError(els.desktopSetupError, null);
    try {
      let data;
      if (target && target !== state.desktop.downloadsRoot) {
        data = await api("/api/desktop/root", { method: "PUT", body: { path: target } });
      } else {
        data = await api("/api/desktop/complete", { method: "POST" });
      }
      applyDesktopState(data);
      state.desktopSetup.busy = false;
      els.desktopSetupChooseBtn.disabled = false;
      els.desktopSetupContinueBtn.disabled = false;
      closeModal(els.desktopSetupModal);
      showToast("Папка загрузок настроена.", "success");
      await loadLocations();
    } catch (error) {
      state.desktopSetup.busy = false;
      els.desktopSetupChooseBtn.disabled = false;
      els.desktopSetupContinueBtn.disabled = false;
      setError(els.desktopSetupError, error.message || "Не удалось сохранить настройки.");
    }
  }

  function syncDesktopFolderModal() {
    const current = state.desktop.downloadsRoot;
    const selected = state.desktopFolder.selectedPath || current;
    els.desktopFolderPath.textContent = selected || "—";
    const changed = Boolean(selected) && selected !== current;
    els.desktopFolderSaveBtn.disabled = state.desktopFolder.busy || !changed;
    els.desktopFolderChooseBtn.disabled = state.desktopFolder.busy;
    els.desktopFolderCancelBtn.disabled = state.desktopFolder.busy;
    els.desktopFolderCloseBtn.disabled = state.desktopFolder.busy;
  }

  function openDesktopFolderModal() {
    if (!state.desktop.enabled) return;
    state.desktopFolder = { selectedPath: state.desktop.downloadsRoot, busy: false };
    setError(els.desktopFolderError, null);
    syncDesktopFolderModal();
    openModal(els.desktopFolderModal, els.desktopFolderChooseBtn);
  }

  async function saveDesktopFolder() {
    if (state.desktopFolder.busy) return;
    const target = state.desktopFolder.selectedPath;
    if (!target || target === state.desktop.downloadsRoot) return;
    state.desktopFolder.busy = true;
    setError(els.desktopFolderError, null);
    syncDesktopFolderModal();
    try {
      const data = await api("/api/desktop/root", { method: "PUT", body: { path: target } });
      applyDesktopState(data);
      state.desktopFolder.busy = false;
      state.editing = false;
      closeModal(els.desktopFolderModal);
      showToast("Папка загрузок изменена. Локации сброшены.", "success");
      await loadLocations();
    } catch (error) {
      state.desktopFolder.busy = false;
      syncDesktopFolderModal();
      setError(els.desktopFolderError, error.message || "Не удалось изменить папку загрузок.");
    }
  }

  function syncDesktopPrefsModal() {
    if (!els.desktopTrayToggle || !els.desktopAutostartToggle) return;
    const autostart = state.desktop.autostart || { supported: false, enabled: false };
    els.desktopTrayToggle.checked = Boolean(state.desktop.trayEnabled);
    els.desktopTrayToggle.disabled = state.desktopPrefs.trayBusy;
    els.desktopAutostartToggle.checked = Boolean(autostart.enabled);
    els.desktopAutostartToggle.disabled =
      state.desktopPrefs.autostartBusy || !autostart.supported;
    if (els.desktopAutostartRow) {
      els.desktopAutostartRow.classList.toggle("is-disabled", !autostart.supported);
    }
    if (els.desktopAutostartHint) {
      els.desktopAutostartHint.textContent = autostart.supported
        ? "Приложение запустится свёрнутым в трей."
        : "Доступно только в собранном приложении.";
    }
    syncDesktopCookiesModal();
    const busy =
      state.desktopPrefs.trayBusy ||
      state.desktopPrefs.autostartBusy ||
      state.desktopPrefs.cookiesBusy;
    if (els.desktopPrefsCloseBtn) els.desktopPrefsCloseBtn.disabled = busy;
    if (els.desktopPrefsDoneBtn) els.desktopPrefsDoneBtn.disabled = busy;
  }

  function syncDesktopCookiesModal() {
    if (!els.desktopCookiesSection) return;
    const cookies = state.desktop.cookies || {};
    const savedSource = cookies.source || "none";
    const displaySource = state.desktopPrefs.cookiePanel || savedSource;
    if (els.cookiesSourceNone) els.cookiesSourceNone.checked = displaySource === "none";
    if (els.cookiesSourceBrowser) els.cookiesSourceBrowser.checked = displaySource === "browser";
    if (els.cookiesSourceFile) els.cookiesSourceFile.checked = displaySource === "file";
    if (els.cookieBrowserSelect && cookies.browser) {
      els.cookieBrowserSelect.value = cookies.browser;
      if (!els.cookieBrowserSelect.value) els.cookieBrowserSelect.value = "chrome";
    }
    if (els.cookieWarning) els.cookieWarning.hidden = displaySource === "none";
    if (els.cookieBrowserPanel) els.cookieBrowserPanel.hidden = displaySource !== "browser";
    if (els.cookieFilePanel) els.cookieFilePanel.hidden = displaySource !== "file";
    if (els.cookieFileStatus) {
      if (cookies.fileExists) {
        const parts = ["cookies.txt"];
        if (cookies.fileSize != null) parts.push(formatBytes(cookies.fileSize));
        if (cookies.fileUpdatedAt) {
          parts.push(`обновлён ${formatDateTime(cookies.fileUpdatedAt)}`);
        }
        els.cookieFileStatus.textContent = parts.join(" · ");
      } else {
        els.cookieFileStatus.textContent = "Файл не загружен";
      }
    }
    if (els.cookieFileDeleteBtn) els.cookieFileDeleteBtn.hidden = !cookies.fileExists;
    const busy = state.desktopPrefs.cookiesBusy;
    for (const radio of [
      els.cookiesSourceNone,
      els.cookiesSourceBrowser,
      els.cookiesSourceFile,
    ]) {
      if (radio) radio.disabled = busy;
    }
    if (els.cookieBrowserSelect) {
      els.cookieBrowserSelect.disabled = busy || displaySource !== "browser";
    }
    if (els.cookieProfileInput) {
      els.cookieProfileInput.disabled = busy || displaySource !== "browser";
    }
    if (els.cookieBrowserApplyBtn) {
      els.cookieBrowserApplyBtn.disabled = busy || displaySource !== "browser";
    }
    if (els.cookieFileChooseBtn) els.cookieFileChooseBtn.disabled = busy;
    if (els.cookieFileDeleteBtn) els.cookieFileDeleteBtn.disabled = busy;
  }

  function openDesktopPrefsModal() {
    if (!state.desktop.enabled) return;
    state.desktopPrefs = {
      trayBusy: false,
      autostartBusy: false,
      cookiesBusy: false,
      cookiePanel: null,
    };
    if (els.cookieProfileInput) {
      els.cookieProfileInput.value = state.desktop.cookies.profile || "";
    }
    setError(els.desktopPrefsError, null);
    syncDesktopPrefsModal();
    openModal(els.desktopPrefsModal, els.desktopTrayToggle);
  }

  async function updateDesktopTray(enabled) {
    if (state.desktopPrefs.trayBusy) return;
    state.desktopPrefs.trayBusy = true;
    setError(els.desktopPrefsError, null);
    syncDesktopPrefsModal();
    try {
      const data = await api("/api/desktop/tray", {
        method: "PUT",
        body: { enabled },
      });
      applyDesktopState(data);
      state.desktopPrefs.trayBusy = false;
      syncDesktopPrefsModal();
      showToast(
        enabled
          ? "Закрытие окна сворачивает приложение в трей."
          : "Приложение будет закрываться вместе с окном.",
        "success"
      );
    } catch (error) {
      state.desktopPrefs.trayBusy = false;
      syncDesktopPrefsModal();
      setError(els.desktopPrefsError, error.message || "Не удалось сохранить настройку.");
    }
  }

  async function updateDesktopAutostart(enabled) {
    if (state.desktopPrefs.autostartBusy) return;
    state.desktopPrefs.autostartBusy = true;
    setError(els.desktopPrefsError, null);
    syncDesktopPrefsModal();
    try {
      const data = await api("/api/desktop/autostart", {
        method: "PUT",
        body: { enabled },
      });
      applyDesktopState(data);
      state.desktopPrefs.autostartBusy = false;
      syncDesktopPrefsModal();
      showToast(
        enabled ? "Автозапуск включён." : "Автозапуск выключен.",
        "success"
      );
    } catch (error) {
      state.desktopPrefs.autostartBusy = false;
      syncDesktopPrefsModal();
      setError(els.desktopPrefsError, error.message || "Не удалось сохранить настройку.");
    }
  }

  async function updateDesktopCookies({ source, browser, profile }) {
    if (!els.desktopCookiesSection || state.desktopPrefs.cookiesBusy) return;
    state.desktopPrefs.cookiesBusy = true;
    setError(els.desktopPrefsError, null);
    try {
      const body = { source };
      if (browser !== undefined) body.browser = browser;
      if (profile !== undefined) body.profile = profile;
      const data = await api("/api/desktop/cookies", { method: "PUT", body });
      applyDesktopState(data);
      state.desktopPrefs.cookiePanel = null;
      const messages = {
        none: "Cookies отключены.",
        browser: "Cookies: чтение из браузера включено.",
        file: "Cookies: используется файл cookies.txt.",
      };
      showToast(messages[source] || "Настройки cookies сохранены.", "success");
    } catch (error) {
      setError(
        els.desktopPrefsError,
        error.message || "Не удалось сохранить настройки cookies."
      );
    } finally {
      state.desktopPrefs.cookiesBusy = false;
      syncDesktopPrefsModal();
    }
  }

  function handleCookiesSourceChange(source) {
    if (state.desktopPrefs.cookiesBusy) return;
    if (source === "file" && !state.desktop.cookies.fileExists) {
      state.desktopPrefs.cookiePanel = "file";
      setError(els.desktopPrefsError, null);
      syncDesktopPrefsModal();
      return;
    }
    const browser = els.cookieBrowserSelect ? els.cookieBrowserSelect.value : undefined;
    const profile = els.cookieProfileInput ? els.cookieProfileInput.value : undefined;
    state.desktopPrefs.cookiePanel = null;
    updateDesktopCookies({ source, browser, profile });
  }

  function applyCookieBrowserSettings() {
    if (state.desktopPrefs.cookiesBusy) return;
    updateDesktopCookies({
      source: "browser",
      browser: els.cookieBrowserSelect ? els.cookieBrowserSelect.value : undefined,
      profile: els.cookieProfileInput ? els.cookieProfileInput.value : undefined,
    });
  }

  async function chooseCookieFile() {
    if (state.desktopPrefs.cookiesBusy) return;
    setError(els.desktopPrefsError, null);
    let picked;
    try {
      picked = await chooseNativeFile("");
    } catch (error) {
      setError(els.desktopPrefsError, error.message || "Не удалось открыть выбор файла.");
      return;
    }
    if (!picked) return;
    state.desktopPrefs.cookiesBusy = true;
    try {
      const data = await api("/api/desktop/cookies/file", {
        method: "POST",
        body: { path: picked },
      });
      applyDesktopState(data);
      state.desktopPrefs.cookiePanel = null;
      showToast("Файл cookies.txt загружен.", "success");
    } catch (error) {
      setError(
        els.desktopPrefsError,
        error.message || "Не удалось загрузить файл cookies.txt."
      );
    } finally {
      state.desktopPrefs.cookiesBusy = false;
      syncDesktopPrefsModal();
    }
  }

  async function deleteCookieFile() {
    if (state.desktopPrefs.cookiesBusy) return;
    state.desktopPrefs.cookiesBusy = true;
    setError(els.desktopPrefsError, null);
    try {
      const data = await api("/api/desktop/cookies/file", { method: "DELETE" });
      applyDesktopState(data);
      state.desktopPrefs.cookiePanel = null;
      showToast("Файл cookies.txt удалён.", "success");
    } catch (error) {
      setError(
        els.desktopPrefsError,
        error.message || "Не удалось удалить файл cookies.txt."
      );
    } finally {
      state.desktopPrefs.cookiesBusy = false;
      syncDesktopPrefsModal();
    }
  }

  // ---------------------------------------------------------------------
  // Event bindings
  // ---------------------------------------------------------------------
  function bindEvents() {
    // Theme picker
    els.themeTrigger.addEventListener("click", (event) => {
      event.stopPropagation();
      if (state.themeMenuOpen) closeThemeMenu({ focusTrigger: true });
      else openThemeMenu();
    });
    els.themeMenu.addEventListener("click", (event) => {
      const option = event.target.closest(".theme-option");
      if (!option) return;
      applyTheme(option.dataset.theme, { persist: true });
      closeThemeMenu({ focusTrigger: true });
    });
    els.themeMenu.addEventListener("keydown", (event) => {
      const options = themeOptions();
      const index = options.indexOf(document.activeElement);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        const delta = event.key === "ArrowDown" ? 1 : -1;
        const next = (index + delta + options.length) % options.length;
        options[next].focus();
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        event.stopPropagation();
        options[event.key === "Home" ? 0 : options.length - 1].focus();
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        closeThemeMenu({ focusTrigger: true });
      } else if (event.key === "Tab") {
        closeThemeMenu();
      }
    });
    document.addEventListener("click", (event) => {
      if (state.themeMenuOpen && !event.target.closest(".theme-picker")) {
        closeThemeMenu();
      }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && state.themeMenuOpen && !topModal()) {
        closeThemeMenu({ focusTrigger: true });
      }
    });

    // URL, image paste and filename
    els.urlInput.addEventListener("input", () => {
      if (!els.urlError.hidden) setError(els.urlError, null);
    });
    document.addEventListener("paste", handleDocumentPaste);
    els.imageClearBtn.addEventListener("click", () => {
      clearStagedImage();
      els.imageDrop.focus();
    });
    els.filenameInput.addEventListener("input", () => {
      if (!els.filenameError.hidden) setError(els.filenameError, null);
    });
    els.imageDrop.addEventListener("click", (event) => {
      if (event.target.closest("#imageClearBtn")) return;
      els.imageDrop.focus({ preventScroll: true });
    });

    // Format and resolution
    els.modeToggle.addEventListener("click", (event) => {
      const button = event.target.closest(".segment");
      if (!button) return;
      setMode(button.dataset.mode);
      if (button.dataset.mode === "image") renderStagedImage();
    });
    els.modeToggle.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const index = ALLOWED_MODES.indexOf(state.mode);
      const delta = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
      const next = ALLOWED_MODES[(index + delta + ALLOWED_MODES.length) % ALLOWED_MODES.length];
      setMode(next, { focus: true });
      if (next === "image") renderStagedImage();
    });
    els.resolutionSelect.addEventListener("change", () => {
      state.resolution = els.resolutionSelect.value;
    });

    // Locations
    els.locationsGrid.addEventListener("click", (event) => {
      const editButton = event.target.closest("[data-edit-location]");
      if (editButton) {
        const location = findLocation(editButton.dataset.editLocation);
        if (location) openLocationModal("edit", location);
        return;
      }
      const locationButton = event.target.closest("[data-location-id]");
      if (!locationButton) return;
      const location = findLocation(locationButton.dataset.locationId);
      if (!location) return;
      if (state.editing) openLocationModal("edit", location);
      else if (state.mode === "image") handleImageSave(location, locationButton);
      else handleDownloadClick(location, locationButton);
    });
    els.editToggle.addEventListener("click", () => {
      state.editing = !state.editing;
      renderLocations();
      const target = state.editing && state.locations.length
        ? $(`[data-location-id="${state.locations[0].id}"]`, els.locationsGrid)
        : els.editToggle;
      if (target) target.focus();
    });
    els.newLocationBtn.addEventListener("click", () => openLocationModal("create", null));

    // Location modal
    els.locationForm.addEventListener("submit", (event) => {
      event.preventDefault();
      saveLocation();
    });
    els.locationCloseBtn.addEventListener("click", () => tryCloseModal(els.locationModal));
    els.cancelLocationBtn.addEventListener("click", () => tryCloseModal(els.locationModal));
    els.browseBtn.addEventListener("click", () => openBrowser(state.locationModal.selectedPath ?? ""));
    els.deleteLocationBtn.addEventListener("click", openDeleteConfirm);
    els.locationName.addEventListener("input", () => {
      if (!els.locationError.hidden) setError(els.locationError, null);
    });

    // Folder browser
    els.browseCloseBtn.addEventListener("click", () => tryCloseModal(els.browseModal));
    els.browseCancelBtn.addEventListener("click", () => tryCloseModal(els.browseModal));
    els.browseUpBtn.addEventListener("click", () => {
      const parent = state.browse.parent;
      if (parent === null || parent === undefined || state.browse.loading) return;
      loadBrowse(parent, { focusAfter: true });
    });
    els.browseBreadcrumbs.addEventListener("click", (event) => {
      const crumb = event.target.closest("[data-browse-path]");
      if (crumb) loadBrowse(crumb.dataset.browsePath, { focusAfter: true });
    });
    els.browseList.addEventListener("click", (event) => {
      const entry = event.target.closest("[data-browse-path]");
      if (entry) {
        loadBrowse(entry.dataset.browsePath, { focusAfter: true });
        return;
      }
      if (event.target.closest("[data-browse-root]")) {
        loadBrowse("", { focusAfter: true });
      }
    });
    els.mkdirForm.addEventListener("submit", submitMkdir);
    els.mkdirInput.addEventListener("input", () => {
      if (!els.mkdirError.hidden) setError(els.mkdirError, null);
    });
    els.browseSelectBtn.addEventListener("click", selectCurrentFolder);

    // Confirm modal
    els.confirmCancelBtn.addEventListener("click", () => {
      state.pendingDelete = null;
      closeModal(els.confirmModal);
    });
    els.confirmDeleteBtn.addEventListener("click", confirmDelete);

    // File name conflict modal
    els.conflictCancelBtn.addEventListener("click", cancelConflict);
    els.conflictRenameBtn.addEventListener("click", () => resolveConflict("rename"));
    els.conflictOverwriteBtn.addEventListener("click", () => resolveConflict("overwrite"));

    // History and queue
    els.historyList.addEventListener("click", (event) => {
      const button = event.target.closest('[data-job-action="retry"]');
      if (button) handleHistoryRetry(button);
    });
    els.queueList.addEventListener("click", handleQueueClick);
    els.loadMoreBtn.addEventListener("click", loadMoreHistory);

    // Desktop folder settings and first-run setup
    els.desktopFolderBtn.addEventListener("click", openDesktopFolderModal);
    els.desktopSetupChooseBtn.addEventListener("click", () => chooseDesktopPath("setup"));
    els.desktopSetupContinueBtn.addEventListener("click", continueDesktopSetup);
    els.desktopFolderChooseBtn.addEventListener("click", () => chooseDesktopPath("folder"));
    els.desktopFolderSaveBtn.addEventListener("click", saveDesktopFolder);
    els.desktopFolderCancelBtn.addEventListener("click", () => tryCloseModal(els.desktopFolderModal));
    els.desktopFolderCloseBtn.addEventListener("click", () => tryCloseModal(els.desktopFolderModal));

    // Desktop preferences: tray, autostart and cookies
    els.desktopPrefsBtn.addEventListener("click", openDesktopPrefsModal);
    els.desktopTrayToggle.addEventListener("change", () => {
      updateDesktopTray(els.desktopTrayToggle.checked);
    });
    els.desktopAutostartToggle.addEventListener("change", () => {
      updateDesktopAutostart(els.desktopAutostartToggle.checked);
    });
    for (const [input, source] of [
      [els.cookiesSourceNone, "none"],
      [els.cookiesSourceBrowser, "browser"],
      [els.cookiesSourceFile, "file"],
    ]) {
      if (input) {
        input.addEventListener("change", () => {
          if (input.checked) handleCookiesSourceChange(source);
        });
      }
    }
    if (els.cookieBrowserSelect) {
      els.cookieBrowserSelect.addEventListener("change", () => {
        if (state.desktopPrefs.cookiesBusy) return;
        updateDesktopCookies({
          source: "browser",
          browser: els.cookieBrowserSelect.value,
          profile: els.cookieProfileInput ? els.cookieProfileInput.value : undefined,
        });
      });
    }
    if (els.cookieBrowserApplyBtn) {
      els.cookieBrowserApplyBtn.addEventListener("click", applyCookieBrowserSettings);
    }
    if (els.cookieProfileInput) {
      els.cookieProfileInput.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        applyCookieBrowserSettings();
      });
    }
    if (els.cookieFileChooseBtn) {
      els.cookieFileChooseBtn.addEventListener("click", chooseCookieFile);
    }
    if (els.cookieFileDeleteBtn) {
      els.cookieFileDeleteBtn.addEventListener("click", deleteCookieFile);
    }
    els.desktopPrefsDoneBtn.addEventListener("click", () => tryCloseModal(els.desktopPrefsModal));
    els.desktopPrefsCloseBtn.addEventListener("click", () => tryCloseModal(els.desktopPrefsModal));
  }

  // ---------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------
  function init() {
    initTheme();
    bindEvents();
    setMode("video");
    state.resolution = els.resolutionSelect.value || "max";
    renderLocations();
    renderStagedImage();
    renderHistory();
    renderQueueWidget();
    loadLocations();
    refreshJobs({ resetHistory: true });
    loadDesktopState();
  }

  init();
})();
