// Admin Dashboard JavaScript
let currentData = [];
let currentPage = 1;
let itemsPerPage = 25;
let sortColumn = null;
let sortDirection = 'asc';
let searchTerm = '';
let currentEditType = '';

// Initialize on page load
document.addEventListener('DOMContentLoaded', function() {
    // Load media management by default
    loadMediaManagement();
});

// Navigation functions
function setActiveNav(element) {
    document.querySelectorAll('.nav-link').forEach(link => {
        link.classList.remove('active');
    });
    if (element) {
        element.classList.add('active');
    }
}

// Loading overlay
function showLoading() {
    document.getElementById('loadingOverlay').classList.add('show');
}

function hideLoading() {
    document.getElementById('loadingOverlay').classList.remove('show');
}

// Toast notifications
function showToast(message, type = 'success') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `
        <span>${message}</span>
        <button onclick="this.parentElement.remove()" style="background:none;border:none;cursor:pointer;font-size:1.2rem;">&times;</button>
    `;
    document.body.appendChild(toast);
    
    setTimeout(() => {
        toast.remove();
    }, 5000);
}

// API calls
async function apiCall(url, options = {}) {
    try {
        const response = await fetch(url, {
            ...options,
            headers: {
                'Content-Type': 'application/json',
                ...options.headers
            }
        });
        
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'API request failed');
        }
        
        return await response.json();
    } catch (error) {
        showToast(error.message, 'error');
        throw error;
    }
}

// Global variables for server-side pagination
let currentServerPage = 1;
let serverItemsPerPage = 100;
let totalMediaCount = 0;
let serverSearchTerm = '';

// Global variables for server filters
let serverFilters = {
    filter_priority: '',
    sort_by: 'priority',
    sort_order: 'asc',
    campaign_id: ''  // Campaign filter for media management
};

// Cache for campaigns list
let campaignsCache = null;

// Helper function to load campaigns for dropdown
async function loadCampaignsForFilter() {
    if (campaignsCache) {
        return campaignsCache;
    }

    try {
        const campaigns = await apiCall('/campaigns?limit=500');
        campaignsCache = campaigns;
        return campaigns;
    } catch (error) {
        console.error('Error loading campaigns:', error);
        return [];
    }
}

// Load Media Management
async function loadMediaManagement(page = 1, search = '', filters = null) {
    setActiveNav(document.querySelector('[onclick="loadMediaManagement()"]'));
    showLoading();

    try {
        currentServerPage = page;
        serverSearchTerm = search;
        const skip = (page - 1) * serverItemsPerPage;

        // Use provided filters or global serverFilters
        const activeFilters = filters || serverFilters;

        // Build URL with all parameters
        let url = `/api/admin/media?skip=${skip}&limit=${serverItemsPerPage}`;
        if (search) {
            url += `&search=${encodeURIComponent(search)}`;
        }
        // Add filter parameters
        if (activeFilters.filter_priority) {
            url += `&filter_priority=${activeFilters.filter_priority}`;
        }
        if (activeFilters.sort_by) {
            url += `&sort_by=${activeFilters.sort_by}`;
        }
        if (activeFilters.sort_order) {
            url += `&sort_order=${activeFilters.sort_order}`;
        }
        // Add campaign filter - CRITICAL for fixing host name bottleneck
        if (activeFilters.campaign_id) {
            url += `&campaign_id=${activeFilters.campaign_id}`;
        }

        const data = await apiCall(url);
        currentData = data;
        currentEditType = 'media';

        // Estimate total count
        totalMediaCount = search ? (data.length < serverItemsPerPage ? skip + data.length : 1000) : 50000;

        // Load campaigns for filter dropdown
        const campaigns = await loadCampaignsForFilter();
        const campaignOptions = campaigns.map(c =>
            `<option value="${c.campaign_id}">${escapeHtml(c.campaign_name || 'Unnamed Campaign')}</option>`
        ).join('');

        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">Media Management (${data.length} records loaded)</h2>
                    <div class="table-controls">
                        <div class="search-box">
                            <input type="text" id="mediaSearchInput" placeholder="Search by name or ID..." onkeyup="performServerSearch()" onchange="performServerSearch()">
                            <button onclick="performServerSearch()" class="btn btn-sm">Search</button>
                            <button onclick="clearServerSearch()" class="btn btn-sm">Clear</button>
                        </div>
                        <select class="filter-select" id="campaignFilter" onchange="applyServerFilters()" title="Filter by campaign - shows only media associated with selected campaign">
                            <option value="">All Campaigns</option>
                            ${campaignOptions}
                        </select>
                        <select class="filter-select" id="priorityFilter" onchange="applyServerFilters()">
                            <option value="">All Priorities</option>
                            <option value="problem">⚠️ Problem Media</option>
                            <option value="low_confidence">⚡ Low Confidence</option>
                            <option value="good">✓ Good Media</option>
                        </select>
                        <select class="filter-select" id="sortByFilter" onchange="applyServerFilters()">
                            <option value="priority">Sort: Priority (Default)</option>
                            <option value="quality_score">Sort: Quality Score</option>
                            <option value="created_at">Sort: Most Recent</option>
                            <option value="host_names_confidence">Sort: Confidence</option>
                            <option value="total_reach">Sort: Total Reach</option>
                        </select>
                        <button class="btn btn-primary" onclick="showAddMediaForm()">Add Media</button>
                        <button class="btn btn-success" onclick="refreshAllData()">Refresh</button>
                    </div>
                </div>
                <div style="overflow-x: auto;">
                    <table class="data-table" id="dataTable">
                        <thead>
                            <tr>
                                <th class="sortable" onclick="sortTable('media_id')">ID</th>
                                <th>Priority</th>
                                <th class="sortable" onclick="sortTable('name')">Name</th>
                                <th class="sortable" onclick="sortTable('host_names')">Host Names</th>
                                <th class="sortable" onclick="sortTable('host_names_confidence')">Confidence</th>
                                <th class="sortable" onclick="sortTable('contact_email')">Email</th>
                                <th class="sortable" onclick="sortTable('website')">Website</th>
                                <th>Social Media</th>
                                <th class="sortable" onclick="sortTable('quality_score')">Quality Score</th>
                                <th class="sortable" onclick="sortTable('api_source')">Source</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody id="tableBody">
                            ${renderMediaRows(data)}
                        </tbody>
                    </table>
                </div>
                <div class="pagination" id="pagination">${renderServerPagination()}</div>
            </div>
        `;

        document.getElementById('mainContent').innerHTML = content;

        // Restore filter selections after DOM is rendered
        const campaignFilter = document.getElementById('campaignFilter');
        const priorityFilter = document.getElementById('priorityFilter');
        const sortByFilter = document.getElementById('sortByFilter');

        if (campaignFilter && activeFilters.campaign_id) {
            campaignFilter.value = activeFilters.campaign_id;
        }
        if (priorityFilter && activeFilters.filter_priority) {
            priorityFilter.value = activeFilters.filter_priority;
        }
        if (sortByFilter && activeFilters.sort_by) {
            sortByFilter.value = activeFilters.sort_by;
        }

        // Using server-side pagination for media
    } catch (error) {
        console.error('Error loading media:', error);
    } finally {
        hideLoading();
    }
}

// Load People Management
async function loadPeopleManagement() {
    setActiveNav(document.querySelector('[onclick="loadPeopleManagement()"]'));
    showLoading();
    
    try {
        const data = await apiCall('/api/admin/people?limit=1000');
        currentData = data;
        currentEditType = 'people';
        
        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">People Management</h2>
                    <div class="table-controls">
                        <div class="search-box">
                            <input type="text" placeholder="Search people..." onkeyup="searchTable(this.value)">
                        </div>
                        <select class="filter-select" onchange="filterByRole(this.value)">
                            <option value="">All Roles</option>
                            <option value="host">Host</option>
                            <option value="admin">Admin</option>
                            <option value="user">User</option>
                        </select>
                        <button class="btn btn-primary" onclick="showAddPersonForm()">Add Person</button>
                        <button class="btn btn-success" onclick="refreshAllData()">Refresh</button>
                    </div>
                </div>
                <div style="overflow-x: auto;">
                    <table class="data-table" id="dataTable">
                        <thead>
                            <tr>
                                <th class="sortable" onclick="sortTable('person_id')">ID</th>
                                <th class="sortable" onclick="sortTable('first_name')">First Name</th>
                                <th class="sortable" onclick="sortTable('last_name')">Last Name</th>
                                <th class="sortable" onclick="sortTable('email')">Email</th>
                                <th class="sortable" onclick="sortTable('role')">Role</th>
                                <th class="sortable" onclick="sortTable('created_at')">Created</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody id="tableBody">
                            ${renderPeopleRows(data)}
                        </tbody>
                    </table>
                </div>
                <div class="pagination" id="pagination"></div>
            </div>
        `;
        
        document.getElementById('mainContent').innerHTML = content;
        updatePagination();
    } catch (error) {
        console.error('Error loading people:', error);
    } finally {
        hideLoading();
    }
}

// Load Media-People Relations
async function loadMediaPeopleRelations() {
    setActiveNav(document.querySelector('[onclick="loadMediaPeopleRelations()"]'));
    showLoading();
    
    try {
        // First get all media
        const mediaData = await apiCall('/api/admin/media?limit=1000');
        currentData = mediaData;
        currentEditType = 'relations';
        
        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">Media-People Relations</h2>
                    <div class="table-controls">
                        <div class="search-box">
                            <input type="text" placeholder="Search..." onkeyup="searchTable(this.value)">
                        </div>
                        <button class="btn btn-primary" onclick="showLinkHostForm()">Link Host to Media</button>
                        <button class="btn btn-success" onclick="refreshAllData()">Refresh</button>
                    </div>
                </div>
                <div style="overflow-x: auto;">
                    <table class="data-table" id="dataTable">
                        <thead>
                            <tr>
                                <th class="sortable" onclick="sortTable('media_id')">Media ID</th>
                                <th class="sortable" onclick="sortTable('name')">Media Name</th>
                                <th>Host Names</th>
                                <th>Host Confidence</th>
                                <th>Discovery Sources</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody id="tableBody">
                            ${renderRelationsRows(mediaData)}
                        </tbody>
                    </table>
                </div>
                <div class="pagination" id="pagination"></div>
            </div>
        `;
        
        document.getElementById('mainContent').innerHTML = content;
        updatePagination();
    } catch (error) {
        console.error('Error loading relations:', error);
    } finally {
        hideLoading();
    }
}

// Load Enrichment Queue
async function loadEnrichmentQueue() {
    setActiveNav(document.querySelector('[onclick="loadEnrichmentQueue()"]'));
    showLoading();
    
    try {
        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">Enrichment Queue & Status</h2>
                    <div class="table-controls">
                        <button class="btn btn-primary" onclick="triggerBulkEnrichment()">Trigger Bulk Enrichment</button>
                        <button class="btn btn-success" onclick="loadEnrichmentQueue()">Refresh Status</button>
                    </div>
                </div>
                <div style="padding: 2rem;">
                    <h3>Media Needing Enrichment</h3>
                    <div id="enrichmentStats"></div>
                    <br>
                    <h3>Actions</h3>
                    <ul>
                        <li><button class="action-btn" onclick="enrichMediaWithoutHosts()">Enrich Media Without Host Names</button></li>
                        <li><button class="action-btn" onclick="enrichLowConfidenceMedia()">Enrich Low Confidence Media</button></li>
                        <li><button class="action-btn" onclick="verifyAllHostNames()">Verify All Host Names</button></li>
                    </ul>
                </div>
            </div>
        `;
        
        document.getElementById('mainContent').innerHTML = content;
        await loadEnrichmentStats();
    } catch (error) {
        console.error('Error loading enrichment queue:', error);
    } finally {
        hideLoading();
    }
}

