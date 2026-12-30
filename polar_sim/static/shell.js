'use strict';

(() => {
    const sidebar = $('workspace-sidebar');
    const main = $('workspace-main');
    const opener = $('nav-open');
    const scrim = $('nav-scrim');
    const navigation = $('workspace-navigation');
    const runtime = $('runtime-details');
    const phone = matchMedia('(max-width: 720px)');

    function setDrawer(open, restoreFocus = false) {
        open = phone.matches && open;
        opener.setAttribute('aria-expanded', String(open));
        sidebar.classList.toggle('is-open', open);
        sidebar.inert = phone.matches && !open;
        main.inert = open;
        scrim.hidden = !open;
        document.body.classList.toggle('nav-is-open', open);
        if (open) {
            sidebar.setAttribute('role','dialog');
            sidebar.setAttribute('aria-modal','true');
            $('nav-close').focus();
        } else {
            sidebar.removeAttribute('role');
            sidebar.removeAttribute('aria-modal');
            if (restoreFocus && phone.matches) opener.focus();
        }
    }
    opener.onclick = () => setDrawer(true);
    $('nav-close').onclick = scrim.onclick = () => setDrawer(false, true);
    phone.addEventListener('change', () => setDrawer(false));
    setDrawer(false);

    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && runtime.open) {
            runtime.open = false;
            runtime.querySelector('summary').focus();
        }
        if (main.inert && event.key === 'Escape') setDrawer(false, true);
        if (main.inert && event.key === 'Tab') {
            const first = $('nav-close'), last = $('logout');
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault(); last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault(); first.focus();
            }
        }
    });
    document.addEventListener('click', event => {
        if (runtime.open && !runtime.contains(event.target)) runtime.open = false;
        if (main.inert && event.target.closest('nav a, #logout')) setDrawer(false, true);
    });

    function updateNavigation(name) {
        const area = ['sequence', 'sequence-logs'].includes(name) ? 'sequences' : name;
        $('new-sequence').classList.toggle('primary', name === 'dashboard' || name === 'sequences');
        for (const button of navigation.querySelectorAll('[data-view]')) {
            if (button.dataset.view === area) {
                button.setAttribute('aria-current', 'page');
                $('workspace-area').textContent = button.closest('.nav-group').querySelector('.nav-label').textContent;
            } else button.removeAttribute('aria-current');
        }
        document.title = $('page-title').textContent + ' · PolarSim';
    }
    const oldView = view;
    view = function(name, navigate = true) {
        const changed = name !== app.view;
        const wasOpen = main.inert;
        oldView(name, navigate);
        updateNavigation(name);
        if (changed && name === 'dashboard' && app.system) renderOverview();
        runtime.open = false;
        if (wasOpen) { setDrawer(false); main.focus({preventScroll: true}); }
        if (changed) window.scrollTo(0,0);
        if (changed && ['sequences','dashboard','backups','plots','resources'].includes(name)) syncVisibleView();
    };
    updateNavigation(app.view);
    // Carry scheduler health into the closed summary using the existing poll.
    const compactStatus = matchMedia('(max-width: 379px)');
    function updateRuntimeLabel() {
        const label = $('runtime-label'), state = app.system?.runtime;
        const offline = $('connection-dot').classList.contains('off') || app.safeExit;
        if (offline || !state) {
            label.textContent = offline ? tr('连接断开') : tr('运行状态');
            runtime.dataset.health = offline ? 'offline' : 'waiting';
            return;
        }
        const activity = $('runtime-strip').querySelector('strong')?.textContent || tr('运行状态');
        const short = compactStatus.matches || (phone.matches && activity.length > 11);
        label.textContent = !short && Number.isFinite(app.system.cpu_percent)
            ? activity + ' · CPU ' + Math.round(app.system.cpu_percent) + '%' : activity;
        runtime.dataset.health = !state.scheduler_alive || Date.now()/1000-state.heartbeat_at>=8 ||
            state.error ? 'attention' : 'online';
    }
    compactStatus.addEventListener('change', updateRuntimeLabel);
    phone.addEventListener('change', updateRuntimeLabel);
    new MutationObserver(updateRuntimeLabel).observe($('runtime-strip'), {childList:true,subtree:true});
    new MutationObserver(updateRuntimeLabel).observe($('connection-dot'), {attributes:true,attributeFilter:['class']});
    updateRuntimeLabel();

    // A static polar-transform butterfly on the sign-in panel, independent of run data.
    const pattern = $('polar-pattern');
    const ctx = pattern.getContext('2d');
    if (ctx) {
        const n = 16, left = 24, top = 18, dx = 145, dy = 18;
        ctx.lineWidth = 1.2;
        for (let stage = 0; stage < 4; stage++) {
            const bit = 1 << stage;
            for (let row = 0; row < n; row++) {
                const x = left + stage*dx, y = top + row*dy;
                ctx.strokeStyle = row === 7 ? '#c6eb86' : '#546882';
                ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(x+dx,y); ctx.stroke();
                if (row & bit) {
                    ctx.strokeStyle = row === 7 ? '#a5ca6b' : '#61758e';
                    ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(x+dx,y-bit*dy); ctx.stroke();
                }
            }
        }
        for (let stage=0; stage<=4; stage++) for (let row=0; row<n; row++) {
            ctx.beginPath();ctx.fillStyle = row===7 ? '#d4f396' : '#a9b9ce';
            ctx.arc(left+stage*dx,top+row*dy,row===7?3.6:2.2,0,Math.PI*2);ctx.fill();
        }
    }
})();
