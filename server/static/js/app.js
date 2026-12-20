// Main Liquid Audio App Coordinator

class LiquidApp {
  constructor() {
    this.currentView = 'home';
    this.searchResults = { local: [], online: [], subsonic: [], playlists: [] };
    this.searchFilter = 'all';
    this.playlists = [];
    this.currentPlaylist = null;
    this.trackToAddToPlaylist = null;
    this._playSeq = 0;
    this.defaultCoverSvg = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Crect width='180' height='180' fill='%231f242d'/%3E%3C/svg%3E";

    try { this.initNavigation(); } catch (e) { console.error('[App] initNavigation error:', e); }
    try { this.initSearch(); } catch (e) { console.error('[App] initSearch error:', e); }
    try { this.initHome(); } catch (e) { console.error('[App] initHome error:', e); }
    try { this.initPlaylists(); } catch (e) { console.error('[App] initPlaylists error:', e); }
    try { this.initHistory(); } catch (e) { console.error('[App] initHistory error:', e); }
    try { this.initLibrary(); } catch (e) { console.error('[App] initLibrary error:', e); }
    try { this.initSettings(); } catch (e) { console.error('[App] initSettings error:', e); }
    try { this.initImporter(); } catch (e) { console.error('[App] initImporter error:', e); }
  }