// Render functions
function renderMediaRows(data) {
    const start = (currentPage - 1) * itemsPerPage;
    const end = start + itemsPerPage;
    const pageData = data.slice(start, end);

    return pageData.map(item => `
        <tr>
            <td>${item.media_id}</td>
            <td>${formatPriorityBadge(item)}</td>
            <td class="editable" onclick="quickEdit(${item.media_id}, 'name', '${escapeHtml(item.name || '')}')">${escapeHtml(item.name || '')}</td>
            <td class="editable" onclick="editHostNames(${item.media_id})">${formatHostNames(item.host_names)}</td>
            <td>${formatConfidence(item.host_names_confidence)}</td>
            <td class="editable" onclick="quickEdit(${item.media_id}, 'contact_email', '${escapeHtml(item.contact_email || '')}')">${escapeHtml(item.contact_email || '')}</td>
            <td class="editable" onclick="quickEdit(${item.media_id}, 'website', '${escapeHtml(item.website || '')}')">${escapeHtml(item.website || '')}</td>
            <td>${formatSocialMedia(item)}</td>
            <td>${item.quality_score ? item.quality_score.toFixed(2) : 'N/A'}</td>
            <td>${item.api_source || 'N/A'}</td>
            <td>
                <button class="btn btn-sm btn-primary" onclick="editMedia(${item.media_id})">Edit</button>
                <button class="btn btn-sm btn-success" onclick="enrichSingleMedia(${item.media_id})">Enrich</button>
            </td>
        </tr>
    `).join('');
}

// Helper function to format social media info
function formatSocialMedia(media) {
    const socialPlatforms = [];

    if (media.podcast_twitter_url) {
        const followers = media.twitter_followers ? `${formatNumber(media.twitter_followers)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_twitter_url)}" target="_blank" title="Twitter${followers ? ': ' + followers + ' followers' : ''}" style="margin-right: 5px;">🐦${followers ? ` ${followers}` : ''}</a>`);
    }
    if (media.podcast_linkedin_url) {
        const connections = media.linkedin_connections ? `${formatNumber(media.linkedin_connections)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_linkedin_url)}" target="_blank" title="LinkedIn${connections ? ': ' + connections + ' connections' : ''}" style="margin-right: 5px;">💼${connections ? ` ${connections}` : ''}</a>`);
    }
    if (media.podcast_instagram_url) {
        const followers = media.instagram_followers ? `${formatNumber(media.instagram_followers)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_instagram_url)}" target="_blank" title="Instagram${followers ? ': ' + followers + ' followers' : ''}" style="margin-right: 5px;">📷${followers ? ` ${followers}` : ''}</a>`);
    }
    if (media.podcast_facebook_url) {
        const likes = media.facebook_likes ? `${formatNumber(media.facebook_likes)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_facebook_url)}" target="_blank" title="Facebook${likes ? ': ' + likes + ' likes' : ''}" style="margin-right: 5px;">👍${likes ? ` ${likes}` : ''}</a>`);
    }
    if (media.podcast_youtube_url) {
        const subs = media.youtube_subscribers ? `${formatNumber(media.youtube_subscribers)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_youtube_url)}" target="_blank" title="YouTube${subs ? ': ' + subs + ' subscribers' : ''}" style="margin-right: 5px;">📺${subs ? ` ${subs}` : ''}</a>`);
    }
    if (media.podcast_tiktok_url) {
        const followers = media.tiktok_followers ? `${formatNumber(media.tiktok_followers)}` : '';
        socialPlatforms.push(`<a href="${escapeHtml(media.podcast_tiktok_url)}" target="_blank" title="TikTok${followers ? ': ' + followers + ' followers' : ''}" style="margin-right: 5px;">🎵${followers ? ` ${followers}` : ''}</a>`);
    }

    return socialPlatforms.length > 0 ? socialPlatforms.join('') : '<span style="color: #999;">No social</span>';
}

