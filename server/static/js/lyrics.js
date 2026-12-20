// Apple Music Synced & Multi-Variety Lyrics Controller

class LyricsViewer {
  constructor() {
    this.overlay = document.getElementById('lyrics-overlay');
    this.container = document.getElementById('lyrics-scroll-container');
    this.linesWrapper = document.getElementById('lyrics-lines-wrapper');
    this.btnClose = document.getElementById('btn-close-lyrics');
    this.coverImg = document.getElementById('lyrics-artwork-img');
    this.titleEl = document.getElementById('lyrics-track-title');
    this.artistEl = document.getElementById('lyrics-track-artist');
    this.qualityPill = document.getElementById('lyrics-quality-pill');

    // Multi-Variety & Mode Controls
    this.varietyPicker = document.getElementById('lyrics-variety-picker');
    this.varietySelect = document.getElementById('lyrics-variety-select');
    this.btnModeSynced = document.getElementById('btn-lyrics-mode-synced');
    this.btnModePlain = document.getElementById('btn-lyrics-mode-plain');
    this.btnFontSm = document.getElementById('btn-lyrics-font-sm');
    this.btnFontMd = document.getElementById('btn-lyrics-font-md');
    this.btnFontLg = document.getElementById('btn-lyrics-font-lg');
    this.btnAlign = document.getElementById('btn-lyrics-align');
    this.btnSyncM2 = document.getElementById('btn-lyrics-sync-m2');
    this.btnSyncMinus = document.getElementById('btn-lyrics-sync-minus');
    this.btnSyncReset = document.getElementById('btn-lyrics-sync-reset');
    this.btnSyncPlus = document.getElementById('btn-lyrics-sync-plus');
    this.btnSyncP2 = document.getElementById('btn-lyrics-sync-p2');

    // State
    this.currentLyricsData = null;
    this.currentVariety = null;
    this.currentTrackKey = '';
    this.lyricOffset = 0;
    this.displayMode = localStorage.getItem('liquid_lyrics_mode') || 'synced'; // 'synced' or 'plain'
    this.fontSize = localStorage.getItem('liquid_lyrics_font_size') || 'default'; // 'compact', 'default', 'immersive'
    this.alignment = localStorage.getItem('liquid_lyrics_align') || 'left'; // 'left' or 'center'

    this.activeLineIdx = -1;
    this.isOpen = false;
    this.userScrolling = false;
    this.scrollTimeout = null;

    this.bindEvents();
    this.applyPreferences();
  }

  applyPreferences() {
    // Mode UI
    if (this.btnModeSynced && this.btnModePlain) {
      this.btnModeSynced.classList.toggle('active', this.displayMode === 'synced');
      this.btnModePlain.classList.toggle('active', this.displayMode === 'plain');
    }

    // Font size classes
    if (this.container) {
      this.container.classList.remove('lyrics-size-compact', 'lyrics-size-default', 'lyrics-size-immersive');
      this.container.classList.add(`lyrics-size-${this.fontSize}`);
    }
    if (this.btnFontSm && this.btnFontMd && this.btnFontLg) {
      this.btnFontSm.classList.toggle('active', this.fontSize === 'compact');
      this.btnFontMd.classList.toggle('active', this.fontSize === 'default');
      this.btnFontLg.classList.toggle('active', this.fontSize === 'immersive');
    }

    // Alignment classes
    if (this.container) {
      this.container.classList.remove('lyrics-align-left', 'lyrics-align-center');
      this.container.classList.add(`lyrics-align-${this.alignment}`);
    }
  }

