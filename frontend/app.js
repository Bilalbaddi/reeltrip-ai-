/**
 * ReelTrip — Frontend Application Logic
 *
 * Handles user interaction, API communication, and DOM updates
 * for the video metadata extraction, Stage 2 analysis, Stage 3
 * location validation, and Stage 4 itinerary planning flow.
 */

// API base URL — empty string means same-origin (when served by FastAPI).
// If you serve the frontend from a different port (e.g. VS Code Live Server),
// set this to the backend URL, e.g. 'http://localhost:8002'
const API_BASE = '';

document.addEventListener('DOMContentLoaded', () => {
    // DOM element references
    const urlInput = document.getElementById('url-input');
    const submitBtn = document.getElementById('submit-btn');
    const loadingEl = document.getElementById('loading');
    const errorEl = document.getElementById('error-message');
    const resultEl = document.getElementById('result-card');
    const analysisProgress = document.getElementById('analysis-progress');
    const analysisCard = document.getElementById('analysis-card');
    const locationCard = document.getElementById('location-card');
    const itineraryCard = document.getElementById('itinerary-card');
    const enhancedItineraryCard = document.getElementById('enhanced-itinerary-card');
    const htlInputPanel = document.getElementById('htl-input-panel');
    const htlCityPanel = document.getElementById('htl-city-panel');
    const saveHtl1Btn = document.getElementById('save-htl1-btn');
    const runAgentBtn = document.getElementById('run-agent-btn');

    let activeUrl = '';
    let detectedVideoCity = '';
    let savedHtl1Payload = null;

    function wirePanelToggle(toggleId, bodyId) {
        const toggle = document.getElementById(toggleId);
        const body = document.getElementById(bodyId);
        if (!toggle || !body) return;
        toggle.addEventListener('click', () => {
            const panel = toggle.closest('.preferences-panel');
            if (!panel) return;
            if (panel.classList.contains('open')) {
                panel.classList.remove('open');
                body.style.display = 'none';
            } else {
                panel.classList.add('open');
                body.style.display = 'flex';
            }
        });
    }

    wirePanelToggle('htl-input-toggle', 'htl-input-body');
    wirePanelToggle('htl-city-toggle', 'htl-city-body');

    // Progress timer IDs for cleanup
    let progressTimers = [];

    // Leaflet map instance
    let leafletMap = null;

    // Event listeners
    submitBtn.addEventListener('click', handleSubmit);
    if (saveHtl1Btn) {
        saveHtl1Btn.addEventListener('click', handleSaveHtl1);
    }
    if (runAgentBtn) {
        runAgentBtn.addEventListener('click', handleRunAgent);
    }
    urlInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            handleSubmit();
        }
    });

    // Clear previous results when user pastes a new URL
    urlInput.addEventListener('paste', () => {
        resetAllUI();
    });

    /**
     * Show an error message to the user.
     */
    function showError(message) {
        errorEl.textContent = message;
        errorEl.style.display = 'block';
        resultEl.style.display = 'none';
        loadingEl.style.display = 'none';
        analysisProgress.style.display = 'none';
        analysisCard.style.display = 'none';
        locationCard.style.display = 'none';
        itineraryCard.style.display = 'none';
    }

    function hideError() {
        errorEl.style.display = 'none';
    }

    function showLoading() {
        loadingEl.style.display = 'flex';
        submitBtn.disabled = true;
        hideError();
        resetAllUI();
    }

    function hideLoading() {
        loadingEl.style.display = 'none';
        submitBtn.disabled = false;
    }

    /**
     * Reset all result UI elements to hidden state.
     */
    function resetAllUI() {
        resultEl.style.display = 'none';
        analysisCard.style.display = 'none';
        analysisProgress.style.display = 'none';
        locationCard.style.display = 'none';
        itineraryCard.style.display = 'none';
        if (enhancedItineraryCard) enhancedItineraryCard.style.display = 'none';
        if (htlInputPanel) htlInputPanel.style.display = 'none';
        if (htlCityPanel) htlCityPanel.style.display = 'none';
        savedHtl1Payload = null;
        if (runAgentBtn) runAgentBtn.disabled = false;
        if (saveHtl1Btn) saveHtl1Btn.disabled = false;

        // Reset all progress steps (including Stage 3 + Stage 4 + pricing)
        ['metadata', 'audio', 'vision', 'fusion', 'locate', 'places', 'planning', 'pricing'].forEach(step => {
            setStepStatus(step, 'waiting');
        });

        // Reset analysis card sections
        document.getElementById('partial-warning').style.display = 'none';
        document.getElementById('vibe-section').style.display = 'none';
        document.getElementById('locations-section').style.display = 'none';
        document.getElementById('summary-section').style.display = 'none';
        document.getElementById('transcript-section').style.display = 'none';
        document.getElementById('observations-section').style.display = 'none';
        document.getElementById('transcript-toggle').style.display = 'none';
        document.getElementById('transcript-full').style.display = 'none';

        // Reset Stage 3 sections
        document.getElementById('primary-destination').style.display = 'none';
        document.getElementById('map-section').style.display = 'none';
        document.getElementById('other-locations-section').style.display = 'none';
        document.getElementById('nearby-section').style.display = 'none';

        // Reset Stage 4 sections
        document.getElementById('day-plans-container').innerHTML = '';
        document.getElementById('budget-section').style.display = 'none';
        document.getElementById('tips-section').style.display = 'none';

        // Reset pricing stream status
        const pricingStreamEl = document.getElementById('pricing-stream-status');
        if (pricingStreamEl) {
            pricingStreamEl.style.display = 'none';
            pricingStreamEl.textContent = '';
        }

        const htlBody = document.getElementById('htl-input-body');
        if (htlBody) htlBody.style.display = 'none';
        if (htlInputPanel) htlInputPanel.classList.remove('open');
        const htlCityBody = document.getElementById('htl-city-body');
        if (htlCityBody) htlCityBody.style.display = 'none';
        if (htlCityPanel) htlCityPanel.classList.remove('open');

        // Destroy Leaflet map if exists
        if (leafletMap) {
            leafletMap.remove();
            leafletMap = null;
        }
    }

    /**
     * Set a progress step's visual status.
     * @param {string} stepName - One of: metadata, audio, vision, fusion, locate, places
     * @param {string} status - One of: waiting, active, done, skipped
     */
    function setStepStatus(stepName, status) {
        const stepEl = document.getElementById(`step-${stepName}`);
        const statusEl = document.getElementById(`step-${stepName}-status`);
        if (!stepEl || !statusEl) return;

        stepEl.classList.remove('active', 'done', 'skipped');
        if (status === 'active') {
            stepEl.classList.add('active');
            statusEl.textContent = 'running';
        } else if (status === 'done') {
            stepEl.classList.add('done');
            statusEl.textContent = 'done';
        } else if (status === 'skipped') {
            stepEl.classList.add('skipped');
            statusEl.textContent = 'skipped';
        } else {
            statusEl.textContent = 'waiting';
        }
    }

    /**
     * Clear all progress animation timers.
     */
    function clearProgressTimers() {
        progressTimers.forEach(id => clearTimeout(id));
        progressTimers = [];
    }

    /**
     * Format a large number into a compact human-readable string.
     */
    function formatNumber(num) {
        if (num == null) return '';
        if (num >= 1_000_000) {
            return (num / 1_000_000).toFixed(1).replace(/\.0$/, '') + 'M';
        }
        if (num >= 1_000) {
            return (num / 1_000).toFixed(1).replace(/\.0$/, '') + 'K';
        }
        return num.toLocaleString();
    }

    function getPlatformBadge(platform) {
        const label = platform === 'instagram' ? 'Instagram Reel' : 'YouTube Short';
        return `<span class="platform-badge ${platform}">${label}</span>`;
    }

    /**
     * Render the video metadata result card (Stage 1).
     */
    function renderResult(metadata) {
        if (!metadata) return;

        // Thumbnail
        const thumbnailWrapper = document.getElementById('thumbnail-wrapper');
        if (metadata.thumbnail) {
            thumbnailWrapper.innerHTML = `<img src="${metadata.thumbnail}" alt="Video thumbnail" />`;
        } else {
            thumbnailWrapper.innerHTML = '<div class="thumbnail-placeholder">No thumbnail available</div>';
        }

        document.getElementById('platform-badge-wrapper').innerHTML = getPlatformBadge(metadata.platform);
        document.getElementById('result-title').textContent = metadata.title || 'Untitled Video';

        const durationEl = document.getElementById('result-duration');
        durationEl.textContent = metadata.duration_formatted
            ? `\u23F1 ${metadata.duration_formatted}`
            : '\u23F1 Unknown duration';

        const uploaderEl = document.getElementById('result-uploader');
        uploaderEl.textContent = metadata.uploader
            ? `\uD83D\uDC64 ${metadata.uploader}`
            : '\uD83D\uDC64 Unknown creator';

        const viewsEl = document.getElementById('result-views');
        if (metadata.view_count != null) {
            viewsEl.textContent = `\uD83D\uDC41 ${formatNumber(metadata.view_count)} views`;
            viewsEl.style.display = '';
        } else {
            viewsEl.style.display = 'none';
        }

        const descEl = document.getElementById('result-description');
        if (metadata.description) {
            let desc = metadata.description;
            if (desc.length > 200) {
                desc = desc.substring(0, 200) + '...';
            }
            descEl.textContent = desc;
            descEl.style.display = '';
        } else {
            descEl.style.display = 'none';
        }

        // Hide "coming soon" box when analysis is available
        const comingSoon = document.getElementById('coming-soon-box');
        if (comingSoon) comingSoon.style.display = 'none';

        resultEl.style.display = 'none';
        void resultEl.offsetWidth;
        resultEl.style.display = 'block';
    }

    /**
     * Render the Stage 2 analysis results.
     */
    function renderAnalysis(analysis, partial, partialReason) {
        if (!analysis) return;

        analysisCard.style.display = 'none';
        void analysisCard.offsetWidth;
        analysisCard.style.display = 'flex';

        // Mark Stage 2 progress steps as done
        ['metadata', 'audio', 'vision', 'fusion'].forEach(step => {
            setStepStatus(step, 'done');
        });

        // Mark skipped steps
        if (analysis.transcription_skipped) setStepStatus('audio', 'skipped');
        if (analysis.vision_skipped) setStepStatus('vision', 'skipped');
        if (analysis.fusion_skipped) setStepStatus('fusion', 'skipped');

        // Partial warning
        if (partial && partialReason) {
            const warn = document.getElementById('partial-warning');
            document.getElementById('partial-reason-text').textContent = partialReason;
            warn.style.display = 'flex';
        }

        // Vibe badge
        if (analysis.dominant_vibe) {
            const vibeSection = document.getElementById('vibe-section');
            const badge = document.getElementById('vibe-badge');
            badge.textContent = analysis.dominant_vibe;
            badge.className = `vibe-badge vibe-${analysis.dominant_vibe.toLowerCase()}`;
            vibeSection.style.display = 'block';
        }

        // Location pills
        if (analysis.candidate_locations && analysis.candidate_locations.length > 0) {
            const section = document.getElementById('locations-section');
            const container = document.getElementById('locations-pills');
            container.innerHTML = analysis.candidate_locations
                .map(loc => `<span class="location-pill">\uD83D\uDCCD ${loc}</span>`)
                .join('');
            section.style.display = 'block';
        }

        // Content summary
        if (analysis.content_summary) {
            document.getElementById('summary-text').textContent = analysis.content_summary;
            document.getElementById('summary-section').style.display = 'block';
        }

        // Transcript
        if (analysis.transcript && analysis.transcript.text) {
            const full = analysis.transcript.text;
            const snippet = full.slice(0, 300);
            const isLong = full.length > 300;

            document.getElementById('transcript-snippet').textContent = isLong ? snippet + '\u2026' : snippet;
            document.getElementById('transcript-section').style.display = 'block';

            if (isLong) {
                const toggle = document.getElementById('transcript-toggle');
                const fullEl = document.getElementById('transcript-full');
                fullEl.textContent = full;
                toggle.style.display = 'inline';
                toggle.onclick = () => {
                    if (fullEl.style.display === 'none') {
                        fullEl.style.display = 'block';
                        toggle.textContent = 'Show less';
                    } else {
                        fullEl.style.display = 'none';
                        toggle.textContent = 'Show more';
                    }
                };
            }
        }

        // Visual observations
        if (analysis.frame_observations && analysis.frame_observations.length > 0) {
            const section = document.getElementById('observations-section');
            const list = document.getElementById('observations-list');
            list.innerHTML = '';

            analysis.frame_observations.forEach((obs, i) => {
                const parts = [];
                if (obs.location_type) parts.push(`Location: ${obs.location_type}`);
                if (obs.landmarks && obs.landmarks.length) parts.push(`Landmarks: ${obs.landmarks.join(', ')}`);
                if (obs.activities && obs.activities.length) parts.push(`Activities: ${obs.activities.join(', ')}`);
                if (obs.visible_text && obs.visible_text.length) parts.push(`Text: ${obs.visible_text.join(', ')}`);
                if (obs.geographic_clues && obs.geographic_clues.length) parts.push(`Clues: ${obs.geographic_clues.join(', ')}`);

                if (parts.length > 0) {
                    const li = document.createElement('li');
                    li.textContent = `Frame ${i + 1} (${obs.timestamp_seconds.toFixed(1)}s): ${parts.join(' | ')}`;
                    list.appendChild(li);
                } else if (obs.raw_observation && !obs.raw_observation.startsWith('Analysis failed')) {
                    const li = document.createElement('li');
                    li.textContent = `Frame ${i + 1}: ${obs.raw_observation.slice(0, 150)}`;
                    list.appendChild(li);
                }
            });

            if (list.children.length > 0) {
                section.style.display = 'block';
            }
        }
    }

    /**
     * Render Stage 3 location results: primary destination, map, other locations, nearby places.
     */
    function renderLocations(location) {
        if (!location) return;

        locationCard.style.display = 'none';
        void locationCard.offsetWidth;
        locationCard.style.display = 'flex';

        // Mark Stage 3 steps
        setStepStatus('locate', location.ranking_skipped ? 'skipped' : 'done');
        setStepStatus('places', location.geocoding_skipped ? 'skipped' : 'done');

        // ── Primary destination ──────────────────────────────────────────
        const primary = location.primary_place;
        if (primary && primary.validated) {
            const primarySection = document.getElementById('primary-destination');
            primarySection.style.display = 'flex';

            document.getElementById('primary-name').textContent = primary.name || primary.raw_name;
            document.getElementById('primary-address').textContent = primary.formatted_address || '';
            detectedVideoCity = (primary.name || primary.raw_name || '').trim();
            const videoCityEl = document.getElementById('pref-video-city');
            if (videoCityEl) {
                videoCityEl.value = detectedVideoCity;
            }
            const citiesEl = document.getElementById('pref-selected-cities');
            if (citiesEl && !citiesEl.value.trim()) {
                citiesEl.value = detectedVideoCity;
            }

            // Photo
            if (primary.photo && primary.photo.photo_url) {
                const img = document.getElementById('primary-photo');
                img.src = primary.photo.photo_url;
                img.style.display = 'block';
                document.getElementById('primary-photo-placeholder').style.display = 'none';
            }

            // Confidence badge
            const badge = document.getElementById('primary-confidence-badge');
            const conf = primary.confidence || 0;
            const confLabel = conf >= 0.75 ? 'High' : conf >= 0.45 ? 'Medium' : 'Low';
            const confClass = conf >= 0.75 ? 'confidence-high' : conf >= 0.45 ? 'confidence-medium' : 'confidence-low';
            badge.textContent = `${confLabel} confidence`;
            badge.className = `confidence-badge ${confClass}`;

            // Rating
            if (primary.rating) {
                document.getElementById('primary-rating').textContent = `\u2B50 ${primary.rating.toFixed(1)}`;
            }

            // Types
            if (primary.types && primary.types.length) {
                const humanTypes = primary.types
                    .filter(t => !['point_of_interest', 'establishment', 'geocode'].includes(t))
                    .slice(0, 3)
                    .map(t => t.replace(/_/g, ' '));
                document.getElementById('primary-types').textContent = humanTypes.join(' \u00B7 ');
            }

            // Editorial summary
            if (primary.editorial_summary) {
                const editorial = document.getElementById('primary-editorial');
                editorial.textContent = primary.editorial_summary;
                editorial.style.display = 'block';
            }

            // Maps link
            if (primary.google_maps_url) {
                const mapsLink = document.getElementById('primary-maps-link');
                mapsLink.href = primary.google_maps_url;
                mapsLink.style.display = 'inline-flex';
            }

            // Website link
            if (primary.website) {
                const siteLink = document.getElementById('primary-website-link');
                siteLink.href = primary.website;
                siteLink.style.display = 'inline-flex';
            }

            // Opening hours
            if (primary.opening_hours && primary.opening_hours.length) {
                const hoursSection = document.getElementById('primary-hours');
                const hoursList = document.getElementById('hours-list');
                hoursList.innerHTML = primary.opening_hours
                    .map(h => `<li>${h}</li>`)
                    .join('');
                hoursSection.style.display = 'block';
            }
        }

        // ── Leaflet Map ──────────────────────────────────────────────────
        const mapPoints = (location.validated_places || [])
            .filter(p => p.validated && p.latitude && p.longitude);

        if (mapPoints.length > 0) {
            document.getElementById('map-section').style.display = 'block';

            // Destroy previous map if exists
            if (leafletMap) {
                leafletMap.remove();
                leafletMap = null;
            }

            // Initialize map centered on primary or first point
            const center = primary && primary.latitude
                ? [primary.latitude, primary.longitude]
                : [mapPoints[0].latitude, mapPoints[0].longitude];

            leafletMap = L.map('map').setView(center, 12);

            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                attribution: '\u00A9 OpenStreetMap contributors',
                maxZoom: 19,
            }).addTo(leafletMap);

            // Add markers for all validated places
            const markers = [];
            mapPoints.forEach((place, index) => {
                const marker = L.marker([place.latitude, place.longitude]).addTo(leafletMap);
                const popupContent = `
                    <strong>${place.name || place.raw_name}</strong><br/>
                    ${place.formatted_address || ''}<br/>
                    ${place.rating ? '\u2B50 ' + place.rating : ''}
                    ${place.google_maps_url ? '<br/><a href="' + place.google_maps_url + '" target="_blank" style="color:#A099FF;">View on Maps \u2192</a>' : ''}
                `;
                marker.bindPopup(popupContent);
                if (index === 0) marker.openPopup();
                markers.push(marker);
            });

            // Fit bounds if multiple markers
            if (markers.length > 1) {
                const group = L.featureGroup(markers);
                leafletMap.fitBounds(group.getBounds().pad(0.2));
            }

            // Force Leaflet to recalculate size after DOM is visible
            setTimeout(() => {
                if (leafletMap) leafletMap.invalidateSize();
            }, 100);
        }

        // ── Other validated locations ────────────────────────────────────
        const otherPlaces = (location.validated_places || []).slice(1);
        if (otherPlaces.length > 0) {
            const section = document.getElementById('other-locations-section');
            const list = document.getElementById('other-locations-list');
            list.innerHTML = otherPlaces.map(p => `
                <div class="other-location-item">
                    <div style="flex:1;">
                        <div class="other-location-name">${p.name || p.raw_name}</div>
                        ${p.formatted_address ? `<div class="other-location-address">${p.formatted_address}</div>` : ''}
                    </div>
                    <span class="location-type-badge">${p.location_type || 'place'}</span>
                    ${p.google_maps_url ? `<a href="${p.google_maps_url}" target="_blank" class="maps-link" style="margin-left:0.5rem;">\uD83D\uDCCD</a>` : ''}
                </div>
            `).join('');
            section.style.display = 'block';
        }

        // ── Nearby places ────────────────────────────────────────────────
        const hasNearby = (location.nearby_attractions?.length || 0) +
                          (location.nearby_restaurants?.length || 0) +
                          (location.nearby_stays?.length || 0) > 0;

        if (hasNearby) {
            document.getElementById('nearby-section').style.display = 'block';

            const renderNearbyList = (containerId, items) => {
                const el = document.getElementById(containerId);
                if (!items || items.length === 0) {
                    el.innerHTML = '<div style="font-size:0.82rem;color:var(--color-text-secondary);padding:0.5rem;">No results found</div>';
                    return;
                }
                el.innerHTML = items.map(item => `
                    <div class="nearby-item">
                        <div class="nearby-item-info">
                            <div class="nearby-item-name">${item.name}</div>
                            ${item.vicinity ? `<div class="nearby-item-vicinity">${item.vicinity}</div>` : ''}
                        </div>
                        ${item.rating ? `<div class="nearby-item-rating">\u2B50 ${item.rating}</div>` : ''}
                    </div>
                `).join('');
            };

            renderNearbyList('nearby-attractions', location.nearby_attractions || []);
            renderNearbyList('nearby-restaurants', location.nearby_restaurants || []);
            renderNearbyList('nearby-stays', location.nearby_stays || []);

            // Tab switching
            document.querySelectorAll('.nearby-tab').forEach(tab => {
                tab.addEventListener('click', () => {
                    document.querySelectorAll('.nearby-tab').forEach(t => t.classList.remove('active'));
                    document.querySelectorAll('.nearby-list').forEach(l => {
                        l.style.display = 'none';
                        l.classList.remove('active');
                    });
                    tab.classList.add('active');
                    const target = document.getElementById(tab.dataset.target);
                    if (target) {
                        target.style.display = 'flex';
                        target.classList.add('active');
                    }
                });
            });
        }
    }

    /**
     * Render Stage 4 itinerary: day accordion, budget breakdown, travel tips.
     */
    function renderItinerary(itinerary) {
        console.log('[ReelTrip] renderItinerary called with:', itinerary ? 'itinerary object' : 'null/undefined');
        if (itinerary) {
            console.log('[ReelTrip] itinerary details:', {
                planning_skipped: itinerary.planning_skipped,
                days: itinerary.days?.length || 0,
                destination: itinerary.destination_name,
            });
        }

        if (!itinerary) {
            setStepStatus('planning', 'skipped');
            return;
        }

        // Mark planning step
        if (itinerary.planning_skipped) {
            setStepStatus('planning', 'skipped');
        } else {
            setStepStatus('planning', 'done');
        }

        // Don't render card if planning was skipped entirely
        if (itinerary.planning_skipped && (!itinerary.days || itinerary.days.length === 0)) {
            return;
        }

        itineraryCard.style.display = 'none';
        void itineraryCard.offsetWidth;
        itineraryCard.style.display = 'flex';

        // Header
        document.getElementById('itinerary-destination').textContent = itinerary.destination_name || 'Your Trip';
        document.getElementById('itinerary-days-badge').textContent = `${itinerary.trip_duration_days} day${itinerary.trip_duration_days !== 1 ? 's' : ''}`;

        const vibeBadge = document.getElementById('itinerary-vibe-badge');
        if (itinerary.overview) {
            vibeBadge.style.display = 'inline';
        } else {
            vibeBadge.style.display = 'none';
        }

        // Overview
        const overviewEl = document.getElementById('itinerary-overview');
        if (itinerary.overview) {
            overviewEl.textContent = itinerary.overview;
            overviewEl.style.display = 'block';
        } else {
            overviewEl.style.display = 'none';
        }

        // Best time to visit
        const bestTimeEl = document.getElementById('itinerary-best-time');
        if (itinerary.best_time_to_visit) {
            bestTimeEl.textContent = `Best time to visit: ${itinerary.best_time_to_visit}`;
            bestTimeEl.style.display = 'block';
        } else {
            bestTimeEl.style.display = 'none';
        }

        // ── Day Plans Accordion ──────────────────────────────────────────
        const container = document.getElementById('day-plans-container');
        container.innerHTML = '';

        if (itinerary.days && itinerary.days.length > 0) {
            itinerary.days.forEach((day, index) => {
                const dayDiv = document.createElement('div');
                dayDiv.className = `day-plan${index === 0 ? ' open' : ''}`;

                const slotsHTML = (day.slots || []).map(slot => {
                    const tipsHTML = slot.tips && slot.tips.length > 0
                        ? `<div class="slot-tips">${slot.tips.map(t => `<span class="slot-tip">${t}</span>`).join('')}</div>`
                        : '';

                    return `
                        <div class="time-slot">
                            <div class="slot-time">
                                <span class="slot-label">${slot.slot}</span>
                                <span class="slot-range">${slot.time_range || ''}</span>
                            </div>
                            <div class="slot-info">
                                <div class="slot-place">${slot.place_name}</div>
                                ${slot.place_address ? `<div class="slot-address">${slot.place_address}</div>` : ''}
                                <div class="slot-activity">${slot.activity}</div>
                                ${tipsHTML}
                            </div>
                            <div class="slot-meta">
                                <span class="slot-duration">${slot.duration_hours}h</span>
                                ${slot.google_maps_url ? `<a href="${slot.google_maps_url}" target="_blank" class="slot-maps-link">\uD83D\uDCCD</a>` : ''}
                            </div>
                        </div>
                    `;
                }).join('');

                dayDiv.innerHTML = `
                    <div class="day-plan-header" onclick="this.parentElement.classList.toggle('open')">
                        <div class="day-plan-title">
                            <span class="day-number">Day ${day.day_number}</span>
                            <span class="day-title-text">${day.day_title || ''}</span>
                        </div>
                        <div class="day-plan-meta">
                            <span class="day-theme">${day.theme || ''}</span>
                            <span class="day-chevron">\u25BC</span>
                        </div>
                    </div>
                    <div class="day-plan-slots">
                        ${slotsHTML}
                        ${day.day_notes ? `<div class="day-notes">${day.day_notes}</div>` : ''}
                    </div>
                `;

                container.appendChild(dayDiv);
            });
        }

        // Remove static budget UI from base itinerary; only show live budget from enhanced card.
        const budgetSection = document.getElementById('budget-section');
        if (budgetSection) {
            budgetSection.style.display = 'none';
        }

        // ── Travel Tips Section ──────────────────────────────────────────
        const tipsSection = document.getElementById('tips-section');
        if (itinerary.travel_tips && itinerary.travel_tips.length > 0) {
            tipsSection.style.display = 'block';
            const tipsList = document.getElementById('tips-list');
            tipsList.innerHTML = itinerary.travel_tips.map(tip => `
                <div class="tip-item">
                    <span class="tip-category-badge ${tip.importance || 'general'}">${tip.category}</span>
                    <span class="tip-text">${tip.tip}</span>
                </div>
            `).join('');
        }
    }

    function collectHtlInputs() {
        const tripType = document.getElementById('pref-trip-type')?.value || 'Couple';
        const tripDays = parseInt(document.getElementById('pref-trip-days')?.value) || 3;
        const budgetTier = document.getElementById('pref-budget-tier')?.value || 'mid-range';
        const estimatedBudgetInr = parseInt(document.getElementById('pref-budget-inr')?.value) || 0;
        const activityType = document.getElementById('pref-activity-type')?.value || 'general';
        const videoCity = (document.getElementById('pref-video-city')?.value || detectedVideoCity || '').trim();
        const originCity = (document.getElementById('pref-origin-city')?.value || '').trim();
        const transportMode = document.getElementById('pref-transport')?.value || 'train';
        const dietaryPreference = document.getElementById('pref-diet')?.value || 'No Preference';
        let familyMembers = parseInt(document.getElementById('pref-family-members')?.value) || 1;
        const adultsCount = parseInt(document.getElementById('pref-adults')?.value) || 1;
        const childrenCount = parseInt(document.getElementById('pref-children')?.value) || 0;
        const seniorCitizensCount = parseInt(document.getElementById('pref-seniors')?.value) || 0;
        const specialNotes = document.getElementById('pref-notes')?.value || '';

        const countedTotal = adultsCount + childrenCount + seniorCitizensCount;
        if (countedTotal > familyMembers) familyMembers = countedTotal;

        return {
            trip_days: tripDays,
            budget_tier: budgetTier,
            activity_type: activityType,
            video_city: videoCity,
            origin_city: originCity,
            transport_mode: transportMode,
            trip_type: tripType,
            family_members: familyMembers,
            adults_count: adultsCount,
            children_count: childrenCount,
            senior_citizens_count: seniorCitizensCount,
            estimated_budget_inr: estimatedBudgetInr,
            dietary_preference: dietaryPreference,
            special_notes: specialNotes,
        };
    }

    function collectSelectedCities() {
        const raw = (document.getElementById('pref-selected-cities')?.value || '').trim();
        if (!raw) return [];
        return raw.split(',').map(s => s.trim()).filter(Boolean);
    }

    function handleSaveHtl1() {
        if (!activeUrl) {
            showError('Fetch place details first.');
            return;
        }
        savedHtl1Payload = collectHtlInputs();
        if (htlCityPanel) htlCityPanel.style.display = 'block';
        const cityBody = document.getElementById('htl-city-body');
        if (cityBody) cityBody.style.display = 'flex';
        if (htlCityPanel) htlCityPanel.classList.add('open');
    }

    async function handleRunAgent() {
        if (!activeUrl) {
            showError('Fetch place details first, then run the HTL agent.');
            return;
        }
        if (!savedHtl1Payload) {
            showError('Save HTL 1 first, then continue to HTL 2.');
            return;
        }

        const selectedCities = collectSelectedCities();
        const finalPayload = {
            ...savedHtl1Payload,
            selected_cities: selectedCities,
        };

        const buildFallbackEnhanced = (baseItinerary) => {
            const route = [];
            const origin = (finalPayload.origin_city || '').trim();
            const videoCity = (finalPayload.video_city || '').trim();
            if (origin) route.push(origin);
            if (videoCity && route[route.length - 1]?.toLowerCase() !== videoCity.toLowerCase()) {
                route.push(videoCity);
            }
            (finalPayload.selected_cities || []).forEach((city) => {
                const c = (city || '').trim();
                if (c && route[route.length - 1]?.toLowerCase() !== c.toLowerCase()) {
                    route.push(c);
                }
            });

            const transit_legs = [];
            for (let i = 0; i < route.length - 1; i += 1) {
                transit_legs.push({
                    leg_sequence: i + 1,
                    from_location: route[i],
                    to_location: route[i + 1],
                    transport_mode: i === 0 ? 'Flight' : 'Train',
                    live_prices: [{ provider: 'not found', price_inr: 0, booking_source: 'not found' }],
                });
            }

            const tabbed_itinerary = (baseItinerary?.days || []).map((day, idx) => {
                const slots = day.slots || [];
                const pickSlot = (name) => slots.find(s => (s.slot || '').toLowerCase() === name);
                const mapSlot = (slot) => slot ? {
                    time: slot.time_range || '',
                    activity: slot.activity || '',
                    location: slot.place_name || '',
                    entry_fee_inr: 0,
                } : null;
                return {
                    tab_id: `day_${idx + 1}`,
                    tab_label: `Day ${idx + 1}`,
                    content: {
                        title: day.day_title || `Day ${idx + 1}`,
                        morning: mapSlot(pickSlot('morning')),
                        afternoon: mapSlot(pickSlot('afternoon')),
                        evening: mapSlot(pickSlot('evening')),
                        hotel: null,
                        food_recommendations: [],
                    },
                };
            });

            return {
                reservations: { transit_legs },
                tabbed_itinerary,
            };
        };

        try {
            hideError();
            if (runAgentBtn) runAgentBtn.disabled = true;
            analysisProgress.style.display = 'block';
            setStepStatus('planning', 'active');
            setStepStatus('pricing', 'waiting');
            let baseItineraryData = null;

            const response = await fetch(`${API_BASE}/api/plan/stream`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url: activeUrl, ...finalPayload }),
            });

            if (!response.ok) {
                throw new Error(`Server returned ${response.status}`);
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            const pricingStatusEl = document.getElementById('pricing-stream-status');
            if (pricingStatusEl) pricingStatusEl.style.display = 'block';

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop();

                for (const line of lines) {
                    if (!line.startsWith('data: ')) continue;
                    const jsonStr = line.slice(6).trim();
                    if (!jsonStr) continue;

                    let event;
                    try {
                        event = JSON.parse(jsonStr);
                    } catch {
                        continue;
                    }

                    console.log('[ReelTrip] SSE event:', event.type, event.type === 'status' ? event.message : '');

                    if (event.type === 'status') {
                        if (pricingStatusEl) pricingStatusEl.textContent = event.message;
                        const msg = (event.message || '').toLowerCase();
                        if (msg.includes('planning itinerary')) {
                            setStepStatus('planning', 'active');
                        } else if (msg.includes('base itinerary ready') || msg.includes('starting live price')) {
                            setStepStatus('planning', 'done');
                            setStepStatus('pricing', 'active');
                        } else if (msg.includes('searching online') || msg.includes('agent reasoning') || msg.includes('searching the internet') || msg.includes('search results received')) {
                            setStepStatus('pricing', 'active');
                        } else if (msg.includes('live pricing complete')) {
                            setStepStatus('pricing', 'done');
                        }
                    } else if (event.type === 'itinerary') {
                        // Store base itinerary as fallback in case pricing fails
                        baseItineraryData = event.data;
                        console.log('[ReelTrip] Base itinerary received, storing as fallback');
                        if (itineraryCard) itineraryCard.style.display = 'none';
                    } else if (event.type === 'result') {
                        console.log('[ReelTrip] Result event, data present:', !!event.data);
                        if (event.data) {
                            setStepStatus('pricing', 'done');
                            renderEnhancedItinerary(event.data);
                        } else {
                            // Pricing failed or returned null — keep tabbed layout fallback.
                            setStepStatus('pricing', 'skipped');
                            console.warn('[ReelTrip] Pricing returned null, using fallback enhanced structure');
                            if (baseItineraryData) {
                                renderEnhancedItinerary(buildFallbackEnhanced(baseItineraryData));
                            } else {
                                renderEnhancedItinerary({
                                    reservations: { transit_legs: [] },
                                    tabbed_itinerary: [],
                                });
                            }
                        }
                        if (pricingStatusEl) pricingStatusEl.style.display = 'none';
                    } else if (event.type === 'error') {
                        showError(event.message || 'Something went wrong.');
                        return;
                    }
                }
            }

            // Stream ended — if no result event was received, show fallback
            if (!enhancedItineraryCard || enhancedItineraryCard.style.display === 'none') {
                console.warn('[ReelTrip] Stream ended without a rendered result. Showing fallback.');
                if (baseItineraryData) {
                    setStepStatus('pricing', 'skipped');
                    renderEnhancedItinerary(buildFallbackEnhanced(baseItineraryData));
                } else {
                    renderEnhancedItinerary({
                        reservations: { transit_legs: [] },
                        tabbed_itinerary: [],
                    });
                }
                if (pricingStatusEl) pricingStatusEl.style.display = 'none';
            }

        } catch (err) {
            if (err instanceof TypeError) {
                showError('Something went wrong rendering the results. Check the console for details.');
            } else {
                showError('Could not connect to the server. Make sure the backend is running.');
            }
            console.error('[ReelTrip] Error:', err);
        } finally {
            if (runAgentBtn) runAgentBtn.disabled = false;
            hideLoading();
        }
    }

    /**
     * Step 1 flow: fetch place details only, then show HTL 1 panel.
     */
    async function handleSubmit() {
        const url = urlInput.value.trim();

        if (!url) {
            showError('Please paste a video URL first.');
            return;
        }

        if (!url.startsWith('http')) {
            showError('Please enter a valid URL starting with http:// or https://');
            return;
        }

        activeUrl = url;
        showLoading();
        analysisProgress.style.display = 'block';
        clearProgressTimers();
        setStepStatus('metadata', 'active');
        setStepStatus('planning', 'waiting');
        setStepStatus('pricing', 'waiting');

        try {
            const response = await fetch(`${API_BASE}/api/locate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url }),
            });

            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(data.error || `Server returned ${response.status}`);
            }

            if (data.metadata) {
                renderResult(data.metadata);
                setStepStatus('metadata', 'done');
            }
            if (data.analysis) {
                renderAnalysis(data.analysis, data.partial, data.partial_reason);
            }
            if (data.location) {
                renderLocations(data.location);
            }

            if (htlInputPanel) htlInputPanel.style.display = 'block';
            const htlBody = document.getElementById('htl-input-body');
            if (htlBody) htlBody.style.display = 'flex';
            if (htlInputPanel) htlInputPanel.classList.add('open');
            if (htlCityPanel) htlCityPanel.style.display = 'none';
            savedHtl1Payload = null;

        } catch (err) {
            showError(err.message || 'Could not fetch place details.');
            console.error('[ReelTrip] Locate Error:', err);
        } finally {
            hideLoading();
        }
    }

    /**
     * Render the Enhanced Itinerary from the Pricing Agent.
        * Field names match the strict two-part schema:
        *   reservations.transit_legs + tabbed_itinerary[]
     */
    function renderEnhancedItinerary(enhanced) {
        console.log('[ReelTrip] renderEnhancedItinerary called, data:', enhanced ? 'present' : 'null/undefined');
        if (!enhanced || !enhancedItineraryCard) {
            console.warn('[ReelTrip] Enhanced itinerary data is null — pricing may have failed.');
            setStepStatus('pricing', enhanced === undefined ? 'skipped' : 'done');
            return;
        }
        console.log('[ReelTrip] Enhanced data keys:', Object.keys(enhanced));

        const reservations = enhanced.reservations || {};
        const transitLegs = Array.isArray(reservations.transit_legs) ? reservations.transit_legs : [];
        const dayTabs = Array.isArray(enhanced.tabbed_itinerary) ? enhanced.tabbed_itinerary : [];

        setStepStatus('pricing', 'done');
        enhancedItineraryCard.style.display = 'none';
        void enhancedItineraryCard.offsetWidth;
        enhancedItineraryCard.style.display = 'flex';

        // ── Header (derived from reservations/day tabs) ──
        const destEl = document.getElementById('enhanced-destination');
        const primaryDestination = transitLegs[0]?.to_location || dayTabs[0]?.content?.morning?.location || 'Your Trip';
        if (destEl) destEl.textContent = primaryDestination;

        const tripTypeBadge = document.getElementById('enhanced-trip-type');
        if (tripTypeBadge) tripTypeBadge.textContent = 'Multi-City Journey';

        const budgetTypeBadge = document.getElementById('enhanced-budget-type');
        if (budgetTypeBadge) budgetTypeBadge.textContent = `${transitLegs.length} Transit Leg${transitLegs.length === 1 ? '' : 's'}`;

        const durBadge = document.getElementById('enhanced-duration');
        if (durBadge) durBadge.textContent = `${dayTabs.length} day${dayTabs.length === 1 ? '' : 's'}`;

        const bestTimeEl = document.getElementById('enhanced-best-time');
        if (bestTimeEl) {
            bestTimeEl.textContent = 'Reservations + Day-wise tabbed itinerary';
            bestTimeEl.style.display = 'block';
        }

        // Hide budget/meta sections not part of the new strict schema.
        const budgetSectionEl = document.getElementById('enhanced-budget-section');
        if (budgetSectionEl) budgetSectionEl.style.display = 'none';
        const metaFooter = document.getElementById('enhanced-meta-footer');
        if (metaFooter) metaFooter.style.display = 'none';

        // ── Top Section: Reservations ──
        const transportSection = document.getElementById('enhanced-transport-section');
        const howToReach = document.getElementById('enhanced-how-to-reach');
        const localTransport = document.getElementById('enhanced-local-transport');
        const interTravel = document.getElementById('enhanced-inter-travel');
        if (transportSection && interTravel) {
            transportSection.style.display = 'block';
            if (howToReach) {
                howToReach.textContent = 'Reservations (entire journey): origin to first destination + all inter-city legs';
            }
            if (localTransport) {
                localTransport.textContent = `Total legs: ${transitLegs.length}`;
            }

            if (!transitLegs.length) {
                interTravel.innerHTML = '<div class="inter-travel-item"><div class="slot-activity-text">No transit legs available.</div></div>';
            } else {
                interTravel.innerHTML = transitLegs.map((leg) => {
                    const quotes = Array.isArray(leg.live_prices) ? leg.live_prices : [];
                    const quoteRows = quotes.length
                        ? quotes.map((q) => `
                            <div style="display:flex;justify-content:space-between;gap:10px;align-items:center;">
                                <span class="travel-source">${q.provider || 'Provider'}</span>
                                <span class="travel-price">\u20B9${Number(q.price_inr || 0).toLocaleString()}</span>
                                <span class="travel-source">${q.booking_source || ''}</span>
                            </div>
                        `).join('')
                        : '<div class="travel-source">No live price options found.</div>';

                    return `
                        <div class="inter-travel-item" style="margin-bottom:12px; flex-direction: column; align-items: stretch; gap: 8px;">
                            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                                <div class="travel-route">
                                    <span>${leg.from_location || ''}</span>
                                    <span class="travel-arrow">\u2192</span>
                                    <span>${leg.to_location || ''}</span>
                                </div>
                                <span class="travel-mode-badge">${leg.transport_mode || 'Flight'}</span>
                            </div>
                            <div style="display:flex; flex-direction:column; gap:6px;">${quoteRows}</div>
                        </div>
                    `;
                }).join('');
            }
        }

        // Hide legacy sections that conflict with strict tabbed day UI.
        const daysContainer = document.getElementById('enhanced-days-container');
        const tipsSection = document.getElementById('enhanced-tips-section');
        if (daysContainer) daysContainer.style.display = 'none';
        if (tipsSection) tipsSection.style.display = 'none';

        // ── Bottom Section: Day-wise tabs (one day per tab) ──
        const tabsEl = document.getElementById('enhanced-plan-tabs');
        const contentEl = document.getElementById('enhanced-plan-content');
        if (tabsEl && contentEl) {
            tabsEl.innerHTML = dayTabs.map((tab, idx) => `
                <button class="enhanced-tab-btn${idx === 0 ? ' active' : ''}" data-tab="${tab.tab_id || `day_${idx + 1}`}">
                    ${tab.tab_label || `Day ${idx + 1}`}
                </button>
            `).join('');

            const renderDayTab = (tab) => {
                if (!tab || !tab.content) {
                    contentEl.innerHTML = '<div class="enhanced-day-tab-card"><div class="slot-activity-text">No day content available.</div></div>';
                    return;
                }

                const content = tab.content;
                const slots = [
                    { label: 'Morning', value: content.morning },
                    { label: 'Afternoon', value: content.afternoon },
                    { label: 'Evening', value: content.evening },
                ].filter(s => s.value);

                const slotsHTML = slots.map((slot) => `
                    <div class="enhanced-slot">
                        <div class="slot-time-col">${slot.value.time || slot.label}</div>
                        <div class="slot-content-col">
                            <div class="slot-location-name">${slot.value.location || ''}</div>
                            <div class="slot-activity-text">${slot.value.activity || ''}</div>
                            ${slot.value.entry_fee_inr ? `<span class="slot-fee">\u20B9${Number(slot.value.entry_fee_inr).toLocaleString()}</span>` : ''}
                        </div>
                    </div>
                `).join('');

                const hotel = content.hotel || {};
                const stayHTML = content.hotel ? `
                    <div class="enhanced-stay">
                        <div class="stay-hotel-name">\uD83C\uDFE8 ${hotel.hotel_suggestion || 'Hotel'}</div>
                        ${hotel.area ? `<div class="stay-area">${hotel.area}</div>` : ''}
                        <div class="stay-price-row">
                            <span class="stay-price">\u20B9${Number(hotel.live_price_per_night_inr || 0).toLocaleString()}/night</span>
                            ${hotel.booking_source ? `<span class="stay-source">${hotel.booking_source}</span>` : ''}
                        </div>
                    </div>
                ` : '';

                const foodHTML = Array.isArray(content.food_recommendations) && content.food_recommendations.length ? `
                    <div class="enhanced-food">
                        <div class="enhanced-food-title">\uD83C\uDF7D\uFE0F Food Recommendations</div>
                        ${content.food_recommendations.map((f) => `
                            <div class="food-item">
                                <div class="food-info">
                                    <span class="food-meal-label">${f.meal || ''}</span>
                                    <span class="food-dish">${f.dish || ''}</span>
                                    ${f.place ? `<span class="food-place-name">${f.place}</span>` : ''}
                                </div>
                                <span class="food-cost">\u20B9${Number(f.approx_cost_per_person || 0).toLocaleString()}</span>
                            </div>
                        `).join('')}
                    </div>
                ` : '';

                contentEl.innerHTML = `<div class="enhanced-day-tab-card">${slotsHTML}${stayHTML}${foodHTML}</div>`;
            };

            if (dayTabs.length > 0) {
                renderDayTab(dayTabs[0]);
                tabsEl.querySelectorAll('.enhanced-tab-btn').forEach(btn => {
                    btn.addEventListener('click', () => {
                        tabsEl.querySelectorAll('.enhanced-tab-btn').forEach(b => b.classList.remove('active'));
                        btn.classList.add('active');
                        const tab = dayTabs.find(t => (t.tab_id || '') === btn.dataset.tab);
                        renderDayTab(tab);
                    });
                });
            } else {
                contentEl.innerHTML = '<div class="enhanced-day-tab-card"><div class="slot-activity-text">No day tabs returned.</div></div>';
            }
        }
    }
});