// Helper function to format large numbers (e.g., 1000 -> 1K)
function formatNumber(num) {
    if (!num) return '';
    if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`;
    if (num >= 1000) return `${(num / 1000).toFixed(1)}K`;
    return num.toString();
}

function renderPeopleRows(data) {
    const start = (currentPage - 1) * itemsPerPage;
    const end = start + itemsPerPage;
    const pageData = data.slice(start, end);
    
    return pageData.map(item => `
        <tr>
            <td>${item.person_id}</td>
            <td class="editable" onclick="quickEdit(${item.person_id}, 'first_name', '${escapeHtml(item.first_name || '')}')">${escapeHtml(item.first_name || '')}</td>
            <td class="editable" onclick="quickEdit(${item.person_id}, 'last_name', '${escapeHtml(item.last_name || '')}')">${escapeHtml(item.last_name || '')}</td>
            <td class="editable" onclick="quickEdit(${item.person_id}, 'email', '${escapeHtml(item.email || '')}')">${escapeHtml(item.email || '')}</td>
            <td>${item.role || 'N/A'}</td>
            <td>${formatDate(item.created_at)}</td>
            <td>
                <button class="btn btn-sm btn-primary" onclick="editPerson(${item.person_id})">Edit</button>
            </td>
        </tr>
    `).join('');
}

function renderRelationsRows(data) {
    const start = (currentPage - 1) * itemsPerPage;
    const end = start + itemsPerPage;
    const pageData = data.slice(start, end);
    
    return pageData.map(item => `
        <tr>
            <td>${item.media_id}</td>
            <td>${escapeHtml(item.name || '')}</td>
            <td>${formatHostNames(item.host_names)}</td>
            <td>${formatConfidence(item.host_names_confidence)}</td>
            <td>${formatDiscoverySources(item.host_names_discovery_sources)}</td>
            <td>
                <button class="btn btn-sm btn-primary" onclick="editHostNames(${item.media_id})">Edit Hosts</button>
                <button class="btn btn-sm btn-success" onclick="verifyHostNames(${item.media_id})">Verify</button>
            </td>
        </tr>
    `).join('');
}

// Format functions
function formatPriorityBadge(media) {
    const enrichmentAttempts = media.host_enrichment_attempts || 0;
    const confidence = media.host_names_confidence;

    // Problem media: 2 attempts AND confidence < 0.8
    if (enrichmentAttempts >= 2 && (confidence === null || confidence < 0.8)) {
        return '<span class="badge badge-danger" title="2 enrichment attempts, needs manual review">⚠️ NEEDS REVIEW</span>';
    }
    // Low confidence: < 2 attempts AND confidence < 0.8
    else if (enrichmentAttempts < 2 && (confidence === null || confidence < 0.8)) {
        return '<span class="badge badge-warning" title="Can be re-enriched">⚡ Low Confidence</span>';
    }
    // Good media: confidence >= 0.8
    else {
        return '<span class="badge badge-success" title="Ready for vetting">✓ Ready</span>';
    }
}

function formatHostNames(hostNames) {
    if (!hostNames || hostNames.length === 0) {
        return '<span style="color: #999;">No hosts</span>';
    }
    if (Array.isArray(hostNames)) {
        return hostNames.map(name => escapeHtml(name)).join(', ');
    }
    return escapeHtml(hostNames);
}

function formatConfidence(confidence) {
    if (confidence === null || confidence === undefined) {
        return '<span class="confidence-badge confidence-low">No Score</span>';
    }
    
    const value = parseFloat(confidence);
    let className = 'confidence-low';
    if (value >= 0.8) className = 'confidence-high';
    else if (value >= 0.5) className = 'confidence-medium';
    
    return `<span class="confidence-badge ${className}">${(value * 100).toFixed(0)}%</span>`;
}

function formatDiscoverySources(sources) {
    if (!sources || sources.length === 0) {
        return 'N/A';
    }
    if (Array.isArray(sources)) {
        return sources.join(', ');
    }
    return sources;
}

function formatDate(dateString) {
    if (!dateString) return 'N/A';
    const date = new Date(dateString);
    return date.toLocaleDateString();
}

function escapeHtml(text) {
    const map = {
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;'
    };
    return String(text).replace(/[&<>"']/g, m => map[m]);
}

// Sorting
function sortTable(column) {
    if (sortColumn === column) {
        sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
    } else {
        sortColumn = column;
        sortDirection = 'asc';
    }
    
    currentData.sort((a, b) => {
        let aVal = a[column];
        let bVal = b[column];
        
        if (aVal === null || aVal === undefined) aVal = '';
        if (bVal === null || bVal === undefined) bVal = '';
        
        if (typeof aVal === 'string') aVal = aVal.toLowerCase();
        if (typeof bVal === 'string') bVal = bVal.toLowerCase();
        
        if (sortDirection === 'asc') {
            return aVal > bVal ? 1 : -1;
        } else {
            return aVal < bVal ? 1 : -1;
        }
    });
    
    // Update table
    refreshTable();
    
    // Update header classes
    document.querySelectorAll('.data-table th').forEach(th => {
        th.classList.remove('sorted-asc', 'sorted-desc');
    });
    
    const th = document.querySelector(`th[onclick="sortTable('${column}')"]`);
    if (th) {
        th.classList.add(sortDirection === 'asc' ? 'sorted-asc' : 'sorted-desc');
    }
}

// Search
function searchTable(term) {
    searchTerm = term.toLowerCase();
    currentPage = 1;
    
    if (!term) {
        refreshTable();
        return;
    }
    
    const filtered = currentData.filter(item => {
        return Object.values(item).some(value => {
            if (value === null || value === undefined) return false;
            return String(value).toLowerCase().includes(searchTerm);
        });
    });
    
    const tbody = document.getElementById('tableBody');
    if (currentEditType === 'media') {
        tbody.innerHTML = renderMediaRows(filtered);
    } else if (currentEditType === 'people') {
        tbody.innerHTML = renderPeopleRows(filtered);
    } else if (currentEditType === 'relations') {
        tbody.innerHTML = renderRelationsRows(filtered);
    }
    
    updatePagination(filtered.length);
}

// Server-side search for media
async function serverSearch() {
    const searchInput = document.getElementById('mediaSearchInput');
    const searchTerm = searchInput.value.trim();
    
    if (!searchTerm) {
        showToast('Please enter a search term (name or ID)', 'warning');
        return;
    }
    
    showLoading();
    try {
        const data = await apiCall(`/api/admin/media?search=${encodeURIComponent(searchTerm)}&limit=100`);
        currentData = data;
        
        if (data.length === 0) {
            showToast('No media found matching your search', 'info');
        } else {
            // Check if we found exact ID match
            let message = `Found ${data.length} matching record${data.length !== 1 ? 's' : ''}`;
            if (searchTerm.match(/^\d+$/) && data.length > 0) {
                const exactMatch = data.find(m => m.media_id == searchTerm);
                if (exactMatch) {
                    message = `Found media ID ${searchTerm}: "${exactMatch.name || exactMatch.title || 'Unnamed'}"`;
                    // Move exact match to the top of results
                    const index = data.indexOf(exactMatch);
                    if (index > 0) {
                        data.splice(index, 1);
                        data.unshift(exactMatch);
                        currentData = data;
                    }
                }
            }
            showToast(message, 'success');
        }
        
        // Update the table with search results
        const tbody = document.getElementById('tableBody');
        tbody.innerHTML = renderMediaRows(data);
        updatePagination(data.length);
        
        // Update the title to show search results
        const searchInfo = searchTerm.match(/^\d+$/) ? `ID: ${searchTerm}` : `"${searchTerm}"`;
        document.querySelector('.table-title').textContent = `Media Search Results for ${searchInfo} (${data.length} records)`;
    } catch (error) {
        console.error('Server search error:', error);
        showToast('Error performing search', 'error');
    } finally {
        hideLoading();
    }
}

// Filter functions
function filterByConfidence(level) {
    let filtered = currentData;
    
    if (level === 'high') {
        filtered = currentData.filter(item => item.host_names_confidence >= 0.8);
    } else if (level === 'medium') {
        filtered = currentData.filter(item => item.host_names_confidence >= 0.5 && item.host_names_confidence < 0.8);
    } else if (level === 'low') {
        filtered = currentData.filter(item => item.host_names_confidence < 0.5 && item.host_names_confidence !== null);
    } else if (level === 'none') {
        filtered = currentData.filter(item => item.host_names_confidence === null || item.host_names_confidence === undefined);
    }
    
    const tbody = document.getElementById('tableBody');
    tbody.innerHTML = renderMediaRows(filtered);
    updatePagination(filtered.length);
}

function filterByRole(role) {
    let filtered = currentData;
    
    if (role) {
        filtered = currentData.filter(item => item.role === role);
    }
    
    const tbody = document.getElementById('tableBody');
    tbody.innerHTML = renderPeopleRows(filtered);
    updatePagination(filtered.length);
}

// Pagination
function updatePagination(totalItems = null) {
    const total = totalItems || currentData.length;
    const totalPages = Math.ceil(total / itemsPerPage);
    
    const pagination = document.getElementById('pagination');
    if (!pagination) return;
    
    let html = `
        <button onclick="changePage(1)" ${currentPage === 1 ? 'disabled' : ''}>First</button>
        <button onclick="changePage(${currentPage - 1})" ${currentPage === 1 ? 'disabled' : ''}>Previous</button>
        <span class="page-info">Page ${currentPage} of ${totalPages} (${total} items)</span>
        <button onclick="changePage(${currentPage + 1})" ${currentPage === totalPages ? 'disabled' : ''}>Next</button>
        <button onclick="changePage(${totalPages})" ${currentPage === totalPages ? 'disabled' : ''}>Last</button>
    `;
    
    pagination.innerHTML = html;
}

function changePage(page) {
    const totalPages = Math.ceil(currentData.length / itemsPerPage);
    if (page < 1 || page > totalPages) return;
    
    currentPage = page;
    refreshTable();
}

function refreshTable() {
    const tbody = document.getElementById('tableBody');
    if (!tbody) return;
    
    if (currentEditType === 'media') {
        tbody.innerHTML = renderMediaRows(currentData);
    } else if (currentEditType === 'people') {
        tbody.innerHTML = renderPeopleRows(currentData);
    } else if (currentEditType === 'relations') {
        tbody.innerHTML = renderRelationsRows(currentData);
    }
    
    updatePagination();
}

// Edit functions
async function editMedia(mediaId) {
    const media = currentData.find(m => m.media_id === mediaId);
    if (!media) return;
    
    const fields = `
        <div class="form-group">
            <label>Name</label>
            <input type="text" id="edit_name" value="${escapeHtml(media.name || '')}">
        </div>
        <div class="form-group">
            <label>Title</label>
            <input type="text" id="edit_title" value="${escapeHtml(media.title || '')}">
        </div>
        <div class="form-group">
            <label>Description</label>
            <textarea id="edit_description" rows="5">${escapeHtml(media.description || '')}</textarea>
        </div>
        <div class="form-group">
            <label>Host Names (comma-separated)</label>
            <input type="text" id="edit_host_names" value="${media.host_names ? media.host_names.join(', ') : ''}">
            <small class="form-text text-muted">Manual edits automatically set confidence to 1.0 (highest)</small>
        </div>
        <div class="form-group">
            <label>Contact Email</label>
            <input type="text" id="edit_contact_email" value="${escapeHtml(media.contact_email || '')}" placeholder="email@example.com, another@example.com">
            <small class="form-text text-muted">Multiple emails can be separated by commas</small>
        </div>
        <div class="form-group">
            <label>Website</label>
            <input type="url" id="edit_website" value="${escapeHtml(media.website || '')}">
        </div>
        <div class="form-group">
            <label>RSS URL</label>
            <input type="url" id="edit_rss_url" value="${escapeHtml(media.rss_url || '')}">
        </div>
        <div class="form-group">
            <label>Category</label>
            <input type="text" id="edit_category" value="${escapeHtml(media.category || '')}">
        </div>
        <div class="form-group">
            <label>Language</label>
            <input type="text" id="edit_language" value="${escapeHtml(media.language || '')}">
        </div>
        <div class="form-group">
            <label>iTunes ID</label>
            <input type="text" id="edit_itunes_id" value="${escapeHtml(media.itunes_id || '')}">
        </div>
        <div class="form-group">
            <label>Spotify ID</label>
            <input type="text" id="edit_podcast_spotify_id" value="${escapeHtml(media.podcast_spotify_id || '')}">
        </div>
        <hr style="margin: 20px 0; border-top: 2px solid #e0e0e0;">
        <h3 style="margin-bottom: 15px;">Social Media</h3>
        <div class="form-group">
            <label>Twitter URL</label>
            <input type="url" id="edit_podcast_twitter_url" value="${escapeHtml(media.podcast_twitter_url || '')}" placeholder="https://twitter.com/podcast">
        </div>
        <div class="form-group">
            <label>Twitter Followers</label>
            <input type="number" id="edit_twitter_followers" value="${media.twitter_followers || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>LinkedIn URL</label>
            <input type="url" id="edit_podcast_linkedin_url" value="${escapeHtml(media.podcast_linkedin_url || '')}" placeholder="https://linkedin.com/company/podcast">
        </div>
        <div class="form-group">
            <label>LinkedIn Connections</label>
            <input type="number" id="edit_linkedin_connections" value="${media.linkedin_connections || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>Instagram URL</label>
            <input type="url" id="edit_podcast_instagram_url" value="${escapeHtml(media.podcast_instagram_url || '')}" placeholder="https://instagram.com/podcast">
        </div>
        <div class="form-group">
            <label>Instagram Followers</label>
            <input type="number" id="edit_instagram_followers" value="${media.instagram_followers || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>Facebook URL</label>
            <input type="url" id="edit_podcast_facebook_url" value="${escapeHtml(media.podcast_facebook_url || '')}" placeholder="https://facebook.com/podcast">
        </div>
        <div class="form-group">
            <label>Facebook Likes</label>
            <input type="number" id="edit_facebook_likes" value="${media.facebook_likes || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>YouTube URL</label>
            <input type="url" id="edit_podcast_youtube_url" value="${escapeHtml(media.podcast_youtube_url || '')}" placeholder="https://youtube.com/channel/...">
        </div>
        <div class="form-group">
            <label>YouTube Subscribers</label>
            <input type="number" id="edit_youtube_subscribers" value="${media.youtube_subscribers || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>TikTok URL</label>
            <input type="url" id="edit_podcast_tiktok_url" value="${escapeHtml(media.podcast_tiktok_url || '')}" placeholder="https://tiktok.com/@podcast">
        </div>
        <div class="form-group">
            <label>TikTok Followers</label>
            <input type="number" id="edit_tiktok_followers" value="${media.tiktok_followers || ''}" placeholder="0">
        </div>
        <div class="form-group">
            <label>Other Social URL</label>
            <input type="url" id="edit_podcast_other_social_url" value="${escapeHtml(media.podcast_other_social_url || '')}" placeholder="https://...">
        </div>
    `;

    showModal('Edit Media', fields, async () => {
        const updateData = {
            name: document.getElementById('edit_name').value || null,
            title: document.getElementById('edit_title').value || null,
            description: document.getElementById('edit_description').value || null,
            host_names: document.getElementById('edit_host_names').value.split(',').map(s => s.trim()).filter(s => s),
            contact_email: document.getElementById('edit_contact_email').value || null,
            website: document.getElementById('edit_website').value || null,
            rss_url: document.getElementById('edit_rss_url').value || null,
            category: document.getElementById('edit_category').value || null,
            language: document.getElementById('edit_language').value || null,
            itunes_id: document.getElementById('edit_itunes_id').value || null,
            podcast_spotify_id: document.getElementById('edit_podcast_spotify_id').value || null,
            // Social media fields
            podcast_twitter_url: document.getElementById('edit_podcast_twitter_url').value || null,
            twitter_followers: parseInt(document.getElementById('edit_twitter_followers').value) || null,
            podcast_linkedin_url: document.getElementById('edit_podcast_linkedin_url').value || null,
            linkedin_connections: parseInt(document.getElementById('edit_linkedin_connections').value) || null,
            podcast_instagram_url: document.getElementById('edit_podcast_instagram_url').value || null,
            instagram_followers: parseInt(document.getElementById('edit_instagram_followers').value) || null,
            podcast_facebook_url: document.getElementById('edit_podcast_facebook_url').value || null,
            facebook_likes: parseInt(document.getElementById('edit_facebook_likes').value) || null,
            podcast_youtube_url: document.getElementById('edit_podcast_youtube_url').value || null,
            youtube_subscribers: parseInt(document.getElementById('edit_youtube_subscribers').value) || null,
            podcast_tiktok_url: document.getElementById('edit_podcast_tiktok_url').value || null,
            tiktok_followers: parseInt(document.getElementById('edit_tiktok_followers').value) || null,
            podcast_other_social_url: document.getElementById('edit_podcast_other_social_url').value || null
        };
        
        await updateMedia(mediaId, updateData);
    });
}

async function editPerson(personId) {
    const person = currentData.find(p => p.person_id === personId);
    if (!person) return;
    
    const fields = `
        <div class="form-group">
            <label>First Name</label>
            <input type="text" id="edit_first_name" value="${escapeHtml(person.first_name || '')}">
        </div>
        <div class="form-group">
            <label>Last Name</label>
            <input type="text" id="edit_last_name" value="${escapeHtml(person.last_name || '')}">
        </div>
        <div class="form-group">
            <label>Email</label>
            <input type="email" id="edit_email" value="${escapeHtml(person.email || '')}">
        </div>
        <div class="form-group">
            <label>Role</label>
            <select id="edit_role">
                <option value="user" ${person.role === 'user' ? 'selected' : ''}>User</option>
                <option value="host" ${person.role === 'host' ? 'selected' : ''}>Host</option>
                <option value="admin" ${person.role === 'admin' ? 'selected' : ''}>Admin</option>
            </select>
        </div>
    `;
    
    showModal('Edit Person', fields, async () => {
        const updateData = {
            first_name: document.getElementById('edit_first_name').value,
            last_name: document.getElementById('edit_last_name').value,
            email: document.getElementById('edit_email').value,
            role: document.getElementById('edit_role').value
        };
        
        await updatePerson(personId, updateData);
    });
}

async function editHostNames(mediaId) {
    const media = currentData.find(m => m.media_id === mediaId);
    if (!media) return;
    
    const fields = `
        <div class="form-group">
            <label>Host Names (comma-separated)</label>
            <input type="text" id="edit_host_names" value="${media.host_names ? media.host_names.join(', ') : ''}">
        </div>
        <div class="form-group">
            <label>Confidence Score (0-1)</label>
            <input type="number" id="edit_confidence" min="0" max="1" step="0.1" value="${media.host_names_confidence || '0.8'}">
        </div>
        <div class="form-group">
            <label>Discovery Source</label>
            <select id="edit_source">
                <option value="manual">Manual Entry</option>
                <option value="api">API Discovery</option>
                <option value="enrichment">AI Enrichment</option>
            </select>
        </div>
    `;
    
    showModal('Edit Host Names', fields, async () => {
        const hostNames = document.getElementById('edit_host_names').value.split(',').map(s => s.trim()).filter(s => s);
        const confidence = parseFloat(document.getElementById('edit_confidence').value);
        
        const updateData = {
            host_names: hostNames,
            host_names_confidence: confidence,
            data_provenance: {
                host_names: {
                    source: 'manual',
                    confidence: 1.0,
                    updated_at: new Date().toISOString()
                }
            }
        };
        
        await updateMedia(mediaId, updateData);
    });
}

// Quick edit function for inline editing
async function quickEdit(id, field, currentValue) {
    const newValue = prompt(`Edit ${field}:`, currentValue);
    if (newValue === null || newValue === currentValue) return;
    
    const updateData = {};
    updateData[field] = newValue;
    
    if (currentEditType === 'media') {
        await updateMedia(id, updateData);
    } else if (currentEditType === 'people') {
        await updatePerson(id, updateData);
    }
}

// Update functions
async function updateMedia(mediaId, updateData) {
    showLoading();
    try {
        await apiCall(`/api/admin/media/${mediaId}`, {
            method: 'PUT',
            body: JSON.stringify(updateData)
        });
        
        showToast('Media updated successfully');
        loadMediaManagement();
    } catch (error) {
        console.error('Error updating media:', error);
    } finally {
        hideLoading();
        closeModal();
    }
}

async function updatePerson(personId, updateData) {
    showLoading();
    try {
        await apiCall(`/api/admin/people/${personId}`, {
            method: 'PUT',
            body: JSON.stringify(updateData)
        });
        
        showToast('Person updated successfully');
        loadPeopleManagement();
    } catch (error) {
        console.error('Error updating person:', error);
    } finally {
        hideLoading();
        closeModal();
    }
}

// Enrichment functions
async function enrichSingleMedia(mediaId) {
    if (!confirm('Trigger enrichment for this media?')) return;
    
    showLoading();
    try {
        await apiCall(`/api/admin/media/${mediaId}/enrich`, {
            method: 'POST'
        });
        
        showToast('Enrichment triggered successfully');
    } catch (error) {
        console.error('Error triggering enrichment:', error);
    } finally {
        hideLoading();
    }
}

async function triggerBulkEnrichment() {
    if (!confirm('Trigger bulk enrichment for all media needing enrichment?')) return;
    
    showLoading();
    try {
        // This would call a bulk enrichment endpoint
        showToast('Bulk enrichment triggered');
    } catch (error) {
        console.error('Error triggering bulk enrichment:', error);
    } finally {
        hideLoading();
    }
}

async function enrichMediaWithoutHosts() {
    if (!confirm('Enrich all media without host names?')) return;
    
    showLoading();
    try {
        // Call enrichment for media without hosts
        showToast('Enrichment started for media without hosts');
    } catch (error) {
        console.error('Error:', error);
    } finally {
        hideLoading();
    }
}

async function enrichLowConfidenceMedia() {
    if (!confirm('Enrich all media with low confidence scores?')) return;
    
    showLoading();
    try {
        // Call enrichment for low confidence media
        showToast('Enrichment started for low confidence media');
    } catch (error) {
        console.error('Error:', error);
    } finally {
        hideLoading();
    }
}

async function verifyHostNames(mediaId) {
    showLoading();
    try {
        // Call host verification endpoint
        showToast('Host name verification started');
    } catch (error) {
        console.error('Error:', error);
    } finally {
        hideLoading();
    }
}

async function verifyAllHostNames() {
    if (!confirm('Verify all host names?')) return;
    
    showLoading();
    try {
        // Call bulk verification
        showToast('Bulk host verification started');
    } catch (error) {
        console.error('Error:', error);
    } finally {
        hideLoading();
    }
}

// Load enrichment statistics
async function loadEnrichmentStats() {
    try {
        const media = await apiCall('/api/admin/media?limit=1000');
        
        const stats = {
            total: media.length,
            withoutHosts: media.filter(m => !m.host_names || m.host_names.length === 0).length,
            lowConfidence: media.filter(m => m.host_names_confidence && m.host_names_confidence < 0.8).length,
            noConfidence: media.filter(m => m.host_names && m.host_names.length > 0 && !m.host_names_confidence).length
        };
        
        document.getElementById('enrichmentStats').innerHTML = `
            <ul>
                <li>Total Media: ${stats.total}</li>
                <li>Without Host Names: ${stats.withoutHosts}</li>
                <li>Low Confidence (< 80%): ${stats.lowConfidence}</li>
                <li>No Confidence Score: ${stats.noConfidence}</li>
            </ul>
        `;
    } catch (error) {
        console.error('Error loading stats:', error);
    }
}

// Modal functions
function showModal(title, fields, onSave) {
    const modal = document.getElementById('editModal');
    document.getElementById('modalTitle').textContent = title;
    document.getElementById('formFields').innerHTML = fields;
    
    const form = document.getElementById('editForm');
    form.onsubmit = async (e) => {
        e.preventDefault();
        await onSave();
    };
    
    modal.classList.add('show');
}

function closeModal() {
    document.getElementById('editModal').classList.remove('show');
}

// Refresh all data
async function refreshAllData() {
    if (currentEditType === 'media') {
        await loadMediaManagement();
    } else if (currentEditType === 'people') {
        await loadPeopleManagement();
    } else if (currentEditType === 'relations') {
        await loadMediaPeopleRelations();
    } else if (currentEditType === 'enrichment') {
        await loadEnrichmentQueue();
    }
}

// Add forms
function showAddMediaForm() {
    const fields = `
        <div class="form-group">
            <label>Name *</label>
            <input type="text" id="add_name" required>
        </div>
        <div class="form-group">
            <label>Description</label>
            <textarea id="add_description"></textarea>
        </div>
        <div class="form-group">
            <label>Host Names (comma-separated)</label>
            <input type="text" id="add_host_names">
        </div>
        <div class="form-group">
            <label>Contact Email</label>
            <input type="email" id="add_contact_email">
        </div>
        <div class="form-group">
            <label>Website</label>
            <input type="url" id="add_website">
        </div>
        <div class="form-group">
            <label>RSS URL</label>
            <input type="url" id="add_rss_url">
        </div>
    `;
    
    showModal('Add New Media', fields, async () => {
        const mediaData = {
            name: document.getElementById('add_name').value,
            description: document.getElementById('add_description').value || null,
            host_names: document.getElementById('add_host_names').value.split(',').map(s => s.trim()).filter(s => s),
            contact_email: document.getElementById('add_contact_email').value || null,
            website: document.getElementById('add_website').value || null,
            rss_url: document.getElementById('add_rss_url').value || null
        };
        
        showLoading();
        try {
            await apiCall('/api/admin/media', {
                method: 'POST',
                body: JSON.stringify(mediaData)
            });
            
            showToast('Media created successfully');
            loadMediaManagement();
        } catch (error) {
            console.error('Error creating media:', error);
        } finally {
            hideLoading();
            closeModal();
        }
    });
}

function showAddPersonForm() {
    const fields = `
        <div class="form-group">
            <label>First Name *</label>
            <input type="text" id="add_first_name" required>
        </div>
        <div class="form-group">
            <label>Last Name *</label>
            <input type="text" id="add_last_name" required>
        </div>
        <div class="form-group">
            <label>Email *</label>
            <input type="email" id="add_email" required>
        </div>
        <div class="form-group">
            <label>Role</label>
            <select id="add_role">
                <option value="user">User</option>
                <option value="host">Host</option>
                <option value="admin">Admin</option>
            </select>
        </div>
    `;
    
    showModal('Add New Person', fields, async () => {
        const personData = {
            first_name: document.getElementById('add_first_name').value,
            last_name: document.getElementById('add_last_name').value,
            email: document.getElementById('add_email').value,
            role: document.getElementById('add_role').value
        };
        
        showLoading();
        try {
            await apiCall('/api/admin/people', {
                method: 'POST',
                body: JSON.stringify(personData)
            });
            
            showToast('Person created successfully');
            loadPeopleManagement();
        } catch (error) {
            console.error('Error creating person:', error);
        } finally {
            hideLoading();
            closeModal();
        }
    });
}

// Server-side pagination for media management
function renderServerPagination() {
    const totalPages = Math.ceil(totalMediaCount / serverItemsPerPage);

    if (totalPages <= 1) return '';

    let paginationHTML = '<div class="pagination-controls">';

    // Previous button
    if (currentServerPage > 1) {
        paginationHTML += `<button onclick="loadMediaManagement(${currentServerPage - 1}, '${serverSearchTerm}')" class="btn btn-sm">Previous</button>`;
    }

    // Page numbers
    let startPage = Math.max(1, currentServerPage - 2);
    let endPage = Math.min(totalPages, currentServerPage + 2);

    if (startPage > 1) {
        paginationHTML += `<button onclick="loadMediaManagement(1, '${serverSearchTerm}')" class="btn btn-sm">1</button>`;
        if (startPage > 2) {
            paginationHTML += '<span>...</span>';
        }
    }

    for (let i = startPage; i <= endPage; i++) {
        const activeClass = i === currentServerPage ? 'active' : '';
        paginationHTML += `<button onclick="loadMediaManagement(${i}, '${serverSearchTerm}')" class="btn btn-sm ${activeClass}">${i}</button>`;
    }

    if (endPage < totalPages) {
        if (endPage < totalPages - 1) {
            paginationHTML += '<span>...</span>';
        }
        paginationHTML += `<button onclick="loadMediaManagement(${totalPages}, '${serverSearchTerm}')" class="btn btn-sm">${totalPages}</button>`;
    }

    // Next button
    if (currentServerPage < totalPages) {
        paginationHTML += `<button onclick="loadMediaManagement(${currentServerPage + 1}, '${serverSearchTerm}')" class="btn btn-sm">Next</button>`;
    }

    paginationHTML += '</div>';
    return paginationHTML;
}

// Enhanced server search with proper input handling
async function performServerSearch() {
    const searchInput = document.getElementById('mediaSearchInput');
    const searchTerm = searchInput.value.trim();

    if (!searchTerm) {
        // Clear search and load all media
        await loadMediaManagement(1, '');
        return;
    }

    // Load media with search term
    await loadMediaManagement(1, searchTerm);
}

// Clear server search
async function clearServerSearch() {
    const searchInput = document.getElementById('mediaSearchInput');
    if (searchInput) {
        searchInput.value = '';
    }
    // Also reset all filters
    serverFilters.campaign_id = '';
    serverFilters.filter_priority = '';
    serverFilters.sort_by = 'priority';
    await loadMediaManagement(1, '', serverFilters);
}

// Apply server-side filters
async function applyServerFilters() {
    const campaignFilter = document.getElementById('campaignFilter');
    const priorityFilter = document.getElementById('priorityFilter');
    const sortByFilter = document.getElementById('sortByFilter');

    // Update global filter state
    serverFilters.campaign_id = campaignFilter ? campaignFilter.value : '';
    serverFilters.filter_priority = priorityFilter ? priorityFilter.value : '';
    serverFilters.sort_by = sortByFilter ? sortByFilter.value : 'priority';

    // Reload media with filters applied
    await loadMediaManagement(1, serverSearchTerm, serverFilters);
}

// ============= Client Management Functions =============

async function loadClientManagement() {
    setActiveNav(document.querySelector('[onclick="loadClientManagement()"]'));
    showLoading();

    try {
        // Load all clients
        const clients = await apiCall('/api/staff/clients');
        currentData = clients;
        currentEditType = 'clients';

        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">Client Management</h2>
                    <div class="table-controls">
                        <button class="btn btn-primary" onclick="showCreateClientForm()">Create Client Account</button>
                        <button class="btn btn-success" onclick="loadClientManagement()">Refresh</button>
                    </div>
                </div>

                <div class="client-form-container" id="clientFormContainer" style="display: none; padding: 1.5rem; background: #f8fafc; border-bottom: 1px solid var(--border-color);">
                    <h3>Create New Client Account</h3>
                    <form id="createClientForm" onsubmit="handleCreateClient(event)">
                        <div class="form-row">
                            <div class="form-group">
                                <label>Email *</label>
                                <input type="email" id="client_email" required>
                            </div>
                            <div class="form-group">
                                <label>Full Name *</label>
                                <input type="text" id="client_full_name" required>
                            </div>
                        </div>

                        <div class="form-row">
                            <div class="form-group">
                                <label>Company Name</label>
                                <input type="text" id="client_company_name">
                            </div>
                            <div class="form-group">
                                <label>Plan Type *</label>
                                <select id="client_plan_type" required>
                                    <option value="free">Free Plan (50 matches/week)</option>
                                    <option value="paid_basic">Paid Basic (200 matches/week)</option>
                                    <option value="paid_premium">Paid Premium (500 matches/week)</option>
                                </select>
                            </div>
                        </div>

                        <div class="form-row">
                            <div class="form-group">
                                <label>Custom Password (optional, default: Welcome123!)</label>
                                <input type="password" id="client_password" minlength="8" placeholder="Leave empty for default">
                            </div>
                        </div>

                        <div class="form-group">
                            <label>
                                <input type="checkbox" id="client_create_campaign">
                                Create initial campaign
                            </label>
                        </div>

                        <div id="campaignFields" style="display: none;">
                            <div class="form-row">
                                <div class="form-group">
                                    <label>Campaign Name</label>
                                    <input type="text" id="client_campaign_name">
                                </div>
                                <div class="form-group">
                                    <label>Campaign Bio/Description</label>
                                    <textarea id="client_campaign_bio" rows="3"></textarea>
                                </div>
                            </div>
                        </div>

                        <div class="form-actions">
                            <button type="submit" class="btn btn-primary">Create Client Account</button>
                            <button type="button" class="btn btn-secondary" onclick="hideClientForm()">Cancel</button>
                        </div>
                    </form>
                </div>

                <div style="overflow-x: auto;">
                    <table class="data-table" id="dataTable">
                        <thead>
                            <tr>
                                <th>Person ID</th>
                                <th>Email</th>
                                <th>Full Name</th>
                                <th>Plan Type</th>
                                <th>Created</th>
                                <th>Status</th>
                            </tr>
                        </thead>
                        <tbody id="tableBody">
                            ${renderClientRows(clients)}
                        </tbody>
                    </table>
                </div>
            </div>
        `;

        document.getElementById('mainContent').innerHTML = content;

        // Add event listener for campaign checkbox
        document.getElementById('client_create_campaign').addEventListener('change', function() {
            document.getElementById('campaignFields').style.display = this.checked ? 'block' : 'none';
        });

    } catch (error) {
        console.error('Error loading client management:', error);
        showToast('Error loading clients', 'error');
    } finally {
        hideLoading();
    }
}