  bindEvents() {
    if (this.btnClose) {
      this.btnClose.addEventListener('click', () => this.close());
    }

    if (this.container) {
      this.container.addEventListener('wheel', () => {
        if (this.displayMode === 'synced') {
          this.userScrolling = true;
          clearTimeout(this.scrollTimeout);
          this.scrollTimeout = setTimeout(() => {
            this.userScrolling = false;
          }, 3500);
        }
      });
    }

    // Variety Dropdown
    if (this.varietySelect) {
      this.varietySelect.addEventListener('change', (e) => {
        const selectedId = e.target.value;
        this.selectVarietyById(selectedId);
      });
    }

    // Mode Toggle
    if (this.btnModeSynced) {
      this.btnModeSynced.addEventListener('click', () => {
        this.displayMode = 'synced';
        localStorage.setItem('liquid_lyrics_mode', 'synced');
        this.applyPreferences();
        this.renderLyrics();
      });
    }

    if (this.btnModePlain) {
      this.btnModePlain.addEventListener('click', () => {
        this.displayMode = 'plain';
        localStorage.setItem('liquid_lyrics_mode', 'plain');
        this.applyPreferences();
        this.renderLyrics();
      });
    }

    // Font Size
    if (this.btnFontSm) {
      this.btnFontSm.addEventListener('click', () => {
        this.fontSize = 'compact';
        localStorage.setItem('liquid_lyrics_font_size', 'compact');
        this.applyPreferences();
      });
    }
    if (this.btnFontMd) {
      this.btnFontMd.addEventListener('click', () => {
        this.fontSize = 'default';
        localStorage.setItem('liquid_lyrics_font_size', 'default');
        this.applyPreferences();
      });
    }
    if (this.btnFontLg) {
      this.btnFontLg.addEventListener('click', () => {
        this.fontSize = 'immersive';
        localStorage.setItem('liquid_lyrics_font_size', 'immersive');
        this.applyPreferences();
      });
    }

    // Alignment
    if (this.btnAlign) {
      this.btnAlign.addEventListener('click', () => {
        this.alignment = this.alignment === 'left' ? 'center' : 'left';
        localStorage.setItem('liquid_lyrics_align', this.alignment);
        this.applyPreferences();
      });
    }

    const updateOffset = (delta, reset = false) => {
      this.lyricOffset = reset ? 0 : Math.round(((this.lyricOffset || 0) + delta) * 10) / 10;
      if (this.currentTrackKey) {
        localStorage.setItem(`liquid_lyric_offset::${this.currentTrackKey}`, String(this.lyricOffset));
      }
      if (this.btnSyncReset) {
        this.btnSyncReset.textContent = `${this.lyricOffset >= 0 && this.lyricOffset > 0 ? '+' : ''}${this.lyricOffset.toFixed(1)}s`;
      }
      this.updateTime(window.player?.currentState?.time_pos || 0);
    };
    this.btnSyncM2?.addEventListener('click', () => updateOffset(-2.0));
    this.btnSyncMinus?.addEventListener('click', () => updateOffset(-0.5));
    this.btnSyncReset?.addEventListener('click', () => updateOffset(0, true));
    this.btnSyncPlus?.addEventListener('click', () => updateOffset(0.5));
    this.btnSyncP2?.addEventListener('click', () => updateOffset(2.0));
  }

  toggle() {
    if (this.isOpen) {
      this.close();
    } else {
      this.open();
    }
  }

  open() {
    this.isOpen = true;
    this.overlay.classList.add('active');
    const toggleBtn = document.getElementById('btn-toggle-lyrics');
    if (toggleBtn) toggleBtn.classList.add('active');
    if (this.displayMode === 'synced') {
      this.scrollActiveLineIntoView();
    }
    if (window.player?.currentState) {
      window.player.syncVideoState(window.player.currentState);
    }
  }

  close() {
    this.isOpen = false;
    this.overlay.classList.remove('active', 'video-theater', 'cinema-idle');
    document.body.classList.remove('video-stage-open');
    const toggleBtn = document.getElementById('btn-toggle-lyrics');
    if (toggleBtn) toggleBtn.classList.remove('active');
    if (window.player) {
      window.player.setFullscreen(false);
      window.player.setTheaterMode(false);
      if (window.player.videoEl && !window.player.videoEl.paused) {
        window.player.videoEl.pause();
      }
    } else if (document.fullscreenElement === this.overlay && document.exitFullscreen) {
      document.exitFullscreen().catch(() => {});
    }
  }

