/* One completion form for the workbench and the standalone work log. The host owns
   its token, data and refresh. No user values are interpolated into the template. */
(() => {
  const fmt = value => new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value);
  const unlinkedReceipts = (rows, logs) => rows.filter(row => row.status === 'written' &&
    !logs.some(log => (row.log_id && log.id === row.log_id) || (row.mode === 'finish' && log.task_id === row.task_id &&
      Number(log.hours) === Number(row.hours) && log.work === row.work)));
  function summary(rows) {
    const finishing = rows.filter(r => r.mode === 'finish');
    return rows.length + ' 条草稿，共 ' + fmt(rows.reduce((s, r) => s + Number(r.hours), 0)) + ' 小时。' +
      (finishing.length ? '\n将同时完成任务 ' + finishing.map(r => '#' + r.task_id).join('、') + '。' : '\n仅登记工时，任务状态不会改为已完成。');
  }
  async function finish({ id, date, request }) {
    if (document.getElementById('finish-dialog')) return null;
    const opener = document.activeElement;
    const dialog = document.createElement('dialog');
    dialog.id = 'finish-dialog';
    dialog.className = 'aw-hours';
    dialog.setAttribute('aria-labelledby', 'finish-title');
    dialog.innerHTML = `
      <header><div><h2 id="finish-title">完成任务</h2><p id="finish-task"></p></div>
        <button type="button" class="quiet" id="finish-close" aria-label="关闭">×</button></header>
      <p id="finish-loading" role="status">正在核对禅道工时和交付物…</p>
      <form hidden>
        <div class="aw-facts"><span>之前消耗 <b id="finish-consumed"></b></span><span>预计剩余 <b id="finish-remaining"></b></span>
          <span>完成后累计 <b id="finish-total"></b></span></div>
        <div class="aw-fields"><label>实际完成时间（北京时间）<input id="finish-finished-at" name="finished_at" type="datetime-local" required></label>
        <label>本次耗时（小时）<input id="finish-hours" name="hours" type="number" min="0" max="24" step="1" required></label></div>
        <label>交付物链接<input id="finish-delivery" name="review_url" type="url" maxlength="350" placeholder="粘贴 GitLab 合并请求链接" required></label>
        <small id="finish-source"></small>
        <div class="aw-radios" role="radiogroup" aria-label="AI 辅助比例">AI 辅助比例
          <label><input type="radio" name="ai" value="70">70%</label>
          <label><input type="radio" name="ai" value="80" checked>80%</label>
        </div>
        <label>完成备注<textarea id="finish-work" name="work" rows="3" maxlength="600" placeholder="可选，说明实际完成的工作"></textarea></label>
        <small>本次耗时会计入任务累计工时，已登记的工时不需重填。完成后剩余为 0。</small>
        <p id="finish-feedback" role="alert" hidden></p>
        <footer><button id="finish-cancel" type="button" class="quiet">取消</button>
        <button type="submit" class="primary" id="finish-submit">确认完成并写入禅道</button></footer>
      </form>`;
    const $ = sel => dialog.querySelector(sel);
    let dirty = false, saving = false, outcome = null;
    const close = () => {
      if (!saving && (!dirty || confirm('放弃未提交的完成信息？'))) dialog.close();
    };
    dialog.addEventListener('cancel', e => { e.preventDefault(); close(); });
    dialog.addEventListener('keydown', e => e.stopPropagation());
    $('#finish-close').onclick = $('#finish-cancel').onclick = close;
    const unload = e => { if (dirty || saving) { e.preventDefault(); e.returnValue = ''; } };
    const closed = new Promise(resolve => dialog.addEventListener('close', () => {
      window.removeEventListener('beforeunload', unload);
      dialog.remove();
      if (opener?.isConnected) opener.focus();
      resolve(outcome);
    }, { once: true }));
    document.body.append(dialog);
    window.addEventListener('beforeunload', unload);
    dialog.showModal();
    const form = $('form');
    const show = async () => {
      const data = await request('finish-preview', { task_id: id, date });
      if (!dialog.open) return;
      if (String(data.task_id) !== String(id)) throw Error('任务已变化，请刷新。');
      $('#finish-task').textContent = '#' + id + ' · ' + data.name;
      $('#finish-consumed').textContent = fmt(data.consumed) + 'h';
      $('#finish-remaining').textContent = fmt(data.remaining) + 'h';
      $('#finish-hours').value = data.hours;
      const time = $('#finish-finished-at');
      time.min = date + 'T00:00';
      time.max = data.latest_at.replace(' ', 'T');
      time.value = data.finished_at.replace(' ', 'T');
      $('#finish-delivery').value = data.delivery?.url || '';
      $('#finish-source').textContent = data.warning || '请核对合并请求与当前任务的关联。';
      const total = () => {
        $('#finish-total').textContent = fmt(Number(data.consumed) + Number($('#finish-hours').value)) + 'h';
      };
      total();
      form.oninput = () => { dirty = true; total(); };
      $('#finish-loading').hidden = true;
      form.hidden = false;
      $('#finish-hours').focus();
      $('#finish-hours').select();
      form.onsubmit = async e => {
        e.preventDefault();
        e.stopPropagation();
        if (saving) return;
        const fields = Object.fromEntries(new FormData(form));
        saving = true;
        $('#finish-feedback').hidden = true;
        dialog.querySelectorAll('button,input,textarea').forEach(el => { el.disabled = true; });
        $('#finish-submit').textContent = '正在写入并核对…';
        try {
          outcome = await request('finish', { ...fields, task_id:id, date, confirmed:true, expected_consumed:data.consumed });
          dirty = false;
          dialog.close();
        } catch (error) {
          $('#finish-feedback').textContent = error.message;
          $('#finish-feedback').hidden = false;
          $('#finish-submit').textContent = '确认完成并写入禅道';
          dialog.querySelectorAll('button,input,textarea').forEach(el => { el.disabled = false; });
          saving = false;
        }
      };
    };
    show().catch(error => {
      if (dialog.open) $('#finish-loading').textContent = error.message;
    });
    return closed;
  }
  window.AIWWorkHours = { finish, summary, unlinkedReceipts };
})();
