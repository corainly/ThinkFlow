/* 首次启动的教材向导：只在打包版、且本地还没有教材 PDF 时出现 */
(function () {
  var mask = document.getElementById('setupMask');
  if (!mask) return;

  var bar = mask.querySelector('.setup-bar > i');
  var pctEl = mask.querySelector('[data-pct]');
  var sizeEl = mask.querySelector('[data-size]');
  var speedEl = mask.querySelector('[data-speed]');
  var errEl = mask.querySelector('.setup-err');
  var okEl = mask.querySelector('.setup-ok');
  var progEl = mask.querySelector('.setup-progress');
  var dlBtn = mask.querySelector('[data-dl]');
  var cancelBtn = mask.querySelector('[data-cancel]');
  var fileBtn = mask.querySelector('[data-file]');
  var fileInput = mask.querySelector('input[type=file]');
  var skipBtn = mask.querySelector('.setup-skip');

  var timer = null;

  function fmt(n) {
    if (!n) return '0 MB';
    return (n / 1048576).toFixed(1) + ' MB';
  }

  function paint(st) {
    var pct = st.percent || 0;
    if (bar) bar.style.width = pct + '%';
    if (pctEl) pctEl.textContent = pct.toFixed(1) + '%';
    if (sizeEl) sizeEl.textContent = fmt(st.done) + ' / ' + fmt(st.total);
    if (speedEl) speedEl.textContent = st.speed ? (st.speed / 1048576).toFixed(2) + ' MB/s' : '';

    if (st.state === 'downloading' || st.state === 'probing') {
      progEl.classList.add('on');
      dlBtn.disabled = true;
      cancelBtn.style.display = '';
      errEl.classList.remove('on');
    } else {
      dlBtn.disabled = false;
      cancelBtn.style.display = 'none';
    }

    if (st.state === 'error' && st.error) {
      errEl.textContent = '下载失败：' + st.error + '（可以重试，或改用「选择本地文件」）';
      errEl.classList.add('on');
      progEl.classList.remove('on');
    }

    if (st.pdfReady) done();
  }

  function done() {
    if (timer) { clearInterval(timer); timer = null; }
    progEl.classList.remove('on');
    okEl.classList.add('on');
    dlBtn.disabled = true;
    fileBtn.disabled = true;
    setTimeout(close, 1200);
  }

  function close() {
    mask.classList.remove('on');
    // 教材刚就绪，刷新一下让课本页重新拉索引
    if (window.KB && typeof window.KB.reload === 'function') window.KB.reload();
  }

  function poll() {
    fetch('/api/setup/progress', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (st) {
        paint(st);
        if (st.state === 'done' || st.state === 'error' || st.state === 'idle') {
          if (timer) { clearInterval(timer); timer = null; }
        }
      })
      .catch(function () {});
  }

  function startPolling() {
    if (timer) clearInterval(timer);
    timer = setInterval(poll, 600);
    poll();
  }

  dlBtn.addEventListener('click', function () {
    dlBtn.disabled = true;
    errEl.classList.remove('on');
    okEl.classList.remove('on');
    progEl.classList.add('on');
    if (bar) bar.style.width = '0%';
    if (pctEl) pctEl.textContent = '0%';
    fetch('/api/setup/download', { method: 'POST' })
      .then(function (r) { return r.json(); })
      .then(function (st) { paint(st); startPolling(); })
      .catch(function (e) {
        errEl.textContent = '启动下载失败：' + e;
        errEl.classList.add('on');
        dlBtn.disabled = false;
      });
  });

  cancelBtn.addEventListener('click', function () {
    fetch('/api/setup/cancel', { method: 'POST' }).then(function () { poll(); });
  });

  fileBtn.addEventListener('click', function () { fileInput.click(); });

  fileInput.addEventListener('change', function () {
    var f = fileInput.files && fileInput.files[0];
    if (!f) return;
    if (!/\.pdf$/i.test(f.name)) {
      errEl.textContent = '请选 PDF 文件';
      errEl.classList.add('on');
      return;
    }
    errEl.classList.remove('on');
    okEl.classList.remove('on');
    progEl.classList.add('on');
    if (pctEl) pctEl.textContent = '上传中…';
    if (sizeEl) sizeEl.textContent = fmt(f.size);

    var xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/setup/upload');
    xhr.setRequestHeader('Content-Type', 'application/pdf');
    xhr.upload.onprogress = function (e) {
      if (!e.lengthComputable) return;
      var p = e.loaded / e.total * 100;
      if (bar) bar.style.width = p + '%';
      if (pctEl) pctEl.textContent = '导入 ' + p.toFixed(0) + '%';
      if (speedEl) speedEl.textContent = '';
    };
    xhr.onload = function () {
      var st = {};
      try { st = JSON.parse(xhr.responseText); } catch (e) {}
      if (xhr.status === 200 && st.pdfReady) { done(); return; }
      errEl.textContent = '导入失败：' + (st.error || ('HTTP ' + xhr.status));
      errEl.classList.add('on');
      progEl.classList.remove('on');
    };
    xhr.onerror = function () {
      errEl.textContent = '导入失败：网络中断';
      errEl.classList.add('on');
      progEl.classList.remove('on');
    };
    xhr.send(f);
  });

  skipBtn.addEventListener('click', function () {
    mask.classList.remove('on');
  });

  fetch('/api/setup/status', { cache: 'no-store' })
    .then(function (r) { return r.json(); })
    .then(function (st) {
      if (!st.needSetup) return;
      mask.classList.add('on');
      if (st.state === 'downloading') { progEl.classList.add('on'); startPolling(); }
      paint(st);
    })
    .catch(function () {});
})();
