(() => {
  const isRemoteSession = !["127.0.0.1", "localhost", "::1"].includes(window.location.hostname);
  const isMobileDevice =
    /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent) ||
    (window.matchMedia && window.matchMedia("(max-width: 640px)").matches && navigator.maxTouchPoints > 0);
  const supportsDeviceDirPicker = typeof window.showDirectoryPicker === "function";

  const state = {
    quality: "1080",
    theme: "slate",
    outputDir: "",
    saveMode: isRemoteSession || isMobileDevice ? "device" : "server",
    deviceDirHandle: null,
    pendingDeviceJobs: new Set(),
    authRequired: false,
    dirBrowser: { current: "", parent: "", home: "", downloads: "" },
    inspectedInfo: null,
    jobs: [],
    history: [],
    pollingTimer: null,
    isInspecting: false,
    isUpdatingEngine: false,
  };

  // DOM Elements
  const urlInput = document.getElementById("urlInput");
  const clearUrlBtn = document.getElementById("clearUrlBtn");
  const pasteBtn = document.getElementById("pasteBtn");
  const inspectBtn = document.getElementById("inspectBtn");
  const inspectBtnText = document.getElementById("inspectBtnText");
  const detectedBadge = document.getElementById("detectedBadge");

  const previewCard = document.getElementById("previewCard");
  const previewThumb = document.getElementById("previewThumb");
  const previewDuration = document.getElementById("previewDuration");
  const previewPlatform = document.getElementById("previewPlatform");
  const previewMaxRes = document.getElementById("previewMaxRes");
  const previewTitle = document.getElementById("previewTitle");
  const previewUploader = document.getElementById("previewUploader");

  const qualityGrid = document.getElementById("qualityGrid");
  const qualityHint = document.getElementById("qualityHint");
  const modeDeviceBtn = document.getElementById("modeDeviceBtn");
  const modeServerBtn = document.getElementById("modeServerBtn");
  const deviceSavePanel = document.getElementById("deviceSavePanel");
  const serverSavePanel = document.getElementById("serverSavePanel");
  const deviceFolderLabel = document.getElementById("deviceFolderLabel");
  const deviceFolderHint = document.getElementById("deviceFolderHint");
  const pickDeviceDirBtn = document.getElementById("pickDeviceDirBtn");

  const dirInput = document.getElementById("dirInput");
  const pickDirBtn = document.getElementById("pickDirBtn");
  const openDirQuickBtn = document.getElementById("openDirQuickBtn");
  const downloadBtn = document.getElementById("downloadBtn");
  const downloadBtnText = document.getElementById("downloadBtnText");
  const feedbackBox = document.getElementById("feedbackBox");

  const downloadsList = document.getElementById("downloadsList");
  const clearHistoryBtn = document.getElementById("clearHistoryBtn");

  const themeSlateBtn = document.getElementById("themeSlateBtn");
  const themeAmberBtn = document.getElementById("themeAmberBtn");
  const updateEngineBtn = document.getElementById("updateEngineBtn");
  const engineDot = document.getElementById("engineDot");
  const engineLabel = document.getElementById("engineLabel");
  const engineBanner = document.getElementById("engineBanner");
  const engineBannerMsg = document.getElementById("engineBannerMsg");
  const bannerUpdateBtn = document.getElementById("bannerUpdateBtn");
  const logoutBtn = document.getElementById("logoutBtn");

  // Auth modal
  const authGate = document.getElementById("authGate");
  const authForm = document.getElementById("authForm");
  const authPasswordInput = document.getElementById("authPasswordInput");
  const toggleAuthPwBtn = document.getElementById("toggleAuthPwBtn");
  const eyeOpenIcon = document.getElementById("eyeOpenIcon");
  const eyeClosedIcon = document.getElementById("eyeClosedIcon");
  const authError = document.getElementById("authError");
  const authSubmitBtn = document.getElementById("authSubmitBtn");

  // Directory browser modal
  const dirModal = document.getElementById("dirModal");
  const dirModalCloseBtn = document.getElementById("dirModalCloseBtn");
  const dirUpBtn = document.getElementById("dirUpBtn");
  const dirDownloadsBtn = document.getElementById("dirDownloadsBtn");
  const dirHomeBtn = document.getElementById("dirHomeBtn");
  const dirCurrentPath = document.getElementById("dirCurrentPath");
  const dirListContainer = document.getElementById("dirListContainer");
  const newFolderForm = document.getElementById("newFolderForm");
  const newFolderInput = document.getElementById("newFolderInput");
  const dirCancelBtn = document.getElementById("dirCancelBtn");
  const dirSelectBtn = document.getElementById("dirSelectBtn");

  function showFeedback(message, type = "info") {
    feedbackBox.textContent = message;
    feedbackBox.className = `feedback-box ${type}`;
    feedbackBox.classList.remove("hidden");
  }

  function hideFeedback() {
    feedbackBox.classList.add("hidden");
  }

  function applyTheme(theme, persist = false) {
    state.theme = theme === "amber" ? "amber" : "slate";
    document.documentElement.setAttribute("data-theme", state.theme);
    themeSlateBtn.classList.toggle("active", state.theme === "slate");
    themeAmberBtn.classList.toggle("active", state.theme === "amber");
    if (persist) {
      fetch("/api/set-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ theme: state.theme }),
      }).catch(() => {});
    }
  }

  function selectQuality(q, persist = false) {
    state.quality = q;
    qualityGrid.querySelectorAll(".quality-card").forEach((card) => {
      card.classList.toggle("selected", card.dataset.quality === q);
    });
    if (persist) {
      fetch("/api/set-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quality: q }),
      }).catch(() => {});
    }
  }

  function detectPlatformClient(url) {
    const lower = (url || "").toLowerCase();
    if (lower.includes("instagram.com") || lower.includes("instagr.am")) return "Instagram";
    if (lower.includes("tiktok.com")) return "TikTok";
    if (lower.includes("facebook.com") || lower.includes("fb.watch") || lower.includes("fb.com")) return "Facebook";
    if (lower.includes("youtube.com") || lower.includes("youtu.be")) return "YouTube";
    if (lower.includes("x.com") || lower.includes("twitter.com")) return "X / Twitter";
    if (lower.startsWith("http://") || lower.startsWith("https://")) return "Web";
    return "";
  }

  function updatePlatformHighlight() {
    const val = urlInput.value.trim();
    clearUrlBtn.classList.toggle("hidden", !val);
    const plat = detectPlatformClient(val);
    document.querySelectorAll(".platform-chips .chip").forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.platform === plat);
    });
    if (plat) {
      detectedBadge.textContent = plat;
      detectedBadge.classList.remove("hidden");
    } else {
      detectedBadge.classList.add("hidden");
    }
  }

  function resetInspectState() {
    state.inspectedInfo = null;
    previewCard.classList.add("hidden");
    qualityHint.textContent = "Se a resolução exata não existir, baixa a mais próxima disponível";
    qualityGrid.querySelectorAll(".quality-card").forEach((card) => {
      card.classList.remove("unavailable");
      const meta = card.querySelector(".q-meta");
      if (meta) meta.textContent = "";
    });
  }

  function renderEngineStatus(ytdlp) {
    if (!ytdlp || !ytdlp.available) {
      engineDot.className = "status-dot warn";
      engineLabel.textContent = "yt-dlp ausente";
      engineBanner.classList.remove("hidden");
      engineBannerMsg.textContent = "Clique em atualizar para baixar o motor yt-dlp oficial automaticamente.";
      return;
    }

    engineLabel.textContent = `yt-dlp ${ytdlp.version}`;
    if (ytdlp.outdated) {
      engineDot.className = "status-dot warn";
      engineBanner.classList.remove("hidden");
      engineBannerMsg.textContent = `Versão atual (${ytdlp.version}) está antiga. Atualize para garantir downloads do Instagram, TikTok e Facebook.`;
    } else {
      engineDot.className = "status-dot ok";
      engineBanner.classList.add("hidden");
    }
  }

  function showAuthGate(msg = "") {
    authGate.classList.remove("hidden");
    if (msg) {
      authError.textContent = msg;
      authError.classList.remove("hidden");
    } else {
      authError.classList.add("hidden");
    }
    setTimeout(() => authPasswordInput.focus(), 50);
  }

  function setPasswordVisible(visible) {
    authPasswordInput.type = visible ? "text" : "password";
    eyeOpenIcon.classList.toggle("hidden", visible);
    eyeClosedIcon.classList.toggle("hidden", !visible);
    toggleAuthPwBtn.setAttribute("aria-pressed", visible ? "true" : "false");
    toggleAuthPwBtn.setAttribute("aria-label", visible ? "Ocultar senha" : "Mostrar senha");
    toggleAuthPwBtn.title = visible ? "Ocultar senha" : "Mostrar senha";
  }

  function hideAuthGate() {
    authGate.classList.add("hidden");
    authError.classList.add("hidden");
    authPasswordInput.value = "";
    setPasswordVisible(false);
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, options);
    if (res.status === 401) {
      state.authRequired = true;
      logoutBtn.classList.add("hidden");
      showAuthGate();
      throw new Error("AUTH_REQUIRED");
    }
    return res;
  }

  function applySaveMode(mode) {
    const effectiveMode = isMobileDevice ? "device" : mode === "device" ? "device" : "server";
    state.saveMode = effectiveMode;
    const isDevice = state.saveMode === "device";
    modeDeviceBtn.classList.toggle("active", isDevice);
    modeServerBtn.classList.toggle("active", !isDevice);
    modeServerBtn.classList.toggle("hidden", isMobileDevice);
    deviceSavePanel.classList.toggle("hidden", !isDevice);
    serverSavePanel.classList.toggle("hidden", isDevice);
    openDirQuickBtn.classList.toggle("hidden", isRemoteSession);

    if (supportsDeviceDirPicker) {
      pickDeviceDirBtn.classList.remove("hidden");
    }
  }

  async function saveJobToDevice(job) {
    const fileUrl = `/api/jobs/${encodeURIComponent(job.id)}/file`;
    const filename = job.filename || `${job.title || "video"}.mp4`;

    if (state.deviceDirHandle) {
      try {
        const res = await apiFetch(fileUrl);
        if (!res.ok) throw new Error("Falha ao baixar arquivo do servidor.");
        const fileHandle = await state.deviceDirHandle.getFileHandle(filename, { create: true });
        const writable = await fileHandle.createWritable();
        if (res.body && res.body.pipeTo) {
          await res.body.pipeTo(writable);
        } else {
          const blob = await res.blob();
          await writable.write(blob);
          await writable.close();
        }
        showFeedback(`Arquivo salvo na pasta "${state.deviceDirHandle.name}" do seu aparelho!`, "success");
        return;
      } catch (err) {
        if (err && err.message === "AUTH_REQUIRED") return;
      }
    }

    // Standard browser download fallback (works on all mobile & desktop browsers)
    const a = document.createElement("a");
    a.href = fileUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function loadDirBrowser(targetPath = "") {
    dirListContainer.innerHTML = `<div class="dir-empty">Carregando pastas...</div>`;
    try {
      const qs = targetPath ? `?path=${encodeURIComponent(targetPath)}` : "";
      const res = await apiFetch(`/api/browse-dirs${qs}`);
      const data = await res.json();
      if (!data.ok) {
        dirListContainer.innerHTML = `<div class="dir-empty">${escapeHtml(data.error || "Erro ao abrir pasta.")}</div>`;
        return;
      }
      state.dirBrowser = {
        current: data.current,
        parent: data.parent || "",
        home: data.home || "",
        downloads: data.downloads || "",
      };
      dirCurrentPath.textContent = data.current;
      dirUpBtn.disabled = !data.parent;

      if (!data.dirs || data.dirs.length === 0) {
        dirListContainer.innerHTML = `<div class="dir-empty">Nenhuma subpasta aqui.</div>`;
        return;
      }

      dirListContainer.innerHTML = data.dirs
        .map(
          (d) => `
          <button type="button" class="dir-entry" data-path="${escapeHtml(d.path)}">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.9">
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path>
            </svg>
            <span>${escapeHtml(d.name)}</span>
          </button>
        `
        )
        .join("");
    } catch (err) {
      if (err && err.message === "AUTH_REQUIRED") return;
      dirListContainer.innerHTML = `<div class="dir-empty">Erro de conexão ao listar pastas.</div>`;
    }
  }

  function openDirModal(initialPath = "") {
    dirModal.classList.remove("hidden");
    loadDirBrowser(initialPath || dirInput.value.trim() || state.outputDir);
  }

  function closeDirModal() {
    dirModal.classList.add("hidden");
    newFolderInput.value = "";
  }

  async function loadInitialStatus() {
    try {
      const res = await apiFetch("/api/status");
      const data = await res.json();
      if (!data.ok) return;

      state.authRequired = Boolean(data.auth_required);
      logoutBtn.classList.toggle("hidden", !state.authRequired);

      applyTheme(data.config.theme || "slate", false);
      selectQuality(data.config.quality || "1080", false);
      state.outputDir = data.config.output_dir || "";
      dirInput.value = state.outputDir;
      state.history = data.history || [];
      renderEngineStatus(data.ytdlp);
      renderDownloads();
    } catch (err) {
      if (err && err.message === "AUTH_REQUIRED") return;
      showFeedback("Não foi possível conectar ao servidor.", "error");
    }
  }

  async function handleInspect() {
    const url = urlInput.value.trim();
    if (!url) {
      showFeedback("Cole o link do vídeo antes de analisar.", "error");
      urlInput.focus();
      return;
    }

    hideFeedback();
    state.isInspecting = true;
    inspectBtn.disabled = true;
    inspectBtnText.textContent = "Analisando...";

    try {
      const res = await fetch("/api/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        resetInspectState();
        showFeedback(data.error || "Não foi possível analisar este vídeo.", "error");
        return;
      }

      const info = data.info;
      state.inspectedInfo = info;

      previewTitle.textContent = info.title || "Vídeo";
      previewUploader.textContent = info.uploader ? `Por ${info.uploader}` : "";
      previewPlatform.textContent = info.platform || "Vídeo";

      if (info.duration) {
        previewDuration.textContent = info.duration;
        previewDuration.classList.remove("hidden");
      } else {
        previewDuration.classList.add("hidden");
      }

      if (info.max_height) {
        previewMaxRes.textContent = info.max_height >= 2160 ? "Até 4K" : `Até ${info.max_height}p`;
        previewMaxRes.classList.remove("hidden");
      } else {
        previewMaxRes.classList.add("hidden");
      }

      if (info.thumbnail) {
        previewThumb.src = `/api/thumb?url=${encodeURIComponent(info.thumbnail)}`;
        previewThumb.style.display = "block";
      } else {
        previewThumb.removeAttribute("src");
        previewThumb.style.display = "none";
      }

      previewCard.classList.remove("hidden");

      // Annotate quality cards with available resolutions
      const availMap = new Map();
      (info.available_qualities || []).forEach((q) => availMap.set(q.key, q));

      if (availMap.size > 0) {
        qualityHint.textContent = "Qualidades detectadas para este vídeo destacadas abaixo";
        qualityGrid.querySelectorAll(".quality-card").forEach((card) => {
          const q = card.dataset.quality;
          const meta = card.querySelector(".q-meta");
          if (q === "best" || q === "audio") {
            card.classList.remove("unavailable");
            if (meta) meta.textContent = "Disponível";
            return;
          }
          const found = availMap.get(q);
          if (found) {
            card.classList.remove("unavailable");
            if (meta) meta.textContent = found.size ? `~${found.size}` : "Disponível";
          } else {
            card.classList.add("unavailable");
            if (meta) meta.textContent = "—";
          }
        });
      }
    } catch {
      showFeedback("Erro de rede ao tentar analisar o vídeo.", "error");
    } finally {
      state.isInspecting = false;
      inspectBtn.disabled = false;
      inspectBtnText.textContent = "Analisar";
    }
  }

  async function handlePickDirectory() {
    if (isRemoteSession) {
      openDirModal(dirInput.value.trim());
      return;
    }
    pickDirBtn.disabled = true;
    try {
      const res = await apiFetch("/api/pick-directory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initial_dir: dirInput.value.trim() }),
      });
      const data = await res.json();
      if (data.ok && data.path) {
        state.outputDir = data.path;
        dirInput.value = data.path;
        hideFeedback();
      } else if (!data.cancelled) {
        openDirModal(dirInput.value.trim());
      }
    } catch (err) {
      if (err && err.message === "AUTH_REQUIRED") return;
      openDirModal(dirInput.value.trim());
    } finally {
      pickDirBtn.disabled = false;
    }
  }

  async function openDirectory(path) {
    try {
      const res = await fetch("/api/open-directory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: path || dirInput.value.trim() }),
      });
      const data = await res.json();
      if (!data.ok && data.error) {
        showFeedback(data.error, "error");
      }
    } catch {
      showFeedback("Não foi possível abrir a pasta.", "error");
    }
  }

  async function handleDownload() {
    const url = urlInput.value.trim();
    const outputDir = dirInput.value.trim();
    if (!url) {
      showFeedback("Cole o link do vídeo antes de iniciar o download.", "error");
      urlInput.focus();
      return;
    }

    hideFeedback();
    downloadBtn.disabled = true;
    downloadBtnText.textContent = "Iniciando...";

    try {
      const res = await apiFetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          quality: state.quality,
          output_dir: outputDir,
          title: state.inspectedInfo ? state.inspectedInfo.title : "",
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showFeedback(data.error || "Não foi possível iniciar o download.", "error");
        return;
      }

      if (state.saveMode === "device" && data.job && data.job.id) {
        state.pendingDeviceJobs.add(data.job.id);
      }

      showFeedback("Download iniciado! Acompanhe o progresso abaixo.", "info");
      await pollJobs();
      startPolling();
    } catch (err) {
      if (err && err.message === "AUTH_REQUIRED") return;
      showFeedback("Erro ao comunicar com o servidor.", "error");
    } finally {
      downloadBtn.disabled = false;
      downloadBtnText.textContent = "Baixar vídeo";
    }
  }

  async function handleUpdateEngine() {
    if (state.isUpdatingEngine) return;
    state.isUpdatingEngine = true;
    updateEngineBtn.disabled = true;
    bannerUpdateBtn.disabled = true;
    const prevLabel = engineLabel.textContent;
    engineLabel.textContent = "Atualizando...";
    showFeedback("Baixando a versão mais recente do yt-dlp oficial...", "info");

    try {
      const res = await fetch("/api/update-ytdlp", { method: "POST" });
      const data = await res.json();
      if (data.ok) {
        renderEngineStatus(data.ytdlp);
        showFeedback(data.message || "Motor atualizado com sucesso!", "success");
      } else {
        engineLabel.textContent = prevLabel;
        showFeedback(data.error || "Falha ao atualizar o yt-dlp.", "error");
      }
    } catch {
      engineLabel.textContent = prevLabel;
      showFeedback("Erro de conexão ao atualizar o yt-dlp.", "error");
    } finally {
      state.isUpdatingEngine = false;
      updateEngineBtn.disabled = false;
      bannerUpdateBtn.disabled = false;
    }
  }

  async function cancelJob(jobId) {
    try {
      await fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
      await pollJobs();
    } catch {}
  }

  async function removeJob(jobId) {
    try {
      await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
      await pollJobs();
    } catch {}
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderDownloads() {
    const activeIds = new Set(state.jobs.map((j) => j.id));
    const combined = [
      ...state.jobs,
      ...state.history.filter((h) => !activeIds.has(h.id)),
    ];

    clearHistoryBtn.classList.toggle("hidden", combined.length === 0);

    if (combined.length === 0) {
      downloadsList.innerHTML = `
        <div class="empty-state">
          Nenhum download ainda. Cole um link acima, escolha a qualidade e a pasta de destino.
        </div>
      `;
      return;
    }

    downloadsList.innerHTML = combined
      .map((item) => {
        const isActive = ["queued", "fetching", "downloading", "merging"].includes(item.status);
        const isDone = item.status === "completed";
        const isError = item.status === "error";
        const pct = isDone ? 100 : Math.round(item.percent || 0);

        const metaParts = [];
        if (item.platform) metaParts.push(item.platform);
        if (item.quality_label) metaParts.push(item.quality_label);
        if (item.filesize) metaParts.push(item.filesize);
        if (item.completed_at) metaParts.push(item.completed_at);

        let statusRight = "";
        if (isActive) {
          const stats = [];
          if (pct > 0) stats.push(`${pct}%`);
          if (item.speed) stats.push(item.speed);
          if (item.eta) stats.push(`ETA ${item.eta}`);
          statusRight = stats.join(" • ");
        } else if (isDone) {
          statusRight = item.output_dir || "";
        }

        const actionsHtml = isActive
          ? `<button class="job-btn danger" data-action="cancel" data-id="${escapeHtml(item.id)}">Cancelar</button>`
          : `
            ${isDone ? `<button class="job-btn primary-link" data-action="download-file" data-id="${escapeHtml(item.id)}">Baixar arquivo</button>` : ""}
            ${isDone && !isRemoteSession ? `<button class="job-btn" data-action="open" data-path="${escapeHtml(item.output_dir)}">Abrir pasta</button>` : ""}
            <button class="job-btn" data-action="remove" data-id="${escapeHtml(item.id)}" title="Remover da lista">Remover</button>
          `;

        const fillClass = isDone ? "done" : isError ? "error" : "";

        return `
          <article class="job-card">
            <div class="job-top">
              <div class="job-info">
                <div class="job-title" title="${escapeHtml(item.filename || item.title)}">${escapeHtml(item.title || item.filename || "Vídeo")}</div>
                <div class="job-sub">${metaParts.map(escapeHtml).join(" · ")}</div>
              </div>
              <div class="job-actions">${actionsHtml}</div>
            </div>

            ${
              isActive || isDone
                ? `<div class="progress-track"><div class="progress-fill ${fillClass}" style="width: ${pct}%"></div></div>`
                : ""
            }

            <div class="job-status-line">
              <span>${escapeHtml(item.stage || (isDone ? "Salvo com sucesso" : ""))}</span>
              <span>${escapeHtml(statusRight)}</span>
            </div>

            ${isError && item.error ? `<div class="job-error">${escapeHtml(item.error)}</div>` : ""}
          </article>
        `;
      })
      .join("");
  }

  async function pollJobs() {
    try {
      const res = await apiFetch("/api/jobs");
      const data = await res.json();
      if (!data.ok) return;
      state.jobs = data.jobs || [];
      state.history = data.history || [];
      renderDownloads();

      // Auto-transfer completed device-mode jobs to the user's browser/folder
      for (const job of state.jobs) {
        if (job.status === "completed" && state.pendingDeviceJobs.has(job.id)) {
          state.pendingDeviceJobs.delete(job.id);
          saveJobToDevice(job);
        } else if (["error", "cancelled"].includes(job.status)) {
          state.pendingDeviceJobs.delete(job.id);
        }
      }

      const hasRunning = state.jobs.some((j) =>
        ["queued", "fetching", "downloading", "merging"].includes(j.status)
      );
      if (!hasRunning && state.pollingTimer) {
        clearInterval(state.pollingTimer);
        state.pollingTimer = null;
      }
    } catch {}
  }

  function startPolling() {
    if (state.pollingTimer) return;
    state.pollingTimer = setInterval(pollJobs, 900);
  }

  // Event Listeners
  themeSlateBtn.addEventListener("click", () => applyTheme("slate", true));
  themeAmberBtn.addEventListener("click", () => applyTheme("amber", true));

  urlInput.addEventListener("input", () => {
    updatePlatformHighlight();
    resetInspectState();
  });

  urlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      handleInspect();
    }
  });

  clearUrlBtn.addEventListener("click", () => {
    urlInput.value = "";
    updatePlatformHighlight();
    resetInspectState();
    hideFeedback();
    urlInput.focus();
  });

  pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text.trim();
        updatePlatformHighlight();
        resetInspectState();
        hideFeedback();
      }
    } catch {
      urlInput.focus();
      showFeedback("Use Ctrl+V no campo acima para colar o link.", "info");
    }
  });

  inspectBtn.addEventListener("click", handleInspect);

  qualityGrid.addEventListener("click", (e) => {
    const card = e.target.closest(".quality-card");
    if (!card) return;
    selectQuality(card.dataset.quality, true);
  });

  modeDeviceBtn.addEventListener("click", () => applySaveMode("device"));
  modeServerBtn.addEventListener("click", () => applySaveMode("server"));

  pickDeviceDirBtn.addEventListener("click", async () => {
    if (!supportsDeviceDirPicker) return;
    try {
      const handle = await window.showDirectoryPicker({ mode: "readwrite" });
      state.deviceDirHandle = handle;
      deviceFolderLabel.textContent = `Pasta escolhida: ${handle.name}`;
      deviceFolderHint.textContent = "Os vídeos concluídos serão salvos diretamente dentro desta pasta do seu aparelho.";
    } catch (err) {
      if (err && err.name !== "AbortError") {
        showFeedback("Não foi possível acessar a pasta escolhida no aparelho.", "error");
      }
    }
  });

  pickDirBtn.addEventListener("click", handlePickDirectory);
  openDirQuickBtn.addEventListener("click", () => openDirectory(dirInput.value.trim()));

  dirInput.addEventListener("change", () => {
    const val = dirInput.value.trim();
    if (val) {
      state.outputDir = val;
      apiFetch("/api/set-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ output_dir: val }),
      }).catch(() => {});
    }
  });

  // Directory browser modal listeners
  dirModalCloseBtn.addEventListener("click", closeDirModal);
  dirCancelBtn.addEventListener("click", closeDirModal);
  dirModal.addEventListener("click", (e) => {
    if (e.target === dirModal) closeDirModal();
  });
  dirUpBtn.addEventListener("click", () => {
    if (state.dirBrowser.parent) loadDirBrowser(state.dirBrowser.parent);
  });
  dirDownloadsBtn.addEventListener("click", () => {
    if (state.dirBrowser.downloads) loadDirBrowser(state.dirBrowser.downloads);
  });
  dirHomeBtn.addEventListener("click", () => {
    if (state.dirBrowser.home) loadDirBrowser(state.dirBrowser.home);
  });
  dirListContainer.addEventListener("click", (e) => {
    const entry = e.target.closest(".dir-entry");
    if (entry && entry.dataset.path) {
      loadDirBrowser(entry.dataset.path);
    }
  });
  newFolderForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = newFolderInput.value.trim();
    if (!name || !state.dirBrowser.current) return;
    try {
      const res = await apiFetch("/api/mkdir", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent: state.dirBrowser.current, name }),
      });
      const data = await res.json();
      if (data.ok && data.path) {
        newFolderInput.value = "";
        loadDirBrowser(data.path);
      } else if (data.error) {
        showFeedback(data.error, "error");
      }
    } catch {}
  });
  dirSelectBtn.addEventListener("click", () => {
    if (state.dirBrowser.current) {
      state.outputDir = state.dirBrowser.current;
      dirInput.value = state.dirBrowser.current;
      apiFetch("/api/set-config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ output_dir: state.dirBrowser.current }),
      }).catch(() => {});
    }
    closeDirModal();
  });

  // Auth listeners
  toggleAuthPwBtn.addEventListener("click", () => {
    const isCurrentlyVisible = authPasswordInput.type === "text";
    setPasswordVisible(!isCurrentlyVisible);
    authPasswordInput.focus();
  });

  authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const password = authPasswordInput.value;
    if (!password) return;
    authSubmitBtn.disabled = true;
    authError.classList.add("hidden");
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        hideAuthGate();
        await loadInitialStatus();
        await pollJobs();
      } else {
        showAuthGate(data.error || "Senha incorreta.");
      }
    } catch {
      showAuthGate("Erro de conexão ao verificar senha.");
    } finally {
      authSubmitBtn.disabled = false;
    }
  });

  logoutBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/auth/logout", { method: "POST" });
    } catch {}
    showAuthGate();
  });

  downloadBtn.addEventListener("click", handleDownload);
  updateEngineBtn.addEventListener("click", handleUpdateEngine);
  bannerUpdateBtn.addEventListener("click", handleUpdateEngine);

  clearHistoryBtn.addEventListener("click", async () => {
    try {
      await apiFetch("/api/clear-history", { method: "POST" });
      await pollJobs();
    } catch {}
  });

  downloadsList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    if (action === "download-file") {
      const id = btn.dataset.id;
      const item =
        state.jobs.find((j) => j.id === id) ||
        state.history.find((h) => h.id === id) ||
        { id };
      saveJobToDevice(item);
    } else if (action === "open") {
      openDirectory(btn.dataset.path);
    } else if (action === "cancel") {
      cancelJob(btn.dataset.id);
    } else if (action === "remove") {
      removeJob(btn.dataset.id);
    }
  });

  // Boot
  applySaveMode(state.saveMode);
  (async () => {
    try {
      const res = await fetch("/api/auth/status");
      const auth = await res.json();
      if (auth.auth_required && !auth.authenticated) {
        state.authRequired = true;
        showAuthGate();
        return;
      }
    } catch {}
    await loadInitialStatus();
    await pollJobs();
  })();
})();
