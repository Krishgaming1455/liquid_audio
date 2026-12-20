// Player Controller & Telemetry Manager

class PlayerController {
  constructor() {
    this.btnPlayPause = document.getElementById('btn-play-pause');
    this.iconPlay = document.getElementById('icon-play');
    this.iconPause = document.getElementById('icon-pause');
    this.btnPrev = document.getElementById('btn-prev');
    this.btnNext = document.getElementById('btn-next');
    this.btnShuffle = document.getElementById('btn-shuffle');
    this.btnRepeat = document.getElementById('btn-repeat');
    this.btnAutoplay = document.getElementById('btn-autoplay');
    this.btnQueueAutoplay = document.getElementById('btn-queue-autoplay');
    this.autoplay = true;

    this.progressContainer = document.getElementById('progress-container');
    this.progressFill = document.getElementById('progress-fill');
    this.progressThumb = document.getElementById('progress-thumb');
    this.timeCurrent = document.getElementById('time-current');
    this.timeDuration = document.getElementById('time-duration');

    this.npCover = document.getElementById('np-cover');
    this.npTitle = document.getElementById('np-title');
    this.npArtist = document.getElementById('np-artist');
    this.npQualityBadge = document.getElementById('np-quality-badge');

    this.btnTelemetryBadge = document.getElementById('btn-telemetry-badge');
    this.telemetryShortInfo = document.getElementById('telemetry-short-info');
    this.statsPopover = document.getElementById('stats-popover');
    this.btnCloseStats = document.getElementById('btn-close-stats');

    this.btnToggleQueue = document.getElementById('btn-toggle-queue');
    this.queueDrawer = document.getElementById('queue-drawer');
    this.btnCloseQueue = document.getElementById('btn-close-queue');
    this.btnClearQueue = document.getElementById('btn-clear-queue');
    this.queueList = document.getElementById('queue-tracks-list');

    this.btnToggleVideo = document.getElementById('btn-toggle-video');
    this.btnStageAudio = document.getElementById('btn-stage-mode-audio');
    this.btnStageVideo = document.getElementById('btn-stage-mode-video');
    this.btnStageLyrics = document.getElementById('btn-stage-lyrics');
    this.videoQualitySelect = document.getElementById('video-quality-select');
    this.dspPresetSelect = document.getElementById('dsp-preset-select');
    this.btnVideoTheater = document.getElementById('btn-video-theater');
    this.btnVideoFullscreen = document.getElementById('btn-video-fullscreen');
    this.stageOverlay = document.getElementById('lyrics-overlay');
    this.splitContainer = document.getElementById('lyrics-split-container');
    this.coverWrapper = document.getElementById('lyrics-cover-wrapper');
    this.artworkImg = document.getElementById('lyrics-artwork-img');
    this.videoEl = document.getElementById('vibe-video-player');
    this.videoStatusPill = document.getElementById('video-status-pill');
    this.btnTheaterPlay = document.getElementById('btn-theater-play');
    this.theaterProgressContainer = document.getElementById('theater-progress-container');
    this.theaterProgressFill = document.getElementById('theater-progress-fill');
    this.theaterTimeCur = document.getElementById('theater-time-cur');
    this.theaterTimeDur = document.getElementById('theater-time-dur');
    this.btnTheaterExit = document.getElementById('btn-theater-exit');

    this.btnToggleLyrics = document.getElementById('btn-toggle-lyrics');
    this.npCoverWrap = document.getElementById('btn-open-lyrics');
    this.btnDownloadCurrent = document.getElementById('btn-download-current');
    this.btnLikeCurrent = document.getElementById('btn-like-current');
    this.btnShareYt = document.getElementById('btn-share-yt');

    // Volume Elements
    this.volumeControlWrap = document.getElementById('volume-control-wrap');
    this.volumeSliderTrack = document.getElementById('volume-slider-track');
    this.volumeBarFill = document.getElementById('volume-bar-fill');
    this.volumeThumb = document.getElementById('volume-thumb');
    this.volumePctLabel = document.getElementById('volume-pct-label');
    this.btnVolumeIcon = document.getElementById('btn-volume-icon');
    this.iconVolHigh = document.getElementById('icon-vol-high');
    this.iconVolMuted = document.getElementById('icon-vol-muted');

    this.isDraggingProgress = false;
    this.isDraggingVolume = false;
    this._pendingSeekTime = null;
    this._lastVolumeSendAt = 0;
    this.currentVolume = 85;
    this.savedVolume = 85;
    this.shuffle = false;
    this.repeat = 'off';
    this.videoMode = false;
    this.videoLyricsVisible = localStorage.getItem('liquid_video_lyrics') === 'true';
    this.videoQuality = localStorage.getItem('liquid_video_quality') || '360';
    this.isTheaterMode = false;
    this.isFullscreen = false;
    this._theaterBeforeFs = false;
    this._stageOpenedForVideo = false;
    this._lastVideoHardSeekAt = 0;
    this._needsInitialVideoSeek = false;
    this._cinemaIdleTimer = null;
    this._lastAuditTrackKey = null;
    this.currentState = null;
    this.currentTrack = null;
    this._lyricsLoadedKey = null;
    this._optimisticSeq = 0;
    this._optimisticToken = null;
    this._optimisticTrack = null;
    this._optimisticStartedAt = 0;
    this._optimisticTimeout = null;
    this._preOptimisticState = null;
    this._defaultCover = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='100' height='100'%3E%3Crect width='100' height='100' fill='%231f242d'/%3E%3C/svg%3E";

    if (this.videoQualitySelect) {
      this.videoQualitySelect.value = this.videoQuality;
    }
    this.dspPreset = localStorage.getItem('liquid_dsp_preset') || 'auto';
    if (this.dspPresetSelect) {
      this.dspPresetSelect.value = this.dspPreset;
      if (this.dspPreset !== 'auto') {
        window.api?.setDspPreset(this.dspPreset).catch(() => {});
      }
    }

    this.bindEvents();
    this.listenToState();
    this.fetchInitialState();
  }