  async loadLyricsForTrack(track) {
    if (!track) return;
    this.currentTrackKey = String(track.id || `${track.artist || ''}::${track.title || ''}`).toLowerCase();
    this.lyricOffset = parseFloat(localStorage.getItem(`liquid_lyric_offset::${this.currentTrackKey}`) || '0') || 0;
    if (this.btnSyncReset) {
      this.btnSyncReset.textContent = `${this.lyricOffset > 0 ? '+' : ''}${this.lyricOffset.toFixed(1)}s`;
    }
    const fallbackCover = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='200' height='200'%3E%3Crect width='200' height='200' fill='%231f242d'/%3E%3C/svg%3E";
    this.titleEl.textContent = track.title || 'Unknown Title';
    this.artistEl.textContent = track.artist || 'Unknown Artist';
    if (track.cover_url) {
      this.coverImg.crossOrigin = 'Anonymous';
      this.coverImg.onerror = () => {
        if (this.coverImg.crossOrigin) {
          this.coverImg.removeAttribute('crossorigin');
          this.coverImg.src = track.cover_url;
        } else {
          this.coverImg.onerror = null;
          this.coverImg.src = fallbackCover;
        }
      };
      this.coverImg.onload = () => {
        if (window.visualizer) window.visualizer.updateColorsFromImage(this.coverImg);
      };
      this.coverImg.src = track.cover_url;
    } else {
      this.coverImg.removeAttribute('crossorigin');
      this.coverImg.src = fallbackCover;
    }

    // Sync quality badge
    this.updateQualityBadge(track);

    this.linesWrapper.innerHTML = '<p class="lyrics-placeholder">Searching lyrics databases...</p>';
    this.activeLineIdx = -1;
    const loadToken = (this._lyricsLoadToken = (this._lyricsLoadToken || 0) + 1);

    try {
      const data = await window.api.getLyrics(
        track.title,
        track.artist,
        track.album || '',
        track.duration || 0,
        track.path || ''
      );
      if (this._lyricsLoadToken !== loadToken) return;
      this.currentLyricsData = data;
      this.setupVarieties(data);
      this.renderLyrics();
    } catch (e) {
      if (this._lyricsLoadToken !== loadToken) return;
      console.error('[Lyrics] Fetch error:', e);
      this.linesWrapper.innerHTML = '<p class="lyrics-placeholder">Could not retrieve lyrics.</p>';
    }
  }

  updateQualityBadge(track) {
    if (!this.qualityPill || !track) return;
    const isHiRes = track.extra_meta?.quality_tier === 'Hi-Res Lossless';
    const isLossless = track.is_lossless;
    const isStudio = Boolean(track.source_name?.includes('Saavn') || track.source_name?.includes('Studio'));

    if (isHiRes) {
      this.qualityPill.textContent = 'HI-RES LOSSLESS';
      this.qualityPill.className = 'quality-badge badge-hires';
    } else if (isLossless) {
      this.qualityPill.textContent = 'LOSSLESS';
      this.qualityPill.className = 'quality-badge badge-lossless';
    } else if (isStudio) {
      this.qualityPill.textContent = '320k STUDIO';
      this.qualityPill.className = 'quality-badge badge-hires';
    } else {
      this.qualityPill.textContent = (track.source_name || 'ONLINE STREAM').toUpperCase();
      this.qualityPill.className = 'quality-badge badge-stream';
    }
  }

  setupVarieties(data) {
    if (!this.varietyPicker || !this.varietySelect) return;

    const varieties = data.varieties || [];
    if (varieties.length > 1) {
      this.varietyPicker.style.display = 'flex';
      this.varietySelect.innerHTML = '';
      varieties.forEach((v) => {
        const opt = document.createElement('option');
        opt.value = v.id;
        opt.textContent = v.label;
        this.varietySelect.appendChild(opt);
      });

      // Default to active variety
      const activeId = data.active_variety_id || varieties[0].id;
      this.varietySelect.value = activeId;
      this.currentVariety = varieties.find(v => v.id === activeId) || varieties[0];
    } else {
      this.varietyPicker.style.display = 'none';
      this.currentVariety = varieties.length ? varieties[0] : data;
    }
  }

  selectVarietyById(id) {
    if (!this.currentLyricsData || !this.currentLyricsData.varieties) return;
    const found = this.currentLyricsData.varieties.find(v => v.id === id);
    if (found) {
      this.currentVariety = found;
      // Auto-switch mode if variety is exclusively plain
      if (found.type === 'plain' && this.displayMode === 'synced' && (!found.lines || !found.lines.length)) {
        this.displayMode = 'plain';
        this.applyPreferences();
      } else if (found.type === 'synced' && found.lines && found.lines.length) {
        this.displayMode = 'synced';
        this.applyPreferences();
      }
      this.renderLyrics();
    }
  }

