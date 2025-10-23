// AI Cost Analytics Dashboard JavaScript

// Global variable to store current media data for modal view
let currentMediaData = null;

// Utility Functions
function showLoading() {
    document.getElementById('loadingOverlay').style.display = 'flex';
}

function hideLoading() {
    document.getElementById('loadingOverlay').style.display = 'none';
}

function showError(message) {
    alert('Error: ' + message);
}

function showSuccess(message) {
    // Simple success notification
    const notification = document.createElement('div');
    notification.className = 'success-notification';
    notification.textContent = message;
    notification.style.cssText = 'position: fixed; top: 20px; right: 20px; background: #10b981; color: white; padding: 16px 24px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); z-index: 10000;';
    document.body.appendChild(notification);
    setTimeout(() => notification.remove(), 3000);
}

// Table Sorting
let sortDirection = {};

function sortTable(columnIndex) {
    const table = document.getElementById('campaignTable');
    const tbody = table.querySelector('tbody');
    const rows = Array.from(tbody.querySelectorAll('tr'));

    // Toggle sort direction
    sortDirection[columnIndex] = !sortDirection[columnIndex];
    const ascending = sortDirection[columnIndex];

    rows.sort((a, b) => {
        const aValue = a.cells[columnIndex].textContent.trim();
        const bValue = b.cells[columnIndex].textContent.trim();

        // Check if numeric (remove $ and commas)
        const aNum = parseFloat(aValue.replace(/[$,]/g, ''));
        const bNum = parseFloat(bValue.replace(/[$,]/g, ''));

        if (!isNaN(aNum) && !isNaN(bNum)) {
            return ascending ? aNum - bNum : bNum - aNum;
        }

        // String comparison
        return ascending ? aValue.localeCompare(bValue) : bValue.localeCompare(aValue);
    });

    // Clear tbody and re-append sorted rows
    tbody.innerHTML = '';
    rows.forEach(row => tbody.appendChild(row));

    // Update sort icons
    const headers = table.querySelectorAll('th');
    headers.forEach((header, index) => {
        const icon = header.querySelector('.sort-icon');
        if (icon) {
            if (index === columnIndex) {
                icon.textContent = ascending ? '↑' : '↓';
                icon.style.opacity = '1';
            } else {
                icon.textContent = '⇅';
                icon.style.opacity = '0.4';
            }
        }
    });
}

// Campaign Search
document.addEventListener('DOMContentLoaded', () => {
    const searchInput = document.getElementById('campaignSearch');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => {
            const searchTerm = e.target.value.toLowerCase();
            const table = document.getElementById('campaignTable');
            const rows = table.querySelectorAll('tbody tr');

            rows.forEach(row => {
                const campaignId = row.cells[0].textContent.toLowerCase();
                if (campaignId.includes(searchTerm)) {
                    row.style.display = '';
                } else {
                    row.style.display = 'none';
                }
            });
        });
    }
});

// View Campaign Details
async function viewCampaignDetails(campaignId) {
    showLoading();

    try {
        const response = await fetch(`/ai-usage/campaign/${campaignId}`);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        // Build detailed view
        let html = `
            <h2>📊 Campaign Cost Breakdown</h2>
            <p><strong>Campaign ID:</strong> <code>${data.campaign_id}</code></p>
            <p><strong>Total AI Cost:</strong> <span style="color: #10b981; font-size: 24px; font-weight: bold;">$${data.total_ai_cost.toFixed(2)}</span></p>

            <h3>Cost by Stage</h3>
            <table class="cost-table" style="margin-top: 16px;">
                <thead>
                    <tr>
                        <th>Stage</th>
                        <th>Cost</th>
                        <th>Calls</th>
                        <th>Tokens</th>
                    </tr>
                </thead>
                <tbody>
        `;

        for (const [stage, stageData] of Object.entries(data.cost_breakdown)) {
            const stageIcon = {
                'discovery': '🔍',
                'vetting': '✅',
                'pitching': '📧',
                'enrichment': '🎯',
                'other': '📌'
            }[stage] || '📌';

            html += `
                <tr>
                    <td>${stageIcon} ${stage.charAt(0).toUpperCase() + stage.slice(1)}</td>
                    <td style="font-weight: bold; color: #10b981;">$${stageData.total_cost.toFixed(2)}</td>
                    <td>${stageData.total_calls.toLocaleString()}</td>
                    <td>${stageData.total_tokens.toLocaleString()}</td>
                </tr>
            `;
        }

        html += `
                </tbody>
            </table>

            <h3>Funnel Metrics</h3>
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 16px; margin-top: 16px;">
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Discovered</div>
                    <div style="font-size: 24px; font-weight: bold;">${data.metrics.funnel_metrics.podcasts_discovered}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Pitches Sent</div>
                    <div style="font-size: 24px; font-weight: bold;">${data.metrics.funnel_metrics.pitches_sent}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Responses</div>
                    <div style="font-size: 24px; font-weight: bold;">${data.metrics.funnel_metrics.responses_received}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Placements</div>
                    <div style="font-size: 24px; font-weight: bold; color: #10b981;">${data.metrics.funnel_metrics.placements_confirmed}</div>
                </div>
            </div>

            <h3>Cost Efficiency</h3>
            <ul style="list-style: none; padding: 0;">
                <li>💵 <strong>Cost per Pitch (generation):</strong> $${data.metrics.avg_cost_per_pitch_generation_only.toFixed(4)}</li>
                <li>💰 <strong>Cost per Pitch (end-to-end):</strong> $${data.metrics.avg_cost_per_pitch_end_to_end.toFixed(4)}</li>
                <li>🎯 <strong>Cost per Response:</strong> $${data.metrics.funnel_adjusted_costs.avg_cost_per_response.toFixed(4)}</li>
                <li>✅ <strong>Cost per Placement:</strong> $${data.metrics.funnel_adjusted_costs.avg_cost_per_placement.toFixed(4)}</li>
            </ul>
        `;

        document.getElementById('modalContent').innerHTML = html;
        document.getElementById('detailsModal').style.display = 'block';

    } catch (error) {
        console.error('Error fetching campaign details:', error);
        showError('Failed to load campaign details: ' + error.message);
    } finally {
        hideLoading();
    }
}

