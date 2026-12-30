'use strict';

function icon(name) {
    return `<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="#ui-${name}"></use></svg>`;
}
function iconButton(iconName,label,attribute,id,extra='') {
    return `<button type="button" class="tool-icon ${extra}" aria-label="${esc(label)}" data-tip="${esc(label)}" ${attribute}="${esc(id)}">${icon(iconName)}</button>`;
}

(() => {
    // Snapshot the authored UI once, before the first server response. Never
    // traverse imported documents or live rows looking for text to translate.
    const labels=[];
    const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()) {
        const node=walker.currentNode;
        const key=node.data.trim();
        if(!Object.hasOwn(english,key)||node.parentElement.closest('textarea,[lang="zh-CN"] option[lang]')) continue;
        const original=node.data;
        labels.push(()=>{if(node.isConnected)node.data=original.replace(key,()=>tr(key));});
    }
    for(const elem of document.querySelectorAll('[aria-label], [placeholder], [title]')) {
        for(const attr of ['aria-label','placeholder','title']) {
            const value=elem.getAttribute(attr);
            if(!value||!Object.hasOwn(english,value)) continue;
            if(attr==='title')elem.removeAttribute(attr);
            labels.push(()=>elem.setAttribute(attr==='title'?'data-tip':attr,tr(value)));
        }
    }

    function tip(id,zh,en) {
        const target=$(id);
        if(target) labels.push(()=>target.dataset.tip=bi(zh,en));
    }
    function iconize(element,name,zh,en) {
        if(!element)return;
        element.classList.add('tool-icon');
        element.innerHTML=icon(name);
        labels.push(()=>{
            element.dataset.tip=bi(zh,en);
            element.setAttribute('aria-label',bi(zh,en));
        });
    }
    for(const b of document.querySelectorAll('[data-close]')) {
        if(b.textContent.trim()==='×') iconize(b,'x','关闭','Close');
    }
    for(const prefix of ['','ber-']) {
        const metric=prefix?'BER':'FER';
        tip(prefix+'plot-png','将当前 '+metric+' 图和可见图例保存为 PNG。','Save this '+metric+' chart and its visible legend as a PNG.');
        iconize($(prefix+'chart-enlarge'),'expand','放大图表窗口','Enlarge chart');
        iconize($(prefix+'chart-zoom-in'),'zoom-in','放大坐标范围','Zoom in');
        iconize($(prefix+'chart-zoom-out'),'zoom-out','缩小坐标范围','Zoom out');
        tip(prefix+'chart-reset','复位缩放，按可见数据重新计算范围。','Reset zoom and fit visible data.');
        tip(prefix+'chart-python','按当前可见曲线与坐标范围导出 Python 绘图脚本。','Export a Python script for the visible curves and axes.');
        tip(prefix+'chart-matlab','按当前可见曲线与坐标范围导出 MATLAB 绘图脚本。','Export a MATLAB script for the visible curves and axes.');
    }
    for(const scope of ['global','sequence']) iconize($(scope+'-log-refresh'),'refresh','刷新本页日志','Refresh this log page');
    for(const [id,name] of Object.entries({'open-generator':'generate','import-code':'upload','detail-add':'plus',
        'detail-pause':'pause','detail-resume':'play','generate-preview':'generate','editor-download':'download',
        'plot-import':'upload','generator-store':'check'})) {
        $(id).insertAdjacentHTML('afterbegin',icon(name));
        $(id).classList.add('with-icon');
    }
    iconize($('generator-download'),'download','下载生成的 JSON','Download code JSON');
    tip('logout','退出当前登录，服务器会继续仿真。','Sign out. Simulations continue on the server.');
    tip('nav-open','打开导航','Open navigation');
    tip('nav-close','关闭导航','Close navigation');
    tip('new-sequence','创建独立仿真序列，可随后批量添加任务。','Create a sequence and optionally add a batch of tasks.');
    labels.push(()=>$('runtime-details').querySelector('summary').dataset.tip=
        bi('展开查看 CPU、调度心跳、在途批次与最近提交。','Show CPU use, scheduler heartbeat, in-flight chunks and last commit.'));
    tip('detail-pause','停止派发新批次，已在计算的批次提交后暂停。','Stop dispatching work and pause after in-flight chunks commit.');
    tip('detail-resume','从已提交的断点继续，已完成的任务保持不变。','Continue from checkpoints. Completed tasks stay finished.');
    tip('detail-add','按码、列表大小、信道与信噪比组合生成任务，提交前可核对。','Combine codes, list sizes, channels and SNRs. Review before creating.');
    tip('detail-budget','调整整个序列的帧数上限。仅改部分任务时，请在列表勾选。','Change the frame budget for the whole sequence. Select rows to change a subset.');
    tip('selected-budget','对所选任务统一设置帧数与停止模式。','Use a shared budget and stopping mode for the selected tasks.');
    tip('detail-export','按需导出序列参数、结果与原始批次。','Choose sequence data, results and chunks for export.');
    tip('detail-csv','下载当前序列的结果汇总。','Download a CSV summary of this sequence.');
    tip('review-create','按这次核对的参数创建任务。','Create the tasks using the reviewed settings.');
    tip('create-code','打开新的手动草稿，自行填写信息位和约束。','Start a manual draft with your own information positions and constraints.');
    tip('open-generator','从选位方法和冻结规则开始构造。','Start from a ranking method and freezing rule.');
    tip('import-code','选择单码或码库 JSON，导入时校验科学构造。','Import code or library JSON and verify the construction.');
    tip('generate-preview','在服务器校验并构造，预览阶段不写入码库。','Validate and generate on the server without saving to the library.');
    tip('generator-store','保存已验证的预览。相同科学构造不能重复保存。','Save the validated preview. Duplicate codes are rejected.');
    tip('generator-save','作为新草稿打开，可继续编辑。','Open a new draft for further editing.');
    tip('editor-copy','复制为新草稿，修改构造后才能保存为另一码。','Make a draft. Change the construction to save a distinct code.');
    tip('editor-apply','以表单为准，校验后更新 JSON。','Validate the form and replace the JSON.');
    tip('editor-parse','以 JSON 为准，校验后更新表单。','Validate the JSON and replace the form fields.');
    tip('matrix-apply','校验二进制矩阵的秩并转为因果冻结约束。','Check matrix rank and derive causal freezing constraints.');
    tip('recommend-resources','将推荐值填入表单，应用后才会更改计算池。','Fill in recommended values. Apply settings to change the pool.');
    tip('compact-sequence','校验并整理旧散文件，删除原文件需另行确认。','Pack and verify legacy files. Deletion needs separate confirmation.');
    tip('compact-selected','整理勾选序列的旧批次，不影响后续续跑。','Pack legacy chunks for selected sequences while preserving resume capability.');
    tip('backup-download','固定已提交的样本边界，在后台生成可恢复备份。','Create a restorable snapshot of committed samples in the background.');
    tip('safe-exit','停止整台服务器的仿真服务，等待在途结果写入磁盘。','Shut down the simulation service for all users after pending results commit.');
    tip('verify-full','需先暂停所有序列。逐个核验保留的归档与帧数。','Pause all sequences first. Verify each retained archive and its frame counts.');
    tip('update-apply','等待在途结果提交并重启服务，保留数据与连接设置。','Commit in-flight results and restart, preserving data and connection settings.');
    tip('auth-language','切换语言','Switch language');
    tip('language-select','切换语言','Switch language');
    for(const item of document.querySelectorAll('.sequence-metrics .metric')) {
        const note=item.querySelector('small');
        item.tabIndex=0;
        labels.push(()=>item.dataset.tip=note.textContent);
    }
    const generator=$('generator-form').elements;
    const fieldTips=[
        [generator.N,'2 的幂，2–16384。5G 仅支持 32–1024。','Power of two, 2–16384. 5G allows 32–1024.'],
        [generator.payload,'不含 CRC 的净信息位数，至少 1 位。','At least one payload bit, excluding CRC.'],
        [generator.beta,'1 ≤ β ≤ 4，默认 2^(1/4)。','1 ≤ β ≤ 4. Default 2^(1/4).'],
        [generator.design_snr_db,'−20 至 40 dB。用于选位，与仿真点独立。','−20 to 40 dB for construction, independent of simulated SNRs.'],
        [generator.erasure_probability,'0 < ε < 1，例如 0.5。','0 < ε < 1, e.g. 0.5.'],
        [generator.ebch_distance,'从 2 到 N 的偶数。距离增大可能降低母码维数。','Even, 2 to N. A larger distance can reduce parent dimension.'],
        [generator.ebch_polynomial,'输入十进制或十六进制本原多项式，后端核对本原元。','Decimal or hex polynomial. The server checks primitivity.'],
        [generator.pac_generator,'g₀ = 1，逗号或空格分隔，最多 N 个二进制系数。','g₀ = 1. Up to N binary taps separated by commas or spaces.'],
        [generator.expressions,'每行一个因果约束，例如 u[6] = u[1] ^ u[3]。','One causal constraint per line, e.g. u[6] = u[1] ^ u[3].'],
        [generator.crc_width,'1–32 位，K = payload + CRC 位数。','1–32 bits. K = payload + CRC width.'],
        [generator.crc_polynomial,'须含最高项和常数项，例如 0x107 或 x^8+x^2+x+1。','Include the leading and constant terms, e.g. 0x107 or x^8+x^2+x+1.'],
        [$('edit-profile'),'恰好 K 个唯一索引，0 到 N − 1。','Exactly K distinct indices, from 0 to N − 1.'],
        [$('edit-systematic-positions'),'须对应可逆子矩阵。留空则自动选择。','Requires an invertible submatrix. Leave blank to select automatically.'],
        [$('batch-form').elements.seed,'0 至 2⁶³ − 1 的整数，按文本保留全部精度。','Integer from 0 to 2⁶³ − 1. Stored as text for full precision.'],
        [$('batch-form').elements.chunk_size,'提交、统计与断点续跑的基本帧数单位。','Number of frames per commit and checkpoint.'],
        [$('batch-form').elements.batch_size,'每次调用译码器的帧数。较小的值可降低内存占用。','Frames per decoder call. Smaller batches may reduce memory use.'],
        [$('batch-form').elements.list_sizes,'多个 SCL 列表大小用逗号分隔，每种大小单独创建任务。','Comma-separated SCL list sizes. Each size creates a separate task.']
    ];
    for(const [original,zh,en] of fieldTips) {
        const inputs=[original];
        const alt={N:'edit-N',payload:'edit-payload',crc_width:'edit-crc-width',crc_polynomial:'edit-crc-poly',
            pac_generator:'edit-pac',expressions:'edit-expressions'}[original.name];
        if(alt) inputs.push($(alt));
        for(const input of inputs) labels.push(()=>{
            input.dataset.tip=bi(zh,en);
            input.setAttribute('aria-description',input.dataset.tip);
        });
    }

    const tooltip=$('ui-tip');
    let anchor=null,timer;
    function hide() {
        clearTimeout(timer);
        if(anchor&&anchor.getAttribute('aria-describedby')===tooltip.id)anchor.removeAttribute('aria-describedby');
        anchor=null;
        tooltip.hidden=true;
    }
    function show(target,keyboard) {
        const el=target.closest?.('[data-tip]');
        if(anchor===el)return;
        hide();
        if(!el||!el.dataset.tip||el.disabled)return;
        anchor=el;
        timer=setTimeout(()=>{
            if(!el.isConnected||!el.getClientRects().length)return hide();
            const dialog=el.closest('dialog[open]');
            (dialog||document.body).append(tooltip);
            tooltip.textContent=el.dataset.tip;
            tooltip.hidden=false;
            const r=el.getBoundingClientRect(),gap=9;
            const left=Math.min(innerWidth-tooltip.offsetWidth-gap,Math.max(gap,r.left+(r.width-tooltip.offsetWidth)/2));
            let top=r.bottom+gap;
            if(top+tooltip.offsetHeight>innerHeight-gap)top=r.top-tooltip.offsetHeight-gap;
            tooltip.style.left=left+'px';
            tooltip.style.top=Math.max(gap,Math.min(top,innerHeight-tooltip.offsetHeight-gap))+'px';
            if(!el.hasAttribute('aria-describedby'))el.setAttribute('aria-describedby',tooltip.id);
        },keyboard?200:420);
    }
    document.addEventListener('pointerover',e=>{if(e.pointerType!=='touch')show(e.target,false);});
    document.addEventListener('pointerout',e=>{if(anchor&&!anchor.contains(e.relatedTarget))hide();});
    document.addEventListener('focusin',e=>{if(e.target.matches(':focus-visible'))show(e.target,true);});
    for(const type of ['focusout','pointerdown','input','scroll','close'])document.addEventListener(type,hide,true);
    document.addEventListener('keydown',e=>{if(e.key==='Escape')hide();});
    window.addEventListener('resize',hide);

    function setLanguage(value,initial=false) {
        hide();
        uiLocale=value==='en'?'en':'zh-CN';
        document.documentElement.lang=uiLocale;
        $('guide-link').href=bi('/help','/help?lang=en');
        $('api-docs-link').href=bi('/api/docs','/api/docs?lang=en');
        if(!initial) $('toast').hidden=true;
        if(!initial)try{localStorage.setItem('polar-language',uiLocale);}catch{}
        for(const id of ['auth-language','language-select'])$(id).value=uiLocale;
        for(const render of labels) render();
        if(initial)return;
        app.catalogSource=null;
        renderCheckedTime();
        for(const scope of Object.keys(app.logStates)) renderLog(scope);
        if(!app.unsavedDraft&&!app.originalCode&&!app.editorCode?.code_hash) {
            const currentName=blankCode().name;
            $('code-name').value=currentName;
            app.editorCode.name=currentName;
            $('code-json').value=JSON.stringify(app.editorCode,null,2);
        }
        if(!$('auth-screen').hidden) {
            renderLogin();
            return;
        }
        const position=window.scrollY;
        const current=app.view;
        setPageTitle(current);
        $('workspace-area').textContent=document.querySelector('nav [aria-current="page"]').closest('.nav-group').querySelector('.nav-label').textContent;
        document.title=$('page-title').textContent+' · PolarSim';
        if(app.system) {
            renderRuntime();
            $('connection').textContent=tr(app.safeExit?'服务已安全退出':$('connection-dot').classList.contains('off')?'连接中断，重试中':'服务器已连接');
            if(current==='resources') updateHardware();
            if(current==='dashboard') renderOverview();
        }
        if(current==='sequence'&&app.detail){renderDetail();updateChartLabels();}
        if(current==='sequences'){$('tasks-table').replaceChildren();renderSequences();}
        if(current==='codes')renderCodeCatalog(false);
        if(current==='plots') {
            renderPlotSequences();populateCodeFilters('curve',app.comparison);
            renderScopedCurves();updateChartLabels();drawChart();
            $('plot-curve-hint').textContent=plotHint(app.plotSequences.size,app.comparison.length);
            const placeholder=$('plot-saved').options[0];
            if(placeholder)placeholder.textContent=tr('加载已保存方案');
        }
        if(current==='backups'){renderBackups();refreshBackupJobs();}
        contextFields();
        renderEditorPreview();
        renderEditorNote();
        showGenerator();
        for(const prefix of ['edit','generator']) if(!$(prefix+'-crc-advice').closest('.crc-advice').hidden)crcAdvice(prefix);
        document.dispatchEvent(new CustomEvent('polar-language'));
        window.scrollTo(0,position);
    }
    for(const id of ['auth-language','language-select'])$(id).onchange=e=>setLanguage(e.target.value);
    setLanguage(uiLocale,true);
    installDesign();
})();