  _escapeHtml(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  _setCoverImage(imgEl, url, updateVisualizer = false) {
    if (!imgEl) return;
    if (!url) {
      delete imgEl.dataset.rawSrc;
      imgEl.removeAttribute('crossorigin');
      imgEl.onerror = null;
      imgEl.src = this._defaultCover;
      return;
    }
    if (imgEl.dataset.rawSrc === url) return;
    imgEl.dataset.rawSrc = url;
    imgEl.crossOrigin = 'Anonymous';
    imgEl.onerror = () => {
      if (imgEl.crossOrigin) {
        imgEl.removeAttribute('crossorigin');
        imgEl.src = url;
      } else {
        imgEl.onerror = null;
        imgEl.src = this._defaultCover;
      }
    };
    imgEl.onload = () => {
      if (updateVisualizer && window.visualizer) {
        window.visualizer.updateColorsFromImage(imgEl);
      }
    };
    imgEl.src = url;
  }

  async fetchInitialState() {
    try {
      const st = await window.api.getState();
      if (st) {
        this.currentState = st;
        this.renderState(st, { force: true });
        return st;
      }
    } catch (e) {
      console.warn('[Player] Initial state fetch error:', e);
    }
    return null;
  }

  _isSameTrack(a, b) {
    if (!a || !b) return false;
    if (a.id && b.id && String(a.id) === String(b.id)) return true;
    if (a.video_id && b.video_id && String(a.video_id) === String(b.video_id)) return true;
    if (a.path && b.path && String(a.path) === String(b.path)) return true;
    const tA = String(a.title || '').trim().toLowerCase();
    const tB = String(b.title || '').trim().toLowerCase();
    const arA = String(a.artist || '').trim().toLowerCase();
    const arB = String(b.artist || '').trim().toLowerCase();
    return Boolean(tA && tA === tB && (!arA || !arB || arA === arB));
  }

  _isStaleDuringOptimistic(state) {
    if (!this._optimisticToken) return false;
    if (Date.now() - (this._optimisticStartedAt || 0) >= 15000) return false;

    const track = state?.current_track;
    const prevTrack = this._preOptimisticState?.current_track;
    const optTrack = this._optimisticTrack;

    // Don't let an idle/unloaded poll tick wipe out RESOLVING... while playTrack is in flight
    if (!track || (state.idle && !state.playing)) {
      return true;
    }

    // Don't let a poll/WS tick for the previous track overwrite the new track's preview
    if (prevTrack && this._isSameTrack(track, prevTrack) && !this._isSameTrack(track, optTrack)) {
      return true;
    }

    return false;
  }

  _clearOptimisticLock() {
    clearTimeout(this._optimisticTimeout);
    this._optimisticTimeout = null;
    this._optimisticToken = null;
    this._optimisticTrack = null;
    this._optimisticStartedAt = 0;
    this._preOptimisticState = null;
  }

  _resetToIdleUI() {
    this.currentTrack = null;
    if (this.npTitle) this.npTitle.textContent = 'No Track Loaded';
    if (this.npArtist) this.npArtist.textContent = 'Liquid Audio Player';
    this._setCoverImage(this.npCover, null, false);
    if (this.npQualityBadge) {
      this.npQualityBadge.textContent = 'NONE';
      this.npQualityBadge.className = 'quality-badge badge-stream';
    }
    if (this.telemetryShortInfo) {
      this.telemetryShortInfo.textContent = 'IDLE';
    }
    if (this.iconPlay) this.iconPlay.style.display = 'block';
    if (this.iconPause) this.iconPause.style.display = 'none';
    if (this.btnTheaterPlay) this.btnTheaterPlay.textContent = 'Play';
  }

  optimisticPlay(track) {
    if (!track) return null;
    clearTimeout(this._optimisticTimeout);
    this._optimisticSeq = (this._optimisticSeq || 0) + 1;
    const token = this._optimisticSeq;
    this._optimisticToken = token;
    this._optimisticTrack = track;
    this._optimisticStartedAt = Date.now();
    this._preOptimisticState = this.currentState;
    this.npTitle.textContent = track.title || 'Loading track...';
    this.npArtist.textContent = track.artist || 'Resolving source...';
    if (track.cover_url) {
      this._setCoverImage(this.npCover, track.cover_url, true);
    }
    const isLossless = track.is_lossless;
    this.npQualityBadge.textContent = isLossless ? 'LOSSLESS' : 'RESOLVING...';
    this.npQualityBadge.className = 'quality-badge ' + (isLossless ? 'badge-lossless' : 'badge-stream');
    this.telemetryShortInfo.textContent = isLossless ? 'FLAC MATCH' : 'RESOLVING...';
    this.iconPlay.style.display = 'none';
    this.iconPause.style.display = 'block';
    this._optimisticTimeout = setTimeout(() => {
      if (this._optimisticToken === token) {
        this.revertOptimisticPlay(token);
      }
    }, 15000);
    return token;
  }

  async revertOptimisticPlay(expectedToken = null) {
    if (expectedToken !== null && expectedToken !== undefined && this._optimisticToken !== expectedToken) {
      return;
    }
    const prev = this._preOptimisticState;
    this._clearOptimisticLock();

    if (prev && prev.current_track) {
      this.renderState(prev, { force: true });
      return;
    }

    const st = await this.fetchInitialState();
    if (!st || !st.current_track) {
      this._resetToIdleUI();
    }
  }

  bindEvents() {
    this.btnPlayPause?.addEventListener('click', () => window.api?.togglePlay());
    this.btnPrev?.addEventListener('click', () => window.api?.prevTrack());
    this.btnNext?.addEventListener('click', () => window.api?.nextTrack());
    this.btnShuffle?.addEventListener('click', () => this.toggleShuffle());
    this.btnRepeat?.addEventListener('click', () => this.cycleRepeat());

    // Progress bar seeking (visual preview on drag, single IPC seek on release)
    this.progressContainer?.addEventListener('mousedown', (e) => {
      this.isDraggingProgress = true;
      this.handleSeekEvent(e, false);
    });

    // Volume bar dragging & clicking
    if (this.volumeSliderTrack) {
      this.volumeSliderTrack.addEventListener('mousedown', (e) => {
        this.isDraggingVolume = true;
        this.handleVolumeEvent(e, true);
      });
    }

    window.addEventListener('mousemove', (e) => {
      if (this.isDraggingProgress) this.handleSeekEvent(e, false);
      if (this.isDraggingVolume) this.handleVolumeEvent(e, false);
    });

    window.addEventListener('mouseup', () => {
      if (this.isDraggingProgress) {
        this.isDraggingProgress = false;
        if (this._pendingSeekTime !== null) {
          window.api.seek(this._pendingSeekTime);
          if (this.videoEl && this.videoMode && this.videoEl.readyState >= 1) {
            this._lastVideoHardSeekAt = Date.now();
            this.videoEl.currentTime = this._pendingSeekTime;
          }
          this._pendingSeekTime = null;
        }
      }
      if (this.isDraggingVolume) {
        this.isDraggingVolume = false;
        window.api.setVolume(this.currentVolume);
      }
    });

    // Volume Scroll Wheel
    if (this.volumeControlWrap) {
      this.volumeControlWrap.addEventListener('wheel', (e) => {
        e.preventDefault();
        const delta = e.deltaY < 0 ? 5 : -5;
        const newVol = Math.max(0, Math.min(100, this.currentVolume + delta));
        this.setVolumeInternal(newVol, true);
      }, { passive: false });
    }

    // Speaker Icon Click (Mute / Unmute Toggle)
    if (this.btnVolumeIcon) {
      this.btnVolumeIcon.addEventListener('click', () => {
        if (this.currentVolume > 0) {
          this.savedVolume = this.currentVolume;
          this.setVolumeInternal(0, true);
        } else {
          const restoreVol = this.savedVolume > 0 ? this.savedVolume : 80;
          this.setVolumeInternal(restoreVol, true);
        }
      });
    }

    // Stats for Nerds Popover
    this.btnTelemetryBadge?.addEventListener('click', () => this.toggleStats());
    document.getElementById('btn-toggle-stats-top')?.addEventListener('click', () => this.toggleStats());
    this.btnCloseStats?.addEventListener('click', () => this.closeStats());

    // Synced Lyrics & Vibe Video Mode
    this.btnToggleLyrics?.addEventListener('click', () => {
      this._stageOpenedForVideo = false;
      window.lyricsViewer?.toggle();
    });
    this.npCoverWrap?.addEventListener('click', () => {
      this._stageOpenedForVideo = false;
      window.lyricsViewer?.toggle();
    });
    this.btnToggleVideo?.addEventListener('click', () => this.toggleVideoMode(null, true));
    this.btnStageAudio?.addEventListener('click', () => this.toggleVideoMode(false, false));
    this.btnStageVideo?.addEventListener('click', () => this.toggleVideoMode(true, false));
    this.btnStageLyrics?.addEventListener('click', () => {
      this.videoLyricsVisible = !this.videoLyricsVisible;
      localStorage.setItem('liquid_video_lyrics', String(this.videoLyricsVisible));
      this.applyVideoStageLayout();
      if (this.videoLyricsVisible && this.currentState) {
        window.lyricsViewer?.updateTime(this.currentState.time_pos || 0);
        window.lyricsViewer?.scrollActiveLineIntoView();
      }
    });
    this.dspPresetSelect?.addEventListener('change', (e) => {
      this.dspPreset = String(e.target.value || 'auto');
      localStorage.setItem('liquid_dsp_preset', this.dspPreset);
      window.api?.setDspPreset(this.dspPreset).catch(() => {});
    });
    this.videoQualitySelect?.addEventListener('change', (e) => {
      this.videoQuality = String(e.target.value || '360');
      localStorage.setItem('liquid_video_quality', this.videoQuality);
      clearTimeout(this._qualitySwitchTimer);
      this._qualitySwitchTimer = setTimeout(() => {
        if (this.currentState) {
          this.syncVideoState(this.currentState);
        }
      }, 180);
    });
    this.btnVideoTheater?.addEventListener('click', () => this.toggleTheaterMode());
    this.btnVideoFullscreen?.addEventListener('click', () => this.toggleFullscreen());
    this.btnTheaterPlay?.addEventListener('click', () => window.api?.togglePlay());
    this.btnTheaterExit?.addEventListener('click', () => {
      if (this.isFullscreen) {
        this.setFullscreen(false);
      }
      this.setTheaterMode(false);
    });
    this.theaterProgressContainer?.addEventListener('click', (e) => {
      if (!this.currentState?.duration) return;
      const rect = this.theaterProgressContainer.getBoundingClientRect();
      const pos = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const seekTime = pos * this.currentState.duration;
      this.updateProgressUI(seekTime, this.currentState.duration);
      window.api?.seek(seekTime);
      if (this.videoEl && this.videoEl.readyState >= 1) {
        this._lastVideoHardSeekAt = Date.now();
        this.videoEl.currentTime = seekTime;
      }
    });

    document.addEventListener('fullscreenchange', () => {
      const inFs = document.fullscreenElement === this.stageOverlay;
      this.isFullscreen = inFs;
      this.btnVideoFullscreen?.classList.toggle('active', inFs);
      this._kickCinemaIdle();
    });

    document.addEventListener('keydown', (e) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target?.tagName)) return;
      if (e.key === 'Escape') {
        if (this.isFullscreen) {
          this.setFullscreen(false);
        } else if (this.isTheaterMode) {
          this.setTheaterMode(false);
        }
      } else if ((e.key === 'f' || e.key === 'F') && this.videoMode && window.lyricsViewer?.isOpen) {
        e.preventDefault();
        this.toggleFullscreen();
      }
    });

    if (this.stageOverlay) {
      this.stageOverlay.addEventListener('mousemove', () => this._kickCinemaIdle());
    }

    if (this.videoEl) {
      this._bindVideoElEvents(this.videoEl);
    }

    // Up Next Queue Drawer
    this.btnToggleQueue?.addEventListener('click', () => this.toggleQueue());
    this.btnCloseQueue?.addEventListener('click', () => this.closeQueue());
    this.btnClearQueue?.addEventListener('click', () => window.api?.clearQueue());

    // Offline Download, Like & Share Buttons
    this.btnDownloadCurrent?.addEventListener('click', () => this.downloadCurrentTrack());
    this.btnLikeCurrent?.addEventListener('click', () => this.toggleLikeCurrentTrack());
    this.btnShareYt?.addEventListener('click', () => this.shareCurrentTrackYouTube());

    // Autoplay (Infinity Mode)
    if (this.btnAutoplay) {
      this.btnAutoplay.addEventListener('click', () => this.toggleAutoplay());
    }
    if (this.btnQueueAutoplay) {
      this.btnQueueAutoplay.addEventListener('click', () => this.toggleAutoplay());
    }
  }

  async toggleAutoplay() {
    try {
      const res = await window.api.toggleAutoplay();
      if (res && res.autoplay !== undefined) {
        this.updateAutoplayUI(res.autoplay);
      }
    } catch (e) {
      console.warn('[Player] toggleAutoplay error:', e);
    }
  }

  updateAutoplayUI(enabled) {
    this.autoplay = !!enabled;
    if (this.btnAutoplay) {
      this.btnAutoplay.classList.toggle('active', this.autoplay);
      this.btnAutoplay.title = this.autoplay 
        ? "Autoplay Similar Vibe (Infinity Mode: ON)" 
        : "Autoplay Similar Vibe (Infinity Mode: OFF)";
    }
    if (this.btnQueueAutoplay) {
      this.btnQueueAutoplay.classList.toggle('active', this.autoplay);
    }
  }

  async toggleShuffle() {
    try {
      const res = await window.api.toggleShuffle();
      if (res && res.shuffle !== undefined) {
        this.updateShuffleUI(res.shuffle);
      }
    } catch (e) {
      console.warn('[Player] toggleShuffle error:', e);
    }
  }

  updateShuffleUI(enabled) {
    this.shuffle = !!enabled;
    if (this.btnShuffle) {
      this.btnShuffle.classList.toggle('active', this.shuffle);
      this.btnShuffle.title = this.shuffle ? 'Shuffle: ON' : 'Shuffle: OFF';
    }
  }

  async cycleRepeat() {
    const order = ['off', 'all', 'one'];
    const nextMode = order[(order.indexOf(this.repeat) + 1) % order.length];
    try {
      const res = await window.api.setRepeat(nextMode);
      if (res && res.success) {
        this.updateRepeatUI(res.repeat);
      }
    } catch (e) {
      console.warn('[Player] cycleRepeat error:', e);
    }
  }

  updateRepeatUI(mode) {
    this.repeat = mode || 'off';
    if (this.btnRepeat) {
      this.btnRepeat.classList.toggle('active', this.repeat !== 'off');
      this.btnRepeat.classList.toggle('repeat-one', this.repeat === 'one');
      this.btnRepeat.title = this.repeat === 'one'
        ? 'Repeat: One Track'
        : (this.repeat === 'all' ? 'Repeat: All Tracks' : 'Repeat: Off');
    }
  }

  listenToState() {
    this._needsRenderOnVisible = false;

    window.api.onStateUpdate((state) => {
      if (!this._isStaleDuringOptimistic(state)) {
        this.currentState = state;
      }
      // When window is hidden in background, pause DOM repaints to avoid Wayland buffer stalls
      if (document.hidden) {
        this._needsRenderOnVisible = true;
        return;
      }
      this.renderState(state);
    });

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (this.videoEl && !this.videoEl.paused) {
          this.videoEl.pause();
        }
        return;
      }
      if (this._needsRenderOnVisible && this.currentState) {
        this._needsRenderOnVisible = false;
        this.renderState(this.currentState);
      } else if (this.currentState) {
        this.syncVideoState(this.currentState);
      }
    });
  }

  _setVideoStatus(msg) {
    if (!this.videoStatusPill) return;
    if (msg) {
      this.videoStatusPill.textContent = msg;
      this.videoStatusPill.style.display = 'inline-block';
    } else {
      this.videoStatusPill.style.display = 'none';
    }
  }

  _kickCinemaIdle() {
    if (!this.stageOverlay) return;
    this.stageOverlay.classList.remove('cinema-idle');
    if (this._cinemaIdleTimer) {
      clearTimeout(this._cinemaIdleTimer);
      this._cinemaIdleTimer = null;
    }
    const inCinema = this.isTheaterMode || this.isFullscreen;
    if (inCinema && this.currentState?.playing && !this.currentState?.paused) {
      this._cinemaIdleTimer = setTimeout(() => {
        if ((this.isTheaterMode || this.isFullscreen) && this.currentState?.playing && !this.currentState?.paused) {
          this.stageOverlay?.classList.add('cinema-idle');
        }
      }, 2800);
    }
  }

  setTheaterMode(enabled) {
    this.isTheaterMode = Boolean(enabled && this.videoMode);
    this.stageOverlay?.classList.toggle('video-theater', this.isTheaterMode);
    this.btnVideoTheater?.classList.toggle('active', this.isTheaterMode);
    if (!this.isTheaterMode) {
      this.stageOverlay?.classList.remove('cinema-idle');
      if (this._cinemaIdleTimer) {
        clearTimeout(this._cinemaIdleTimer);
        this._cinemaIdleTimer = null;
      }
    } else {
      this._kickCinemaIdle();
    }
  }

  toggleTheaterMode() {
    if (!this.videoMode) return;
    this.setTheaterMode(!this.isTheaterMode);
  }

  async setFullscreen(enabled = null) {
    if (!this.stageOverlay) return;
    const target = enabled === null ? !this.isFullscreen : Boolean(enabled);
    if (target === this.isFullscreen && target === false) return;

    try {
      const res = await window.api?.setWindowFullscreen(target);
      if (res && res.managed) {
        if (target && !this.isFullscreen) {
          this._theaterBeforeFs = this.isTheaterMode;
        }
        this.isFullscreen = Boolean(res.fullscreen);
        this.btnVideoFullscreen?.classList.toggle('active', this.isFullscreen);
        if (this.isFullscreen) {
          this.setTheaterMode(true);
        } else {
          this.setTheaterMode(Boolean(this._theaterBeforeFs && this.videoMode));
        }
        return;
      }
    } catch (_) {}

    // Fallback for external browser mode (--web) only
    if (target && this.stageOverlay.requestFullscreen) {
      this.stageOverlay.requestFullscreen().catch(() => this.setTheaterMode(true));
    } else if (!target && document.fullscreenElement === this.stageOverlay) {
      document.exitFullscreen?.().catch(() => {});
    }
  }

  toggleFullscreen() {
    if (!this.videoMode) return;
    this.setFullscreen(!this.isFullscreen);
  }

  applyVideoStageLayout() {
    const stageOpen = Boolean(window.lyricsViewer?.isOpen);
    const inVideoStage = Boolean(this.videoMode && stageOpen);

    document.body.classList.toggle('video-stage-open', inVideoStage);
    if (this.stageOverlay) {
      this.stageOverlay.classList.toggle('video-stage-active', inVideoStage);
      this.stageOverlay.classList.toggle('with-video-lyrics', inVideoStage && this.videoLyricsVisible);
      if (!inVideoStage) {
        this.stageOverlay.classList.remove('video-theater', 'cinema-idle');
      }
    }
    if (this.splitContainer) {
      this.splitContainer.classList.toggle('video-only', inVideoStage && !this.videoLyricsVisible);
      this.splitContainer.classList.toggle('video-with-lyrics', inVideoStage && this.videoLyricsVisible);
    }
    if (this.btnStageLyrics) {
      this.btnStageLyrics.style.display = this.videoMode ? 'inline-flex' : 'none';
      this.btnStageLyrics.classList.toggle('active', this.videoLyricsVisible);
    }
    if (this.videoQualitySelect) {
      this.videoQualitySelect.style.display = this.videoMode ? 'inline-flex' : 'none';
    }
    if (this.btnVideoTheater) {
      this.btnVideoTheater.style.display = this.videoMode ? 'inline-flex' : 'none';
      this.btnVideoTheater.classList.toggle('active', this.isTheaterMode);
    }
    if (this.btnVideoFullscreen) {
      this.btnVideoFullscreen.style.display = this.videoMode ? 'inline-flex' : 'none';
    }
  }

  async toggleVideoMode(targetState = null, openStageOnEnable = false) {
    const nextEnabled = targetState !== null ? Boolean(targetState) : !this.videoMode;
    this.updateVideoButtons(nextEnabled);
    if (nextEnabled) {
      if (openStageOnEnable) {
        this._stageOpenedForVideo = !window.lyricsViewer?.isOpen;
        window.lyricsViewer?.open();
      }
      this.applyVideoStageLayout();
      if (this.currentState?.current_track) {
        this._setVideoStatus('Finding Music Video...');
        this.coverWrapper?.classList.add('video-active');
      } else {
        this._setVideoStatus('');
      }
    } else {
      this._setVideoStatus('');
      this.setFullscreen(false);
      this.setTheaterMode(false);
      if (openStageOnEnable && this._stageOpenedForVideo) {
        this._stageOpenedForVideo = false;
        window.lyricsViewer?.close();
      } else {
        this.applyVideoStageLayout();
      }
    }

    try {
      const res = await window.api.toggleVideoMode(nextEnabled);
      if (res && res.video_mode !== undefined) {
        this.updateVideoButtons(res.video_mode);
        if (res.video_mode && !res.has_video && this.currentState?.current_track) {
          this._setVideoStatus('No official music video found — audio active');
        }
      }
    } catch (e) {
      console.warn('[Player] toggleVideoMode error:', e);
      this._setVideoStatus('');
    }
  }

  updateVideoButtons(enabled) {
    this.videoMode = !!enabled;
    this.btnToggleVideo?.classList.toggle('active', this.videoMode);
    this.btnStageAudio?.classList.toggle('active', !this.videoMode);
    this.btnStageVideo?.classList.toggle('active', this.videoMode);
    if (!this.videoMode) {
      this.isTheaterMode = false;
    }
    this.applyVideoStageLayout();
  }

  _bindVideoElEvents(el) {
    if (!el || el.dataset.eventsBound === '1') return;
    el.dataset.eventsBound = '1';
    let clickTimer = null;
    el.addEventListener('click', () => {
      if (this.videoEl !== el) return;
      if (clickTimer) clearTimeout(clickTimer);
      clickTimer = setTimeout(() => {
        clickTimer = null;
        window.api?.togglePlay();
      }, 200);
    });
    el.addEventListener('dblclick', (e) => {
      if (this.videoEl !== el) return;
      if (clickTimer) {
        clearTimeout(clickTimer);
        clickTimer = null;
      }
      e.preventDefault();
      this.toggleFullscreen();
    });
    el.addEventListener('loadedmetadata', () => {
      if (this.videoEl !== el) return;
      if (this._needsInitialVideoSeek && this.currentState) {
        this._needsInitialVideoSeek = false;
        const t = Number(this.currentState.time_pos || 0);
        if (t > 0.4) {
          this._lastVideoHardSeekAt = Date.now();
          el.currentTime = t;
        }
      }
    });
    el.addEventListener('waiting', () => {
      if (this.videoEl === el) this._setVideoStatus('Buffering Video...');
    });
    el.addEventListener('canplay', () => {
      if (this.videoEl === el && !this._stagingVideoEl) this._setVideoStatus('');
    });
    el.addEventListener('playing', () => {
      if (this.videoEl === el && !this._stagingVideoEl) this._setVideoStatus('');
    });
    el.addEventListener('error', () => {
      if (this.videoEl === el && el.getAttribute('src')) {
        this._setVideoStatus('Video unavailable — audio active');
      }
    });
  }

  _cancelStagingVideo() {
    if (this._stagingVideoEl) {
      const s = this._stagingVideoEl;
      this._stagingVideoEl = null;
      this._stagingTargetUrl = null;
      try {
        s.pause();
        s.removeAttribute('src');
        s.load();
        s.remove();
      } catch (_) {}
    }
  }

  _clearFrozenVideoFrame() {
    this._cancelStagingVideo();
  }

  syncVideoState(state) {
    if (!this.videoEl || !this.coverWrapper || !this.artworkImg) return;
    const track = state?.current_track;
    const wantVideo = Boolean(state?.video_mode && track && track.video_stream_url);

    if (state?.video_mode !== undefined) {
      this.updateVideoButtons(state.video_mode);
    } else {
      this.applyVideoStageLayout();
    }

    if (!wantVideo) {
      this._cancelStagingVideo();
      this._videoSegmentsVid = null;
      this._videoSkipSegments = [];
      this.coverWrapper.classList.remove('video-active');
      this.artworkImg.style.display = 'block';
      this.videoEl.style.display = 'none';
      if (!state?.video_mode) {
        this._setVideoStatus('');
      }
      if (this.videoEl.dataset.streamUrl || this.videoEl.getAttribute('src')) {
        this.videoEl.pause();
        this.videoEl.playbackRate = 1.0;
        delete this.videoEl.dataset.streamUrl;
        this.videoEl.removeAttribute('src');
        this.videoEl.load();
      }
      return;
    }

    const baseUrl = track.video_stream_url;
    const sep = baseUrl.includes('?') ? '&' : '?';
    const url = `${baseUrl}${sep}quality=${encodeURIComponent(this.videoQuality || '360')}`;
    const videoId = track.video_id || null;
    if (videoId && this._videoSegmentsVid !== videoId) {
      this._videoSegmentsVid = videoId;
      this._videoSkipSegments = [];
      fetch(`/api/video/segments/${encodeURIComponent(videoId)}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (this._videoSegmentsVid === videoId && Array.isArray(data?.segments)) {
            this._videoSkipSegments = data.segments;
          }
        })
        .catch(() => {});
    }

    this.coverWrapper.classList.add('video-active');
    this.artworkImg.style.display = 'none';
    this.videoEl.style.display = 'block';

    if (this.videoEl.dataset.streamUrl === url) {
      if (this._stagingVideoEl) {
        this._cancelStagingVideo();
        this._qualitySwitchToken = (this._qualitySwitchToken || 0) + 1;
        this._setVideoStatus('');
      }
    } else if (this._stagingTargetUrl !== url) {
      const prevBase = (this.videoEl.dataset.streamUrl || '').split('?')[0];
      const isQualitySwitch = prevBase === baseUrl && this.videoEl.readyState >= 2;
      this._cancelStagingVideo();
      this._qualitySwitchToken = (this._qualitySwitchToken || 0) + 1;
      const switchToken = this._qualitySwitchToken;

      if (isQualitySwitch) {
        // Double-buffer: keep old video playing visibly until new quality finishes loading & seeking
        const staging = document.createElement('video');
        staging.muted = true;
        staging.playsInline = true;
        staging.preload = 'auto';
        staging.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:contain;opacity:0;pointer-events:none;z-index:1;';
        this._stagingVideoEl = staging;
        this._stagingTargetUrl = url;
        this._setVideoStatus(`Loading ${this.videoQuality || '360'}p...`);
        this.coverWrapper.appendChild(staging);

        let seekedOnce = false;
        const swapToStaging = () => {
          if (this._qualitySwitchToken !== switchToken || this._stagingVideoEl !== staging) return;
          if (staging.readyState < 3) return;
          const oldEl = this.videoEl;
          staging.id = 'vibe-video-player';
          staging.style.cssText = '';
          staging.style.display = 'block';
          staging.dataset.streamUrl = url;
          this._bindVideoElEvents(staging);
          this.videoEl = staging;
          this._stagingVideoEl = null;
          this._stagingTargetUrl = null;
          this._needsInitialVideoSeek = false;
          this._lastVideoHardSeekAt = Date.now();
          this._setVideoStatus('');

          if (this.currentState?.playing && !this.currentState?.paused) {
            staging.play().catch(() => {});
          }
          if (oldEl) {
            oldEl.removeAttribute('id');
            oldEl.pause();
            oldEl.removeAttribute('src');
            oldEl.load();
            oldEl.remove();
          }
        };

        staging.addEventListener('loadedmetadata', () => {
          if (this._qualitySwitchToken !== switchToken || this._stagingVideoEl !== staging) return;
          const t = Number(this.currentState?.time_pos || this.videoEl?.currentTime || 0);
          if (t > 0.4) {
            seekedOnce = true;
            staging.currentTime = t;
          } else {
            swapToStaging();
          }
        }, { once: true });
        staging.addEventListener('seeked', () => {
          if (seekedOnce) swapToStaging();
        });
        staging.addEventListener('canplay', () => {
          if (!seekedOnce || !staging.seeking) swapToStaging();
        });
        staging.addEventListener('error', () => {
          if (this._qualitySwitchToken === switchToken) {
            this._cancelStagingVideo();
            this._setVideoStatus('');
          }
        }, { once: true });

        staging.src = url;
      } else {
        this.videoEl.dataset.streamUrl = url;
        this._needsInitialVideoSeek = true;
        this._lastVideoHardSeekAt = 0;
        this.videoEl.playbackRate = 1.0;
        this._setVideoStatus('Loading Video...');
        this.videoEl.src = url;
      }
    }

    const stageOpen = window.lyricsViewer ? window.lyricsViewer.isOpen : true;
    let targetPos = Number(state.time_pos || 0) + (
      state.playing && !state.paused && state.sampled_at
        ? Math.min(0.6, Math.max(0, Date.now() / 1000 - state.sampled_at))
        : 0
    );
    const audioReady = Boolean((state.telemetry?.codec && state.telemetry.codec !== 'NONE') || targetPos > 0.25);

    if (!stageOpen || document.hidden || !state.playing || state.paused || state.idle || !audioReady) {
      if (!this.videoEl.paused) {
        this.videoEl.pause();
      }
      if (state.paused && this.isTheaterMode) {
        this._kickCinemaIdle();
      }
      return;
    }

    const now = Date.now();
    if (Array.isArray(this._videoSkipSegments) && this._videoSkipSegments.length > 0 && now - (this._lastSegmentSkipAt || 0) > 2000) {
      const seg = this._videoSkipSegments.find(
        (s) => (!s.category || s.category === 'music_offtopic') && targetPos >= Number(s.start) && targetPos < Number(s.end) - 0.4
      );
      if (seg) {
        const skipTo = Number(seg.end);
        this._lastSegmentSkipAt = now;
        this._lastVideoHardSeekAt = now;
        this._needsInitialVideoSeek = false;
        targetPos = skipTo;
        window.api?.seek(skipTo);
        if (this.videoEl.readyState >= 1) {
          this.videoEl.playbackRate = 1.0;
          this.videoEl.currentTime = skipTo;
        }
      }
    }

    if (this.videoEl.readyState >= 1 && !this.videoEl.seeking) {
      const drift = targetPos - this.videoEl.currentTime;
      const absDrift = Math.abs(drift);
      if (this._needsInitialVideoSeek || (absDrift > 1.2 && (now - this._lastVideoHardSeekAt > 2000))) {
        this._needsInitialVideoSeek = false;
        this._lastVideoHardSeekAt = now;
        this.videoEl.playbackRate = 1.0;
        this.videoEl.currentTime = targetPos;
      } else if (absDrift > 0.25 && this.videoEl.readyState >= 3) {
        const rate = drift > 0 ? 1.08 : 0.92;
        if (this.videoEl.playbackRate !== rate) {
          this.videoEl.playbackRate = rate;
        }
      } else if (absDrift <= 0.15 && this.videoEl.playbackRate !== 1.0) {
        this.videoEl.playbackRate = 1.0;
      }
    }

    if (this.videoEl.paused) {
      this.videoEl.play().catch(() => {});
    }
  }

  handleVolumeEvent(e, force = false) {
    if (!this.volumeSliderTrack) return;
    const rect = this.volumeSliderTrack.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const pct = Math.max(0, Math.min(1, clickX / rect.width));
    const vol = Math.round(pct * 100);
    this.setVolumeInternal(vol, force);
  }

  setVolumeInternal(vol, force = false) {
    this.currentVolume = vol;
    this.updateVolumeUI(vol);
    const now = Date.now();
    if (force || now - this._lastVolumeSendAt >= 80) {
      this._lastVolumeSendAt = now;
      window.api.setVolume(vol);
    }
  }

  updateVolumeUI(vol) {
    if (this.volumeBarFill) {
      this.volumeBarFill.style.width = `${vol}%`;
    }
    if (this.volumeThumb) {
      this.volumeThumb.style.left = `${vol}%`;
    }
    if (this.volumePctLabel) {
      this.volumePctLabel.textContent = `${vol}%`;
    }
    if (this.iconVolHigh && this.iconVolMuted) {
      if (vol === 0) {
        this.iconVolHigh.style.display = 'none';
        this.iconVolMuted.style.display = 'block';
      } else {
        this.iconVolHigh.style.display = 'block';
        this.iconVolMuted.style.display = 'none';
      }
    }
  }

  handleSeekEvent(e, commit = true) {
    if (!this.currentState || !this.currentState.duration) return;
    const rect = this.progressContainer.getBoundingClientRect();
    const pos = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const seekTime = pos * this.currentState.duration;
    this._pendingSeekTime = seekTime;
    this.updateProgressUI(seekTime, this.currentState.duration);
    if (commit) {
      window.api.seek(seekTime);
      this._pendingSeekTime = null;
      if (this.videoEl && this.videoMode && this.videoEl.readyState >= 1) {
        this._lastVideoHardSeekAt = Date.now();
        this.videoEl.playbackRate = 1.0;
        this.videoEl.currentTime = seekTime;
      }
    }
  }

  renderState(state, opts = {}) {
    if (!state) return;

    if (!opts?.force && this._isStaleDuringOptimistic(state)) {
      return;
    }

    if (this._optimisticToken !== null) {
      this._clearOptimisticLock();
    }
    this.currentState = state;

    // Play/Pause icon
    const isPlaying = Boolean(state.playing && !state.paused);
    this.iconPlay.style.display = isPlaying ? 'none' : 'block';
    this.iconPause.style.display = isPlaying ? 'block' : 'none';
    if (this.btnTheaterPlay) {
      this.btnTheaterPlay.textContent = isPlaying ? 'Pause' : 'Play';
    }
    if (window.visualizer) {
      window.visualizer.setPlaying(isPlaying);
    }
    if (this.btnLikeCurrent) {
      this.btnLikeCurrent.classList.toggle('liked', Boolean(state.liked));
    }

    // Track metadata
    const track = state.current_track;
    if (track) {
      this.currentTrack = track;
      this.npTitle.textContent = track.title || 'Unknown Title';
      this.npArtist.textContent = track.artist || 'Unknown Artist';
      this._setCoverImage(this.npCover, track.cover_url, true);

      const trackKey = `${track.id || ''}::${track.title || ''}::${track.artist || ''}`;
      if (this._lyricsLoadedKey !== trackKey) {
        this._lyricsLoadedKey = trackKey;
        window.lyricsViewer.loadLyricsForTrack(track);
      } else {
        window.lyricsViewer.updateQualityBadge?.(track);
      }
    } else if (state.idle) {
      this.currentTrack = null;
      this.npTitle.textContent = 'No Track Loaded';
      this.npArtist.textContent = 'Liquid Audio Player';
      this._setCoverImage(this.npCover, null, false);
    }

    // Time & Scrubber
    if (!this.isDraggingProgress) {
      this.updateProgressUI(state.time_pos || 0, state.duration || 0);
    }

    // Sync lyrics time position
    window.lyricsViewer.updateTime(state.time_pos || 0);

    if (state.dsp_preset && this.dspPresetSelect && this.dspPresetSelect.value !== state.dsp_preset) {
      this.dspPreset = state.dsp_preset;
      this.dspPresetSelect.value = state.dsp_preset;
    }

    // Volume
    if (state.volume !== undefined && !this.isDraggingVolume) {
      this.currentVolume = state.volume;
      this.updateVolumeUI(state.volume);
    }

    // Telemetry updates
    this.updateTelemetry(state.telemetry, track);

    // Shuffle / Repeat / Autoplay state
    if (state.shuffle !== undefined) {
      this.updateShuffleUI(state.shuffle);
    }
    if (state.repeat !== undefined) {
      this.updateRepeatUI(state.repeat);
    }
    if (state.autoplay !== undefined) {
      this.updateAutoplayUI(state.autoplay);
    }

    // Sync Video Stage
    this.syncVideoState(state);

    // Render Queue drawer
    this.renderQueue(state.queue || [], state.queue_index ?? -1);
  }

  updateProgressUI(current, duration) {
    const curStr = this.formatTime(current);
    const durStr = this.formatTime(duration);
    this.timeCurrent.textContent = curStr;
    this.timeDuration.textContent = durStr;

    const pct = duration > 0 ? (current / duration) * 100 : 0;
    this.progressFill.style.width = `${pct}%`;
    this.progressThumb.style.left = `${pct}%`;

    if (this.theaterProgressFill) this.theaterProgressFill.style.width = `${pct}%`;
    if (this.theaterTimeCur) this.theaterTimeCur.textContent = curStr;
    if (this.theaterTimeDur) this.theaterTimeDur.textContent = durStr;
  }

  formatTime(seconds) {
    if (isNaN(seconds) || seconds < 0) return '0:00';
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  }

  updateTelemetry(telem, track) {
    if (!telem && !track) {
      if (this.npQualityBadge) {
        this.npQualityBadge.textContent = 'NONE';
        this.npQualityBadge.className = 'quality-badge badge-stream';
      }
      if (this.telemetryShortInfo) {
        this.telemetryShortInfo.textContent = 'IDLE';
      }
      return;
    }
    telem = telem || {};

    // Quality Badge
    const isLossless = telem.lossless || (track && track.is_lossless);
    const isHiRes = telem.quality_tier === 'Hi-Res Lossless';
    const isStudio = Boolean(
      (telem.quality_tier && telem.quality_tier.includes('Studio')) ||
      (track && (track.source_name?.includes('Saavn') || track.source_name?.includes('Studio'))) ||
      (telem.source && (telem.source.includes('Saavn') || telem.source.includes('Studio')))
    );

    if (isHiRes) {
      this.npQualityBadge.textContent = 'HI-RES LOSSLESS';
      this.npQualityBadge.className = 'quality-badge badge-hires';
    } else if (isLossless) {
      this.npQualityBadge.textContent = 'LOSSLESS';
      this.npQualityBadge.className = 'quality-badge badge-lossless';
    } else if (isStudio) {
      this.npQualityBadge.textContent = '320k STUDIO';
      this.npQualityBadge.className = 'quality-badge badge-hires';
    } else if (telem.codec && telem.codec !== 'NONE') {
      this.npQualityBadge.textContent = telem.codec;
      this.npQualityBadge.className = 'quality-badge badge-stream';
    } else if (track && track.source_name) {
      this.npQualityBadge.textContent = track.source_name.toUpperCase();
      this.npQualityBadge.className = 'quality-badge badge-stream';
    } else if (!track && (!telem.codec || telem.codec === 'NONE')) {
      this.npQualityBadge.textContent = 'NONE';
      this.npQualityBadge.className = 'quality-badge badge-stream';
    } else {
      this.npQualityBadge.textContent = 'HIGH QUALITY';
      this.npQualityBadge.className = 'quality-badge badge-stream';
    }

    // Short Info Pill
    const hasCodec = Boolean(telem.codec && telem.codec !== 'NONE');
    const sampleRateKhz = Number(telem.sample_rate_khz || 0);
    if (isStudio) {
      this.telemetryShortInfo.textContent = 'AAC 320kbps STUDIO';
    } else if (sampleRateKhz > 0) {
      const shortRate = `${sampleRateKhz}kHz`;
      const shortDepth = telem.bit_depth ? telem.bit_depth.split(' ')[0] : '';
      const shortCodec = hasCodec ? telem.codec : (isLossless ? 'FLAC' : 'OPUS');
      this.telemetryShortInfo.textContent = `${shortCodec} ${shortRate} ${shortDepth}`.trim();
    } else if (!hasCodec && sampleRateKhz === 0) {
      if (!track || this.currentState?.idle) {
        this.telemetryShortInfo.textContent = 'IDLE';
      } else {
        const srcName = track.source_name || (isLossless ? 'Local FLAC' : 'Online Stream');
        this.telemetryShortInfo.textContent = isLossless ? 'FLAC LOSSLESS' : (track.source_name ? `${srcName} (Ready)` : 'READY');
      }
    } else if (track) {
      const srcName = track.source_name || (isLossless ? 'Local FLAC' : 'Online Stream');
      this.telemetryShortInfo.textContent = isLossless ? 'FLAC LOSSLESS' : `${srcName} (Best Audio)`;
    } else {
      this.telemetryShortInfo.textContent = hasCodec ? 'READY' : 'IDLE';
    }

    // Populate Stats for Nerds Popover fields
    const sourceDisplay = telem.source || (track && track.source_name) || 'Online Stream';
    const tierDisplay = telem.priority_tier || (track && track.priority_tier) || (isLossless ? 1 : 4);
    const qualityDesc = isHiRes ? 'Hi-Res Lossless' : (isLossless ? 'Lossless (Bit-Perfect)' : (isStudio ? '320kbps Studio Master' : 'High-Fidelity Opus 48kHz (Stream)'));

    document.getElementById('stat-source').textContent = sourceDisplay;
    document.getElementById('stat-priority-tier').textContent = `Priority Tier ${tierDisplay} (${qualityDesc})`;
    document.getElementById('stat-codec').textContent = (telem.codec && telem.codec !== 'NONE') ? telem.codec : (isLossless ? 'FLAC' : 'OPUS');
    document.getElementById('stat-samplerate').textContent = telem.sample_rate ? `${telem.sample_rate.toLocaleString()} Hz (${telem.sample_rate_khz} kHz)` : (isLossless ? '44,100 Hz' : '48,000 Hz');
    document.getElementById('stat-bitdepth').textContent = telem.bit_depth || (isLossless ? '16-bit / 24-bit' : '16-bit');
    document.getElementById('stat-bitrate').textContent = telem.bitrate_kbps ? `${telem.bitrate_kbps.toLocaleString()} kbps` : (isLossless ? 'Lossless VBR' : '~160 kbps');
    document.getElementById('stat-ao').textContent = telem.ao || 'PipeWire (Bit-Perfect)';
    document.getElementById('stat-channels').textContent = telem.channels || 'Stereo';

    // Populate resolver audit list only when track changes
    const auditList = document.getElementById('resolver-audit-list');
    const auditKey = track ? `${track.id || ''}::${track.video_id || ''}::${track.source_name || ''}` : '';
    if (auditList && track && track.chain_log && track.chain_log.length > 0 && this._lastAuditTrackKey !== auditKey) {
      this._lastAuditTrackKey = auditKey;
      auditList.innerHTML = '';
      track.chain_log.forEach(item => {
        const li = document.createElement('li');
        const matchIcon = item.matched ? '✓' : '•';
        li.textContent = `${item.name}: ${matchIcon} ${item.details || (item.matched ? 'Matched' : 'Skipped')}`;
        if (item.matched) {
          li.style.color = '#34c759';
          li.style.fontWeight = '600';
        } else {
          li.style.color = 'rgba(255, 255, 255, 0.45)';
        }
        auditList.appendChild(li);
      });
    }
  }

  toggleStats() {
    this.statsPopover.classList.toggle('active');
  }

  closeStats() {
    this.statsPopover.classList.remove('active');
  }

  toggleQueue() {
    this.queueDrawer.classList.toggle('active');
    this.btnToggleQueue.classList.toggle('active');
  }

  closeQueue() {
    this.queueDrawer.classList.remove('active');
    this.btnToggleQueue.classList.remove('active');
  }

  renderQueue(queue, currentIndex) {
    if (!this.queueList) return;
    const queueKey = `${currentIndex}:${(queue || []).map(t => (t.id || t.title || '')).join('|')}`;
    if (this._lastQueueKey === queueKey) return;
    this._lastQueueKey = queueKey;

    this.queueList.innerHTML = '';

    if (!queue.length) {
      this.queueList.innerHTML = '<p class="lyrics-placeholder" style="font-size:0.95rem;margin-top:40px;">Queue is empty.</p>';
      return;
    }

    let vibeHeaderRendered = false;

    queue.forEach((track, idx) => {
      // If this is the start of vibe-recommended tracks, show an infinity divider
      if (track.vibe_recommended && !vibeHeaderRendered) {
        vibeHeaderRendered = true;
        const divider = document.createElement('div');
        divider.className = 'queue-vibe-divider';
        divider.innerHTML = `
          <div class="vibe-divider-line"></div>
          <div class="vibe-divider-label">
            <span class="vibe-infinity">∞</span>
            <span>AUTOPLAY (SIMILAR VIBE)</span>
          </div>
          <div class="vibe-divider-line"></div>
        `;
        this.queueList.appendChild(divider);
      }

      const item = document.createElement('div');
      item.className = `queue-item ${idx === currentIndex ? 'active' : ''} ${track.vibe_recommended ? 'vibe-item' : ''}`;

      const coverSrc = track.cover_url || "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='40' height='40'%3E%3Crect width='40' height='40' fill='%231f242d'/%3E%3C/svg%3E";
      const safeTitle = this._escapeHtml(track.title || 'Unknown');
      const safeArtist = this._escapeHtml(track.artist || 'Unknown Artist');
      const safeCover = this._escapeHtml(coverSrc);

      item.innerHTML = `
        <img class="queue-item-thumb" src="${safeCover}" alt="thumb">
        <div class="queue-item-meta">
          <div class="queue-item-title">${safeTitle} ${track.vibe_recommended ? '<span class="vibe-tag">VIBE</span>' : ''}</div>
          <div class="queue-item-artist">${safeArtist}</div>
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          <button class="queue-item-add-pl" title="Add to Playlist" data-idx="${idx}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:14px;height:14px;"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
          </button>
          <button class="queue-item-remove" data-idx="${idx}">&times;</button>
        </div>
      `;

      const thumbImg = item.querySelector('.queue-item-thumb');
      if (thumbImg) {
        thumbImg.onerror = () => {
          thumbImg.onerror = null;
          thumbImg.src = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='40' height='40'%3E%3Crect width='40' height='40' fill='%231f242d'/%3E%3C/svg%3E";
        };
      }

      item.addEventListener('click', async (e) => {
        if (e.target.closest('.queue-item-remove')) {
          e.stopPropagation();
          await window.api.removeQueueItem(idx);
        } else if (e.target.closest('.queue-item-add-pl')) {
          e.stopPropagation();
          if (window.app) window.app.openAddToPlaylistModal(track);
        } else {
          const token = this.optimisticPlay(track);
          try {
            const res = await window.api.playTrack(track);
            if (this._optimisticSeq !== token) return;
            if (res && res.success) {
              if (res.track) {
                const prevState = this.currentState || {};
                const isSameAsPrev = prevState.current_track && this._isSameTrack(res.track, prevState.current_track);
                this.renderState({
                  ...prevState,
                  current_track: res.track,
                  playing: true,
                  paused: false,
                  idle: false,
                  telemetry: isSameAsPrev ? prevState.telemetry : {
                    codec: 'NONE',
                    sample_rate_khz: 0,
                    lossless: Boolean(res.track.is_lossless),
                    source: res.track.source_name || ''
                  }
                }, { force: true });
              } else {
                await this.fetchInitialState();
              }
            } else {
              this.revertOptimisticPlay(token);
              alert(res?.error || 'Could not resolve audio stream.');
            }
          } catch (err) {
            if (err?.name === 'AbortError' || this._optimisticSeq !== token) return;
            this.revertOptimisticPlay(token);
          }
        }
      });

      this.queueList.appendChild(item);
    });
  }

  async downloadCurrentTrack() {
    if (!this.currentTrack) return;
    this.btnDownloadCurrent.style.transform = 'scale(0.85)';
    setTimeout(() => this.btnDownloadCurrent.style.transform = '', 200);

    const res = await window.api.downloadTrack(this.currentTrack);
    if (res.success) {
      alert(`Downloading "${this.currentTrack.title}" with embedded artwork and tags in the background. It will be added to your Local Library automatically.`);
    } else {
      alert(res.message || 'Download error');
    }
  }

  async copyLinkWithFeedback(btn, link, promptMsg = 'Copy YouTube link:') {
    let copied = false;
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(link);
        copied = true;
      } catch (_) {}
    }
    if (!copied) {
      const ta = document.createElement('textarea');
      ta.value = link;
      ta.style.cssText = 'position:fixed;opacity:0;pointer-events:none;';
      document.body.appendChild(ta);
      ta.select();
      try { copied = document.execCommand('copy'); } catch (_) {}
      ta.remove();
    }
    if (copied && btn) {
      const prevTitle = btn.title;
      const prevColor = btn.style.color;
      btn.title = `Copied: ${link}`;
      btn.style.color = '#4ade80';
      setTimeout(() => {
        btn.title = prevTitle;
        btn.style.color = prevColor;
      }, 2200);
    } else if (!copied) {
      window.prompt(promptMsg, link);
    }
    return copied;
  }

  async toggleLikeCurrentTrack() {
    if (!this.currentTrack || !this.btnLikeCurrent) return;
    const btn = this.btnLikeCurrent;
    btn.style.transform = 'scale(0.85)';
    setTimeout(() => { btn.style.transform = ''; }, 180);

    try {
      const res = await window.api.toggleLike(this.currentTrack);
      if (res?.success) {
        btn.classList.toggle('liked', Boolean(res.liked));
        if (this.currentState) {
          this.currentState.liked = Boolean(res.liked);
        }
        window.app?.loadPlaylists?.();
        if (window.app?.currentView === 'playlist-detail' && window.app?.currentPlaylist?.id === 'liked-songs') {
          window.app.openPlaylistDetail('liked-songs');
        }
      }
    } catch (e) {
      console.error('[Player] Toggle like error:', e);
    }
  }

  async shareCurrentTrackYouTube() {
    if (!this.currentTrack || !this.btnShareYt) return;
    const btn = this.btnShareYt;
    btn.style.transform = 'scale(0.85)';
    setTimeout(() => { btn.style.transform = ''; }, 180);

    try {
      const res = await window.api.shareYouTubeLink(this.currentTrack);
      if (!res?.success || !res.watch_url) {
        alert(res?.error || 'Could not find a YouTube link for this track');
        return;
      }
      await this.copyLinkWithFeedback(btn, res.watch_url, 'Copy YouTube link for Discord:');
    } catch (e) {
      alert('Failed to fetch YouTube link');
    }
  }
}

window.player = new PlayerController();