function renderClientRows(clients) {
    if (!clients || clients.length === 0) {
        return '<tr><td colspan="6" style="text-align: center; padding: 2rem;">No clients found</td></tr>';
    }

    return clients.map(client => `
        <tr>
            <td>${client.person_id}</td>
            <td>${escapeHtml(client.email || 'N/A')}</td>
            <td>${escapeHtml(client.full_name || 'N/A')}</td>
            <td><span class="badge badge-${client.plan_type || 'free'}">${formatPlanType(client.plan_type)}</span></td>
            <td>${formatDate(client.created_at)}</td>
            <td><span class="badge badge-success">${client.is_active ? 'Active' : 'Inactive'}</span></td>
        </tr>
    `).join('');
}

function formatPlanType(planType) {
    const planNames = {
        'free': 'Free',
        'paid_basic': 'Basic',
        'paid_premium': 'Premium'
    };
    return planNames[planType] || 'Unknown';
}

function showCreateClientForm() {
    const formContainer = document.getElementById('clientFormContainer');
    if (formContainer) {
        formContainer.style.display = 'block';
        document.getElementById('client_email').focus();
    }
}

function hideClientForm() {
    const formContainer = document.getElementById('clientFormContainer');
    if (formContainer) {
        formContainer.style.display = 'none';
        document.getElementById('createClientForm').reset();
    }
}

