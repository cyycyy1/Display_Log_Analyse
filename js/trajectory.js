// Chery 8155 · 原始时间用于查看和定位，回放时间按报点顺序递增。
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const offset = Number(params.get('tz') || 8);
  const zone = (Number.isFinite(offset) && Math.abs(offset) <= 14 ? offset : 8) * 3600000;
  const actions = {press: '按下', move: '移动', release: '抬起'};
  const colors = ['#0878ed','#e45127','#8251ce','#00866a','#d62776','#057b98','#af7100','#4c55cf','#628424','#b9434c'];
  const canvas = $('touchCanvas');
  const trail = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  const ink = trail.getContext('2d');
  const slider = $('progressBar');
  const fingers = new Map();
  let frames = [], duration = 0, cursor = 0, frameIndex = -1, drawn = -1, cleared = -1;
  let playing = false, animation, lastTick, requestId = 0;
  let width = 2560, height = 1440, radius = 7;
  const pad = n => String(n).padStart(2, '0');
  function elapsed(ms) {
    const hours = Math.floor(ms / 3600000);
    return (hours ? pad(hours) + ':' : '') + pad(Math.floor(ms / 60000) % 60) + ':' +
      pad(Math.floor(ms / 1000) % 60) + '.' + String(ms % 1000).padStart(3, '0');
  }

  window.parseLogTimestamp = text => {
    const [y,m,d,h,min,s,ms] = text.split(/[- :.]/).map(Number);
    return Date.UTC(y,m-1,d,h,min,s,ms) - zone;
  };

  function buildFrames(events) {
    frames = [];
    fingers.clear();
    duration = 0;
    for (const event of events) {
      let frame = frames.at(-1);
      if (!frame || frame.raw !== event.rawTimestamp) {
        const delta = frame ? event.rawTimestamp - frame.raw : 0;
        duration += delta < 0 || delta > 60000 ? 1 : delta;
        frame = {time:duration, raw:event.rawTimestamp, events:[]};
        frames.push(frame);
      }
      frame.events.push(event);
      if (!fingers.has(event.fingerId)) {
        fingers.set(event.fingerId, {
          color:colors[fingers.size % colors.length], visible:true,
          counts:{press:0, move:0, release:0}, last:null
        });
      }
    }
    slider.max = duration || 1;
    $('fingerCount').textContent = fingers.size;
    $('eventCount').textContent = events.length;
    $('timeRange').textContent = elapsed(duration);
    $('empty').hidden = !!frames.length;
    $('jumpBtn').disabled = $('clearCanvasBtn').disabled = !frames.length;
    $('showAll').disabled = !frames.length;
    slider.disabled = $('playPauseBtn').disabled = $('speedSelect').disabled = !duration;
    $('fingerStatsBody').replaceChildren();
    for (const [id, finger] of fingers) {
      const row = $('fingerStatsBody').insertRow();
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = true;
      check.style.setProperty('--color', finger.color);
      check.onchange = () => {
        finger.visible = check.checked;
        render(true);
      };
      label.append(check, id);
      row.insertCell().append(label);
      finger.check = check;
      finger.cells = {};
      for (const key of Object.keys(actions)) finger.cells[key] = row.insertCell();
    }
    cleared = -1;
    frameIndex = -1;
    cursor = 0;
    setPlaying(false);
    drawRuler();
    render(true);
  }

  function resize(surface) {
    const box = surface.getBoundingClientRect();
    surface.width = Math.max(1, Math.round(box.width * devicePixelRatio));
    surface.height = Math.max(1, Math.round(box.height * devicePixelRatio));
    surface.getContext('2d').setTransform(devicePixelRatio,0,0,devicePixelRatio,0,0);
  }

  function drawRuler() {
    const ruler = $('timelineRuler');
    resize(ruler);
    if (!duration) return;
    const pen = ruler.getContext('2d');
    const w = ruler.width / devicePixelRatio;
    pen.fillStyle = '#afc6df';
    let last = -2;
    for (const frame of frames) {
      const x = Math.floor(frame.time / duration * (w-1));
      if (x === last) continue;
      pen.fillRect(x,6,1,7);
      last = x;
    }
  }

  // 顺序播放只追加新帧。后退、筛选和尺寸变化时再重绘历史轨迹。
  function drawPoint(p, keep) {
    const finger = fingers.get(p.fingerId);
    finger.counts[p.eventType]++;
    if (!finger.visible || !keep) return;
    const x = p.x * trail.width / devicePixelRatio / width;
    const y = p.y * trail.height / devicePixelRatio / height;
    ink.fillStyle = ink.strokeStyle = finger.color;
    ink.lineWidth = Math.max(2.5, radius * .43);
    ink.lineCap = 'round';
    ink.beginPath();
    if (p.eventType === 'move') {
      if (finger.last) {
        ink.moveTo(finger.last.x, finger.last.y);
        ink.lineTo(x,y);
        ink.stroke();
      }
    } else {
      ink.arc(x,y,radius,0,Math.PI * 2);
      if (p.eventType === 'release') {
        ink.fillStyle = 'white';
        ink.fill();
        ink.stroke();
      } else ink.fill();
    }
    finger.last = p.eventType === 'release' ? null : {x,y};
  }

  function drawLabels(frame) {
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(trail,0,0,canvas.width / devicePixelRatio,canvas.height / devicePixelRatio);
    $('points').replaceChildren();
    if (!frame) return;
    const w = canvas.width / devicePixelRatio, h = canvas.height / devicePixelRatio;
    const occupied = [];
    for (const p of frame.events) {
      const finger = fingers.get(p.fingerId);
      if (!finger.visible) continue;
      const row = document.createElement('div');
      row.className = 'point';
      row.style.setProperty('--color',finger.color);
      const dot = document.createElement('i');
      dot.className = 'dot';
      const name = document.createElement('b'), action = document.createElement('span');
      const coords = document.createElement('code');
      name.textContent = p.fingerId;
      action.textContent = actions[p.eventType];
      coords.textContent = '(' + p.x + ', ' + p.y + ')';
      row.append(dot,name,action,coords);
      $('points').append(row);
      if (frameIndex <= cleared) continue;
      const x = p.x * w / width, y = p.y * h / height;
      if (x > w || y > h) continue;
      ctx.fillStyle = finger.color;
      ctx.beginPath();
      ctx.arc(x,y,radius + 7,0,Math.PI*2);
      ctx.globalAlpha = .15;
      ctx.fill();
      ctx.globalAlpha = 1;
      if (p.eventType !== 'release') {
        ctx.beginPath();
        ctx.arc(x,y,radius,0,Math.PI*2);
        ctx.fill();
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      const label = [ $('showIds').checked && p.fingerId, $('showCoords').checked && coords.textContent ]
        .filter(Boolean).join('  ');
      if (!label) continue;
      ctx.font = '600 12px "Segoe UI", sans-serif';
      const size = ctx.measureText(label).width + 18;
      const left = Math.max(3,Math.min(x - size/2, w-size-3));
      let top = y > 49 ? y-44 : y+16;
      for (const box of occupied) {
        if (Math.abs(box.top-top)<28 && Math.abs(box.left-left)<size) top = box.top + 28;
      }
      top = Math.max(2,Math.min(top,h-28));
      occupied.push({left,top});
      ctx.fillStyle = finger.color;
      ctx.beginPath();
      ctx.roundRect(left,top,size,25,8);
      ctx.fill();
      ctx.fillStyle = 'white';
      ctx.fillText(label,left+9,top+17);
    }
  }

  function frameAt(time) {
    let lo = 0, hi = frames.length;
    while (lo < hi) {
      const mid = Math.floor((lo+hi)/2);
      if (frames[mid].time <= time) lo = mid+1;
      else hi = mid;
    }
    return lo-1;
  }

  function render(reset = false) {
    slider.value = Math.floor(cursor);
    slider.style.setProperty('--pct', (duration ? cursor/duration*100 : 0) + '%');
    $('elapsed').textContent = elapsed(Math.floor(cursor));
    const index = frameAt(cursor);
    if (!reset && index === frameIndex) return;
    frameIndex = index;
    if (reset || index < drawn) {
      ink.clearRect(0,0,trail.width,trail.height);
      drawn = -1;
      for (const finger of fingers.values()) {
        finger.counts = {press:0, move:0, release:0};
        finger.last = null;
      }
    }
    while (drawn < index) {
      drawn++;
      for (const point of frames[drawn].events) drawPoint(point,drawn > cleared);
    }
    for (const finger of fingers.values()) {
      for (const key of Object.keys(actions)) finger.cells[key].textContent = finger.counts[key];
    }
    const frame = frames[index];
    drawLabels(frame);
    const date = frame && new Date(frame.raw + zone).toISOString();
    $('currentAbsTime').textContent = date ? date.slice(11,23) : '--:--:--.---';
    $('dateStr').textContent = date ? date.slice(0,10) + '  ·  第 ' + (index+1) + ' / ' + frames.length + ' 帧' : '尚无时间信息';
    $('prevFrameBtn').disabled = $('prevPressEventBtn').disabled = index <= 0;
    $('nextFrameBtn').disabled = $('nextPressEventBtn').disabled = index >= frames.length-1;
    $('restartBtn').disabled = !frame;
  }

  function setPlaying(on) {
    playing = on;
    cancelAnimationFrame(animation);
    $('playPauseBtn').querySelector('use').setAttribute('href', on ? '#pause' : '#play');
    $('playPauseBtn').setAttribute('aria-label', on ? '暂停' : '播放');
    $('statusText').className = on ? 'playing' : frames.length ? 'ready' : '';
    $('statusText').textContent = !frames.length ? '等待数据' : on ? '播放中' :
      !duration ? '单帧' : cursor >= duration ? '播放结束' : cursor ? '已暂停' : '已就绪';
    if (on) {
      lastTick = performance.now();
      animation = requestAnimationFrame(tick);
    }
  }

  function tick(now) {
    cursor = Math.min(duration,cursor + Math.max(0,now-lastTick)*Number($('speedSelect').value));
    lastTick = now;
    render();
    if (cursor >= duration) setPlaying(false);
    else animation = requestAnimationFrame(tick);
  }

  function seek(time) {
    cursor = Math.min(duration,Math.max(0,time));
    const restore = cleared >= 0 && frameAt(cursor) <= cleared;
    if (restore) cleared = -1;
    setPlaying(false);
    render(restore);
  }

  function toggle() {
    if (!duration) return;
    if (!playing && cursor >= duration) seek(0);
    setPlaying(!playing);
  }

  function step(direction, boundary = false) {
    for (let i = frameIndex+direction; frames[i]; i += direction) {
      if (!boundary || frames[i].events.some(p => p.eventType !== 'move' && fingers.get(p.fingerId).visible)) {
        seek(frames[i].time);
        break;
      }
    }
  }

  function notice(title = '', details = '') {
    $('notice').hidden = !title;
    $('notice').open = false;
    $('notice').querySelector('summary').textContent = title;
    $('notice').querySelector('pre').textContent = details;
  }

  async function load(name, read) {
    const id = ++requestId;
    notice();
    buildFrames([]);
    $('filename').textContent = $('filename').title = name;
    $('statusText').textContent = '正在载入';
    try {
      const buffer = await read();
      if (id !== requestId) return;
      let text = new TextDecoder().decode(buffer);
      if (text.includes('\uFFFD')) text = new TextDecoder('gbk').decode(buffer);
      const events = window.HOST_PARSERS.desay8155.parse(text);
      const warnings = window._parserWarnings;
      buildFrames(events);
      if (!events.length) {
        $('statusText').textContent = '无有效报点';
        notice('未找到 Chery 8155 触摸报点', warnings.join('\n') ||
          '请检查文件是否包含 ads_ivi[INFO] 和 display_process_tp_point 记录。');
      } else if (warnings.length) {
        notice('部分报点存在解析提示，点击查看详情', warnings.join('\n'));
      }
    } catch (error) {
      if (id !== requestId) return;
      $('statusText').textContent = '加载失败';
      notice('无法读取日志，请重新选择文件', error.message);
    }
  }

  function loadFile(file) {
    if (file) load(file.name, () => file.arrayBuffer());
  }

  $('openBtn').onclick = $('chooseBtn').onclick = () => $('logFileInput').click();
  $('logFileInput').onchange = e => {
    loadFile(e.target.files[0]);
    e.target.value = '';
  };
  document.ondragover = e => {
    e.preventDefault();
    document.body.classList.add('dragging');
  };
  document.ondragleave = e => {
    if (!e.relatedTarget) document.body.classList.remove('dragging');
  };
  document.ondrop = e => {
    e.preventDefault();
    document.body.classList.remove('dragging');
    loadFile(e.dataTransfer.files[0]);
  };

  function fit() {
    resize(canvas);
    trail.width = canvas.width;
    trail.height = canvas.height;
    ink.setTransform(devicePixelRatio,0,0,devicePixelRatio,0,0);
    render(true);
    drawRuler();
  }

  function applySettings() {
    width = Number($('canvasWidth').value);
    height = Number($('canvasHeight').value);
    radius = Number($('circleSize').value);
    $('dimensions').textContent = width + ' × ' + height;
    $('screen').style.aspectRatio = width + ' / ' + height;
    $('screen').style.setProperty('--ratio',width / height);
    $('screen').classList.toggle('grid',$('showGrid').checked);
    fit();
  }

  $('settingsBtn').onclick = () => {
    setPlaying(false);
    for (const field of $('settingsForm').querySelectorAll('input')) {
      if (field.type === 'checkbox') field.defaultChecked = field.checked;
      else field.defaultValue = field.value;
    }
    $('settingsDialog').showModal();
  };
  $('settingsDialog').oncancel = () => $('settingsForm').reset();
  $('settingsForm').onsubmit = e => {
    e.preventDefault();
    applySettings();
    $('settingsDialog').close();
  };
  $('clearCanvasBtn').onclick = () => {
    $('settingsForm').reset();
    cleared = frameIndex;
    render(true);
    $('settingsDialog').close();
  };
  $('jumpBtn').onclick = () => {
    setPlaying(false);
    $('targetTime').value = new Date(frames[frameIndex].raw + zone).toISOString().slice(0,-1);
    $('jumpError').textContent = '';
    $('jumpDialog').showModal();
  };
  $('jumpForm').onsubmit = e => {
    e.preventDefault();
    const target = $('targetTime').valueAsNumber - zone;
    // 真实日志可能发生时间回退，按日志顺序取时间最接近的报点。
    let nearest = frames[0], before = false, after = false;
    for (const frame of frames) {
      if (frame.raw <= target) before = true;
      if (frame.raw >= target) after = true;
      if (Math.abs(frame.raw-target) < Math.abs(nearest.raw-target)) nearest = frame;
    }
    if (!before || !after) {
      $('jumpError').textContent = '请选择日志时间范围内的时间';
      return;
    }
    seek(nearest.time);
    $('jumpDialog').close();
  };
  $('cancelJump').onclick = () => $('jumpDialog').close();
  $('showAll').onclick = () => {
    for (const finger of fingers.values()) finger.visible = finger.check.checked = true;
    render(true);
  };
  $('fullscreenBtn').onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await $('player').requestFullscreen();
    } catch (error) {
      notice('浏览器未能切换全屏', error.message);
    }
  };
  $('playPauseBtn').onclick = toggle;
  $('restartBtn').onclick = () => seek(0);
  $('prevFrameBtn').onclick = () => step(-1);
  $('nextFrameBtn').onclick = () => step(1);
  $('prevPressEventBtn').onclick = () => step(-1,true);
  $('nextPressEventBtn').onclick = () => step(1,true);
  slider.oninput = () => seek(Number(slider.value));
  document.onkeydown = e => {
    if (e.altKey || e.ctrlKey || e.metaKey || document.querySelector('dialog[open]') ||
        e.target.matches('select,input:not(#progressBar)')) return;
    switch(e.key) {
      case ' ': toggle(); break;
      case 'ArrowLeft': step(-1,e.shiftKey); break;
      case 'ArrowRight': step(1,e.shiftKey); break;
      case 'Home': seek(0); break;
      case 'End': seek(duration); break;
      default: return;
    }
    e.preventDefault();
  };

  buildFrames([]);
  applySettings();
  new ResizeObserver(fit).observe($('player'));
  new ResizeObserver(fit).observe($('screen'));
  const log = params.get('log') || params.get('logurl');
  if (log) {
    load(log.split('/').pop(), async () => {
      const response = await fetch(log,{cache:'no-store'});
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.arrayBuffer();
    });
  }
})();