  escapeHtml(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  attachCoverFallback(imgEl) {
    if (!imgEl) return;
    imgEl.onerror = () => {
      imgEl.onerror = null;
      imgEl.src = this.defaultCoverSvg;
    };
  }

  async _applyPlayResponse(res) {
    if (res?.track) {
      const prevState = window.player?.currentState || {};
      const isSameAsPrev = prevState.current_track && window.player?._isSameTrack?.(res.track, prevState.current_track);
      window.player?.renderState({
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
      await window.player?.fetchInitialState();
    }
  }

  async playSingleTrack(track) {
    if (!track) return;
    const seq = (this._playSeq = (this._playSeq || 0) + 1);
    const optToken = window.player?.optimisticPlay(track);
    try {
      const res = await window.api.playTrack(track);
      if (seq !== this._playSeq) return;
      if (res && res.success) {
        await this._applyPlayResponse(res);
      } else {
        window.player?.revertOptimisticPlay(optToken);
        alert(res?.error || 'Could not resolve audio stream.');
      }
    } catch (e) {
      if (e?.name === 'AbortError' || seq !== this._playSeq) return;
      window.player?.revertOptimisticPlay(optToken);
      console.error('[App] Play error:', e);
    }
  }

  initNavigation() {
    const navItems = document.querySelectorAll('.sidebar-nav .nav-item[data-view]');
    navItems.forEach(item => {
      item.addEventListener('click', (e) => {
        e.preventDefault();
        const view = item.dataset.view;
        this.switchView(view);
      });
    });

    document.getElementById('btn-see-all-history')?.addEventListener('click', () => {
      this.switchView('history');
    });

    document.getElementById('btn-hero-play')?.addEventListener('click', () => {
      const firstCard = document.querySelector('#home-jump-back-in-grid .music-card, #home-trending-grid .music-card');
      if (firstCard) firstCard.click();
    });

    document.getElementById('btn-hero-explore')?.addEventListener('click', () => {
      this.switchView('explore');
    });

    document.getElementById('btn-view-all-playlists')?.addEventListener('click', () => {
      this.switchView('playlists');
    });

    document.getElementById('btn-back-to-playlists')?.addEventListener('click', () => {
      if (this.previousView) {
        this.switchView(this.previousView);
      } else {
        this.switchView('playlists');
      }
    });

    // Bind Explore genre pills once (never inside initHome which runs on every Home visit)
    document.querySelectorAll('.genre-pill').forEach(pill => {
      pill.addEventListener('click', () => {
        const genre = pill.dataset.genre;
        const searchInput = document.getElementById('global-search-input');
        if (searchInput) searchInput.value = genre;
        const clearBtn = document.getElementById('btn-clear-search');
        if (clearBtn) clearBtn.style.display = 'block';
        this.switchView('search');
        this.performSearch(genre);
      });
    });
  }

  switchView(viewName) {
    if (this.currentView && this.currentView !== viewName && viewName === 'playlist-detail') {
      this.previousView = this.currentView;
    }
    this.currentView = viewName;

    // Update back button text if in detail view
    const backText = document.getElementById('btn-back-text');
    if (backText && this.previousView) {
      const prevCapitalized = this.previousView.charAt(0).toUpperCase() + this.previousView.slice(1);
      backText.textContent = `Back to ${prevCapitalized}`;
    } else if (backText) {
      backText.textContent = 'Back';
    }
    document.querySelectorAll('.sidebar-nav .nav-item').forEach(item => {
      if (item.dataset.view === viewName) {
        item.classList.add('active');
      } else {
        item.classList.remove('active');
      }
    });

    document.querySelectorAll('.app-view').forEach(view => {
      view.classList.remove('active');
    });

    const targetView = document.getElementById(`view-${viewName}`);
    if (targetView) targetView.classList.add('active');

    if (viewName === 'playlists') {
      this.loadPlaylists();
    } else if (viewName === 'library') {
      this.loadLocalLibrary();
    } else if (viewName === 'history') {
      this.loadHistory();
    } else if (viewName === 'settings') {
      this.loadSettings();
    } else if (viewName === 'home') {
      this.initHome();
    }
  }

  async initHome() {
    const grid = document.getElementById('home-trending-grid');
    const exploreGrid = document.getElementById('explore-grid');
    const jumpSection = document.getElementById('section-jump-back-in');
    const jumpGrid = document.getElementById('home-jump-back-in-grid');
    const heavySection = document.getElementById('section-heavy-rotation');
    const heavyGrid = document.getElementById('home-heavy-rotation-grid');
    const madeSection = document.getElementById('section-made-for-you');
    const madeGrid = document.getElementById('home-made-for-you-grid');
    const madeTitle = document.getElementById('home-made-for-you-title');
    const historyBadge = document.getElementById('history-count-badge');

    try {
      const data = await window.api.getHome();

      // 1. Jump Back In (Recently Played)
      const recent = data.recently_played || [];
      if (historyBadge) historyBadge.textContent = recent.length;
      if (jumpSection && jumpGrid) {
        if (recent.length > 0) {
          jumpSection.style.display = 'block';
          jumpGrid.innerHTML = '';
          recent.slice(0, 8).forEach(song => {
            jumpGrid.appendChild(this.createMusicCard(song));
          });
        } else {
          jumpSection.style.display = 'none';
        }
      }

      // 2. In Heavy Rotation (Most Played Tracks)
      const heavy = data.heavy_rotation || [];
      if (heavySection && heavyGrid) {
        if (heavy.length > 0 && heavy[0].play_count >= 2) {
          heavySection.style.display = 'block';
          heavyGrid.innerHTML = '';
          heavy.slice(0, 8).forEach(song => {
            heavyGrid.appendChild(this.createMusicCard(song));
          });
        } else {
          heavySection.style.display = 'none';
        }
      }

      // 3. Made For You (Vibe / Artist recommendations)
      const madeForYou = data.made_for_you || [];
      if (madeSection && madeGrid) {
        if (madeForYou.length > 0) {
          madeSection.style.display = 'block';
          if (madeTitle && data.made_for_you_title) madeTitle.textContent = data.made_for_you_title;
          madeGrid.innerHTML = '';
          madeForYou.slice(0, 8).forEach(song => {
            madeGrid.appendChild(this.createMusicCard(song));
          });
        } else {
          madeSection.style.display = 'none';
        }
      }

      // 4. Trending & Charts
      const songs = data.trending || [];
      if (grid) grid.innerHTML = '';
      if (exploreGrid) exploreGrid.innerHTML = '';

      songs.forEach(song => {
        if (grid) grid.appendChild(this.createMusicCard(song));
        if (exploreGrid) exploreGrid.appendChild(this.createMusicCard(song));
      });
    } catch (e) {
      if (grid) grid.innerHTML = '<p class="lyrics-placeholder">Connect to internet to load trending charts.</p>';
    }
  }

  createMusicCard(track) {
    const isArtist = track.type === 'artist';
    const isAlbum = track.type === 'album';

    const card = document.createElement('div');
    card.className = `music-card ${track.direct_url_match ? 'exact-match-card' : ''} ${isArtist ? 'artist-card' : ''}`;

    const coverSrc = track.cover_url || this.defaultCoverSvg;
    const rawTitle = track.title || track.artist || 'Unknown';
    const rawArtist = track.artist || (isArtist ? 'Artist' : 'Unknown Artist');

    let badgeHtml = '';
    if (track.direct_url_match) {
      badgeHtml = '<span class="direct-match-badge">EXACT URL MATCH</span>';
    } else if (isArtist) {
      badgeHtml = '<span class="artist-tag-badge">ARTIST</span>';
    } else if (isAlbum) {
      badgeHtml = '<span class="album-tag-badge">ALBUM</span>';
    }

    card.innerHTML = `
      <div class="card-cover-wrap">
        <img class="card-cover" src="${this.escapeHtml(coverSrc)}" alt="cover" loading="lazy">
        ${badgeHtml}
        ${!isArtist && !isAlbum ? `
        <button class="card-add-btn card-like-btn" title="Like Song (Save to Liked Songs)">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"></path></svg>
        </button>` : ''}
        ${!isArtist ? `
        <button class="card-add-btn" title="Add to Playlist">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
        </button>` : ''}
        <div class="card-play-overlay" title="${isArtist ? 'Play Top Songs' : (isAlbum ? 'Play Album' : 'Play Track')}">
          <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
        </div>
      </div>
      <div class="card-title" title="${this.escapeHtml(rawTitle)}">${this.escapeHtml(rawTitle)}</div>
      <div class="card-artist" title="${this.escapeHtml(rawArtist)}">${this.escapeHtml(rawArtist)}</div>
    `;

    this.attachCoverFallback(card.querySelector('.card-cover'));

    card.querySelector('.card-like-btn')?.addEventListener('click', async (e) => {
      e.stopPropagation();
      const btn = e.currentTarget;
      try {
        const res = await window.api.toggleLike(track);
        if (res?.success) {
          btn.classList.toggle('liked', Boolean(res.liked));
          this.loadPlaylists();
        }
      } catch (_) {}
    });

    card.querySelector('.card-add-btn:not(.card-like-btn)')?.addEventListener('click', (e) => {
      e.stopPropagation();
      this.openAddToPlaylistModal(track);
    });

    const playOverlay = card.querySelector('.card-play-overlay');
    playOverlay?.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (isArtist) {
        await this.playArtist(track);
      } else if (isAlbum) {
        await this.playAlbum(track);
      } else {
        await this.playSingleTrack(track);
      }
    });

    card.addEventListener('click', async () => {
      if (isArtist) {
        this.openArtistDetail(track);
      } else if (isAlbum) {
        this.openAlbumDetail(track);
      } else {
        await this.playSingleTrack(track);
      }
    });

    return card;
  }

  // ==========================================
  // PLAYLIST MANAGEMENT
  // ==========================================
  initPlaylists() {
    // 1. Create Playlist Modal Triggers
    const createModal = document.getElementById('modal-create-playlist');
    document.getElementById('btn-open-create-playlist')?.addEventListener('click', () => {
      createModal.classList.add('active');
      document.getElementById('new-playlist-name').value = '';
      document.getElementById('new-playlist-desc').value = '';
      document.getElementById('new-playlist-name').focus();
    });

    document.getElementById('btn-close-create-playlist')?.addEventListener('click', () => {
      createModal.classList.remove('active');
    });
    document.getElementById('btn-cancel-create-playlist')?.addEventListener('click', () => {
      createModal.classList.remove('active');
    });

    document.getElementById('btn-submit-create-playlist')?.addEventListener('click', async () => {
      const name = document.getElementById('new-playlist-name').value.trim();
      const desc = document.getElementById('new-playlist-desc').value.trim();
      if (!name) {
        alert('Please enter a playlist name.');
        return;
      }
      const res = await window.api.createPlaylist(name, desc);
      createModal.classList.remove('active');
      await this.loadPlaylists();
      if (res && res.id) {
        this.openPlaylistDetail(res.id);
      }
    });

    // 2. Save Queue as Playlist Modal Triggers
    const queueSaveModal = document.getElementById('modal-save-queue-playlist');
    const openQueueSave = () => {
      const q = window.player?.currentState?.queue || [];
      if (!q.length) {
        alert('Playback queue is currently empty. Play or queue songs first to make a playlist from it!');
        return;
      }
      document.getElementById('save-queue-modal-desc').innerHTML = `Save all <strong>${q.length} tracks</strong> from your active playback queue into a new playlist.`;
      document.getElementById('queue-playlist-name').value = `My Queue Mix (${new Date().toLocaleDateString()})`;
      queueSaveModal.classList.add('active');
      document.getElementById('queue-playlist-name').focus();
    };

    document.getElementById('btn-save-queue-as-playlist')?.addEventListener('click', openQueueSave);
    document.getElementById('btn-save-queue-playlist')?.addEventListener('click', openQueueSave);
    document.getElementById('btn-share-liked-playlist')?.addEventListener('click', (e) => {
      this.sharePlaylistYouTubeLink('liked-songs', e.currentTarget);
    });

    document.getElementById('btn-close-queue-save-modal')?.addEventListener('click', () => {
      queueSaveModal.classList.remove('active');
    });
    document.getElementById('btn-cancel-queue-save-modal')?.addEventListener('click', () => {
      queueSaveModal.classList.remove('active');
    });

    document.getElementById('btn-submit-save-queue')?.addEventListener('click', async () => {
      const name = document.getElementById('queue-playlist-name').value.trim();
      if (!name) return;
      const res = await window.api.createPlaylistFromQueue(name);
      queueSaveModal.classList.remove('active');
      if (res && res.success) {
        await this.loadPlaylists();
        this.switchView('playlists');
        if (res.playlist?.id) {
          this.openPlaylistDetail(res.playlist.id);
        }
      } else {
        alert(res.error || 'Failed to save queue as playlist.');
      }
    });

    // 3. Add to Playlist Modal Triggers
    const addModal = document.getElementById('modal-add-to-playlist');
    document.getElementById('btn-close-add-modal')?.addEventListener('click', () => {
      addModal.classList.remove('active');
    });
    document.getElementById('btn-cancel-add-modal')?.addEventListener('click', () => {
      addModal.classList.remove('active');
    });

    document.getElementById('btn-add-modal-new-pl')?.addEventListener('click', (e) => {
      e.preventDefault();
      addModal.classList.remove('active');
      createModal.classList.add('active');
      document.getElementById('new-playlist-name').value = '';
      document.getElementById('new-playlist-name').focus();
    });

    document.getElementById('btn-submit-add-track')?.addEventListener('click', async () => {
      const select = document.getElementById('add-to-playlist-select');
      const playlistId = select.value;
      if (!playlistId || !this.trackToAddToPlaylist) return;

      const res = await window.api.addTracksToPlaylist(playlistId, [this.trackToAddToPlaylist]);
      addModal.classList.remove('active');
      if (res && !res.error) {
        alert(`Added "${this.trackToAddToPlaylist.title}" to "${res.name}"!`);
        this.loadPlaylists();
        if (this.currentPlaylist && this.currentPlaylist.id === playlistId) {
          this.openPlaylistDetail(playlistId);
        }
      } else {
        alert(res?.error || 'Failed to add track.');
      }
    });

    this.loadPlaylists();
  }

  async loadPlaylists() {
    try {
      const playlists = await window.api.getPlaylists();
      this.playlists = Array.isArray(playlists) ? playlists : [];

      // Update badge
      const badge = document.getElementById('playlists-count-badge');
      if (badge) badge.textContent = this.playlists.length;

      // Populate Playlists View Grid
      const grid = document.getElementById('playlists-grid');
      if (grid) {
        grid.innerHTML = '';
        if (!this.playlists.length) {
          grid.innerHTML = '<p class="lyrics-placeholder" style="grid-column: 1/-1;">No playlists yet. Click "+ New Playlist" to create your first mix!</p>';
        } else {
          this.playlists.forEach(pl => {
            grid.appendChild(this.createPlaylistCard(pl));
          });
        }
      }

      // Populate Home Featured Playlists
      const homePlGrid = document.getElementById('home-playlists-grid');
      if (homePlGrid) {
        homePlGrid.innerHTML = '';
        this.playlists.slice(0, 4).forEach(pl => {
          homePlGrid.appendChild(this.createPlaylistCard(pl));
        });
      }

      // Populate Explore Playlists
      const explorePlGrid = document.getElementById('explore-playlists-grid');
      if (explorePlGrid) {
        explorePlGrid.innerHTML = '';
        this.playlists.forEach(pl => {
          explorePlGrid.appendChild(this.createPlaylistCard(pl));
        });
      }
    } catch (e) {
      console.error('[Playlists] Load error:', e);
    }
  }

  createPlaylistCard(playlist) {
    const card = document.createElement('div');
    card.className = 'music-card playlist-card';

    const coverSrc = playlist.cover_url || "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80";
    const trackCount = playlist.track_count || (playlist.tracks ? playlist.tracks.length : 0);

    card.innerHTML = `
      <div class="playlist-card-cover-wrap">
        <img src="${this.escapeHtml(coverSrc)}" alt="cover" loading="lazy">
        <span class="playlist-badge">${trackCount} TRACKS</span>
        <div class="card-play-overlay">
          <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
        </div>
      </div>
      <div class="card-title" title="${this.escapeHtml(playlist.name)}">${this.escapeHtml(playlist.name)}</div>
      <div class="card-artist">${this.escapeHtml(playlist.description || `${trackCount} tracks`)}</div>
    `;

    this.attachCoverFallback(card.querySelector('img'));

    // Click play overlay -> Play All immediately
    card.querySelector('.card-play-overlay')?.addEventListener('click', async (e) => {
      e.stopPropagation();
      const full = await window.api.getPlaylist(playlist.id);
      if (full && full.tracks && full.tracks.length > 0) {
        window.api.playAll(full.tracks, 0);
      } else {
        alert('This playlist is empty. Add songs to it first!');
      }
    });

    // Click card body -> Open Detail View
    card.addEventListener('click', () => {
      this.openPlaylistDetail(playlist.id);
    });

    return card;
  }

  async sharePlaylistYouTubeLink(playlistId, btn = null) {
    if (btn) {
      btn.disabled = true;
      btn.dataset.prevText = btn.innerHTML;
    }
    try {
      const res = await window.api.sharePlaylistYouTube(playlistId);
      if (!res?.success || !res.url) {
        alert(res?.error || 'Could not generate a shareable YouTube playlist link');
        return;
      }
      const copied = await window.player?.copyLinkWithFeedback(btn, res.url, 'Copy YouTube playlist link to share:');
      if (copied && btn) {
        btn.textContent = `Copied (${res.track_count} tracks)!`;
        setTimeout(() => {
          if (btn.dataset.prevText) btn.innerHTML = btn.dataset.prevText;
        }, 2200);
      }
    } catch (e) {
      alert('Failed to generate shareable playlist link');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  _setDetailHeader({ tag, isArtist = false, title, desc, meta, coverUrl, allowDelete = false, onDelete = null, allowShare = false, onShare = null }) {
    this.switchView('playlist-detail');

    const fallback = "https://images.unsplash.com/photo-1511671782779-c97d3d27a1d4?w=500&q=80";
    const coverElem = document.getElementById('playlist-detail-cover');
    const coverWrap = coverElem?.closest('.playlist-hero-cover-wrap');
    if (coverWrap) {
      coverWrap.classList.toggle('artist-hero-wrap', isArtist);
    }
    if (coverElem) {
      this.attachCoverFallback(coverElem);
      coverElem.src = coverUrl || fallback;
    }

    const tagElem = document.getElementById('playlist-detail-tag');
    if (tagElem) tagElem.textContent = tag || 'PLAYLIST';

    document.getElementById('playlist-detail-title').textContent = title || 'Untitled';
    document.getElementById('playlist-detail-desc').textContent = desc || '';
    document.getElementById('playlist-detail-meta').textContent = meta || '';

    const btnShare = document.getElementById('btn-playlist-share-yt');
    if (btnShare) {
      const newShare = btnShare.cloneNode(true);
      newShare.style.display = allowShare ? 'inline-flex' : 'none';
      btnShare.parentNode.replaceChild(newShare, btnShare);
      if (allowShare && onShare) {
        newShare.addEventListener('click', () => onShare(newShare));
      }
    }

    const btnDelete = document.getElementById('btn-playlist-delete');
    if (btnDelete) {
      const newDelete = btnDelete.cloneNode(true);
      newDelete.style.display = allowDelete ? 'inline-flex' : 'none';
      btnDelete.parentNode.replaceChild(newDelete, btnDelete);
      if (allowDelete && onDelete) {
        newDelete.addEventListener('click', onDelete);
      }
    }
  }

  _renderDetailTracks({ tracks, emptyMsg, albumFallback = 'Single', playlistId = null }) {
    const btnPlayAll = document.getElementById('btn-playlist-play-all');
    const btnShuffle = document.getElementById('btn-playlist-shuffle');

    const newPlayAll = btnPlayAll.cloneNode(true);
    btnPlayAll.parentNode.replaceChild(newPlayAll, btnPlayAll);
    const newShuffle = btnShuffle.cloneNode(true);
    btnShuffle.parentNode.replaceChild(newShuffle, btnShuffle);

    newPlayAll.addEventListener('click', () => {
      if (!tracks.length) {
        alert('No playable songs in this collection.');
        return;
      }
      window.api.playAll(tracks, 0);
    });

    newShuffle.addEventListener('click', () => {
      if (!tracks.length) return;
      const shuffled = [...tracks].sort(() => Math.random() - 0.5);
      window.api.playAll(shuffled, 0);
    });

    const tbody = document.getElementById('playlist-tracks-tbody');
    tbody.innerHTML = '';

    if (!tracks.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text-muted)">${this.escapeHtml(emptyMsg || 'No tracks found.')}</td></tr>`;
      return;
    }

    tracks.forEach((track, idx) => {
      const tr = document.createElement('tr');
      tr.className = 'track-row';
      const durationStr = this.formatDuration(track.duration);
      const isLossless = track.is_lossless;
      const qualityText = isLossless ? 'FLAC LOSSLESS' : (track.source?.includes('saavn') ? '320k STUDIO' : 'HIGH RES');

      const secondaryBtnHtml = playlistId
        ? `<button class="track-action-btn btn-remove-track" title="Remove from Playlist">
             <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
           </button>`
        : `<button class="track-action-btn btn-add-pl-track" title="Add to Playlist">
             <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
           </button>`;

      tr.innerHTML = `
        <td>${idx + 1}</td>
        <td>
          <div style="font-weight:600;color:var(--text-primary);">${this.escapeHtml(track.title || 'Unknown Title')}</div>
          <div style="font-size:0.8rem;color:var(--text-secondary);">${this.escapeHtml(track.artist || 'Unknown Artist')}</div>
        </td>
        <td>${this.escapeHtml(track.album || albumFallback)}</td>
        <td><span class="codec-badge ${isLossless ? 'flac' : ''}">${qualityText}</span></td>
        <td>${durationStr === '—' ? '0:00' : durationStr}</td>
        <td>
          <div style="display:flex;gap:6px;">
            <button class="track-action-btn btn-play-track" title="Play">
              <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
            </button>
            ${secondaryBtnHtml}
          </div>
        </td>
      `;

      tr.querySelector('.btn-play-track')?.addEventListener('click', (e) => {
        e.stopPropagation();
        window.api.playAll(tracks, idx);
      });

      tr.querySelector('.btn-remove-track')?.addEventListener('click', async (e) => {
        e.stopPropagation();
        await window.api.removeTrackFromPlaylist(playlistId, idx);
        this.openPlaylistDetail(playlistId);
      });

      tr.querySelector('.btn-add-pl-track')?.addEventListener('click', (e) => {
        e.stopPropagation();
        this.openAddToPlaylistModal(track);
      });

      tr.addEventListener('click', () => {
        window.api.playAll(tracks, idx);
      });

      tbody.appendChild(tr);
    });
  }

  async openPlaylistDetail(playlistId) {
    try {
      const playlist = await window.api.getPlaylist(playlistId);
      if (!playlist || playlist.error) {
        alert('Playlist not found');
        return;
      }

      this.currentPlaylist = playlist;
      const tracks = playlist.tracks || [];
      const totalMinutes = Math.round(tracks.reduce((acc, t) => acc + (t.duration || 0), 0) / 60);

      this._setDetailHeader({
        tag: playlist.id === 'liked-songs' ? 'LIKED SONGS' : 'PLAYLIST',
        isArtist: false,
        title: playlist.name,
        desc: playlist.description || 'Custom playlist created in Liquid Audio.',
        meta: `${tracks.length} tracks • ${totalMinutes} min • Lossless & Studio Chain`,
        coverUrl: playlist.cover_url,
        allowShare: true,
        onShare: (btn) => this.sharePlaylistYouTubeLink(playlist.id, btn),
        allowDelete: playlist.id !== 'liked-songs',
        onDelete: async () => {
          if (confirm(`Are you sure you want to delete playlist "${playlist.name}"?`)) {
            await window.api.deletePlaylist(playlist.id);
            await this.loadPlaylists();
            this.switchView('playlists');
          }
        }
      });

      this._renderDetailTracks({
        tracks,
        emptyMsg: 'This playlist is empty. Add songs by clicking the "+" icon on any song!',
        albumFallback: '—',
        playlistId: playlist.id
      });
    } catch (e) {
      console.error('[Playlist Detail] Error:', e);
    }
  }

  async openOnlinePlaylistDetail(pl) {
    try {
      this.currentPlaylist = null;
      this._setDetailHeader({
        tag: 'ONLINE PLAYLIST',
        isArtist: false,
        title: pl.name || 'Online Playlist',
        desc: pl.description || pl.author || 'YouTube Music Playlist',
        meta: 'Loading playlist tracks...',
        coverUrl: pl.cover_url,
        allowDelete: false
      });

      document.getElementById('playlist-tracks-tbody').innerHTML =
        `<tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text-muted)">Loading playlist tracks...</td></tr>`;

      const data = await window.api.getOnlinePlaylist(pl.id);
      const tracks = (data && data.tracks) || [];
      const totalMinutes = Math.round(tracks.reduce((acc, t) => acc + (t.duration || 0), 0) / 60);

      this._setDetailHeader({
        tag: 'ONLINE PLAYLIST',
        isArtist: false,
        title: (data && data.name) || pl.name || 'Online Playlist',
        desc: (data && data.description) || pl.description || pl.author || '',
        meta: `${tracks.length} tracks • ${totalMinutes} min • Lossless & Studio Chain`,
        coverUrl: (data && data.cover_url) || pl.cover_url,
        allowDelete: false
      });

      this._renderDetailTracks({
        tracks,
        emptyMsg: 'No tracks found in this online playlist.',
        albumFallback: '—'
      });
    } catch (e) {
      console.error('[App] openOnlinePlaylistDetail error:', e);
    }
  }

  async playArtist(track) {
    try {
      const artistName = track.title || track.artist || 'Artist';
      const res = await window.api.getArtist(track.id || artistName);
      if (res && res.tracks && res.tracks.length > 0) {
        window.api.playAll(res.tracks, 0);
      } else {
        const searchRes = await window.api.search(`${artistName} songs`, 'songs');
        if (searchRes && searchRes.online && searchRes.online.length > 0) {
          window.api.playAll(searchRes.online, 0);
        } else {
          alert(`No playable tracks found for ${artistName}.`);
        }
      }
    } catch (e) {
      console.error('[App] playArtist error:', e);
    }
  }

  async playAlbum(track) {
    try {
      const res = await window.api.getAlbum(track.id);
      if (res && res.tracks && res.tracks.length > 0) {
        window.api.playAll(res.tracks, 0);
      } else {
        alert('Could not load album tracks.');
      }
    } catch (e) {
      console.error('[App] playAlbum error:', e);
    }
  }

  async openArtistDetail(track) {
    try {
      this.currentPlaylist = null;
      const artistName = track.title || track.artist || 'Artist';
      this._setDetailHeader({
        tag: 'ARTIST',
        isArtist: true,
        title: artistName,
        desc: track.artist || 'Artist Profile',
        meta: 'Loading top songs & releases...',
        coverUrl: track.cover_url,
        allowDelete: false
      });

      document.getElementById('playlist-tracks-tbody').innerHTML =
        `<tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text-muted)">Loading top releases by ${this.escapeHtml(artistName)}...</td></tr>`;

      const data = await window.api.getArtist(track.id || artistName);
      const tracks = (data && data.tracks) || [];
      const totalMinutes = Math.round(tracks.reduce((acc, t) => acc + (t.duration || 0), 0) / 60);

      this._setDetailHeader({
        tag: 'ARTIST',
        isArtist: true,
        title: (data && data.name) || artistName,
        desc: (data && data.description) || track.artist || 'Artist Profile',
        meta: `${tracks.length} top releases • ${totalMinutes} min • Lossless & Studio Chain`,
        coverUrl: (data && data.cover_url) || track.cover_url,
        allowDelete: false
      });

      this._renderDetailTracks({
        tracks,
        emptyMsg: 'No top songs found for this artist.',
        albumFallback: 'Single'
      });
    } catch (e) {
      console.error('[App] openArtistDetail error:', e);
    }
  }

  async openAlbumDetail(track) {
    try {
      this.currentPlaylist = null;
      const albumTitle = track.title || 'Album';
      this._setDetailHeader({
        tag: 'ALBUM',
        isArtist: false,
        title: albumTitle,
        desc: track.artist || 'Album',
        meta: 'Loading album tracks...',
        coverUrl: track.cover_url,
        allowDelete: false
      });

      document.getElementById('playlist-tracks-tbody').innerHTML =
        `<tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text-muted)">Loading tracks for ${this.escapeHtml(albumTitle)}...</td></tr>`;

      const data = await window.api.getAlbum(track.id);
      const tracks = (data && data.tracks) || [];
      const totalMinutes = Math.round(tracks.reduce((acc, t) => acc + (t.duration || 0), 0) / 60);

      this._setDetailHeader({
        tag: 'ALBUM',
        isArtist: false,
        title: (data && data.title) || albumTitle,
        desc: (data && data.artist) || track.artist || 'Album',
        meta: `${tracks.length} tracks • ${data.year || `${totalMinutes} min`} • Lossless & Studio Chain`,
        coverUrl: (data && data.cover_url) || track.cover_url,
        allowDelete: false
      });

      this._renderDetailTracks({
        tracks,
        emptyMsg: 'No tracks found for this album.',
        albumFallback: albumTitle
      });
    } catch (e) {
      console.error('[App] openAlbumDetail error:', e);
    }
  }

  openAddToPlaylistModal(track) {
    if (!track) return;
    this.trackToAddToPlaylist = track;
    const modal = document.getElementById('modal-add-to-playlist');
    const desc = document.getElementById('add-track-modal-desc');
    const select = document.getElementById('add-to-playlist-select');

    desc.innerHTML = `Add <strong>"${this.escapeHtml(track.title)}"</strong> by <em>${this.escapeHtml(track.artist)}</em> to playlist:`;
    select.innerHTML = '';

    if (!this.playlists.length) {
      select.innerHTML = '<option value="" disabled selected>No playlists found. Create one first!</option>';
    } else {
      this.playlists.forEach(p => {
        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = `${p.name} (${p.track_count || 0} tracks)`;
        select.appendChild(opt);
      });
    }

    modal.classList.add('active');
  }

  // ==========================================
  // SEARCH
  // ==========================================
  initSearch() {
    const input = document.getElementById('global-search-input');
    const clearBtn = document.getElementById('btn-clear-search');
    let debounceTimer = null;

    const triggerSearch = (val) => {
      clearTimeout(debounceTimer);
      if (val) {
        this.switchView('search');
        this.performSearch(val);
      }
    };

    input.addEventListener('input', (e) => {
      const val = e.target.value.trim();
      clearBtn.style.display = val ? 'block' : 'none';

      clearTimeout(debounceTimer);
      // Fast response if pasting a link
      const isUrl = val.includes('http://') || val.includes('https://') || val.includes('youtu.be') || val.includes('youtube.com');
      const delay = isUrl ? 100 : 300;

      if (val.length >= 2) {
        debounceTimer = setTimeout(() => {
          triggerSearch(val);
        }, delay);
      }
    });

    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const val = input.value.trim();
        if (val) {
          triggerSearch(val);
        }
      }
    });