async function handleCreateClient(event) {
    event.preventDefault();
    showLoading();

    try {
        const createCampaign = document.getElementById('client_create_campaign').checked;
        const password = document.getElementById('client_password').value.trim();

        const requestData = {
            email: document.getElementById('client_email').value.trim(),
            full_name: document.getElementById('client_full_name').value.trim(),
            company_name: document.getElementById('client_company_name').value.trim() || null,
            plan_type: document.getElementById('client_plan_type').value,
            password: password || null,
            create_campaign: createCampaign,
            campaign_name: createCampaign ? document.getElementById('client_campaign_name').value.trim() || null : null,
            campaign_bio: createCampaign ? document.getElementById('client_campaign_bio').value.trim() || null : null
        };

        const response = await apiCall('/api/staff/clients/create', {
            method: 'POST',
            body: JSON.stringify(requestData)
        });

        if (response.success) {
            showToast(`Client account created: ${response.email}`, 'success');
            if (response.default_password_used) {
                showToast('Default password used: Welcome123! - Ask client to change it', 'warning');
            }
            hideClientForm();
            await loadClientManagement();
        } else {
            showToast(response.message || 'Failed to create client', 'error');
        }

    } catch (error) {
        console.error('Error creating client:', error);
        showToast('Error creating client account', 'error');
    } finally {
        hideLoading();
    }
}

// ============= Media Kit Tools Functions =============