// View Media-Specific Details
async function viewMediaDetails(mediaData) {
    showLoading();

    try {
        // Build detailed view for media
        let html = `
            <h2>🎙️ Media Cost Breakdown</h2>
            <p><strong>Media ID:</strong> ${mediaData.media_id}</p>
            ${mediaData.filters.campaign_id ?
                `<p><strong>Filtered by Campaign:</strong> <code>${mediaData.filters.campaign_id.substring(0, 8)}...</code></p>` : ''}
            <p><strong>Total AI Cost:</strong> <span style="color: #10b981; font-size: 24px; font-weight: bold;">$${mediaData.total_ai_cost.toFixed(6)}</span></p>

            <h3>Cost by Stage</h3>
            <table class="cost-table" style="margin-top: 16px;">
                <thead>
                    <tr>
                        <th>Stage</th>
                        <th>Cost</th>
                        <th>Calls</th>
                        <th>Tokens</th>
                    </tr>
                </thead>
                <tbody>
        `;

        for (const [stage, stageData] of Object.entries(mediaData.cost_breakdown)) {
            const stageIcon = {
                'discovery': '🔍',
                'vetting': '✅',
                'pitching': '📧',
                'enrichment': '🎯',
                'other': '📌'
            }[stage] || '📌';

            html += `
                <tr>
                    <td>${stageIcon} ${stage.charAt(0).toUpperCase() + stage.slice(1)}</td>
                    <td style="font-weight: bold; color: #10b981;">$${stageData.total_cost.toFixed(6)}</td>
                    <td>${stageData.total_calls.toLocaleString()}</td>
                    <td>${stageData.total_tokens.toLocaleString()}</td>
                </tr>
            `;
        }

        html += `
                </tbody>
            </table>

            <h3>Workflow Details</h3>
            <table class="cost-table" style="margin-top: 16px;">
                <thead>
                    <tr>
                        <th>Workflow</th>
                        <th>Stage</th>
                        <th>Cost</th>
                        <th>Calls</th>
                    </tr>
                </thead>
                <tbody>
        `;

        mediaData.workflow_details.forEach(workflow => {
            html += `
                <tr>
                    <td><code>${workflow.workflow}</code></td>
                    <td>${workflow.stage}</td>
                    <td style="font-weight: bold; color: #10b981;">$${workflow.total_cost.toFixed(6)}</td>
                    <td>${workflow.call_count}</td>
                </tr>
            `;
        });

        html += `
                </tbody>
            </table>

            <h3>Metrics</h3>
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 16px; margin-top: 16px;">
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Total Calls</div>
                    <div style="font-size: 24px; font-weight: bold;">${mediaData.metrics.total_ai_calls}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Total Tokens</div>
                    <div style="font-size: 24px; font-weight: bold;">${mediaData.metrics.total_tokens_used.toLocaleString()}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Avg Cost/Call</div>
                    <div style="font-size: 24px; font-weight: bold; color: #10b981;">$${mediaData.metrics.avg_cost_per_call.toFixed(6)}</div>
                </div>
                <div style="background: #f8fafc; padding: 16px; border-radius: 8px; text-align: center;">
                    <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">Campaigns</div>
                    <div style="font-size: 24px; font-weight: bold;">${mediaData.metrics.campaigns_count}</div>
                </div>
            </div>
        `;

        if (mediaData.campaigns_processed.length > 0) {
            html += `
                <h3 style="margin-top: 24px;">Campaigns Using This Media</h3>
                <ul style="list-style: none; padding: 0;">
            `;
            mediaData.campaigns_processed.forEach(campaign => {
                html += `
                    <li style="margin: 8px 0; padding: 12px; background: #f8fafc; border-radius: 8px;">
                        <code>${campaign.campaign_id}</code><br>
                        <strong style="color: #10b981;">$${campaign.total_cost.toFixed(6)}</strong>
                        (${campaign.total_calls} calls, ${campaign.total_tokens.toLocaleString()} tokens)
                    </li>
                `;
            });
            html += '</ul>';
        }

        document.getElementById('modalContent').innerHTML = html;
        document.getElementById('detailsModal').style.display = 'block';

    } catch (error) {
        console.error('Error displaying media details:', error);
        showError('Failed to display media details: ' + error.message);
    } finally {
        hideLoading();
    }
}