  renderLyrics() {
    const active = this.currentVariety || this.currentLyricsData;
    if (!active) return;

    if (active.instrumental) {
      this.linesWrapper.innerHTML = '<p class="lyrics-placeholder">♪ Instrumental Piece - No Lyrics ♪</p>';
      return;
    }

    const hasSyncedLines = active.lines && active.lines.length > 0;

    // Mode 1: Synced Karaoke Flow
    if (this.displayMode === 'synced' && hasSyncedLines) {
      this.linesWrapper.className = 'lyrics-lines';
      this.linesWrapper.innerHTML = '';

      active.lines.forEach((line, idx) => {
        const div = document.createElement('div');
        div.className = 'lyric-line';
        div.textContent = line.text || '♪';
        div.dataset.time = line.time;
        div.dataset.idx = idx;

        div.addEventListener('click', () => {
          window.api.seek(line.time);
        });

        this.linesWrapper.appendChild(div);
      });

      this.activeLineIdx = -1;
      const curPos = window.player?.currentState?.time_pos || 0;
      if (curPos > 0) {
        this.updateTime(curPos);
      } else {
        this.scrollActiveLineIntoView();
      }
      return;
    }

    // Mode 2: Static Reading Sheet (Full Text)
    const plainText = active.plain || (hasSyncedLines ? active.lines.map(l => l.text).join('\n') : '');
    if (plainText && plainText.trim()) {
      this.linesWrapper.className = 'reading-sheet';
      this.linesWrapper.innerHTML = '';

      // Split into stanzas by double newline
      const stanzas = plainText.split(/\n\s*\n/);
      stanzas.forEach((stanza) => {
        const p = document.createElement('p');
        p.className = 'reading-paragraph';
        p.textContent = stanza.trim();
        this.linesWrapper.appendChild(p);
      });
      return;
    }

    this.linesWrapper.innerHTML = '<p class="lyrics-placeholder">No lyrics available for this track.</p>';
  }

  updateTime(timePos) {
    if (!this.isOpen || this.displayMode !== 'synced') return;
    if (window.player?.videoMode && !window.player?.videoLyricsVisible) return;

    const active = this.currentVariety || this.currentLyricsData;
    if (!active || !active.lines || !active.lines.length) return;

    // In Video Mode, lock lyrics to the visible video frame clock when available
    let baseTime = Number(timePos || 0);
    if (window.player?.videoMode && window.player?.videoEl && window.player.videoEl.readyState >= 2) {
      baseTime = Number(window.player.videoEl.currentTime || baseTime);
    }
    const effectiveTime = Math.max(0, baseTime + (this.lyricOffset || 0));

    const lines = active.lines;
    let currentIdx = -1;

    for (let i = 0; i < lines.length; i++) {
      if (effectiveTime >= lines[i].time) {
        currentIdx = i;
      } else {
        break;
      }
    }

    if (currentIdx !== this.activeLineIdx) {
      this.activeLineIdx = currentIdx;

      // Update DOM classes
      const lineElements = this.linesWrapper.querySelectorAll('.lyric-line');
      lineElements.forEach((el, idx) => {
        if (idx === currentIdx) {
          el.classList.add('active');
        } else {
          el.classList.remove('active');
        }
      });

      if (!this.userScrolling) {
        this.scrollActiveLineIntoView();
      }
    }
  }

  scrollActiveLineIntoView() {
    if (this.activeLineIdx < 0 || !this.container) return;
    const activeEl = this.linesWrapper.querySelector(`.lyric-line[data-idx="${this.activeLineIdx}"]`);
    if (activeEl) {
      const containerHeight = this.container.clientHeight;
      const elTop = activeEl.offsetTop;
      const elHeight = activeEl.clientHeight;
      const targetScroll = elTop - (containerHeight / 2) + (elHeight / 2);

      this.container.scrollTo({
        top: Math.max(0, targetScroll),
        behavior: 'smooth'
      });
    }
  }
}

window.lyricsViewer = new LyricsViewer();