    input.addEventListener('paste', () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        const val = input.value.trim();
        if (val) {
          clearBtn.style.display = 'block';
          triggerSearch(val);
        }
      }, 50);
    });

    clearBtn.addEventListener('click', () => {
      input.value = '';
      clearBtn.style.display = 'none';
      document.getElementById('search-results-container').innerHTML = `
        <div class="search-empty-state">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
          <p>Type in the search bar above to query songs, albums, and local FLAC audio files.</p>
        </div>
      `;
    });

    // Search filter chips
    document.querySelectorAll('.search-filters-bar .filter-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        document.querySelectorAll('.search-filters-bar .filter-chip').forEach(c => c.classList.remove('active'));
        chip.classList.add('active');
        this.searchFilter = chip.dataset.filter;
        const val = input.value.trim();
        if (val) {
          this.performSearch(val);
        } else {
          this.renderSearchResults();
        }
      });
    });
  }

  async performSearch(query) {
    if (this.searchAbortController) {
      try { this.searchAbortController.abort(); } catch(e) {}
    }
    this.searchAbortController = new AbortController();
    const signal = this.searchAbortController.signal;

    const container = document.getElementById('search-results-container');
    if (!this.searchResults || (!this.searchResults.online?.length && !this.searchResults.local?.length)) {
      container.innerHTML = '<p class="lyrics-placeholder">Querying Priority Resolvers across all sources...</p>';
    }

    try {
      const data = await window.api.search(query, this.searchFilter === 'all' ? null : this.searchFilter, signal);
      if (signal.aborted) return;
      this.searchResults = {
        local: data.local || [],
        subsonic: data.subsonic || [],
        online: data.online || [],
        playlists: data.playlists || []
      };
      this.renderSearchResults();
    } catch (e) {
      if (e.name === 'AbortError') return;
      container.innerHTML = '<p class="lyrics-placeholder">Search error. Check network connection.</p>';
    }
  }

  renderSearchResults() {
    const container = document.getElementById('search-results-container');
    container.innerHTML = '';
    const filter = this.searchFilter;
    let hasResults = false;

    // 1. Existing Online Playlists Matches
    if ((filter === 'all' || filter === 'playlists') && this.searchResults.playlists && this.searchResults.playlists.length > 0) {
      hasResults = true;
      const sec = document.createElement('div');
      sec.className = 'content-section';
      sec.innerHTML = `
        <div class="section-header">
          <h3 class="section-title">Online Playlists (${this.searchResults.playlists.length})</h3>
        </div>
      `;
      const grid = document.createElement('div');
      grid.className = 'cards-grid';
      this.searchResults.playlists.forEach(pl => {
        const card = document.createElement('div');
        card.className = 'music-card playlist-card';
        const coverSrc = pl.cover_url || this.defaultCoverSvg;
        card.innerHTML = `
          <div class="playlist-card-cover-wrap">
            <img src="${this.escapeHtml(coverSrc)}" alt="cover" loading="lazy">
            <span class="playlist-badge">ONLINE PLAYLIST</span>
            <div class="card-play-overlay" title="Play Playlist">
              <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
            </div>
          </div>
          <div class="card-title" title="${this.escapeHtml(pl.name)}">${this.escapeHtml(pl.name)}</div>
          <div class="card-artist">${this.escapeHtml(pl.description || pl.author || '')}</div>
        `;

        this.attachCoverFallback(card.querySelector('img'));

        card.querySelector('.card-play-overlay')?.addEventListener('click', async (e) => {
          e.stopPropagation();
          const data = await window.api.getOnlinePlaylist(pl.id);
          if (data && data.tracks && data.tracks.length > 0) {
            window.api.playAll(data.tracks, 0);
          } else {
            alert('No playable tracks found in this playlist.');
          }
        });

        card.addEventListener('click', () => {
          this.openOnlinePlaylistDetail(pl);
        });

        grid.appendChild(card);
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    }

    // 2. Priority 1: Local FLAC Matches
    if ((filter === 'all' || filter === 'local') && this.searchResults.local.length > 0) {
      hasResults = true;
      const sec = document.createElement('div');
      sec.className = 'content-section';
      sec.innerHTML = `
        <div class="section-header">
          <h3 class="section-title">Priority 1: Local Lossless FLAC / Audio (${this.searchResults.local.length})</h3>
        </div>
      `;
      const grid = document.createElement('div');
      grid.className = 'cards-grid';
      this.searchResults.local.forEach(track => {
        grid.appendChild(this.createMusicCard(track));
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    }

    // 3. Priority 2: Subsonic Matches
    if ((filter === 'all' || filter === 'subsonic') && this.searchResults.subsonic && this.searchResults.subsonic.length > 0) {
      hasResults = true;
      const sec = document.createElement('div');
      sec.className = 'content-section';
      sec.innerHTML = `
        <div class="section-header">
          <h3 class="section-title">Priority 2: Self-Hosted Subsonic / Navidrome (${this.searchResults.subsonic.length})</h3>
        </div>
      `;
      const grid = document.createElement('div');
      grid.className = 'cards-grid';
      this.searchResults.subsonic.forEach(track => {
        grid.appendChild(this.createMusicCard(track));
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    }

    // 4. Priority 4: Online Streaming Fallback Matches
    if ((filter === 'all' || filter === 'online') && this.searchResults.online.length > 0) {
      hasResults = true;
      const sec = document.createElement('div');
      sec.className = 'content-section';
      sec.innerHTML = `
        <div class="section-header">
          <h3 class="section-title">Online Catalog (${this.searchResults.online.length})</h3>
        </div>
      `;
      const grid = document.createElement('div');
      grid.className = 'cards-grid';
      this.searchResults.online.forEach(track => {
        grid.appendChild(this.createMusicCard(track));
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    }

    if (!hasResults) {
      container.innerHTML = `
        <div class="search-empty-state">
          <p>No results found for current filter.</p>
        </div>
      `;
    }
  }

  // ==========================================
  // LOCAL LIBRARY
  // ==========================================
  async initLibrary() {
    document.getElementById('btn-rescan-library')?.addEventListener('click', () => this.rescanLibrary());
    document.getElementById('btn-rescan-top')?.addEventListener('click', () => this.rescanLibrary());
    document.getElementById('btn-play-all-local')?.addEventListener('click', async () => {
      const tracks = await window.api.getLocalTracks();
      if (tracks.length > 0) {
        window.api.playAll(tracks, 0);
      }
    });

    this.loadLocalLibrary();
  }

  async loadLocalLibrary() {
    try {
      const tracks = await window.api.getLocalTracks();
      const tbody = document.getElementById('local-tracks-tbody');
      const countEl = document.getElementById('lib-track-count');
      const badgeEl = document.getElementById('local-count-badge');

      if (countEl) countEl.textContent = tracks.length;
      if (badgeEl) {
        badgeEl.textContent = tracks.length;
        badgeEl.style.display = tracks.length > 0 ? 'inline-block' : 'none';
      }

      if (!tbody) return;
      tbody.innerHTML = '';

      if (!tracks.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text-muted)">No tracks found. Put some FLAC or audio files into ~/Music and click Rescan.</td></tr>`;
        return;
      }

      tracks.forEach((track, idx) => {
        const tr = document.createElement('tr');
        tr.className = 'track-row';

        const durationMin = Math.floor(track.duration / 60);
        const durationSec = Math.floor(track.duration % 60);
        const durationStr = `${durationMin}:${durationSec < 10 ? '0' : ''}${durationSec}`;
        const isLossless = track.is_lossless;

        const trackItem = {
          id: track.id,
          title: track.title,
          artist: track.artist,
          album: track.album,
          duration: track.duration,
          cover_url: track.cover_url,
          path: track.path,
          is_lossless: track.is_lossless,
          source: 'local'
        };

        tr.innerHTML = `
          <td>${idx + 1}</td>
          <td>
            <div style="font-weight:600;color:var(--text-primary);">${this.escapeHtml(track.title)}</div>
            <div style="font-size:0.8rem;color:var(--text-secondary);">${this.escapeHtml(track.artist)}</div>
          </td>
          <td>${this.escapeHtml(track.album || '—')}</td>
          <td>
            <span class="codec-badge ${isLossless ? 'flac' : ''}">${this.escapeHtml(track.codec)} ${track.sample_rate ? (track.sample_rate/1000).toFixed(1) + 'kHz' : ''}</span>
          </td>
          <td>${durationStr}</td>
          <td>
            <div style="display:flex;gap:4px;">
              <button class="track-action-btn btn-row-play" title="Play Now">
                <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
              </button>
              <button class="track-action-btn btn-row-add-pl" title="Add to Playlist">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
              </button>
            </div>
          </td>
        `;

        tr.querySelector('.btn-row-add-pl')?.addEventListener('click', (e) => {
          e.stopPropagation();
          this.openAddToPlaylistModal(trackItem);
        });

        tr.addEventListener('click', () => this.playSingleTrack(trackItem));

        tbody.appendChild(tr);
      });
    } catch (e) {
      console.error('[Library] Load error:', e);
    }
  }

  async rescanLibrary() {
    const res = await window.api.rescanLocal();
    if (res.success) {
      alert(`Scanned ${res.count} audio tracks into your local lossless database!`);
      this.loadLocalLibrary();
    }
  }

  // ==========================================
  // LISTENING HISTORY & PERSONALIZATION
  // ==========================================
  initHistory() {
    document.getElementById('btn-play-all-history')?.addEventListener('click', async () => {
      try {
        const data = await window.api.getHistory();
        const tracks = data?.history || [];
        if (tracks.length > 0) {
          const seq = (this._playSeq = (this._playSeq || 0) + 1);
          const optToken = window.player?.optimisticPlay(tracks[0]);
          try {
            const res = await window.api.playAll(tracks, 0);
            if (seq !== this._playSeq) return;
            if (res && res.success) {
              await this._applyPlayResponse(res);
            } else {
              window.player?.revertOptimisticPlay(optToken);
              alert(res?.error || 'Could not start history playback.');
            }
          } catch (e) {
            if (e?.name === 'AbortError' || seq !== this._playSeq) return;
            window.player?.revertOptimisticPlay(optToken);
            console.error('[App] Play All History error:', e);
            alert('Could not start history playback.');
          }
        } else {
          alert('Listening history is currently empty. Play some tracks first!');
        }
      } catch (e) {
        console.error('[App] History fetch error:', e);
      }
    });

    document.getElementById('btn-save-history-playlist')?.addEventListener('click', async () => {
      const data = await window.api.getHistory();
      const tracks = data.history || [];
      if (!tracks.length) {
        alert('History is empty. Play some songs first!');
        return;
      }
      const name = prompt('Enter a name for your History Playlist:', `Listening History (${new Date().toLocaleDateString()})`);
      if (name && name.trim()) {
        const res = await window.api.saveHistoryAsPlaylist(name.trim());
        if (res && res.success) {
          alert(`Saved ${tracks.length} tracks as playlist "${name.trim()}"!`);
          this.loadPlaylists();
        }
      }
    });

    document.getElementById('btn-clear-history')?.addEventListener('click', async () => {
      if (confirm('Are you sure you want to clear your listening history?')) {
        await window.api.clearHistory();
        this.loadHistory();
        this.initHome();
      }
    });
  }

  async loadHistory() {
    const tbody = document.getElementById('history-tracks-tbody');
    const totalCountEl = document.getElementById('history-total-count');
    const badgeEl = document.getElementById('history-count-badge');
    if (!tbody) return;

    try {
      const data = await window.api.getHistory();
      const history = data.history || [];
      if (totalCountEl) totalCountEl.textContent = history.length;
      if (badgeEl) badgeEl.textContent = history.length;

      tbody.innerHTML = '';
      if (!history.length) {
        tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;padding:40px;color:var(--text-muted)">No listening history yet. Play some music to start your feed!</td></tr>';
        return;
      }

      history.forEach((track, idx) => {
        const tr = document.createElement('tr');
        const coverSrc = track.cover_url || this.defaultCoverSvg;
        const relativeTime = this.formatRelativeTime(track.played_at);
        const durationStr = this.formatDuration(track.duration);

        tr.innerHTML = `
          <td>${idx + 1}</td>
          <td>
            <div class="table-track-info">
              <img class="table-track-thumb" src="${this.escapeHtml(coverSrc)}" alt="thumb" loading="lazy">
              <div>
                <div class="table-track-title">${this.escapeHtml(track.title)}</div>
                <div class="table-track-artist">${this.escapeHtml(track.artist)}</div>
              </div>
            </div>
          </td>
          <td>${this.escapeHtml(track.album || '—')}</td>
          <td><span class="nav-badge" style="background:rgba(255,255,255,0.08);">${track.play_count || 1} play${(track.play_count || 1) > 1 ? 's' : ''}</span></td>
          <td style="color:var(--text-secondary);font-size:0.82rem;">${relativeTime}</td>
          <td>${durationStr}</td>
          <td>
            <div style="display:flex;align-items:center;gap:6px;">
              <button class="track-row-play-btn" title="Play">
                <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>
              </button>
              <button class="track-row-add-btn" title="Add to Playlist">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
              </button>
              <button class="track-row-remove-btn" title="Remove from History" style="background:none;border:none;color:var(--text-muted);cursor:pointer;font-size:1.2rem;padding:2px 6px;">
                &times;
              </button>
            </div>
          </td>
        `;

        this.attachCoverFallback(tr.querySelector('.table-track-thumb'));

        tr.querySelector('.track-row-play-btn')?.addEventListener('click', (e) => {
          e.stopPropagation();
          this.playSingleTrack(track);
        });

        tr.querySelector('.track-row-add-btn')?.addEventListener('click', (e) => {
          e.stopPropagation();
          this.openAddToPlaylistModal(track);
        });

        tr.querySelector('.track-row-remove-btn')?.addEventListener('click', async (e) => {
          e.stopPropagation();
          await window.api.removeHistoryItem(idx);
          this.loadHistory();
          this.initHome();
        });

        tr.addEventListener('dblclick', () => this.playSingleTrack(track));

        tbody.appendChild(tr);
      });
    } catch (e) {
      console.error('[History] Load error:', e);
    }
  }

  formatRelativeTime(timestamp) {
    if (!timestamp) return '—';
    const now = Date.now() / 1000;
    const diff = Math.max(0, Math.floor(now - timestamp));
    if (diff < 60) return 'Just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 172800) return 'Yesterday';
    return `${Math.floor(diff / 86400)}d ago`;
  }

  formatDuration(seconds) {
    if (!seconds || isNaN(seconds) || seconds <= 0) return '—';
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  }

  // ==========================================
  // SETTINGS
  // ==========================================
  async initSettings() {
    document.getElementById('btn-save-settings')?.addEventListener('click', () => this.saveSettings());
    document.getElementById('btn-test-subsonic')?.addEventListener('click', () => this.testSubsonic());
    document.getElementById('btn-add-dir')?.addEventListener('click', () => this.addLocalDir());

    // YouTube Music Account linking
    document.getElementById('btn-connect-ytmusic')?.addEventListener('click', async () => {
      const raw = document.getElementById('ytmusic-headers-input')?.value.trim();
      const statusEl = document.getElementById('ytmusic-connect-status');
      if (!raw) {
        if (statusEl) statusEl.innerHTML = '<span style="color:var(--accent-pink)">Please paste request headers from music.youtube.com first.</span>';
        return;
      }
      if (statusEl) statusEl.innerHTML = '<span style="color:var(--accent-cyan)">Connecting YouTube Music...</span>';
      const res = await window.api.connectYTMusic(raw);
      if (res && res.success) {
        if (statusEl) statusEl.innerHTML = '<span style="color:#34c759">✓ YouTube Music connected! Feed will now sync.</span>';
        this.loadSettings();
        this.initHome();
      } else {
        if (statusEl) statusEl.innerHTML = `<span style="color:var(--accent-pink)">Connection failed: ${this.escapeHtml(res?.error || 'Invalid headers')}</span>`;
      }
    });

    document.getElementById('btn-disconnect-ytmusic')?.addEventListener('click', async () => {
      if (confirm('Disconnect YouTube Music account?')) {
        await window.api.disconnectYTMusic();
        this.loadSettings();
        this.initHome();
      }
    });

    document.getElementById('btn-settings-open-importer')?.addEventListener('click', () => {
      document.getElementById('modal-importer')?.classList.add('active');
    });

    const crossfadeSlider = document.getElementById('cfg-crossfade');
    const crossfadeVal = document.getElementById('crossfade-val');
    crossfadeSlider?.addEventListener('input', (e) => {
      crossfadeVal.textContent = `${e.target.value}s`;
    });
  }

  async loadSettings() {
    try {
      const cfg = await window.api.getSettings();
      const sub = cfg.subsonic || {};
      const aud = cfg.audio || {};

      document.getElementById('cfg-subsonic-enabled').checked = Boolean(sub.enabled);
      document.getElementById('cfg-subsonic-url').value = sub.url || '';
      document.getElementById('cfg-subsonic-user').value = sub.username || '';
      document.getElementById('cfg-subsonic-pass').value = sub.password || '';

      document.getElementById('cfg-gapless').checked = Boolean(aud.gapless);
      if (aud.crossfade !== undefined) {
        document.getElementById('cfg-crossfade').value = aud.crossfade;
        document.getElementById('crossfade-val').textContent = `${aud.crossfade}s`;
      }

      if (aud.ao) {
        document.getElementById('cfg-ao').value = aud.ao;
      }

      this.renderLocalDirs(cfg.local_dirs || []);

      // Check account connection status
      const acc = await window.api.getAccountsStatus();
      const ytBadge = document.getElementById('ytmusic-account-badge');
      const btnDisconnect = document.getElementById('btn-disconnect-ytmusic');
      const btnConnect = document.getElementById('btn-connect-ytmusic');

      if (acc && acc.ytmusic_connected) {
        if (ytBadge) {
          ytBadge.textContent = 'LINKED (ACTIVE)';
          ytBadge.style.background = 'rgba(52, 199, 89, 0.2)';
          ytBadge.style.color = '#34c759';
        }
        if (btnDisconnect) btnDisconnect.style.display = 'inline-block';
        if (btnConnect) btnConnect.textContent = 'Update Headers';
      } else {
        if (ytBadge) {
          ytBadge.textContent = 'NOT LINKED';
          ytBadge.style.background = 'rgba(255, 255, 255, 0.1)';
          ytBadge.style.color = 'var(--text-muted)';
        }
        if (btnDisconnect) btnDisconnect.style.display = 'none';
        if (btnConnect) btnConnect.textContent = 'Link Account';
      }
    } catch (e) {
      console.error('[Settings] Load error:', e);
    }
  }

  renderLocalDirs(dirs) {
    const container = document.getElementById('local-dirs-list');
    if (!container) return;
    container.innerHTML = '';
    dirs.forEach(d => {
      const div = document.createElement('div');
      div.className = 'dir-item';
      div.innerHTML = `
        <span>${this.escapeHtml(d)}</span>
        <button class="dir-remove-btn" title="Remove">&times;</button>
      `;
      div.querySelector('.dir-remove-btn').addEventListener('click', async () => {
        const updated = dirs.filter(item => item !== d);
        await window.api.saveSettings({ local_dirs: updated });
        this.renderLocalDirs(updated);
        setTimeout(() => this.loadLocalLibrary(), 600);
      });
      container.appendChild(div);
    });
  }

  async addLocalDir() {
    const input = document.getElementById('cfg-new-dir');
    const path = input.value.trim();
    if (!path) return;

    const cfg = await window.api.getSettings();
    const dirs = cfg.local_dirs || [];
    if (!dirs.includes(path)) {
      dirs.push(path);
      await window.api.saveSettings({ local_dirs: dirs });
      this.renderLocalDirs(dirs);
      input.value = '';
      setTimeout(() => this.loadLocalLibrary(), 600);
    }
  }

  async saveSettings() {
    const subEnabled = document.getElementById('cfg-subsonic-enabled').checked;
    const subUrl = document.getElementById('cfg-subsonic-url').value.trim();
    const subUser = document.getElementById('cfg-subsonic-user').value.trim();
    const subPass = document.getElementById('cfg-subsonic-pass').value.trim();

    const gapless = document.getElementById('cfg-gapless').checked;
    const crossfade = parseFloat(document.getElementById('cfg-crossfade').value);
    const ao = document.getElementById('cfg-ao').value;

    const resultSpan = document.getElementById('save-settings-result');
    resultSpan.textContent = 'Saving...';
    resultSpan.style.color = 'var(--accent-cyan)';

    try {
      await window.api.saveSettings({
        subsonic: {
          enabled: subEnabled,
          url: subUrl,
          username: subUser,
          password: subPass
        },
        audio: {
          gapless: gapless,
          crossfade: crossfade,
          ao: ao
        }
      });
      resultSpan.textContent = 'Settings Saved!';
      resultSpan.style.color = '#34c759';
      setTimeout(() => resultSpan.textContent = '', 3000);
    } catch (e) {
      resultSpan.textContent = `Error: ${e.message}`;
      resultSpan.style.color = 'var(--accent-pink)';
    }
  }

  async testSubsonic() {
    await this.saveSettings();

    const resultBadge = document.getElementById('subsonic-test-result');
    resultBadge.textContent = 'Pinging server...';
    resultBadge.style.color = 'var(--accent-cyan)';

    const res = await window.api.testSubsonic();
    if (res.success) {
      resultBadge.textContent = `Connected! Server: ${res.server || 'Subsonic'} (v${res.version})`;
      resultBadge.style.color = '#34c759';
    } else {
      resultBadge.textContent = `Failed: ${res.message}`;
      resultBadge.style.color = 'var(--accent-pink)';
    }
  }

  // ==========================================
  // IMPORTER
  // ==========================================
  initImporter() {
    const modal = document.getElementById('modal-importer');
    const openBtn = document.getElementById('btn-open-importer');
    const closeBtn = document.getElementById('btn-close-importer');
    const submitBtn = document.getElementById('btn-submit-import');
    const urlInput = document.getElementById('import-playlist-url');
    const statusBox = document.getElementById('import-status-box');

    openBtn?.addEventListener('click', (e) => {
      e.preventDefault();
      modal.classList.add('active');
    });

    closeBtn?.addEventListener('click', () => {
      modal.classList.remove('active');
    });

    submitBtn?.addEventListener('click', async () => {
      const url = urlInput.value.trim();
      if (!url) return;

      statusBox.style.display = 'block';
      statusBox.innerHTML = '<p style="color:var(--accent-cyan)">Parsing link, extracting track details & saving to Playlists library...</p>';

      const res = await window.api.importPlaylist(url);
      if (res && res.success && res.tracks && res.tracks.length > 0) {
        statusBox.innerHTML = `
          <p style="color:#34c759;font-weight:600">✓ Saved "${this.escapeHtml(res.title)}" (${res.track_count} track${res.track_count > 1 ? 's' : ''}) to your Playlists!</p>
          <div style="display:flex;gap:10px;margin-top:12px;">
            <button class="btn-primary" id="btn-play-imported">${res.track_count === 1 ? 'Play Now' : 'Queue & Play All'}</button>
            <button class="btn-secondary" id="btn-view-imported">View in Playlists</button>
          </div>
        `;
        document.getElementById('btn-play-imported').addEventListener('click', () => {
          if (res.track_count === 1) {
            this.playSingleTrack(res.tracks[0]);
          } else {
            window.api.playAll(res.tracks, 0);
          }
          modal.classList.remove('active');
        });
        document.getElementById('btn-view-imported').addEventListener('click', () => {
          modal.classList.remove('active');
          this.loadPlaylists();
          if (res.playlist_id) {
            this.openPlaylistDetail(res.playlist_id);
          } else {
            this.switchView('playlists');
          }
        });
        this.loadPlaylists();
      } else {
        statusBox.innerHTML = `<p style="color:var(--accent-pink)">Error: ${this.escapeHtml(res.error || 'Could not extract playable tracks from this URL. Please verify the link.')}</p>`;
      }
    });
  }
}

document.addEventListener('DOMContentLoaded', () => {
  window.app = new LiquidApp();
});