// Helper function to view current media data
function viewMediaDetailsFromData() {
    if (currentMediaData) {
        viewMediaDetails(currentMediaData);
    } else {
        showError('No media data available');
    }
}

// Media Cost Lookup
async function lookupMediaCost() {
    const mediaId = document.getElementById('mediaIdInput').value;
    const campaignFilter = document.getElementById('mediaCampaignFilter').value;

    if (!mediaId) {
        showError('Please enter a media ID');
        return;
    }

    showLoading();

    try {
        let url = `/ai-usage/media/${mediaId}`;
        const params = new URLSearchParams();
        if (campaignFilter) params.append('campaign_id', campaignFilter);
        if (params.toString()) url += '?' + params.toString();

        const response = await fetch(url);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();

        // Store data for modal view
        currentMediaData = data;

        // Build results view
        let html = `
            <h3>🎙️ Media Cost Analysis</h3>
            <p><strong>Media ID:</strong> ${data.media_id}</p>
            <p><strong>Total AI Cost:</strong> <span style="color: #10b981; font-size: 20px; font-weight: bold;">$${data.total_ai_cost.toFixed(2)}</span></p>

            <h4>Cost by Stage</h4>
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 12px;">
        `;

        for (const [stage, stageData] of Object.entries(data.cost_breakdown)) {
            html += `
                <div style="background: white; padding: 12px; border-radius: 8px; border: 2px solid #e2e8f0;">
                    <div style="font-size: 12px; color: #64748b; text-transform: uppercase;">${stage}</div>
                    <div style="font-size: 18px; font-weight: bold; color: #10b981;">$${stageData.total_cost.toFixed(2)}</div>
                    <div style="font-size: 11px; color: #64748b;">${stageData.total_calls} calls</div>
                </div>
            `;
        }

        html += `
            </div>

            <h4>Campaigns Using This Media</h4>
            <p style="color: #64748b; font-size: 14px;">${data.campaigns_processed.length} campaign(s) processed this podcast</p>
        `;

        if (data.campaigns_processed.length > 0) {
            html += '<ul style="max-height: 200px; overflow-y: auto;">';
            data.campaigns_processed.forEach(campaign => {
                html += `
                    <li>
                        <code>${campaign.campaign_id.substring(0, 8)}...</code> -
                        <strong>$${campaign.total_cost.toFixed(2)}</strong>
                        (${campaign.total_calls} calls)
                        <button onclick="viewMediaDetailsFromData()" class="btn btn-small btn-primary" style="margin-left: 8px;">View Details</button>
                    </li>
                `;
            });
            html += '</ul>';
        }

        document.getElementById('mediaResults').innerHTML = html;
        document.getElementById('mediaResults').style.display = 'block';

        showSuccess('Media cost data loaded successfully');

    } catch (error) {
        console.error('Error looking up media cost:', error);
        showError('Failed to load media cost: ' + error.message);
    } finally {
        hideLoading();
    }
}

// Export to CSV
function exportToCSV() {
    const table = document.getElementById('campaignTable');
    const rows = table.querySelectorAll('tr');
    let csv = [];

    rows.forEach(row => {
        const cols = row.querySelectorAll('td, th');
        const rowData = [];
        cols.forEach((col, index) => {
            // Skip the actions column
            if (index < cols.length - 1) {
                rowData.push('"' + col.textContent.trim().replace(/"/g, '""') + '"');
            }
        });
        csv.push(rowData.join(','));
    });

    const csvContent = csv.join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `ai-costs-${new Date().toISOString().split('T')[0]}.csv`;
    a.click();
    window.URL.revokeObjectURL(url);

    showSuccess('CSV exported successfully');
}

// Close Modal
function closeModal() {
    document.getElementById('detailsModal').style.display = 'none';
}

// Close modal on outside click
window.onclick = function(event) {
    const modal = document.getElementById('detailsModal');
    if (event.target === modal) {
        modal.style.display = 'none';
    }
};

// Refresh Data
function refreshData() {
    location.reload();
}

// Initialize
document.addEventListener('DOMContentLoaded', () => {
    console.log('AI Cost Analytics Dashboard loaded');
    hideLoading();
});