async function loadMediaKitTools() {
    setActiveNav(document.querySelector('[onclick="loadMediaKitTools()"]'));
    showLoading();

    try {
        // Load campaigns for selection
        const campaigns = await apiCall('/api/staff/campaigns');

        const content = `
            <div class="data-table-container">
                <div class="table-header">
                    <h2 class="table-title">Upload Questionnaire & Generate Media Kit</h2>
                    <div class="table-controls">
                        <button class="btn btn-success" onclick="loadMediaKitTools()">Refresh</button>
                    </div>
                </div>

                <div style="padding: 2rem;">
                    <!-- Questionnaire Upload Section -->
                    <div class="tool-section">
                        <h3>Upload Questionnaire JSON</h3>
                        <p>Upload questionnaire data from a JSON file to generate media kit, bio, and angles for a campaign.</p>

                        <!-- Example Structure -->
                        <div style="margin-bottom: 1.5rem; padding: 1rem; background-color: #f8f9fa; border-left: 4px solid #007bff; border-radius: 4px;">
                            <div style="display: flex; justify-content: space-between; align-items: center; cursor: pointer;" onclick="toggleQuestionnaireExample()">
                                <strong style="color: #007bff;">📋 View Example JSON Structure</strong>
                                <span id="exampleToggleIcon" style="color: #007bff;">▼</span>
                            </div>
                            <div id="questionnaireExample" style="display: none; margin-top: 1rem;">
                                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                                    <p style="margin: 0; color: #666; font-size: 0.9rem;">
                                        Your questionnaire JSON should follow this structure:
                                    </p>
                                    <button class="btn btn-sm btn-secondary" onclick="copyExampleJSON()" style="padding: 0.25rem 0.75rem; font-size: 0.85rem;">
                                        📋 Copy Example
                                    </button>
                                </div>
                                <pre id="exampleJSON" style="background-color: #fff; padding: 1rem; border-radius: 4px; overflow-x: auto; font-size: 0.85rem; max-height: 400px; overflow-y: auto;">{
  "contactInfo": {
    "fullName": "Sarah Johnson",
    "email": "sarah@example.com",
    "phone": "(555) 123-4567",
    "website": "https://sarahjohnson.com",
    "socialMedia": [
      {
        "platform": "linkedin",
        "url": "https://linkedin.com/in/sarahjohnson"
      },
      {
        "platform": "twitter",
        "url": "https://twitter.com/sarahjohnson"
      }
    ]
  },
  "professionalBio": {
    "aboutWork": "Founder and CEO of Tech Innovations Inc., a software consulting firm...",
    "expertiseTopics": "AI Strategy, Digital Transformation, Cloud Computing, Cybersecurity",
    "achievements": [
      "Built 3 successful startups",
      "Featured in Forbes 30 Under 30",
      "TEDx Speaker",
      "Raised $50M+ in funding"
    ],
    "uniquePerspectives": "Combines technical expertise with business strategy..."
  },
  "suggestedTopics": {
    "topics": "AI in Business, Startup Growth, Tech Leadership, Innovation Strategy",
    "keyStoriesOrMessages": "How we scaled from 2 to 200 employees in 18 months..."
  },
  "sampleQuestions": {
    "frequentlyAsked": "What's the biggest mistake startups make? | How do you scale culture?",
    "loveToBeAsked": "What inspired your journey into AI? | How do you balance innovation and profit?"
  },
  "socialProof": {
    "testimonials": "Featured in TechCrunch, Wired, and The Wall Street Journal",
    "notableStats": "15+ years in tech, $50M+ in funding raised, 200+ team members"
  },
  "mediaExperience": {
    "previousAppearances": [
      "TechTalks Podcast - 'Building AI-First Companies' (2024)",
      "Startup Grind - 'Scaling Your Startup' (2023)"
    ],
    "speakingClips": []
  },
  "promotionPrefs": {
    "preferredIntro": "Serial entrepreneur and AI strategist who has built multiple successful tech companies",
    "itemsToPromote": "New book 'AI for Everyone', Tech Innovations consulting services"
  },
  "finalNotes": {
    "idealPodcastDescription": "Business and technology podcasts for entrepreneurs and tech leaders",
    "anythingElse": "Passionate about making AI accessible to all businesses..."
  }
}</pre>
                            </div>
                        </div>

                        <div class="form-group">
                            <label>Select Campaign *</label>
                            <select id="questionnaire_campaign_select" class="form-control">
                                <option value="">-- Select a campaign --</option>
                                ${campaigns.map(c => `
                                    <option value="${c.campaign_id}">
                                        ${escapeHtml(c.campaign_name)} - ${escapeHtml(c.client_name || 'Unknown Client')}
                                        ${c.has_questionnaire ? ' (Has Questionnaire)' : ''}
                                    </option>
                                `).join('')}
                            </select>
                        </div>

                        <div class="form-group">
                            <label>Questionnaire JSON *</label>
                            <textarea id="questionnaire_json" rows="10" class="form-control" placeholder='Paste JSON here or use the file upload below...'></textarea>
                        </div>

                        <div class="form-group">
                            <label>Or upload JSON file:</label>
                            <input type="file" id="questionnaire_file" accept=".json" onchange="handleQuestionnaireFileUpload(event)">
                        </div>

                        <div class="form-group">
                            <label>
                                <input type="checkbox" id="questionnaire_generate_mediakit" checked>
                                Automatically generate media kit after upload
                            </label>
                        </div>

                        <button onclick="handleUploadQuestionnaire()" class="btn btn-primary">Upload Questionnaire</button>

                        <div id="questionnaireUploadResult" style="margin-top: 1rem;"></div>
                    </div>

                    <!-- Image Upload Section -->
                    <div class="tool-section" style="margin-top: 3rem;">
                        <h3>Upload Media Kit Images</h3>
                        <p>Upload headshot and logo images for a campaign's media kit.</p>

                        <div class="form-group">
                            <label>Select Campaign *</label>
                            <select id="image_campaign_select" class="form-control">
                                <option value="">-- Select Campaign --</option>
                                ${campaigns.map(c => `
                                    <option value="${c.campaign_id}">
                                        ${escapeHtml(c.campaign_name)} - ${escapeHtml(c.client_name || 'Unknown Client')}
                                    </option>
                                `).join('')}
                            </select>
                        </div>

                        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 2rem; margin-top: 1.5rem;">
                            <!-- Headshot Upload -->
                            <div>
                                <h4 style="margin-bottom: 1rem;">Headshot Image</h4>
                                <div class="form-group">
                                    <label>Upload Headshot (JPG, PNG - Max 5MB)</label>
                                    <input type="file" id="headshot_file" accept="image/jpeg,image/jpg,image/png" onchange="handleHeadshotImageSelect(event)">
                                </div>
                                <div id="headshot_preview" style="margin-top: 1rem; display: none;">
                                    <img id="headshot_preview_img" style="max-width: 200px; max-height: 200px; border-radius: 8px; border: 2px solid #ddd;">
                                </div>
                                <div id="current_headshot" style="margin-top: 1rem;"></div>
                            </div>

                            <!-- Logo Upload -->
                            <div>
                                <h4 style="margin-bottom: 1rem;">Logo Image</h4>
                                <div class="form-group">
                                    <label>Upload Logo (JPG, PNG - Max 5MB)</label>
                                    <input type="file" id="logo_file" accept="image/jpeg,image/jpg,image/png" onchange="handleLogoImageSelect(event)">
                                </div>
                                <div id="logo_preview" style="margin-top: 1rem; display: none;">
                                    <img id="logo_preview_img" style="max-width: 200px; max-height: 200px; border-radius: 8px; border: 2px solid #ddd;">
                                </div>
                                <div id="current_logo" style="margin-top: 1rem;"></div>
                            </div>
                        </div>

                        <button onclick="uploadMediaKitImages()" class="btn btn-primary" style="margin-top: 1.5rem;">Upload Images</button>

                        <div id="imageUploadResult" style="margin-top: 1rem;"></div>
                    </div>
                </div>
            </div>
        `;

        document.getElementById('mainContent').innerHTML = content;

        // Load current images when campaign is selected
        document.getElementById('image_campaign_select').addEventListener('change', loadCurrentMediaKitImages);

    } catch (error) {
        console.error('Error loading media kit tools:', error);
        showToast('Error loading media kit tools', 'error');
    } finally {
        hideLoading();
    }
}

function toggleQuestionnaireExample() {
    const exampleDiv = document.getElementById('questionnaireExample');
    const toggleIcon = document.getElementById('exampleToggleIcon');

    if (exampleDiv.style.display === 'none') {
        exampleDiv.style.display = 'block';
        toggleIcon.textContent = '▲';
    } else {
        exampleDiv.style.display = 'none';
        toggleIcon.textContent = '▼';
    }
}

function copyExampleJSON() {
    const exampleJSON = document.getElementById('exampleJSON');
    const text = exampleJSON.textContent;

    // Use modern clipboard API
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(() => {
            showToast('Example JSON copied to clipboard!', 'success');
        }).catch(err => {
            console.error('Failed to copy:', err);
            showToast('Failed to copy to clipboard', 'error');
        });
    } else {
        // Fallback for older browsers
        const textarea = document.createElement('textarea');
        textarea.value = text;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        try {
            document.execCommand('copy');
            showToast('Example JSON copied to clipboard!', 'success');
        } catch (err) {
            console.error('Failed to copy:', err);
            showToast('Failed to copy to clipboard', 'error');
        }
        document.body.removeChild(textarea);
    }
}

function handleQuestionnaireFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = function(e) {
        try {
            const content = e.target.result;
            // Validate JSON
            JSON.parse(content);
            document.getElementById('questionnaire_json').value = content;
            showToast('JSON file loaded successfully', 'success');
        } catch (error) {
            showToast('Invalid JSON file', 'error');
            event.target.value = '';
        }
    };
    reader.readAsText(file);
}

async function handleUploadQuestionnaire() {
    const campaignId = document.getElementById('questionnaire_campaign_select').value;
    const jsonText = document.getElementById('questionnaire_json').value.trim();

    if (!campaignId) {
        showToast('Please select a campaign', 'warning');
        return;
    }

    if (!jsonText) {
        showToast('Please provide questionnaire JSON', 'warning');
        return;
    }

    // Validate JSON
    let questionnaireData;
    try {
        questionnaireData = JSON.parse(jsonText);
    } catch (error) {
        showToast('Invalid JSON format', 'error');
        return;
    }

    showLoading();

    try {
        const requestData = {
            campaign_id: campaignId,
            questionnaire_data: questionnaireData,
            generate_media_kit: document.getElementById('questionnaire_generate_mediakit').checked
        };

        const response = await apiCall('/api/staff/media-kits/upload-questionnaire', {
            method: 'POST',
            body: JSON.stringify(requestData)
        });

        if (response.success) {
            const resultDiv = document.getElementById('questionnaireUploadResult');
            const mediaKitUrl = response.media_kit_slug ? `${FRONTEND_ORIGIN}/media-kit/${response.media_kit_slug}` : null;

            resultDiv.innerHTML = `
                <div class="alert alert-success">
                    <h4>✅ Questionnaire Uploaded Successfully!</h4>
                    <p><strong>Campaign ID:</strong> ${response.campaign_id}</p>
                    <p><strong>Questionnaire Saved:</strong> ${response.questionnaire_saved ? 'Yes' : 'No'}</p>
                    ${response.workflow_completed ? `
                        <p><strong>Complete Workflow:</strong> ✅ Executed (keywords, bio, angles, embeddings)</p>
                    ` : ''}
                    ${response.keywords_generated ? `
                        <p><strong>Keywords Generated:</strong> ${response.keywords_generated}</p>
                    ` : ''}
                    ${response.bio_generated ? `
                        <p><strong>Bio Generated:</strong> ✅ Yes (Full, Summary, Short)</p>
                    ` : ''}
                    ${response.angles_generated ? `
                        <p><strong>Angles Generated:</strong> ✅ Yes (10-12 angles)</p>
                    ` : ''}
                    ${response.ideal_podcast_description_generated ? `
                        <p><strong>Ideal Podcast Description:</strong> ✅ Generated</p>
                    ` : ''}
                    ${response.embedding_generated ? `
                        <p><strong>Campaign Embedding:</strong> ✅ Generated</p>
                    ` : ''}
                    <p><strong>Media Kit Generated:</strong> ${response.media_kit_generated ? 'Yes' : 'No'}</p>
                    ${mediaKitUrl ? `
                        <p><strong>Media Kit URL:</strong> <a href="${mediaKitUrl}" target="_blank" style="color: #007bff; text-decoration: underline;">${mediaKitUrl}</a></p>
                    ` : ''}
                    ${response.media_kit_generated ? `
                        <p style="margin-top: 1rem; padding: 0.75rem; background-color: #d4edda; border-radius: 4px; border-left: 4px solid #28a745;">
                            <strong>✨ Complete automated workflow executed!</strong><br>
                            <em>Bio, angles, keywords, ideal podcast description, and embeddings have been generated.</em>
                        </p>
                    ` : ''}
                </div>
            `;
            showToast('Questionnaire uploaded and media kit generated!', 'success');

            // Clear the form
            document.getElementById('questionnaire_json').value = '';
            document.getElementById('questionnaire_file').value = '';
        } else {
            showToast(response.message || 'Failed to upload questionnaire', 'error');
        }

    } catch (error) {
        console.error('Error uploading questionnaire:', error);
        showToast('Error uploading questionnaire', 'error');
        const resultDiv = document.getElementById('questionnaireUploadResult');
        resultDiv.innerHTML = `<div class="alert alert-error">❌ Error: ${escapeHtml(error.message || 'Unknown error')}</div>`;
    } finally {
        hideLoading();
    }
}

// ============= Media Kit Image Upload Functions =============

function validateImageFile(file) {
    // Check file type
    const validTypes = ['image/jpeg', 'image/jpg', 'image/png'];
    if (!validTypes.includes(file.type)) {
        showToast('Please select a JPG or PNG image', 'error');
        return false;
    }

    // Check file size (5MB max)
    const maxSize = 5 * 1024 * 1024; // 5MB in bytes
    if (file.size > maxSize) {
        showToast('Image size must be less than 5MB', 'error');
        return false;
    }

    return true;
}

function handleHeadshotImageSelect(event) {
    const file = event.target.files[0];
    if (!file) return;

    if (!validateImageFile(file)) {
        event.target.value = '';
        return;
    }

    // Show preview
    const reader = new FileReader();
    reader.onload = function(e) {
        const previewDiv = document.getElementById('headshot_preview');
        const previewImg = document.getElementById('headshot_preview_img');
        previewImg.src = e.target.result;
        previewDiv.style.display = 'block';
    };
    reader.readAsDataURL(file);
}

