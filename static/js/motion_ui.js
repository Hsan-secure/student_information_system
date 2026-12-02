/**
 * Motion Choreography & UI Micro-Interactions Engine for EPICS SIS.
 * Integrates Anime.js, 3D tilt cursor glare, spring-animated numeric counters,
 * theme syncing, global search, and SweetAlert2 glass dialogues.
 */

document.addEventListener('DOMContentLoaded', () => {
  'use strict';

  // ====================================================================
  // 1. GLOBAL CSRF TOKEN INTERCEPTOR FOR AJAX / FETCH
  // ====================================================================
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

  if (window.jQuery) {
    $.ajaxSetup({
      beforeSend: function (xhr, settings) {
        if (!/^(GET|HEAD|OPTIONS|TRACE)$/i.test(settings.type) && !this.crossDomain) {
          xhr.setRequestHeader('X-CSRFToken', csrfToken);
        }
      }
    });
  }

  // ====================================================================
  // 2. THEME CONTROLLER (Expo Cyber Dark Default + High-Tech Swiss Light)
  // ====================================================================
  const themeToggleBtn = document.getElementById('theme-toggle-btn');
  const currentTheme = localStorage.getItem('epics_theme_v2') || 'dark';

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('epics_theme', theme);
    localStorage.setItem('epics_theme_v2', theme);
    if (themeToggleBtn) {
      const icon = themeToggleBtn.querySelector('i');
      if (icon) {
        icon.className = theme === 'dark' ? 'bi bi-sun-fill' : 'bi bi-moon-stars-fill';
      }
    }
  }

  applyTheme(currentTheme);

  // Ensure active navigation tab is visible and gracefully centered
  try {
    const activeTab = document.querySelector('.executive-nav-deck .active, .executive-nav-pills .active');
    if (activeTab) {
      activeTab.scrollIntoView({ behavior: 'auto', inline: 'center', block: 'nearest' });
    }
  } catch (e) {}

  // Live Precision Clock Ticker for Cyber Omni HUD
  function updateCyberClock() {
    const clockEl = document.getElementById('cyberClockText');
    if (clockEl) {
      const now = new Date();
      clockEl.textContent = now.toLocaleTimeString('en-US', { hour12: true, hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }
    const campusClock = document.getElementById('campusClock');
    if (campusClock) {
      const now = new Date();
      campusClock.textContent = now.toLocaleTimeString('en-US', { hour12: true, hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }
  }
  updateCyberClock();
  setInterval(updateCyberClock, 1000);

  if (themeToggleBtn) {
    themeToggleBtn.addEventListener('click', () => {
      const activeTheme = document.documentElement.getAttribute('data-theme');
      const newTheme = activeTheme === 'dark' ? 'light' : 'dark';
      applyTheme(newTheme);
      // Trigger subtle spring pop on theme toggle
      if (typeof anime !== 'undefined') {
        anime({
          targets: themeToggleBtn,
          scale: [0.8, 1.15, 1],
          duration: 400,
          easing: 'easeOutElastic(1, .6)'
        });
      }
    });
  }

  // ====================================================================
  // 3. COLLAPSIBLE SIDEBAR WITH LOCAL STORAGE SYNC
  // ====================================================================
  const sidebar = document.querySelector('.glass-sidebar');
  const mainWrapper = document.querySelector('.main-wrapper');
  const sidebarToggleBtn = document.getElementById('sidebar-toggle-btn');

  const sidebarCollapsed = (localStorage.getItem('epics_sidebar_collapsed') || localStorage.getItem('nexus_sidebar_collapsed')) === 'true';
  if (sidebar && mainWrapper && sidebarCollapsed) {
    sidebar.classList.add('collapsed');
    mainWrapper.classList.add('sidebar-collapsed');
  }

  if (sidebarToggleBtn && sidebar && mainWrapper) {
    sidebarToggleBtn.addEventListener('click', () => {
      const isCollapsed = sidebar.classList.toggle('collapsed');
      mainWrapper.classList.toggle('sidebar-collapsed', isCollapsed);
      localStorage.setItem('epics_sidebar_collapsed', isCollapsed);
    });
  }

  // ====================================================================
  // 3.5. SCROLL PROGRESS BAR & SCROLL-REVEAL ANIMATION ENGINE
  // ====================================================================
  const scrollProgressBar = document.getElementById('scroll-progress');
  if (scrollProgressBar) {
    window.addEventListener('scroll', () => {
      const scrollTotal = document.documentElement.scrollHeight - window.innerHeight;
      const progress = scrollTotal > 0 ? (window.scrollY / scrollTotal) * 100 : 0;
      scrollProgressBar.style.width = Math.min(100, Math.max(0, progress)) + '%';
    }, { passive: true });
  }

  // Modern IntersectionObserver Scroll-Driven Reveal Engine
  const revealElements = document.querySelectorAll('.scroll-reveal, .glass-card, .tilt-card, .table-responsive');
  if ('IntersectionObserver' in window && revealElements.length > 0) {
    document.documentElement.classList.add('js-scroll-animate');

    const revealObserver = new IntersectionObserver((entries, observer) => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('revealed');
          observer.unobserve(entry.target);
        }
      });
    }, {
      root: null,
      threshold: 0.08,
      rootMargin: '0px 0px -40px 0px'
    });

    revealElements.forEach((el, index) => {
      if (!el.classList.contains('no-auto-reveal')) {
        el.classList.add('scroll-reveal-item');
        el.style.transitionDelay = `${(index % 4) * 60}ms`;
        revealObserver.observe(el);
      }
    });
  }
  const tiltCards = document.querySelectorAll('.tilt-card');

  tiltCards.forEach((card) => {
    // Inject dynamic glare overlay if not present
    let glare = card.querySelector('.glare-overlay');
    if (!glare) {
      glare = document.createElement('div');
      glare.className = 'glare-overlay';
      card.appendChild(glare);
    }

    card.addEventListener('mousemove', (e) => {
      const rect = card.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      const centerX = rect.width / 2;
      const centerY = rect.height / 2;

      // Calculate refined, subtle tilt angles (clamped to max 6 deg for elegance)
      const rotateX = ((y - centerY) / centerY) * -5;
      const rotateY = ((x - centerX) / centerX) * 5;

      card.style.transform = `perspective(1000px) rotateX(${rotateX}deg) rotateY(${rotateY}deg) scale3d(1.01, 1.01, 1.01)`;

      // Subtle ambient specular sheen
      glare.style.background = `radial-gradient(circle at ${x}px ${y}px, rgba(255, 255, 255, 0.08) 0%, transparent 60%)`;
    });

    card.addEventListener('mouseleave', () => {
      card.style.transform = 'perspective(1000px) rotateX(0deg) rotateY(0deg) scale3d(1, 1, 1)';
    });
  });

  // ====================================================================
  // 5. ANIME.JS STAGGERED ENTRANCES & METRIC COUNTERS
  // ====================================================================
  if (typeof anime !== 'undefined') {
    // Staggered cascade entrance on load
    anime({
      targets: '.animate-stagger',
      opacity: [0, 1],
      translateY: [24, 0],
      duration: 750,
      delay: anime.stagger(65, { start: 100 }),
      easing: 'easeOutCubic'
    });

    // Spring-animated KPI numeric counters
    document.querySelectorAll('.counter-value').forEach((el) => {
      const targetValue = parseFloat(el.getAttribute('data-target') || el.innerText || '0');
      const isDecimal = el.getAttribute('data-target')?.includes('.') || el.innerText.includes('.');

      const counterObj = { count: 0 };
      anime({
        targets: counterObj,
        count: targetValue,
        duration: 1600,
        easing: 'easeOutExpo',
        round: isDecimal ? 10 : 1,
        update: () => {
          el.innerText = isDecimal ? counterObj.count.toFixed(1) : Math.floor(counterObj.count);
        }
      });
    });

    // Attendance percentage gradient progress bars
    document.querySelectorAll('.progress-bar-animated-custom').forEach((bar) => {
      const targetWidth = bar.getAttribute('data-width') || '0';
      anime({
        targets: bar,
        width: ['0%', targetWidth + '%'],
        duration: 1200,
        easing: 'easeOutQuart'
      });
    });

    // Magnetic physics on Primary Action Buttons
    document.querySelectorAll('.btn-primary-glass').forEach((btn) => {
      btn.addEventListener('mousemove', (e) => {
        const rect = btn.getBoundingClientRect();
        const x = e.clientX - rect.left - rect.width / 2;
        const y = e.clientY - rect.top - rect.height / 2;

        anime({
          targets: btn,
          translateX: x * 0.25,
          translateY: y * 0.25,
          duration: 200,
          easing: 'easeOutQuad'
        });
      });

      btn.addEventListener('mouseleave', () => {
        anime({
          targets: btn,
          translateX: 0,
          translateY: 0,
          duration: 400,
          easing: 'easeOutElastic(1, .5)'
        });
      });
    });
  }

  // ====================================================================
  // 6. GLOBAL LIVE SEARCH MODAL (Ctrl + K / Search Trigger)
  // ====================================================================
  const searchTriggerBtn = document.getElementById('search-trigger-btn');
  const searchModalEl = document.getElementById('globalSearchModal');
  const searchInput = document.getElementById('globalSearchInput');
  const searchResults = document.getElementById('globalSearchResults');

  if (searchTriggerBtn && searchModalEl) {
    const searchModal = new bootstrap.Modal(searchModalEl);

    searchTriggerBtn.addEventListener('click', () => {
      searchModal.show();
      setTimeout(() => searchInput && searchInput.focus(), 250);
    });

    // Hotkey: Ctrl+K or Cmd+K
    window.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchModal.show();
        setTimeout(() => searchInput && searchInput.focus(), 250);
      }
    });

    let searchTimer = null;
    if (searchInput && searchResults) {
      searchInput.addEventListener('input', () => {
        clearTimeout(searchTimer);
        const query = searchInput.value.trim();

        if (query.length < 2) {
          searchResults.innerHTML = '<div class="text-center py-4 text-muted"><i class="bi bi-search me-2"></i>Type at least 2 characters to search...</div>';
          return;
        }

        searchResults.innerHTML = '<div class="text-center py-4 text-muted"><div class="spinner-border spinner-border-sm me-2 text-indigo"></div>Searching records...</div>';

        searchTimer = setTimeout(() => {
          fetch(`/api/global-search?q=${encodeURIComponent(query)}`)
            .then(res => res.json())
            .then(data => {
              if (!data.results || data.results.length === 0) {
                searchResults.innerHTML = '<div class="text-center py-4 text-muted">No matching students, courses, or departments found.</div>';
                return;
              }

              let html = '<div class="list-group list-group-flush">';
              data.results.forEach(item => {
                html += `
                  <a href="${item.url}" class="list-group-item list-group-item-action d-flex align-items-center justify-content-between p-3 border-0 rounded-3 mb-1" style="background: rgba(255,255,255,0.05); color: var(--text-primary);">
                    <div>
                      <span class="badge bg-indigo-subtle text-indigo me-2">${item.category}</span>
                      <strong class="text-primary-emphasis">${item.title}</strong>
                      <div class="small text-muted mt-1">${item.subtitle}</div>
                    </div>
                    <i class="bi bi-chevron-right text-muted"></i>
                  </a>
                `;
              });
              html += '</div>';
              searchResults.innerHTML = html;
            })
            .catch(() => {
              searchResults.innerHTML = '<div class="text-center py-4 text-danger">Search error. Please try again.</div>';
            });
        }, 220);
      });
    }
  }

  // ====================================================================
  // 7. SWEETALERT2 GLASS DELETE CONFIRMATIONS
  // ====================================================================
  window.confirmGlassDelete = function (formOrEvent, entityTitle) {
    if (typeof Swal === 'undefined') {
      return confirm(`Are you sure you want to delete ${entityTitle || 'this item'}?`);
    }

    let form = null;
    if (formOrEvent && formOrEvent.tagName === 'FORM') {
      form = formOrEvent;
    } else if (formOrEvent && formOrEvent.target) {
      form = formOrEvent.target.closest('form');
    }

    Swal.fire({
      title: 'Confirm Deletion',
      text: `Are you sure you wish to permanently remove ${entityTitle || 'this record'}? This action cannot be reversed.`,
      icon: 'warning',
      showCancelButton: true,
      confirmButtonColor: '#DC2626',
      cancelButtonColor: '#64748B',
      confirmButtonText: '<i class="bi bi-trash-fill me-2"></i>Delete Permanently',
      cancelButtonText: 'Cancel',
      background: document.documentElement.getAttribute('data-theme') === 'dark' ? '#1E293B' : '#FFFFFF',
      color: document.documentElement.getAttribute('data-theme') === 'dark' ? '#F8FAFC' : '#0F172A',
      customClass: {
        popup: 'glass-modal border shadow-lg'
      }
    }).then((result) => {
      if (result.isConfirmed && form) {
        form.submit();
      }
    });

    return false;
  };

  // ====================================================================
  // 8. DATATABLES INITIALIZATION (Graceful Error Handling & Custom Labels)
  // ====================================================================
  if (window.jQuery && $.fn.DataTable) {
    // Suppress intrusive browser alert popups from DataTables
    $.fn.dataTable.ext.errMode = 'none';

    $('.init-datatable').each(function () {
      if (!$.fn.DataTable.isDataTable(this)) {
        $(this).DataTable({
          responsive: true,
          pageLength: 10,
          language: {
            search: '_INPUT_',
            searchPlaceholder: 'Search records...',
            emptyTable: 'No records available in this catalog.',
            zeroRecords: 'No matching records found.',
            paginate: {
              previous: '<i class="bi bi-chevron-left"></i>',
              next: '<i class="bi bi-chevron-right"></i>'
            }
          }
        });
      }
    });
  }

  // ====================================================================
  // 9. MODAL RELOCATION TO BODY (Prevents Stacking Context / Backdrop Traps)
  // ====================================================================
  document.querySelectorAll('.modal').forEach((modalEl) => {
    if (modalEl.parentElement !== document.body) {
      document.body.appendChild(modalEl);
    }
  });
});
