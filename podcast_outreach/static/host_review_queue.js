/**
 * Host Name Review Queue - Frontend Logic
 *
 * Handles the UI and interactions for staff to review and approve
 * AI-suggested host names for media records blocked from vetting.
 */

// Global state
let currentCampaignId = null;
let currentCampaignName = null;
let currentRecords = [];
let currentRecordIndex = 0;
let allCampaigns = [];

// Initialize on page load
document.addEventListener('DOMContentLoaded', async () => {
    await loadQueueStats();
    await loadCampaignsList();
});

// ============================================================================
// Queue Dashboard Functions
// ============================================================================

async function loadQueueStats() {
    try {
        const response = await fetch('/admin/host-review-queue/stats', {
            credentials: 'include'
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        if (data.success && data.stats) {
            document.getElementById('totalPending').textContent = data.stats.total_pending.toLocaleString();
            document.getElementById('premiumCount').textContent = data.stats.premium_count.toLocaleString();
            document.getElementById('basicCount').textContent = data.stats.basic_count.toLocaleString();
            document.getElementById('freeCount').textContent = data.stats.free_count.toLocaleString();
            document.getElementById('affectedCampaigns').textContent = data.stats.affected_campaigns.toLocaleString();
        }
    } catch (error) {
        console.error('Error loading queue stats:', error);
        showToast('Error loading queue statistics', 'error');
    }
}

async function loadCampaignsList(planTypeFilter = null) {
    showLoading();

    try {
        let url = '/admin/host-review-queue/campaigns';
        if (planTypeFilter) {
            url += `?plan_type=${planTypeFilter}`;
        }

        const response = await fetch(url, {
            credentials: 'include'
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        if (data.success && data.campaigns) {
            allCampaigns = data.campaigns;
            renderCampaignsList(data.campaigns);
        }
    } catch (error) {
        console.error('Error loading campaigns:', error);
        showToast('Error loading campaigns list', 'error');
    } finally {
        hideLoading();
    }
}

function renderCampaignsList(campaigns) {
    const container = document.getElementById('campaignsList');

    if (campaigns.length === 0) {
        container.innerHTML = `
            <div class="empty-state">
                <h3>✓ No Campaigns Need Review</h3>
                <p>All records have been reviewed or are already above the confidence threshold.</p>
            </div>
        `;
        return;
    }

    container.innerHTML = campaigns.map(campaign => {
        const planIcon = getPlanIcon(campaign.plan_type);
        const planClass = campaign.plan_type.replace('_', '-');
        const completionPercent = campaign.completion_percentage.toFixed(1);

        return `
            <div class="campaign-card campaign-${planClass}">
                <div class="campaign-header">
                    <div class="campaign-title">
                        <h3>${planIcon} ${escapeHtml(campaign.campaign_name)}</h3>
                        <span class="campaign-client">${escapeHtml(campaign.client_name)}</span>
                    </div>
                    <div class="campaign-stats">
                        <div class="stat-item">
                            <span class="stat-number">${campaign.stuck_count}</span>
                            <span class="stat-label">Pending</span>
                        </div>
                        <div class="stat-item">
                            <span class="stat-number">${campaign.total_discoveries}</span>
                            <span class="stat-label">Total</span>
                        </div>
                    </div>
                </div>
                <div class="campaign-progress">
                    <div class="progress-bar">
                        <div class="progress-fill" style="width: ${completionPercent}%"></div>
                    </div>
                    <span class="progress-text">${completionPercent}% Complete</span>
                </div>
                <div class="campaign-actions">
                    <button class="btn btn-primary" onclick="startCampaignReview('${campaign.campaign_id}', '${escapeHtml(campaign.campaign_name)}')">
                        Review Now →
                    </button>
                </div>
            </div>
        `;
    }).join('');
}

function getPlanIcon(planType) {
    switch(planType) {
        case 'paid_premium': return '💎';
        case 'paid_basic': return '💵';
        case 'free': return '🆓';
        default: return '📋';
    }
}

function filterCampaignsByPlan() {
    const select = document.getElementById('planTypeFilter');
    const planType = select.value;

    if (!planType) {
        renderCampaignsList(allCampaigns);
    } else {
        const filtered = allCampaigns.filter(c => c.plan_type === planType);
        renderCampaignsList(filtered);
    }
}

// ============================================================================
// Record Review Functions
// ============================================================================

async function startCampaignReview(campaignId, campaignName) {
    currentCampaignId = campaignId;
    currentCampaignName = campaignName;
    currentRecordIndex = 0;

    showLoading();

    try {
        const response = await fetch(`/admin/host-review-queue/campaigns/${campaignId}/records?limit=200`, {
            credentials: 'include'
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        if (data.success && data.records) {
            currentRecords = data.records;

            if (currentRecords.length === 0) {
                showToast('No records to review for this campaign', 'info');
                return;
            }

            // Switch to review view
            document.getElementById('queueDashboard').style.display = 'none';
            document.getElementById('recordReview').style.display = 'block';

            // Load first record
            loadRecordForReview(0);
        }
    } catch (error) {
        console.error('Error loading campaign records:', error);
        showToast('Error loading records', 'error');
    } finally {
        hideLoading();
    }
}

function loadRecordForReview(index) {
    if (index < 0 || index >= currentRecords.length) {
        // Finished all records
        showToast(`✓ All ${currentRecords.length} records reviewed!`, 'success');
        backToQueue();
        return;
    }

    currentRecordIndex = index;
    const record = currentRecords[index];

    // Update progress header
    document.getElementById('currentRecordNum').textContent = index + 1;
    document.getElementById('totalRecords').textContent = currentRecords.length;
    document.getElementById('currentCampaignName').textContent = currentCampaignName;

    // Update podcast header
    document.getElementById('podcastName').textContent = record.podcast_name || record.podcast_title || 'Unknown Podcast';
    document.getElementById('currentConfidence').textContent = record.current_confidence ? record.current_confidence.toFixed(2) : 'N/A';
    document.getElementById('enrichmentAttempts').textContent = record.enrichment_attempts || 0;

    // Update confidence badge color
    const confidenceBadge = document.getElementById('currentConfidenceBadge');
    if (record.current_confidence >= 0.8) {
        confidenceBadge.className = 'confidence-badge confidence-high';
    } else if (record.current_confidence >= 0.6) {
        confidenceBadge.className = 'confidence-badge confidence-medium';
    } else {
        confidenceBadge.className = 'confidence-badge confidence-low';
    }

    // Render AI suggestions
    renderAISuggestions(record);

    // Update context panel
    document.getElementById('podcastDescription').textContent = record.description || 'No description available';
    document.getElementById('aiDescription').textContent = record.ai_description || 'No AI summary available';

    // Render recent episodes
    renderRecentEpisodes(record.recent_episodes);

    // Update links
    if (record.website) {
        document.getElementById('podcastWebsite').href = record.website;
        document.getElementById('podcastWebsite').style.display = 'inline-block';
    } else {
        document.getElementById('podcastWebsite').style.display = 'none';
    }

    if (record.rss_url) {
        document.getElementById('podcastRss').href = record.rss_url;
        document.getElementById('podcastRss').style.display = 'inline-block';
    } else {
        document.getElementById('podcastRss').style.display = 'none';
    }

    // Update metadata
    document.getElementById('qualityScore').textContent = record.quality_score ? record.quality_score.toFixed(2) : 'N/A';
    document.getElementById('totalEpisodes').textContent = record.total_episodes || '0';
    document.getElementById('contactEmail').textContent = record.contact_email || 'None';

    // Clear manual input
    document.getElementById('manualHostNames').value = '';
}

function renderAISuggestions(record) {
    const container = document.getElementById('aiSuggestionContent');
    const approveBtn = document.getElementById('approveBtn');

    if (!record.ai_suggested_hosts || record.ai_suggested_hosts.length === 0) {
        container.innerHTML = `
            <div class="no-suggestions">
                <p>⚠️ No AI suggestions available</p>
                <p class="help-text">Please manually enter host names below</p>
            </div>
        `;
        approveBtn.disabled = true;
        approveBtn.classList.add('btn-disabled');
        return;
    }

    // Enable approve button
    approveBtn.disabled = false;
    approveBtn.classList.remove('btn-disabled');

    // Render suggested hosts
    const hostsHTML = record.ai_suggested_hosts.map(host => {
        return `
            <div class="suggested-host">
                <div class="host-name">✓ ${escapeHtml(host)}</div>
            </div>
        `;
    }).join('');

    // Show source information if available
    let sourceInfo = '';
    if (record.host_names_discovery_sources && Array.isArray(record.host_names_discovery_sources) && record.host_names_discovery_sources.length > 0) {
        const sources = record.host_names_discovery_sources.join(', ');
        sourceInfo = `
            <div class="source-info">
                <small>Source: ${escapeHtml(sources)}</small>
            </div>
        `;
    }

    container.innerHTML = `
        <div class="suggestions-list">
            ${hostsHTML}
            ${sourceInfo}
        </div>
        <div class="confidence-info">
            <small>AI Confidence: ${(record.current_confidence * 100).toFixed(0)}%</small>
        </div>
    `;
}

function renderRecentEpisodes(episodes) {
    const container = document.getElementById('recentEpisodes');

    if (!episodes || !Array.isArray(episodes) || episodes.length === 0) {
        container.innerHTML = '<p class="empty-state">No episodes available</p>';
        return;
    }

    container.innerHTML = episodes.map(ep => {
        const date = ep.publish_date ? new Date(ep.publish_date).toLocaleDateString() : 'Unknown date';
        const title = ep.title || 'Untitled';
        const description = ep.description ? ep.description.substring(0, 150) + '...' : '';

        return `
            <div class="episode-item">
                <div class="episode-title">${escapeHtml(title)}</div>
                <div class="episode-date">${date}</div>
                ${description ? `<div class="episode-description">${escapeHtml(description)}</div>` : ''}
            </div>
        `;
    }).join('');
}

// ============================================================================
// Action Handlers
// ============================================================================

async function approveAISuggestion() {
    const record = currentRecords[currentRecordIndex];

    if (!record.ai_suggested_hosts || record.ai_suggested_hosts.length === 0) {
        showToast('No AI suggestions to approve', 'error');
        return;
    }

    showLoading();

    try {
        const response = await fetch(`/admin/host-review-queue/approve/${record.media_id}`, {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
            },
            credentials: 'include',
            body: JSON.stringify({
                approved_by_user_id: CURRENT_USER_ID
            })
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        if (data.success) {
            showToast(`✓ Approved: ${record.ai_suggested_hosts.join(', ')}`, 'success');

            // Remove from current records
            currentRecords.splice(currentRecordIndex, 1);

            // Load next record (same index since we removed current)
            setTimeout(() => {
                loadRecordForReview(currentRecordIndex);
            }, 500);
        }
    } catch (error) {
        console.error('Error approving AI suggestion:', error);
        showToast('Error approving suggestion', 'error');
    } finally {
        hideLoading();
    }
}

async function saveManualHostNames() {
    const input = document.getElementById('manualHostNames').value.trim();

    if (!input) {
        showToast('Please enter at least one host name', 'error');
        return;
    }

    const record = currentRecords[currentRecordIndex];

    showLoading();

    try {
        const response = await fetch(`/admin/host-review-queue/update/${record.media_id}`, {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
            },
            credentials: 'include',
            body: JSON.stringify({
                host_names: input,
                updated_by_user_id: CURRENT_USER_ID
            })
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        if (data.success) {
            showToast(`✓ Updated host names: ${input}`, 'success');

            // Remove from current records
            currentRecords.splice(currentRecordIndex, 1);

            // Load next record
            setTimeout(() => {
                loadRecordForReview(currentRecordIndex);
            }, 500);
        }
    } catch (error) {
        console.error('Error updating host names:', error);
        showToast('Error saving host names', 'error');
    } finally {
        hideLoading();
    }
}

function skipCurrentRecord() {
    // Move to next record without saving
    loadRecordForReview(currentRecordIndex + 1);
}

function backToQueue() {
    // Reset state
    currentCampaignId = null;
    currentCampaignName = null;
    currentRecords = [];
    currentRecordIndex = 0;

    // Switch view
    document.getElementById('recordReview').style.display = 'none';
    document.getElementById('queueDashboard').style.display = 'block';

    // Reload stats and campaigns
    loadQueueStats();
    loadCampaignsList();
}

// ============================================================================
// Utility Functions
// ============================================================================

function showLoading() {
    document.getElementById('loadingOverlay').style.display = 'flex';
}

function hideLoading() {
    document.getElementById('loadingOverlay').style.display = 'none';
}

function showToast(message, type = 'info') {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.className = `toast toast-${type} show`;

    setTimeout(() => {
        toast.classList.remove('show');
    }, 3000);
}

function escapeHtml(text) {
    if (!text) return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}