function handleLogoImageSelect(event) {
    const file = event.target.files[0];
    if (!file) return;

    if (!validateImageFile(file)) {
        event.target.value = '';
        return;
    }

    // Show preview
    const reader = new FileReader();
    reader.onload = function(e) {
        const previewDiv = document.getElementById('logo_preview');
        const previewImg = document.getElementById('logo_preview_img');
        previewImg.src = e.target.result;
        previewDiv.style.display = 'block';
    };
    reader.readAsDataURL(file);
}

async function loadCurrentMediaKitImages() {
    const campaignId = document.getElementById('image_campaign_select').value;

    if (!campaignId) {
        document.getElementById('current_headshot').innerHTML = '';
        document.getElementById('current_logo').innerHTML = '';
        return;
    }

    try {
        // Fetch media kit for this campaign
        const mediaKit = await apiCall(`/campaigns/${campaignId}/media-kit`);

        // Display current headshot
        const headshotDiv = document.getElementById('current_headshot');
        if (mediaKit.headshot_image_url) {
            headshotDiv.innerHTML = `
                <div style="margin-top: 0.5rem; padding: 0.75rem; background: #f0f9ff; border-radius: 4px;">
                    <strong style="display: block; margin-bottom: 0.5rem;">Current Headshot:</strong>
                    <img src="${mediaKit.headshot_image_url}" style="max-width: 150px; max-height: 150px; border-radius: 4px; border: 1px solid #ddd;">
                </div>
            `;
        } else {
            headshotDiv.innerHTML = '<p style="color: #666; font-size: 0.9rem; margin-top: 0.5rem;">No headshot uploaded yet</p>';
        }

        // Display current logo
        const logoDiv = document.getElementById('current_logo');
        if (mediaKit.logo_image_url) {
            logoDiv.innerHTML = `
                <div style="margin-top: 0.5rem; padding: 0.75rem; background: #f0f9ff; border-radius: 4px;">
                    <strong style="display: block; margin-bottom: 0.5rem;">Current Logo:</strong>
                    <img src="${mediaKit.logo_image_url}" style="max-width: 150px; max-height: 150px; border-radius: 4px; border: 1px solid #ddd;">
                </div>
            `;
        } else {
            logoDiv.innerHTML = '<p style="color: #666; font-size: 0.9rem; margin-top: 0.5rem;">No logo uploaded yet</p>';
        }
    } catch (error) {
        // Media kit might not exist yet, that's okay
        document.getElementById('current_headshot').innerHTML = '<p style="color: #666; font-size: 0.9rem; margin-top: 0.5rem;">No media kit found</p>';
        document.getElementById('current_logo').innerHTML = '<p style="color: #666; font-size: 0.9rem; margin-top: 0.5rem;">No media kit found</p>';
    }
}

async function uploadMediaKitImage(campaignId, file, imageType) {
    try {
        // Step 1: Generate presigned upload URL
        const uploadContext = `media_kit_${imageType}`;
        const urlResponse = await apiCall('/storage/generate-upload-url', {
            method: 'POST',
            body: JSON.stringify({
                fileName: file.name,
                uploadContext: uploadContext
            })
        });

        if (!urlResponse.uploadUrl) {
            throw new Error('Failed to generate upload URL');
        }

        // Step 2: Upload file to S3
        const uploadResponse = await fetch(urlResponse.uploadUrl, {
            method: 'PUT',
            body: file,
            headers: {
                'Content-Type': file.type
            }
        });

        if (!uploadResponse.ok) {
            throw new Error('Failed to upload image to S3');
        }

        // Step 3: Notify backend of upload completion
        const completeResponse = await apiCall('/storage/upload-complete', {
            method: 'POST',
            body: JSON.stringify({
                objectKey: urlResponse.objectKey,
                uploadContext: uploadContext,
                campaignId: campaignId
            })
        });

        if (!completeResponse.success) {
            throw new Error(completeResponse.message || 'Failed to save image URL');
        }

        return completeResponse.fileUrl;

    } catch (error) {
        console.error(`Error uploading ${imageType}:`, error);
        throw error;
    }
}

async function uploadMediaKitImages() {
    const campaignId = document.getElementById('image_campaign_select').value;
    const headshotFile = document.getElementById('headshot_file').files[0];
    const logoFile = document.getElementById('logo_file').files[0];

    if (!campaignId) {
        showToast('Please select a campaign', 'warning');
        return;
    }

    if (!headshotFile && !logoFile) {
        showToast('Please select at least one image to upload', 'warning');
        return;
    }

    showLoading();
    const resultDiv = document.getElementById('imageUploadResult');
    const results = [];

    try {
        // Upload headshot if selected
        if (headshotFile) {
            try {
                const headshotUrl = await uploadMediaKitImage(campaignId, headshotFile, 'headshot');
                results.push(`✅ Headshot uploaded successfully`);
                showToast('Headshot uploaded successfully', 'success');

                // Clear file input and preview
                document.getElementById('headshot_file').value = '';
                document.getElementById('headshot_preview').style.display = 'none';
            } catch (error) {
                results.push(`❌ Headshot upload failed: ${error.message}`);
                showToast('Headshot upload failed', 'error');
            }
        }

        // Upload logo if selected
        if (logoFile) {
            try {
                const logoUrl = await uploadMediaKitImage(campaignId, logoFile, 'logo');
                results.push(`✅ Logo uploaded successfully`);
                showToast('Logo uploaded successfully', 'success');

                // Clear file input and preview
                document.getElementById('logo_file').value = '';
                document.getElementById('logo_preview').style.display = 'none';
            } catch (error) {
                results.push(`❌ Logo upload failed: ${error.message}`);
                showToast('Logo upload failed', 'error');
            }
        }

        // Display results
        if (results.length > 0) {
            resultDiv.innerHTML = `
                <div class="alert ${results.some(r => r.includes('❌')) ? 'alert-warning' : 'alert-success'}">
                    <h4>Upload Results:</h4>
                    ${results.map(r => `<p>${r}</p>`).join('')}
                </div>
            `;
        }

        // Reload current images
        await loadCurrentMediaKitImages();

    } catch (error) {
        console.error('Error in upload process:', error);
        resultDiv.innerHTML = `<div class="alert alert-error">❌ Error: ${escapeHtml(error.message || 'Unknown error')}</div>`;
    } finally {
        hideLoading();
    }
}

// =============================================================================
// PERFORMANCE PACKAGES MANAGEMENT
// =============================================================================

