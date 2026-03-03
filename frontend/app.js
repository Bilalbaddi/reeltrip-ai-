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

    // Progress timer IDs for cleanup
    let progressTimers = [];

    // Leaflet map instance
    let leafletMap = null;

    // Event listeners
    submitBtn.addEventListener('click', handleSubmit);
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

        // Reset all progress steps (including Stage 3 + Stage 4)
        ['metadata', 'audio', 'vision', 'fusion', 'locate', 'places', 'planning'].forEach(step => {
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

        // ── Budget Section ───────────────────────────────────────────────
        const budgetSection = document.getElementById('budget-section');
        if (itinerary.budget) {
            budgetSection.style.display = 'block';
            const budget = itinerary.budget;

            document.getElementById('budget-total').textContent =
                `\u20B9${budget.total_min.toLocaleString()} – \u20B9${budget.total_max.toLocaleString()}`;

            document.getElementById('budget-tier-badge').textContent = budget.budget_tier || 'mid-range';

            // Per-category breakdown (aggregate across all days)
            const breakdown = document.getElementById('budget-breakdown');
            if (budget.per_day && budget.per_day.length > 0) {
                const totals = { accommodation: [0, 0], food: [0, 0], transport: [0, 0], entry_fees: [0, 0] };
                budget.per_day.forEach(d => {
                    totals.accommodation[0] += d.accommodation_min || 0;
                    totals.accommodation[1] += d.accommodation_max || 0;
                    totals.food[0] += d.food_min || 0;
                    totals.food[1] += d.food_max || 0;
                    totals.transport[0] += d.transport_min || 0;
                    totals.transport[1] += d.transport_max || 0;
                    totals.entry_fees[0] += d.entry_fees_min || 0;
                    totals.entry_fees[1] += d.entry_fees_max || 0;
                });

                const categories = [
                    { label: 'Accommodation', icon: '\uD83C\uDFE8', key: 'accommodation' },
                    { label: 'Food & Dining', icon: '\uD83C\uDF7D\uFE0F', key: 'food' },
                    { label: 'Transport', icon: '\uD83D\uDE97', key: 'transport' },
                    { label: 'Entry Fees', icon: '\uD83C\uDFAB', key: 'entry_fees' },
                ];

                breakdown.innerHTML = categories.map(cat => `
                    <div class="budget-item">
                        <span class="budget-item-label">${cat.icon} ${cat.label}</span>
                        <span class="budget-item-value">\u20B9${totals[cat.key][0].toLocaleString()} – \u20B9${totals[cat.key][1].toLocaleString()}</span>
                    </div>
                `).join('');
            }

            // Budget notes
            const notesEl = document.getElementById('budget-notes');
            if (budget.notes) {
                notesEl.textContent = budget.notes;
                notesEl.style.display = 'block';
            } else {
                notesEl.style.display = 'none';
            }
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

    /**
     * Handle form submission — validate input, call API, render result.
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

        // Show loading + progress steps
        showLoading();
        analysisProgress.style.display = 'block';

        // Simulate progress steps with timers
        clearProgressTimers();
        setStepStatus('metadata', 'active');

        progressTimers.push(setTimeout(() => {
            setStepStatus('metadata', 'done');
            setStepStatus('audio', 'active');
        }, 2000));

        progressTimers.push(setTimeout(() => {
            setStepStatus('audio', 'done');
            setStepStatus('vision', 'active');
        }, 5000));

        progressTimers.push(setTimeout(() => {
            setStepStatus('vision', 'done');
            setStepStatus('fusion', 'active');
        }, 8000));

        // Stage 3 progress steps
        progressTimers.push(setTimeout(() => {
            setStepStatus('fusion', 'done');
            setStepStatus('locate', 'active');
        }, 11000));

        progressTimers.push(setTimeout(() => {
            setStepStatus('locate', 'done');
            setStepStatus('places', 'active');
        }, 14000));

        // Stage 4 progress step — fires right after places to avoid gap
        progressTimers.push(setTimeout(() => {
            setStepStatus('places', 'done');
            setStepStatus('planning', 'active');
        }, 14500));

        try {
            const response = await fetch(`${API_BASE}/api/plan`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url }),
            });

            const data = await response.json();

            console.log('[ReelTrip] API returned:', {
                success: data.success,
                hasMetadata: !!data.metadata,
                hasAnalysis: !!data.analysis,
                hasLocation: !!data.location,
                hasItinerary: !!data.itinerary,
                partial: data.partial,
                error: data.error,
            });

            // Clear simulated progress timers
            clearProgressTimers();

            // Mark all steps as done (renderers will override to 'skipped' where needed)
            ['metadata', 'audio', 'vision', 'fusion', 'locate', 'places', 'planning'].forEach(step => {
                setStepStatus(step, 'done');
            });

            if (!data.success) {
                analysisProgress.style.display = 'none';
                showError(data.error || 'Something went wrong. Please try again.');
                return;
            }

            // Render Stage 1 metadata card
            renderResult(data.metadata);

            // Render Stage 2 analysis results
            renderAnalysis(data.analysis, data.partial, data.partial_reason);

            // Render Stage 3 location results
            renderLocations(data.location);

            // Render Stage 4 itinerary
            renderItinerary(data.itinerary);

        } catch (err) {
            clearProgressTimers();
            analysisProgress.style.display = 'none';
            if (err instanceof TypeError) {
                showError('Something went wrong rendering the results. Check the console for details.');
            } else {
                showError('Could not connect to the server. Make sure the backend is running.');
            }
            console.error('[ReelTrip] Error:', err);
        } finally {
            hideLoading();
        }
    }
});
