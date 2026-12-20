// Liquid Audio API & WebSocket Client

class LiquidAPI {
  constructor() {
    this.ws = null;
    this.wsListeners = [];
    this._playAbortController = null;
    this._wsReconnectTimer = null;
    this.initWebSocket();
  }

  initWebSocket() {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = window.location.host;
    try {
      this.ws = new WebSocket(`${proto}//${host}/ws`);

      this.ws.onopen = async () => {
        try {
          const st = await this.getState();
          if (st) {
            this.wsListeners.forEach(fn => fn(st));
          }
        } catch (e) {
          console.warn('[WS] State refresh on connect failed:', e);
        }
      };

      this.ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'state' && msg.data) {
            this.wsListeners.forEach(fn => fn(msg.data));
          }
        } catch (e) {
          console.error('[WS] Parse error:', e);
        }
      };

      this.ws.onclose = () => {
        clearTimeout(this._wsReconnectTimer);
        this._wsReconnectTimer = setTimeout(() => this.initWebSocket(), 2000);
      };

      this.ws.onerror = () => {
        if (this.ws) {
          try { this.ws.close(); } catch (_) {}
        }
      };
    } catch (e) {
      console.warn('[WS] WebSocket init failed, relying on HTTP polling.');
    }

    // Start robust HTTP polling fallback only when WebSocket is disconnected
    if (!this._pollingStarted) {
      this._pollingStarted = true;
      setInterval(async () => {
        try {
          // Skip HTTP polling when WebSocket is connected and streaming updates
          if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            return;
          }
          const st = await this.getState();
          if (st) {
            this.wsListeners.forEach(fn => fn(st));
          }
        } catch (_) {}
      }, 1500);
    }
  }

  onStateUpdate(listener) {
    this.wsListeners.push(listener);
  }

  async _fetchJsonWithTimeout(url, options = {}, timeoutMs = 5000, { abortPreviousPlay = false, externalSignal = null } = {}) {
    if (abortPreviousPlay && this._playAbortController) {
      try { this._playAbortController.abort(); } catch (_) {}
    }

    const controller = new AbortController();
    if (abortPreviousPlay) {
      this._playAbortController = controller;
    }

    let onExternalAbort = null;
    if (externalSignal) {
      if (externalSignal.aborted) {
        controller.abort();
      } else {
        onExternalAbort = () => controller.abort();
        externalSignal.addEventListener('abort', onExternalAbort, { once: true });
      }
    }

    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);

    try {
      const res = await fetch(url, { ...options, signal: controller.signal });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status} ${res.statusText || ''}`.trim());
      }
      return await res.json();
    } catch (err) {
      if (timedOut) {
        throw new Error(`Request timed out after ${timeoutMs}ms`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
      if (externalSignal && onExternalAbort) {
        externalSignal.removeEventListener('abort', onExternalAbort);
      }
      if (abortPreviousPlay && this._playAbortController === controller) {
        this._playAbortController = null;
      }
    }
  }

  async getState() {
    return this._fetchJsonWithTimeout('/api/player/state', {}, 5000);
  }

  async play() {
    return (await fetch('/api/player/play', { method: 'POST' })).json();
  }

  async pause() {
    return (await fetch('/api/player/pause', { method: 'POST' })).json();
  }

  async togglePlay() {
    return (await fetch('/api/player/toggle', { method: 'POST' })).json();
  }

  async seek(seconds) {
    return (await fetch('/api/player/seek', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ seconds })
    })).json();
  }

  async setVolume(volume) {
    return (await fetch('/api/player/volume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ volume })
    })).json();
  }

  async playTrack(track, signal = null) {
    return this._fetchJsonWithTimeout(
      '/api/player/play-track',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(track)
      },
      20000,
      { abortPreviousPlay: true, externalSignal: signal }
    );
  }

  async playAll(tracks, startIndex = 0, signal = null) {
    return this._fetchJsonWithTimeout(
      `/api/queue/play-all?start_index=${startIndex}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(tracks)
      },
      20000,
      { abortPreviousPlay: true, externalSignal: signal }
    );
  }

  async nextTrack() {
    return (await fetch('/api/queue/next', { method: 'POST' })).json();
  }

  async prevTrack() {
    return (await fetch('/api/queue/prev', { method: 'POST' })).json();
  }

  async clearQueue() {
    return (await fetch('/api/queue/clear', { method: 'POST' })).json();
  }

  async removeQueueItem(index) {
    return (await fetch(`/api/queue/remove?index=${index}`, { method: 'POST' })).json();
  }

  async setRepeat(mode) {
    return (await fetch(`/api/queue/repeat?mode=${encodeURIComponent(mode)}`, { method: 'POST' })).json();
  }

  async toggleShuffle(enabled = null) {
    const opts = { method: 'POST' };
    if (enabled !== null) {
      opts.headers = { 'Content-Type': 'application/json' };
      opts.body = JSON.stringify({ enabled });
    }
    return (await fetch('/api/queue/shuffle', opts)).json();
  }

  async toggleAutoplay(enabled = null) {
    const opts = { method: 'POST' };
    if (enabled !== null) {
      opts.headers = { 'Content-Type': 'application/json' };
      opts.body = JSON.stringify({ enabled });
    }
    const res = await fetch('/api/queue/autoplay', opts);
    return res.json();
  }

  async toggleVideoMode(enabled = null) {
    const opts = { method: 'POST' };
    if (enabled !== null) {
      opts.headers = { 'Content-Type': 'application/json' };
      opts.body = JSON.stringify({ enabled });
    }
    const res = await fetch('/api/player/video-mode', opts);
    return res.json();
  }

  async setDspPreset(preset) {
    const res = await fetch('/api/player/dsp', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset })
    });
    return res.json();
  }

  async shareYouTubeLink(track) {
    const res = await fetch('/api/player/share-yt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ track: track || null })
    });
    return res.json();
  }

  async toggleLike(track) {
    const res = await fetch('/api/liked/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ track: track || null })
    });
    return res.json();
  }

  async sharePlaylistYouTube(playlistId) {
    const res = await fetch(`/api/playlists/${encodeURIComponent(playlistId)}/share-yt`, {
      method: 'POST'
    });
    return res.json();
  }

  async getAutoplay() {
    const res = await fetch('/api/queue/autoplay');
    return res.json();
  }

  async search(query, filter = null, signal = null) {
    let url = `/api/search?q=${encodeURIComponent(query)}`;
    if (filter) url += `&filter=${encodeURIComponent(filter)}`;
    const opts = signal ? { signal } : {};
    const res = await fetch(url, opts);
    return res.json();
  }

  async getHome() {
    const res = await fetch('/api/home');
    return res.json();
  }

  async getLyrics(title, artist, album = '', duration = 0, path = '') {
    let url = `/api/lyrics?title=${encodeURIComponent(title)}&artist=${encodeURIComponent(artist)}&album=${encodeURIComponent(album)}&duration=${duration}`;
    if (path) {
      url += `&path=${encodeURIComponent(path)}`;
    }
    const res = await fetch(url);
    return res.json();
  }

  async getLocalTracks() {
    const res = await fetch('/api/local/tracks');
    return res.json();
  }

  async rescanLocal() {
    const res = await fetch('/api/local/rescan', { method: 'POST' });
    return res.json();
  }

  async getSettings() {
    const res = await fetch('/api/settings');
    return res.json();
  }

  async saveSettings(settings) {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    });
    return res.json();
  }

  async testSubsonic() {
    const res = await fetch('/api/settings/subsonic/test', { method: 'POST' });
    return res.json();
  }

  async downloadTrack(track) {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(track)
    });
    return res.json();
  }

  async importPlaylist(url) {
    const res = await fetch('/api/playlist/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    return res.json();
  }

  // Playlists API
  async getPlaylists() {
    const res = await fetch('/api/playlists');
    return res.json();
  }

  async getPlaylist(id) {
    const res = await fetch(`/api/playlists/${encodeURIComponent(id)}`);
    return res.json();
  }

  async createPlaylist(name, description = '', tracks = [], cover_url = null) {
    const res = await fetch('/api/playlists', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description, tracks, cover_url })
    });
    return res.json();
  }

  async deletePlaylist(id) {
    const res = await fetch(`/api/playlists/${encodeURIComponent(id)}`, {
      method: 'DELETE'
    });
    return res.json();
  }

  async addTracksToPlaylist(id, tracks) {
    const res = await fetch(`/api/playlists/${encodeURIComponent(id)}/tracks`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tracks })
    });
    return res.json();
  }

  async removeTrackFromPlaylist(id, index) {
    const res = await fetch(`/api/playlists/${encodeURIComponent(id)}/tracks/${index}`, {
      method: 'DELETE'
    });
    return res.json();
  }

  async createPlaylistFromQueue(name, description = '') {
    const res = await fetch('/api/playlists/from-queue', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description })
    });
    return res.json();
  }

  async getOnlinePlaylist(id) {
    const res = await fetch(`/api/online/playlist/${encodeURIComponent(id)}`);
    return res.json();
  }

  async saveOnlinePlaylist(id) {
    const res = await fetch(`/api/online/playlist/${encodeURIComponent(id)}/save`, {
      method: 'POST'
    });
    return res.json();
  }

  async getArtist(channelId) {
    try {
      const res = await fetch(`/api/artist?channel_id=${encodeURIComponent(channelId)}`);
      return await res.json();
    } catch (e) {
      console.error('[API] getArtist error:', e);
      return {};
    }
  }

  async getAlbum(browseId) {
    try {
      const res = await fetch(`/api/album?browse_id=${encodeURIComponent(browseId)}`);
      return await res.json();
    } catch (e) {
      console.error('[API] getAlbum error:', e);
      return {};
    }
  }

  // History & Personalization API
  async getHistory() {
    const res = await fetch('/api/history');
    return res.json();
  }

  async clearHistory() {
    const res = await fetch('/api/history/clear', { method: 'POST' });
    return res.json();
  }

  async removeHistoryItem(index) {
    const res = await fetch(`/api/history/${index}`, { method: 'DELETE' });
    return res.json();
  }

  async saveHistoryAsPlaylist(name, description = '') {
    const res = await fetch('/api/history/save-as-playlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description })
    });
    return res.json();
  }

  // Connected Accounts API
  async getAccountsStatus() {
    const res = await fetch('/api/accounts/status');
    return res.json();
  }

  async connectYTMusic(headersRaw) {
    const res = await fetch('/api/accounts/ytmusic/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ headers_raw: headersRaw })
    });
    return res.json();
  }

  async disconnectYTMusic() {
    const res = await fetch('/api/accounts/ytmusic/disconnect', { method: 'POST' });
    return res.json();
  }

  async setWindowFullscreen(enabled = null) {
    const res = await fetch('/api/window/fullscreen', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled })
    });
    return res.json();
  }
}

window.api = new LiquidAPI();
