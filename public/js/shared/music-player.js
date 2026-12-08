// ============================================================
// js/shared/music-player.js
// Shared hidden YouTube IFrame Player controller for
// music_player / music_control payloads.
// ============================================================

export function createMusicPlayer({ onStatusLine, onStateChange } = {}) {
    let ytPlayer = null;
    let ytApiLoading = false;
    const ytApiWaiters = [];

    function ensureYtIframeApi(cb) {
        if (window.YT && window.YT.Player) { cb(); return; }
        ytApiWaiters.push(cb);
        if (ytApiLoading) return;
        ytApiLoading = true;
        const prevReady = window.onYouTubeIframeAPIReady;
        window.onYouTubeIframeAPIReady = () => {
            if (typeof prevReady === 'function') prevReady();
            ytApiWaiters.splice(0).forEach((fn) => fn());
        };
        if (!document.getElementById('yt-iframe-api-script')) {
            const tag = document.createElement('script');
            tag.id = 'yt-iframe-api-script';
            tag.src = 'https://www.youtube.com/iframe_api';
            document.head.appendChild(tag);
        }
    }

    function ensureHiddenMusicMount() {
        let mount = document.getElementById('hina-music-player-mount');
        if (mount) return mount;
        mount = document.createElement('div');
        mount.id = 'hina-music-player-mount';
        mount.style.cssText = 'position:fixed; width:1px; height:1px; left:-9999px; bottom:-9999px; overflow:hidden;';
        document.body.appendChild(mount);
        return mount;
    }

    function notifyLine(text, icon) {
        if (onStatusLine) onStatusLine(text, icon);
    }

    function setPlaying(playing) {
        if (onStateChange) onStateChange(playing);
    }

    function play(videoId, title) {
        if (!videoId) return;
        const label = title || 'Music';
        setPlaying(true);
        notifyLine(`🎵 Playing: ${label}`, 'fa-solid fa-music');
        ensureYtIframeApi(() => {
            ensureHiddenMusicMount();
            if (ytPlayer && typeof ytPlayer.loadVideoById === 'function') {
                ytPlayer.loadVideoById(videoId);
                try { ytPlayer.playVideo(); } catch (e) {}
                return;
            }
            ytPlayer = new window.YT.Player('hina-music-player-mount', {
                height: '1',
                width: '1',
                videoId,
                playerVars: { autoplay: 1, controls: 0, playsinline: 1 },
                events: {
                    onReady: (e) => { try { e.target.playVideo(); } catch (err) {} },
                    onError: () => notifyLine(`Playback failed — "${label}" is unavailable`, 'fa-solid fa-triangle-exclamation')
                }
            });
        });
    }

    function control(action) {
        if (!ytPlayer) return;
        if (action === 'pause' && typeof ytPlayer.pauseVideo === 'function') {
            ytPlayer.pauseVideo();
            setPlaying(false);
            notifyLine('⏸ Paused music', 'fa-solid fa-pause');
        } else if (action === 'resume' && typeof ytPlayer.playVideo === 'function') {
            ytPlayer.playVideo();
            setPlaying(true);
            notifyLine('▶️ Resumed music', 'fa-solid fa-play');
        } else if (action === 'stop' && typeof ytPlayer.stopVideo === 'function') {
            ytPlayer.stopVideo();
            setPlaying(false);
            notifyLine('⏹ Stopped music', 'fa-solid fa-stop');
        }
    }

    return { play, control };
}