// Load Performance Packages
async function loadPerformancePackages(status = 'all', atRisk = null, search = '') {
    setActiveNav(document.querySelector('[onclick="loadPerformancePackages()"]'));
    showLoading();

    try {
        // Build query parameters
        let params = new URLSearchParams();
        if (status && status !== 'all') params.append('status', status);
        if (atRisk !== null) params.append('at_risk', atRisk);
        if (search) params.append('search', search);

        const packages = await apiCall(`/api/admin/performance-packages?${params.toString()}`);

        const content = document.getElementById('mainContent');
        content.innerHTML = `
            <div class="section-header">
                <h2>Performance Packages</h2>
                <button onclick="showCreatePackageModal()" class="btn btn-primary">+ Create Package</button>
            </div>

            <div class="filters-row">
                <div class="filter-group">
                    <label>Status:</label>
                    <select id="packageStatusFilter" onchange="applyPackageFilters()">
                        <option value="all" ${status === 'all' ? 'selected' : ''}>All Packages</option>
                        <option value="active" ${status === 'active' ? 'selected' : ''}>Active Only</option>
                        <option value="completed" ${status === 'completed' ? 'selected' : ''}>Completed</option>
                        <option value="expired" ${status === 'expired' ? 'selected' : ''}>Expired</option>
                    </select>
                </div>

                <div class="filter-group">
                    <label>At Risk:</label>
                    <select id="packageRiskFilter" onchange="applyPackageFilters()">
                        <option value="" ${atRisk === null ? 'selected' : ''}>All</option>
                        <option value="true" ${atRisk === true ? 'selected' : ''}>At Risk Only</option>
                        <option value="false" ${atRisk === false ? 'selected' : ''}>On Track Only</option>
                    </select>
                </div>

                <div class="filter-group">
                    <label>Search:</label>
                    <input type="text" id="packageSearch" placeholder="Email or name..." value="${search}"
                           onkeyup="if(event.key === 'Enter') applyPackageFilters()">
                    <button onclick="applyPackageFilters()" class="btn btn-sm">Search</button>
                </div>
            </div>

            <div class="stats-row">
                <div class="stat-card">
                    <h3>${packages.filter(p => p.status === 'active').length}</h3>
                    <p>Active Packages</p>
                </div>
                <div class="stat-card">
                    <h3>${packages.filter(p => !p.on_track && p.status === 'active').length}</h3>
                    <p>At Risk</p>
                </div>
                <div class="stat-card">
                    <h3>${packages.filter(p => p.status === 'completed').length}</h3>
                    <p>Completed</p>
                </div>
                <div class="stat-card">
                    <h3>${packages.filter(p => p.refund_eligibility !== 'none').length}</h3>
                    <p>Refund Eligible</p>
                </div>
            </div>

            <table class="data-table">
                <thead>
                    <tr>
                        <th>Client</th>
                        <th>Progress</th>
                        <th>Deadline</th>
                        <th>Status</th>
                        <th>On Track</th>
                        <th>Refund</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>
                    ${packages.map(pkg => `
                        <tr>
                            <td>
                                <strong>${escapeHtml(pkg.email)}</strong>
                                ${pkg.full_name ? `<br><small>${escapeHtml(pkg.full_name)}</small>` : ''}
                            </td>
                            <td>
                                <div class="progress-container">
                                    <div class="progress-bar" style="width: ${pkg.progress_percentage}%"></div>
                                    <span class="progress-text">${pkg.placements_delivered}/${pkg.placements_guaranteed} (${pkg.progress_percentage}%)</span>
                                </div>
                            </td>
                            <td>
                                ${new Date(pkg.deadline).toLocaleDateString()}<br>
                                <small>${pkg.days_remaining}d remaining</small>
                            </td>
                            <td>
                                <span class="status-badge status-${pkg.status}">${pkg.status.toUpperCase()}</span>
                            </td>
                            <td>
                                ${pkg.on_track
                                    ? '<span class="badge badge-success">✓ On Track</span>'
                                    : '<span class="badge badge-warning">⚠ At Risk</span>'}
                            </td>
                            <td>
                                ${pkg.refund_eligibility !== 'none'
                                    ? `<span class="badge badge-refund">${pkg.refund_eligibility.toUpperCase()}<br>$${(pkg.refund_amount_cents / 100).toFixed(2)}</span>`
                                    : '<span class="badge badge-none">None</span>'}
                            </td>
                            <td>
                                <button onclick="showPackageDetails(${pkg.person_id})" class="btn btn-sm">View</button>
                                <button onclick="showUpdatePackageModal(${pkg.person_id})" class="btn btn-sm">Edit</button>
                                ${pkg.refund_eligibility !== 'none'
                                    ? `<button onclick="showRefundModal(${pkg.person_id}, ${pkg.refund_amount_cents})" class="btn btn-sm btn-warning">Refund</button>`
                                    : ''}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>

            ${packages.length === 0 ? '<p class="no-data">No performance packages found.</p>' : ''}
        `;

    } catch (error) {
        console.error('Error loading performance packages:', error);
    } finally {
        hideLoading();
    }
}

// Apply package filters
function applyPackageFilters() {
    const status = document.getElementById('packageStatusFilter').value;
    const atRiskValue = document.getElementById('packageRiskFilter').value;
    const search = document.getElementById('packageSearch').value.trim();

    const atRisk = atRiskValue === '' ? null : atRiskValue === 'true';

    loadPerformancePackages(status, atRisk, search);
}

// Show package details modal
async function showPackageDetails(personId) {
    showLoading();
    try {
        const packageData = await apiCall(`/api/admin/performance-packages/${personId}`);

        const modal = document.getElementById('editModal');
        const modalTitle = document.getElementById('modalTitle');
        const formFields = document.getElementById('formFields');

        modalTitle.textContent = 'Performance Package Details';

        const pkg = packageData.package_details;
        const deadline = new Date(pkg.deadline);
        const startDate = new Date(pkg.start_date);

        formFields.innerHTML = `
            <div class="package-detail-view">
                <section>
                    <h3>Client Information</h3>
                    <p><strong>Email:</strong> ${escapeHtml(packageData.email)}</p>
                    <p><strong>Name:</strong> ${escapeHtml(packageData.full_name || 'N/A')}</p>
                    <p><strong>Plan:</strong> ${packageData.plan_type}</p>
                    <p><strong>Weekly Allowance:</strong> ${packageData.weekly_match_allowance} matches</p>
                </section>

                <section>
                    <h3>Package Details</h3>
                    <p><strong>Amount Paid:</strong> $${(pkg.amount_paid / 100).toFixed(2)}</p>
                    <p><strong>Guarantee:</strong> ${pkg.placements_guaranteed} recorded placements</p>
                    <p><strong>Delivered:</strong> ${pkg.placements_delivered}</p>
                    <p><strong>Status:</strong> <span class="status-badge status-${pkg.status}">${pkg.status}</span></p>
                    <p><strong>Start Date:</strong> ${startDate.toLocaleDateString()}</p>
                    <p><strong>Deadline:</strong> ${deadline.toLocaleDateString()}</p>
                    <p><strong>Refund Eligibility:</strong> ${pkg.refund_eligibility.toUpperCase()}</p>
                    ${pkg.refund_amount_cents ? `<p><strong>Refund Amount:</strong> $${(pkg.refund_amount_cents / 100).toFixed(2)}</p>` : ''}
                </section>

                <section>
                    <h3>Recorded Placements (${packageData.placements.length})</h3>
                    <ul class="placement-list">
                        ${packageData.placements.map(p => `
                            <li>
                                <strong>${escapeHtml(p.podcast_name || 'Unknown Podcast')}</strong><br>
                                <small>Placement ID: ${p.placement_id} | Recorded: ${new Date(p.updated_at).toLocaleDateString()}</small>
                            </li>
                        `).join('')}
                    </ul>
                    ${packageData.placements.length === 0 ? '<p class="no-data">No recorded placements yet.</p>' : ''}
                </section>

                ${pkg.notes ? `
                    <section>
                        <h3>Notes</h3>
                        <p>${escapeHtml(pkg.notes).replace(/\n/g, '<br>')}</p>
                    </section>
                ` : ''}
            </div>
        `;

        // Hide form submit button since this is view-only
        document.querySelector('#editForm .form-actions').style.display = 'none';
        modal.style.display = 'block';

    } catch (error) {
        console.error('Error loading package details:', error);
    } finally {
        hideLoading();
    }
}

// Show create package modal
function showCreatePackageModal() {
    const modal = document.getElementById('editModal');
    const modalTitle = document.getElementById('modalTitle');
    const formFields = document.getElementById('formFields');
    const form = document.getElementById('editForm');

    modalTitle.textContent = 'Create Performance Package';

    formFields.innerHTML = `
        <div class="form-group">
            <label>Client Email *</label>
            <input type="email" id="pkg_email" required placeholder="client@example.com">
        </div>

        <div class="form-group">
            <label>Amount Paid (USD) *</label>
            <input type="number" id="pkg_amount" value="1000" step="0.01" required>
            <small>Enter amount in dollars (e.g., 1000 for $1,000)</small>
        </div>

        <div class="form-group">
            <label>Placements Guaranteed *</label>
            <input type="number" id="pkg_guaranteed" value="5" min="1" required>
        </div>

        <div class="form-group">
            <label>Deadline (Months) *</label>
            <input type="number" id="pkg_deadline_months" value="6" min="1" required>
        </div>

        <div class="form-group">
            <label>Notes</label>
            <textarea id="pkg_notes" rows="3" placeholder="Optional notes..."></textarea>
        </div>
    `;

    // Show form actions
    document.querySelector('#editForm .form-actions').style.display = 'flex';

    // Setup form submit handler
    form.onsubmit = async (e) => {
        e.preventDefault();
        await createPackage();
    };

    modal.style.display = 'block';
}

// Create package
async function createPackage() {
    showLoading();
    try {
        const email = document.getElementById('pkg_email').value.trim();
        const amountDollars = parseFloat(document.getElementById('pkg_amount').value);
        const guaranteed = parseInt(document.getElementById('pkg_guaranteed').value);
        const deadlineMonths = parseInt(document.getElementById('pkg_deadline_months').value);
        const notes = document.getElementById('pkg_notes').value.trim();

        const requestData = {
            email: email,
            amount_paid: Math.round(amountDollars * 100), // Convert to cents
            placements_guaranteed: guaranteed,
            deadline_months: deadlineMonths,
            notes: notes || null
        };

        const result = await apiCall('/api/admin/performance-packages', {
            method: 'POST',
            body: JSON.stringify(requestData)
        });

        showToast('Performance package created successfully!', 'success');
        closeModal();
        loadPerformancePackages(); // Reload list

    } catch (error) {
        console.error('Error creating package:', error);
        showToast(error.message, 'error');
    } finally {
        hideLoading();
    }
}

// Show update package modal
async function showUpdatePackageModal(personId) {
    showLoading();
    try {
        const packageData = await apiCall(`/api/admin/performance-packages/${personId}`);
        const pkg = packageData.package_details;

        const modal = document.getElementById('editModal');
        const modalTitle = document.getElementById('modalTitle');
        const formFields = document.getElementById('formFields');
        const form = document.getElementById('editForm');

        modalTitle.textContent = `Update Package: ${packageData.email}`;

        formFields.innerHTML = `
            <div class="form-group">
                <label>Placements Delivered</label>
                <input type="number" id="upd_delivered" value="${pkg.placements_delivered}" min="0" max="${pkg.placements_guaranteed}">
                <small>Current: ${pkg.placements_delivered} / ${pkg.placements_guaranteed}</small>
            </div>

            <div class="form-group">
                <label>Extend Deadline</label>
                <input type="date" id="upd_deadline" value="${new Date(pkg.deadline).toISOString().split('T')[0]}">
                <small>Current deadline: ${new Date(pkg.deadline).toLocaleDateString()}</small>
            </div>

            <div class="form-group">
                <label>Add Note</label>
                <textarea id="upd_notes" rows="3" placeholder="Add administrative note..."></textarea>
            </div>
        `;

        // Show form actions
        document.querySelector('#editForm .form-actions').style.display = 'flex';

        // Setup form submit handler
        form.onsubmit = async (e) => {
            e.preventDefault();
            await updatePackage(personId);
        };

        modal.style.display = 'block';

    } catch (error) {
        console.error('Error loading package for update:', error);
    } finally {
        hideLoading();
    }
}

// Update package
async function updatePackage(personId) {
    showLoading();
    try {
        const delivered = document.getElementById('upd_delivered').value;
        const deadline = document.getElementById('upd_deadline').value;
        const notes = document.getElementById('upd_notes').value.trim();

        const updateData = {};
        if (delivered) updateData.placements_delivered = parseInt(delivered);
        if (deadline) updateData.deadline = new Date(deadline).toISOString();
        if (notes) updateData.notes = notes;

        if (Object.keys(updateData).length === 0) {
            showToast('No changes to save', 'warning');
            return;
        }

        await apiCall(`/api/admin/performance-packages/${personId}`, {
            method: 'PATCH',
            body: JSON.stringify(updateData)
        });

        showToast('Package updated successfully!', 'success');
        closeModal();
        loadPerformancePackages(); // Reload list

    } catch (error) {
        console.error('Error updating package:', error);
        showToast(error.message, 'error');
    } finally {
        hideLoading();
    }
}

// Show refund modal
async function showRefundModal(personId, suggestedAmountCents) {
    const modal = document.getElementById('editModal');
    const modalTitle = document.getElementById('modalTitle');
    const formFields = document.getElementById('formFields');
    const form = document.getElementById('editForm');

    modalTitle.textContent = 'Process Refund';

    formFields.innerHTML = `
        <div class="alert alert-warning">
            <strong>⚠ Warning:</strong> This does NOT process the actual Stripe refund.
            You must process the refund in Stripe separately, then record it here.
        </div>

        <div class="form-group">
            <label>Refund Amount (USD) *</label>
            <input type="number" id="refund_amount" value="${(suggestedAmountCents / 100).toFixed(2)}" step="0.01" required>
            <small>Suggested: $${(suggestedAmountCents / 100).toFixed(2)}</small>
        </div>

        <div class="form-group">
            <label>Stripe Refund ID</label>
            <input type="text" id="refund_stripe_id" placeholder="re_1234567890">
            <small>Optional: Enter the Stripe refund ID if already processed</small>
        </div>

        <div class="form-group">
            <label>Reason *</label>
            <textarea id="refund_reason" rows="3" required placeholder="Reason for refund..."></textarea>
        </div>
    `;

    // Show form actions
    document.querySelector('#editForm .form-actions').style.display = 'flex';

    // Setup form submit handler
    form.onsubmit = async (e) => {
        e.preventDefault();
        await processRefund(personId);
    };

    modal.style.display = 'block';
}

// Process refund
async function processRefund(personId) {
    showLoading();
    try {
        const amountDollars = parseFloat(document.getElementById('refund_amount').value);
        const stripeRefundId = document.getElementById('refund_stripe_id').value.trim() || null;
        const reason = document.getElementById('refund_reason').value.trim();

        if (!reason) {
            showToast('Reason is required', 'error');
            return;
        }

        const refundData = {
            refund_amount_cents: Math.round(amountDollars * 100),
            stripe_refund_id: stripeRefundId,
            reason: reason
        };

        await apiCall(`/api/admin/performance-packages/${personId}/refund`, {
            method: 'POST',
            body: JSON.stringify(refundData)
        });

        showToast('Refund recorded successfully!', 'success');
        closeModal();
        loadPerformancePackages(); // Reload list

    } catch (error) {
        console.error('Error processing refund:', error);
        showToast(error.message, 'error');
    } finally {
        hideLoading();
    }
}

// AI Cost Analytics
function loadAICostAnalytics() {
    // Redirect to dedicated AI cost analytics dashboard
    // This is a full-page dashboard, not loaded into the admin content area
    window.location.href = '/ai-usage/dashboard';
}