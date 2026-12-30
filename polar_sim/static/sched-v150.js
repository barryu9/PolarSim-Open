(() => {
    const form = document.getElementById('resources-form');
    const fields = form.elements.mode.closest('label').parentElement;
    function addSetting(label, input) {
        const wrapper = document.createElement('label');
        wrapper.append(document.createTextNode(label), input);
        fields.append(wrapper);
    }
    const policy = document.createElement('select');
    policy.name = 'scheduling';
    policy.add(new Option('按仿真点均衡（累计帧数）', 'balanced'));
    policy.add(new Option('按现有序列轮转', 'legacy'));
    addSetting('调度模式', policy);
    const reserve = document.createElement('input');
    Object.assign(reserve, {name:'disk_reserve_mib', type:'number', min:'64', max:'1048576', step:'1', value:'256', required:true});
    addSetting('磁盘预留空间（MiB）', reserve);
    form.addEventListener('submit', async event => {
        event.preventDefault();
        event.stopImmediatePropagation();
        if (form.dataset.busy) return;
        form.dataset.busy = '1';
        const button = form.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const fields = form.elements;
            const resources = {mode:fields.mode.value, scheduling:policy.value};
            for (const key of ['workers', 'core_count', 'max_active_sequences', 'disk_reserve_mib']) {
                resources[key] = Number(fields[key].value);
            }
            await api('/api/resources', resources);
            toast(tr('资源配置已保存。'));
            await refresh();
        } catch (error) {
            toast(error.message);
        } finally {
            button.disabled = false;
            delete form.dataset.busy;
        }
    }, true);
    const previousHardware = updateHardware;
    updateHardware = function() {
        previousHardware();
        const disk = app.system?.runtime?.disk_guard;
        if (!disk?.blocked) return;
        document.getElementById('resource-apply-hint').textContent =
            tr('磁盘空间不足，已停止派发。可用 ') + bytes(disk.free_bytes) +
            tr('，预留和待提交数据需要 ') + bytes(disk.required_bytes) + tr('。空间恢复后自动继续。');
    };
})();
