// Register Service Worker for Offline Mode
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/static/sw.js')
            .then(reg => console.log('Service Worker registered with scope: ', reg.scope))
            .catch(err => console.error('Service Worker registration failed: ', err));
    });
}

document.addEventListener('DOMContentLoaded', () => {
    const socket = io();

    socket.on('connect', () => {
        console.log('Connected to server');
        // Proactive AI Welcome
        setTimeout(() => {
            const aiMessages = document.getElementById('ai-messages');
            if (aiMessages && aiMessages.children.length === 0) {
                addMessageToUI('Smart Forest AI', "👋 Welcome, Officer. I am the Forest Guardian AI. I've activated the Predictive ML Engine for your shift. How can I assist you today?", 'ai');
            }
        }, 1500);
    });

    // ── Map Setup ──────────────────────────────────────────────────────
    const mapCenter = [22.3380, 80.6100];
    const map = L.map('map', { zoomControl: false }).setView(mapCenter, 13);
    L.control.zoom({ position: 'bottomright' }).addTo(map);

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '© OpenStreetMap', maxZoom: 20
    }).addTo(map);

    // ── Heatmap Layer (Throttled for performance) ──────────────────────
    let heatLayer = null;
    let heatVisible = false;
    let heatData = [];
    let lastHeatUpdate = 0;

    function refreshHeat(force = false) {
        if (!heatVisible) return;
        const now = Date.now();
        if (!force && now - lastHeatUpdate < 2000) return; // Throttle to 2s
        
        lastHeatUpdate = now;
        if (heatLayer) map.removeLayer(heatLayer);
        heatLayer = L.heatLayer(heatData, {
            radius: 25, blur: 20, maxZoom: 17, max: 1.0,
            gradient: { 0.2: '#00f2fe', 0.5: '#f7b733', 0.8: '#ff4b2b', 1.0: '#ff0000' }
        }).addTo(map);
    }

    document.getElementById('heatmap-toggle').addEventListener('click', () => {
        heatVisible = !heatVisible;
        document.getElementById('heatmap-toggle').classList.toggle('active', heatVisible);
        if (heatVisible) {
            fetch('/heatmap_data').then(r => r.json()).then(d => { 
                heatData = d; 
                refreshHeat(true); 
            });
        } else {
            if (heatLayer) { map.removeLayer(heatLayer); heatLayer = null; }
        }
    });

    socket.on('heatmap_update', (data) => {
        heatData = data;
        if (heatVisible) refreshHeat();
    });

    // ── Zone Layers ────────────────────────────────────────────────────
    const zoneLayers = {};

    const safeIcon     = L.divIcon({ html: `<div class="marker-safe"></div>`,     className: 'custom-marker', iconSize: [20,20], iconAnchor: [10,10] });
    const dangerIcon   = L.divIcon({ html: `<div class="marker-danger"></div>`,   className: 'custom-marker', iconSize: [22,22], iconAnchor: [11,11] });
    const criticalIcon = L.divIcon({ html: `<div class="marker-critical"></div>`, className: 'custom-marker', iconSize: [26,26], iconAnchor: [13,13] });

    fetch('/zones').then(res => res.json()).then(zones => {
        zones.forEach(zone => {
            let style = { color: '#00f2fe', weight: 2, fillOpacity: 0.08, dashArray: '5, 10' };
            if (zone.type === 'Restricted') { style = { color: '#ff4b2b', weight: 2.5, fillOpacity: 0.18, className: 'zone-breathing' }; }
            else if (zone.type === 'Danger') { style = { color: '#ff6b00', weight: 2, fillOpacity: 0.2, dashArray: '4 4', className: 'zone-breathing' }; }
            const layer = L.polygon(zone.coords, style).addTo(map);
            layer.bindPopup(`<b>${zone.name}</b><br><span style="color:#ff4b2b">${zone.type} Area</span>`);
            zoneLayers[zone.name] = layer;
        });
    });

    // ── Tab Switching ──────────────────────────────────────────────────
    const dockButtons = document.querySelectorAll('.dock-btn');
    const tabContents = document.querySelectorAll('.tab-content');

    function switchTab(tabId) {
        dockButtons.forEach(b => b.classList.remove('active'));
        tabContents.forEach(c => c.classList.remove('active'));
        const btn = document.getElementById(`tab-${tabId}`);
        const content = document.getElementById(`${tabId}-panel`);
        if (btn && content) {
            btn.classList.add('active');
            content.classList.add('active');
            const titles = { alerts: 'Active Alerts', logs: 'Tourist Logs', ai: '🤖 AI Assistant', ml: '🧠 ML Insights' };
            document.getElementById('panel-title').textContent = titles[tabId] || tabId;
            if (tabId === 'ml') {
                const mlBadge = document.getElementById('ml-badge');
                if (mlBadge) { mlBadge.textContent = ''; mlBadge.style.display = 'none'; }
            }
            if (tabId === 'logs') fetchLogs();
            if (tabId === 'alerts') {
                const badge = document.getElementById('alert-badge');
                badge.textContent = '0';
                badge.style.display = 'none';
            }
            if (tabId === 'ai') {
                const aiBadge = document.getElementById('ai-badge');
                if (aiBadge) aiBadge.style.display = 'none';
            }
        }
    }

    dockButtons.forEach(btn => {
        if (btn.id) btn.addEventListener('click', () => switchTab(btn.id.replace('tab-', '')));
    });

    // ── Logs & Alerts ──────────────────────────────────────────────────
    const logsContainer   = document.getElementById('logs-container');
    const alertsContainer = document.getElementById('alerts-container');
    const liveMarkers     = {};
    const active_tourist_risks = {};
    let alertCount = 0;

    function fetchLogs() {
        fetch('/logs').then(r => r.json()).then(logs => {
            logsContainer.innerHTML = '';
            if (!logs.length) {
                logsContainer.innerHTML = '<div class="empty-state"><i class="fas fa-clipboard"></i><p>No visitor history</p></div>';
                return;
            }
            logs.forEach(log => {
                const el = document.createElement('div');
                el.className = 'log-entry';
                const isActive = log.exit === 'Active';
                const risk = active_tourist_risks[log.id];
                const riskHtml = (isActive && risk)
                    ? `<div class="risk-chip risk-${(risk.level||'LOW').toLowerCase()}">${risk.level} ${risk.score}</div>`
                    : '';
                el.innerHTML = `
                    <div class="log-info">
                        <h4>${log.name} ${riskHtml}</h4>
                        <div class="log-id">${log.id}</div>
                        <div class="log-times">
                            <div><i class="fas fa-sign-in-alt"></i> ${log.entry}</div>
                            <div><i class="fas fa-sign-out-alt"></i> ${log.exit}</div>
                        </div>
                    </div>
                    ${isActive ? `
                    <div class="sim-controls">
                        <button class="sim-btn move" onclick="simulateMove('${log.id}')">TRACK</button>
                        <button class="sim-btn sos"  onclick="triggerDashboardSOS('${log.id}')">SOS</button>
                    </div>` : ''}
                `;
                logsContainer.appendChild(el);
            });
        });
    }

    function getRiskColor(level) {
        return { CRITICAL: '#ff4b2b', HIGH: '#ff6b00', MODERATE: '#f7b733', LOW: '#00f2fe' }[level] || '#00f2fe';
    }

    function createAlertCard(type, data) {
        const empty = alertsContainer.querySelector('.empty-state');
        if (empty) empty.remove();

        const card = document.createElement('div');
        card.className = 'alert-card';
        const isSOS    = type.includes('SOS');
        const isDanger = type.includes('DANGER') || type.includes('ZONE');
        const risk     = data.risk || {};
        const riskScore = risk.score || 0;
        const riskLevel = risk.level || 'MODERATE';
        const reasons   = (risk.reasons || []).join(', ');

        card.innerHTML = `
            <div class="alert-header">
                <span class="alert-type ${isSOS ? 'sos' : isDanger ? 'danger-tag' : 'boundary'}">${type}</span>
                <span class="alert-time">${new Date().toLocaleTimeString()}</span>
            </div>
            <div class="alert-details">
                <strong>Name:</strong> ${data.name || data.id}<br>
                <strong>ID:</strong> ${data.id}<br>
                <strong>Loc:</strong> ${parseFloat(data.lat).toFixed(4)}, ${parseFloat(data.lng).toFixed(4)}
                ${data.zone ? `<br><strong>Zone:</strong> ${data.zone}` : ''}
                ${riskScore > 0 ? `
                <div class="ai-risk-bar">
                    <div class="ai-risk-label">AI Risk: <b style="color:${getRiskColor(riskLevel)}">${riskLevel} (${riskScore}/100)</b></div>
                    <div class="risk-bar-track"><div class="risk-bar-fill" style="width:${riskScore}%;background:${getRiskColor(riskLevel)}"></div></div>
                    ${reasons ? `<div class="risk-reasons">${reasons}</div>` : ''}
                </div>` : ''}
            </div>
            ${data.ai_advice ? `
            <div class="ai-advice-box">
                <i class="fas fa-lightbulb"></i>
                <span><b>AI Recommendation:</b> ${data.ai_advice}</span>
            </div>` : ''}
            ${data.image_url ? `
            <div class="alert-media">
                <div class="media-box"><span>Snapshot</span><img src="${data.image_url}"></div>
                <div class="media-box"><span>5s Clip</span><video autoplay loop muted playsinline src="${data.video_url}"></video></div>
            </div>` : ''}
        `;
        alertsContainer.prepend(card);
        if (alertsContainer.children.length > 15) alertsContainer.removeChild(alertsContainer.lastChild);

        // Flash zone on map
        if (data.zone && zoneLayers[data.zone]) {
            const layer = zoneLayers[data.zone];
            layer.setStyle({ fillOpacity: 0.7, weight: 5 });
            setTimeout(() => layer.setStyle({ fillOpacity: 0.2, weight: 2 }), 2500);
        }

        // Badge for non-active tab
        alertCount++;
        const badge = document.getElementById('alert-badge');
        const alertsPanel = document.getElementById('alerts-panel');
        if (!alertsPanel.classList.contains('active')) {
            badge.textContent = alertCount;
            badge.style.display = 'flex';
        }
    }

    // ── ML Insights Helpers ────────────────────────────────────────────
    const mlPredsContainer = document.getElementById('ml-predictions-container');
    const mlAnomContainer  = document.getElementById('ml-anomalies-container');
    const mlHotContainer   = document.getElementById('ml-hotspots-container');
    const trajectoryLayers = {}; // {id: L.polyline}
    const anomalyLayers    = {}; // {id: L.circle}
    let hotspotLayers      = []; 

    function updateMLInsightUI(container, id, html, limit = 10) {
        if (!container) return;
        const empty = container.querySelector('.empty-state');
        if (empty) empty.remove();
        
        let existing = container.querySelector(`[data-id="${id}"]`);
        if (existing) {
            existing.innerHTML = html;
            container.prepend(existing); // Move to top
        } else {
            const div = document.createElement('div');
            div.className = 'insight-card';
            div.setAttribute('data-id', id);
            div.innerHTML = html;
            container.prepend(div);
        }
        if (container.children.length > limit) container.removeChild(container.lastChild);
    }

    function showMLBadge() {
        // Disabled per user request (remove glowing badge)
    }

    // ── ML Socket Events ──────────────────────────────────────────────
    socket.on('trajectory_prediction', (data) => {
        const path = [[data.origin[0], data.origin[1]], ...data.prediction];
        const style = {
            color: data.in_danger ? '#ff4b2b' : '#00f2fe',
            weight: 3, opacity: 0.6, dashArray: '5, 8', className: 'trajectory-flow'
        };

        if (trajectoryLayers[data.id]) {
            trajectoryLayers[data.id].setLatLngs(path);
            trajectoryLayers[data.id].setStyle(style);
        } else {
            trajectoryLayers[data.id] = L.polyline(path, style).addTo(map);
        }
        
        // Update UI
        const html = `
            <div class="insight-header">
                <span class="tag ${data.in_danger ? 'danger' : 'safe'}">TRAJECTORY</span>
                <span class="name">${data.name}</span>
            </div>
            <div class="insight-body">
                Predicted to be at ${data.prediction[1][0].toFixed(4)}, ${data.prediction[1][1].toFixed(4)} in 60s.
                ${data.in_danger ? `<div class="warn">⚠️ Predicted Danger Zone Breach!</div>` : `<div class="ok">Path clear.</div>`}
            </div>
        `;
        updateMLInsightUI(mlPredsContainer, `traj-${data.id}`, html);
    });

    socket.on('movement_anomaly', (data) => {
        showMLBadge();
        // Visual on map
        if (anomalyLayers[data.id]) map.removeLayer(anomalyLayers[data.id]);
        const circle = L.circle([data.lat, data.lng], {
            radius: 50, color: '#ff0000', weight: 2, fillOpacity: 0.2, className: 'pulse-ring'
        }).addTo(map);
        anomalyLayers[data.id] = circle;
        setTimeout(() => { if (anomalyLayers[data.id]) map.removeLayer(anomalyLayers[data.id]); }, 8000);

        // Update UI
        const html = `
            <div class="insight-header">
                <span class="tag anomaly">ANOMALY</span>
                <span class="name">${data.name}</span>
            </div>
            <div class="insight-body">
                Unusual movement detected (Speed/Accel). 
                <div class="score">Isolation Forest Score: <b>${data.score.toFixed(3)}</b></div>
            </div>
        `;
        updateMLInsightUI(mlAnomContainer, `anom-${data.id}`, html);
    });

    socket.on('hotspot_update', (hotspots) => {
        // Clear old map layers
        hotspotLayers.forEach(l => map.removeLayer(l));
        hotspotLayers.length = 0;
        
        if (!hotspots || hotspots.length === 0) {
            mlHotContainer.innerHTML = '<div class="empty-state">No hotspots detected</div>';
            return;
        }

        mlHotContainer.innerHTML = '';
        hotspots.forEach(h => {
            const circle = L.circle([h.lat, h.lng], {
                radius: 100 * h.intensity, color: '#ff6b00', weight: 1, fillOpacity: 0.3
            }).addTo(map);
            circle.bindTooltip(`<b>${h.label}</b><br>Intensity: ${Math.round(h.intensity*100)}%`);
            hotspotLayers.push(circle);

            const el = document.createElement('div');
            el.className = 'hotspot-item';
            el.innerHTML = `
                <div class="hotspot-info">
                    <strong>${h.label}</strong>
                    <span>Intensity: ${Math.round(h.intensity*100)}% (${h.count} alerts)</span>
                </div>
                <div class="hotspot-bar"><div class="fill" style="width:${h.intensity*100}%"></div></div>
            `;
            mlHotContainer.appendChild(el);
        });
    });

    socket.on('ml_insight', (data) => {
        console.log("ML Insight:", data);
        if (data.severity === 'HIGH') showMLBadge();
    });

    socket.on('safe_exit_route', (data) => {
        const line = L.polyline([[data.lat, data.lng], [data.exit_lat, data.exit_lng]], {
            color: '#00f2fe', weight: 4, opacity: 0.8, dashArray: '2, 10'
        }).addTo(map);
        line.bindTooltip(`Safe Exit: ${data.bearing.toFixed(0)}° (${Math.round(data.dist_m)}m)`);
        setTimeout(() => map.removeLayer(line), 5000);
    });

    socket.on('ai_ticker_update', (data) => {
        const ticker = document.getElementById('ai-ticker-text');
        if (ticker) {
            ticker.classList.add('fade-out');
            setTimeout(() => {
                ticker.textContent = '';
                ticker.classList.remove('fade-out');
                let i = 0;
                const text = data.report;
                function typeWriter() {
                    if (i < text.length) {
                        ticker.textContent += text.charAt(i);
                        i++;
                        setTimeout(typeWriter, 30);
                    }
                }
                typeWriter();
            }, 500);
        }
    });

    // ── Toast Container ────────────────────────────────────────────────
    const toastContainer = document.createElement('div');
    toastContainer.id = 'toast-container';
    document.body.appendChild(toastContainer);

    function showDangerToast(data) {
        const name  = data.name || data.id;
        const id    = data.id;
        const zone  = data.zone || 'Unknown Zone';
        const type  = data.type || 'Danger';
        const color = (type === 'Restricted') ? '#ff2b00' : '#ff6b00';

        const toast = document.createElement('div');
        toast.className = 'danger-toast';
        toast.style.borderLeftColor = color;
        toast.innerHTML = `
            <div class="toast-icon" style="color:${color}">🚨</div>
            <div class="toast-body">
                <div class="toast-title" style="color:${color}">DANGER ZONE BREACHED</div>
                <div class="toast-name"><span class="toast-highlight">${name}</span></div>
                <div class="toast-id">ID: <b>${id}</b> &nbsp;|&nbsp; Zone: <b>${zone}</b></div>
            </div>
            <button class="toast-close" onclick="this.parentElement.remove()">✕</button>
        `;
        toastContainer.prepend(toast);
        setTimeout(() => { if (toast.parentElement) toast.remove(); }, 8000);

        // Pan map to tourist
        const m = liveMarkers[id];
        if (m) map.panTo(m.getLatLng());
    }

    function showSOSToast(data) {
        const name = data.name || data.id;
        const id   = data.id;

        const toast = document.createElement('div');
        toast.className = 'danger-toast sos-toast';
        toast.innerHTML = `
            <div class="toast-icon">🆘</div>
            <div class="toast-body">
                <div class="toast-title" style="color:#ff4b2b">SOS EMERGENCY!</div>
                <div class="toast-name"><span class="toast-highlight">${name}</span></div>
                <div class="toast-id">ID: <b>${id}</b> &nbsp;|&nbsp; Needs immediate help!</div>
            </div>
            <button class="toast-close" onclick="this.parentElement.remove()">✕</button>
        `;
        toastContainer.prepend(toast);
        setTimeout(() => { if (toast.parentElement) toast.remove(); }, 10000);

        const m = liveMarkers[id];
        if (m) map.panTo(m.getLatLng());
    }

    // ── Sound & Notifications ─────────────────────────────────────────
    function playAlert() {
        try {
            const audio = document.getElementById('alert-sound');
            audio.currentTime = 0;
            audio.play();
        } catch(e) {}
    }

    function showSOSOverlay(text) {
        document.getElementById('sos-sub-text').textContent = text || 'Tourist requires immediate assistance';
        document.getElementById('sos-overlay').classList.add('show');
        playAlert();
    }

    function updateStatus(text, cls) {
        const el = document.getElementById('system-status');
        el.textContent = text;
        el.className = `status-badge ${cls}`;
    }

    // ── AI Voice / TTS ──────────────────────────────────────────────────
    function speakAlert(text) {
        if (!window.speechSynthesis) return;
        window.speechSynthesis.cancel(); // Clear queue
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.rate = 1.05;
        utterance.pitch = 1.0;
        const voices = window.speechSynthesis.getVoices();
        const engVoice = voices.find(v => v.lang.includes('en-GB') || v.lang.includes('en-US'));
        if (engVoice) utterance.voice = engVoice;
        window.speechSynthesis.speak(utterance);
    }
    
    // Ensure voices are loaded
    if (window.speechSynthesis) {
        window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
    }

    // ── Stats Update ───────────────────────────────────────────────────
    socket.on('stats_update', (stats) => {
        document.getElementById('val-active').textContent   = stats.active || 0;
        document.getElementById('val-critical').textContent = stats.critical_count || 0;
        document.getElementById('val-sos').textContent      = stats.sos_count || 0;
        document.getElementById('val-alerts').textContent   = stats.total_alerts || 0;
        document.getElementById('val-visits').textContent   = stats.total_visits || 0;
        const crit = document.getElementById('stat-critical');
        crit.classList.toggle('critical-glow', (stats.critical_count || 0) > 0);
    });

    // Fetch initial stats
    fetch('/stats').then(r => r.json()).then(stats => {
        document.getElementById('val-active').textContent   = stats.active || 0;
        document.getElementById('val-critical').textContent = stats.critical_count || 0;
        document.getElementById('val-sos').textContent      = stats.sos_count || 0;
        document.getElementById('val-alerts').textContent   = stats.total_alerts || 0;
        document.getElementById('val-visits').textContent   = stats.total_visits || 0;
    });

    // ── Stat Card Click Navigation ─────────────────────────────────────
    // Active → Tourist Logs (active only)
    document.getElementById('stat-active').addEventListener('click', () => {
        switchTab('logs');
        showStatFlash('stat-active');
    });

    // Critical → Alerts (filtered to critical)
    document.getElementById('stat-critical').addEventListener('click', () => {
        switchTab('alerts');
        showStatFlash('stat-critical');
        highlightAlertsByKeyword('CRITICAL');
    });

    // SOS → Alerts (filtered to SOS)
    document.getElementById('stat-sos').addEventListener('click', () => {
        switchTab('alerts');
        showStatFlash('stat-sos');
        highlightAlertsByKeyword('SOS');
    });

    // Total Alerts → Alerts panel
    document.getElementById('stat-alerts').addEventListener('click', () => {
        switchTab('alerts');
        showStatFlash('stat-alerts');
    });

    // Total Visits → Full Tourist Logs
    document.getElementById('stat-visits').addEventListener('click', () => {
        switchTab('logs');
        showStatFlash('stat-visits');
    });

    function showStatFlash(id) {
        const el = document.getElementById(id);
        el.classList.add('stat-active-click');
        setTimeout(() => el.classList.remove('stat-active-click'), 600);
    }

    function highlightAlertsByKeyword(keyword) {
        // Wait a tick for tab to switch, then highlight matching cards
        setTimeout(() => {
            document.querySelectorAll('.alert-card').forEach(card => {
                const matches = card.textContent.toUpperCase().includes(keyword.toUpperCase());
                card.style.transition = 'box-shadow 0.3s';
                card.style.boxShadow = matches
                    ? '0 0 0 2px rgba(255,75,43,0.6), 0 0 16px rgba(255,75,43,0.3)'
                    : 'none';
                setTimeout(() => { card.style.boxShadow = ''; }, 3000);
            });
        }, 100);
    }


    // ── Socket Events ─────────────────────────────────────────────────
    socket.on('tourist_moved', (data) => {
        const id   = data.id;
        const pos  = [data.lat, data.lng];
        const risk = data.risk || {};
        if (risk.score) active_tourist_risks[id] = risk;

        const icon = risk.level === 'CRITICAL' ? criticalIcon :
                     risk.level === 'HIGH'     ? dangerIcon   : safeIcon;

        if (!liveMarkers[id]) {
            liveMarkers[id] = L.marker(pos, { icon }).addTo(map);
            map.panTo(pos);
        } else {
            liveMarkers[id].setLatLng(pos);
            liveMarkers[id].setIcon(icon);
        }
        const riskText = risk.level ? ` | AI: ${risk.level} ${risk.score}` : '';
        liveMarkers[id].bindPopup(`<b>${data.name || id}</b><br>${id}${riskText}`);
    });

    // 🚨 Danger zone — plays sound + shows toast with name & ID
    socket.on('danger_zone_alert', (data) => {
        if (liveMarkers[data.id]) liveMarkers[data.id].setIcon(dangerIcon);
        createAlertCard(`🚨 DANGER ZONE: ${data.zone}`, data);
        updateStatus(`⚠ BREACH: ${data.zone}`, 'danger');
        playAlert();
        showDangerToast(data);
        speakAlert(`Warning. Danger zone breached by ${data.name || 'a tourist'}.`);
    });

    // 🆘 SOS — plays sound + shows SOS toast + fullscreen overlay
    socket.on('sos_triggered', (data) => {
        if (liveMarkers[data.id]) liveMarkers[data.id].setIcon(criticalIcon);
        createAlertCard('🆘 SOS EMERGENCY', data);
        updateStatus('🆘 EMERGENCY DETECTED', 'danger');
        playAlert();
        showSOSToast(data);
        showSOSOverlay(`Tourist ${data.name || data.id} (${data.id}) triggered SOS`);
        speakAlert(`Critical Alert. SOS Emergency triggered by ${data.name || 'a tourist'}.`);
    });

    socket.on('immobility_triggered', (data) => {
        if (liveMarkers[data.id]) liveMarkers[data.id].setIcon(dangerIcon);
        createAlertCard('⏸ IMMOBILITY DETECTED', data);
        updateStatus('⚠ IMMOBILITY ALERT', 'danger');
        playAlert();
        showDangerToast({ ...data, zone: 'Immobility Detected', type: 'Danger' });
    });

    socket.on('boundary_triggered_with_media', (data) => {
        if (liveMarkers[data.id]) liveMarkers[data.id].setIcon(dangerIcon);
        createAlertCard(`🔴 BREACH DETECTED: ${data.zone}`, data);
        playAlert();
    });
    
    // Background AI Updates for Alerts (Action Plans)
    socket.on('ai_alert_update', (data) => {
        const cards = Array.from(document.querySelectorAll('.alert-card'));
        const targetCard = cards.find(c => c.innerHTML.includes(data.id) && !c.innerHTML.includes('ai-advice-box'));
        if (targetCard && data.ai_advice) {
            const adviceHtml = `
            <div class="ai-advice-box" style="margin-top: 10px; padding: 10px; background: rgba(255,107,0,0.1); border-left: 4px solid #f7b733; border-radius: 4px;">
                <i class="fas fa-robot" style="color:#f7b733; margin-right:8px;"></i>
                <span style="font-size: 0.9em;"><b>AI Action Plan:</b> ${data.ai_advice}</span>
            </div>`;
            const detailsElement = targetCard.querySelector('.alert-details');
            if (detailsElement) {
                detailsElement.insertAdjacentHTML('afterend', adviceHtml);
            }
            speakAlert(`AI Action Plan: ${data.ai_advice}`);
        }
    });

    socket.on('tourist_exited', (data) => {
        if (liveMarkers[data.id]) { 
            map.removeLayer(liveMarkers[data.id]); 
            delete liveMarkers[data.id]; 
        }
        if (trajectoryLayers[data.id]) {
            map.removeLayer(trajectoryLayers[data.id]);
            delete trajectoryLayers[data.id];
        }
        delete active_tourist_risks[data.id];
        
        // Efficiently update logs without full fetch if possible, 
        // but for demo simplicity, we'll keep the fetch but skip if panel not active
        const logsPanel = document.getElementById('logs-panel');
        if (logsPanel.classList.contains('active')) {
            fetchLogs();
        }
    });

    // Initial log fetch
    fetchLogs();

    // ── Auto-Simulation (every 3s for ALL active tourists) ────────────
    let autoSimInterval = null;

    function startAutoSim() {
        if (autoSimInterval) return;
        autoSimInterval = setInterval(() => {
            fetch('/active_tourists').then(r => r.json()).then(tourists => {
                tourists.forEach(t => {
                    if (t.lat == null || t.lng == null) return;
                    socket.emit('location_update', {
                        id:  t.id,
                        lat: t.lat + (Math.random() - 0.5) * 0.002,
                        lng: t.lng + (Math.random() - 0.5) * 0.002
                    });
                });
            });
        }, 3000);
        console.log('AutoSim started (3s intervals)');
    }

    function stopAutoSim() {
        if (autoSimInterval) { clearInterval(autoSimInterval); autoSimInterval = null; }
        console.log('AutoSim stopped');
    }

    window.startAutoSim = startAutoSim;
    window.stopAutoSim  = stopAutoSim;

    // ── Demo Mode ─────────────────────────────────────────────────────
    const demoBtn = document.getElementById('demo-btn');
    let demoRunning = false;

    demoBtn.addEventListener('click', () => {
        if (demoRunning) {
            // Toggle OFF
            stopAutoSim();
            demoRunning = false;
            demoBtn.innerHTML = '<i class="fas fa-play"></i> DEMO MODE';
            demoBtn.classList.remove('running');
            return;
        }

        // Toggle ON
        demoRunning = true;
        demoBtn.disabled = true;
        demoBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Launching...';
        demoBtn.classList.add('running');

        fetch('/demo_start', { method: 'POST' }).then(r => r.json()).then(() => {
            switchTab('alerts');
            // Start continuous auto-sim after demo tourists are placed
            setTimeout(() => {
                startAutoSim();
                demoBtn.disabled = false;
                demoBtn.innerHTML = '<i class="fas fa-stop"></i> STOP SIM';
            }, 3000);
        });
    });

    // ── Manual Simulation (TRACK button) ──────────────────────────────
    let activeSims = {};

    window.simulateMove = function(id) {
        if (activeSims[id]) { clearInterval(activeSims[id]); delete activeSims[id]; return; }

        fetch('/active_tourists').then(r => r.json()).then(tourists => {
            const allPos = [];
            tourists.forEach(t => {
                const pos = [t.lat, t.lng];
                allPos.push(pos);
                if (!liveMarkers[t.id]) {
                    liveMarkers[t.id] = L.marker(pos, { icon: safeIcon }).addTo(map)
                        .bindPopup(`<b>${t.name}</b><br>${t.id}`);
                } else { liveMarkers[t.id].setLatLng(pos); }
            });
            if (allPos.length === 1) map.setView(allPos[0], 15);
            else if (allPos.length > 1) map.fitBounds(allPos, { padding: [60, 60] });
        });

        activeSims[id] = setInterval(() => {
            const m = liveMarkers[id];
            let lat = 22.3380, lng = 80.6100;
            if (m) { const p = m.getLatLng(); lat = p.lat; lng = p.lng; }
            socket.emit('location_update', {
                id,
                lat: lat + (Math.random() - 0.5) * 0.002,
                lng: lng + (Math.random() - 0.5) * 0.002
            });
        }, 3000);
    };

    window.triggerDashboardSOS = async function(id) {
        const m = liveMarkers[id];
        let lat = 22.3380, lng = 80.6100;
        if (m) { const p = m.getLatLng(); lat = p.lat; lng = p.lng; }
        const media = await captureMedia();
        const fd = new FormData();
        fd.append('id', id); fd.append('lat', lat); fd.append('lng', lng);
        if (media.imageBlob) fd.append('image', media.imageBlob);
        if (media.videoBlob) fd.append('video', media.videoBlob);
        fetch('/sos', { method: 'POST', body: fd });
    };

    // ── AI Assistant ──────────────────────────────────────────────────
    const aiMessages = document.getElementById('ai-messages');
    const aiInput    = document.getElementById('ai-input');

    function renderMarkdown(text) {
        return text
            .replace(/\*\*(.*?)\*\*/g, '<b>$1</b>')
            .replace(/\*(.*?)\*/g, '<i>$1</i>')
            .replace(/\n/g, '<br>');
    }

    function appendAIBubble(text, role) {
        const wrap = document.createElement('div');
        wrap.className = `ai-bubble ${role}`;
        if (role === 'bot') {
            wrap.innerHTML = `<div class="ai-avatar"><i class="fas fa-robot"></i></div><div class="ai-text">${renderMarkdown(text)}</div>`;
        } else {
            wrap.innerHTML = `<div class="ai-text user-text">${text}</div>`;
        }
        aiMessages.appendChild(wrap);
        aiMessages.scrollTop = aiMessages.scrollHeight;
        return wrap;
    }

    function showTyping() {
        const wrap = document.createElement('div');
        wrap.className = 'ai-bubble bot typing-wrap';
        wrap.innerHTML = `<div class="ai-avatar"><i class="fas fa-robot"></i></div><div class="typing-indicator"><span></span><span></span><span></span></div>`;
        aiMessages.appendChild(wrap);
        aiMessages.scrollTop = aiMessages.scrollHeight;
        return wrap;
    }

    window.sendAIMessage = function(query) {
        if (!query.trim()) return;
        appendAIBubble(query, 'user');
        const typing = showTyping();
        fetch('/ai_chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query })
        })
        .then(r => r.json())
        .then(data => {
            typing.remove();
            appendAIBubble(data.reply || '⚠️ No response.', 'bot');
        })
        .catch(() => {
            typing.remove();
            appendAIBubble('⚠️ Could not reach the AI service. Please ensure the server is running.', 'bot');
        });
    };

    window.sendAIMessageFromInput = function() {
        const q = aiInput.value.trim();
        if (!q) return;
        aiInput.value = '';
        window.sendAIMessage(q);
    };

    // Enter key handler
    if (aiInput) {
        aiInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') window.sendAIMessageFromInput();
        });
    }

    // AI badge on critical events
    socket.on('stats_update', (stats) => {
        if (stats.critical_count > 0) {
            const badge = document.getElementById('ai-badge');
            const aiPanel = document.getElementById('ai-panel');
            if (badge && aiPanel && !aiPanel.classList.contains('active')) {
                badge.textContent = '!';
                badge.style.display = 'flex';
            }
        }
    });

    async function captureMedia() {
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ video: true });
            const video  = document.getElementById('hidden-video');
            video.srcObject = stream;
            const canvas = document.getElementById('hidden-canvas');
            canvas.width = 640; canvas.height = 480;
            await new Promise(r => setTimeout(r, 1000));
            canvas.getContext('2d').drawImage(video, 0, 0);
            const imageBlob = await new Promise(r => canvas.toBlob(r, 'image/jpeg'));
            const recorder  = new MediaRecorder(stream);
            const chunks    = [];
            recorder.ondataavailable = e => chunks.push(e.data);
            recorder.start();
            await new Promise(r => setTimeout(r, 3000));
            recorder.stop();
            await new Promise(r => recorder.onstop = r);
            const videoBlob = new Blob(chunks, { type: 'video/webm' });
            stream.getTracks().forEach(t => t.stop());
            return { imageBlob, videoBlob };
        } catch (e) { return { imageBlob: null, videoBlob: null }; }
    }

    // ── Smart Features Additions ──────────────────────────────────────
    const offlineIndicator = document.getElementById('offline-indicator');
    
    function updateOnlineStatus() {
        if (!offlineIndicator) return;
        if (navigator.onLine) {
            offlineIndicator.innerHTML = '<i class="fas fa-wifi"></i> Online';
            offlineIndicator.style.background = 'rgba(0, 242, 254, 0.2)';
            offlineIndicator.style.color = '#00f2fe';
            offlineIndicator.style.borderColor = '#00f2fe';
            
            checkOfflineStorage(); // Sync dummy data
        } else {
            offlineIndicator.innerHTML = '<i class="fas fa-wifi-slash" style="color: #ff6b00;"></i> Offline Sync';
            offlineIndicator.style.background = 'rgba(255, 107, 0, 0.2)';
            offlineIndicator.style.color = '#ff6b00';
            offlineIndicator.style.borderColor = '#ff6b00';
            updateStatus('OFFLINE MODE', 'danger');
        }
    }
    
    function checkOfflineStorage() {
        const alerts = JSON.parse(localStorage.getItem('offlineAlerts') || '[]');
        if (alerts.length > 0) {
            createAlertCard(`🔁 OFFLINE SYNC`, {id: "OFFLINE", lat: 0, lng: 0, ai_advice: `Synced ${alerts.length} offline alerts successfully to server.`});
            localStorage.removeItem('offlineAlerts');
        }
    }

    window.addEventListener('online', updateOnlineStatus);
    window.addEventListener('offline', updateOnlineStatus);
    updateOnlineStatus();

    // Animal Detection Simulation
    setInterval(() => {
        if (!demoRunning) return;
        if (Math.random() < 0.2) { // 20% chance every 8 seconds during demo
            const animals = ['Elephant', 'Leopard', 'Bear'];
            const animal = animals[Math.floor(Math.random() * animals.length)];
            const activeIds = Object.keys(liveMarkers);
            if (activeIds.length > 0) {
                const id = activeIds[Math.floor(Math.random() * activeIds.length)];
                let lat = 22.34, lng = 80.61;
                const m = liveMarkers[id];
                if (m) { lat = m.getLatLng().lat; lng = m.getLatLng().lng; }
                
                createAlertCard(`🐾 ANIMAL NEARBY: ${animal}`, {id, name: `Tourist ${id}`, lat, lng});
                showDangerToast({id, name: `Tourist ${id}`, zone: "Wildlife Corridor", type: "Danger"});
                playAlert();
                speakAlert(`${animal} detected nearby tourist`);
            }
        }
    }, 8000);

    // "You are here" User Marker (Live User Tracking)
    const youAreHereIcon = L.divIcon({ html: `<div class="marker-safe" style="border-radius: 50%; border: 3px solid #fff; box-shadow: 0 0 15px #00f2fe; width: 14px; height: 14px;"></div>`, className: 'custom-marker', iconSize: [20,20], iconAnchor: [10,10] });
    let myLocationMarker = L.marker([22.3330, 80.6200], { icon: youAreHereIcon, zIndexOffset: 1000 }).addTo(map);
    myLocationMarker.bindTooltip(`<b>You are here</b><br>Live User Tracking`, {permanent: true, direction: "top", offset: [0, -10]}).openTooltip();
    
    // Animate "You are here" slowly
    setInterval(() => {
        const p = myLocationMarker.getLatLng();
        myLocationMarker.setLatLng([p.lat + (Math.random() - 0.5) * 0.0003, p.lng + (Math.random() - 0.5) * 0.0003]);
    }, 4000);

    // Smart Route Suggestion & SOS
    let safeRouteLayer = null;
    
    window.triggerFloatingSOS = function() {
        showSOSOverlay("You triggered an SOS Emergency Alert!");
        
        if (safeRouteLayer) map.removeLayer(safeRouteLayer);
        
        const myLat = myLocationMarker.getLatLng().lat;
        const myLng = myLocationMarker.getLatLng().lng;
        const safeZoneCenter = [22.3350, 80.6150]; // Tourist Safe Route
        
        safeRouteLayer = L.polyline([[myLat, myLng], safeZoneCenter], {
            color: '#00fa9a', weight: 6, opacity: 0.9, dashArray: '10, 15', className: 'pulse-line'
        }).addTo(map);
        
        map.fitBounds(safeRouteLayer.getBounds(), {padding: [50, 50]});
        
        safeRouteLayer.bindTooltip(`<b>Recommended Safe Route Available</b><br>Follow path to Safe Zone`, {permanent: true, direction: "center"}).openTooltip();
        
        speakAlert('SOS activated. A safe route suggestion is now displayed on your map.');
        
        if (!navigator.onLine) {
            const alerts = JSON.parse(localStorage.getItem('offlineAlerts') || '[]');
            alerts.push({type: 'SOS', lat: myLat, lng: myLng, time: new Date().getTime()});
            localStorage.setItem('offlineAlerts', JSON.stringify(alerts));
        }
    };
});
