/* Image-to-sound: reads the edition's key image column by column, left to right,
   and turns colour into sound (after the Stereoscopus key-visual algorithm).
   golden saturation -> harmonic drone · dark stain -> low resonance
   white light leak -> filtered noise · film grain -> granular texture */
(function () {
  const btn = document.getElementById('sonify');
  if (!btn) return;
  let stop = null;

  function analyse(img, columns) {
    const c = document.createElement('canvas');
    const w = columns, h = Math.max(1, Math.round(columns * img.naturalHeight / img.naturalWidth));
    c.width = w; c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, w, h);
    const px = ctx.getImageData(0, 0, w, h).data;
    const out = [];
    for (let x = 0; x < w; x++) {
      let br = 0, sat = 0, dark = 0, warm = 0, tex = 0, prev = null, n = 0;
      for (let y = 0; y < h; y += 2) {
        const i = (y * w + x) * 4, r = px[i] / 255, g = px[i + 1] / 255, b = px[i + 2] / 255;
        const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
        br += lum; sat += Math.max(r, g, b) - Math.min(r, g, b);
        dark += Math.pow(1 - lum, 2); warm += Math.max(0, r - b);
        if (prev !== null) tex += Math.abs(lum - prev);
        prev = lum; n++;
      }
      out.push({ brightness: br / n, saturation: sat / n, darkness: dark / n, warmth: warm / n, texture: Math.min(1, tex / n * 14) });
    }
    return out;
  }

  async function play(src, duration) {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = src;
    await img.decode();
    const cols = analyse(img, 600);
    const AC = window.AudioContext || window.webkitAudioContext;
    const audio = new AC();
    await audio.resume();
    const t0 = audio.currentTime + 0.05, sm = 0.08;

    const master = audio.createGain(); master.gain.value = 0;
    const comp = audio.createDynamicsCompressor(); comp.threshold.value = -18; comp.ratio.value = 5;
    master.connect(comp); comp.connect(audio.destination);

    const droneGain = audio.createGain(); droneGain.connect(master);
    const oscs = [110, 110.6, 165.1].map((f, i) => {
      const o = audio.createOscillator(); o.type = i === 2 ? 'triangle' : 'sine';
      o.frequency.value = f; o.connect(droneGain); o.start(t0); return o;
    });
    const bass = audio.createOscillator(); bass.type = 'sine'; bass.frequency.value = 55;
    const bassGain = audio.createGain(); bassGain.gain.value = 0; bass.connect(bassGain); bassGain.connect(master); bass.start(t0);

    const buf = audio.createBuffer(1, audio.sampleRate * 3, audio.sampleRate);
    const d = buf.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    const noise = audio.createBufferSource(); noise.buffer = buf; noise.loop = true;
    const lightF = audio.createBiquadFilter(); lightF.type = 'bandpass'; lightF.Q.value = 0.8;
    const lightG = audio.createGain(); lightG.gain.value = 0;
    const grainF = audio.createBiquadFilter(); grainF.type = 'highpass'; grainF.frequency.value = 6500;
    const grainG = audio.createGain(); grainG.gain.value = 0;
    noise.connect(lightF); lightF.connect(lightG); lightG.connect(master);
    noise.connect(grainF); grainF.connect(grainG); grainG.connect(master);
    noise.start(t0);

    cols.forEach((p, x) => {
      const t = t0 + (x / cols.length) * duration;
      droneGain.gain.setTargetAtTime(0.016 + p.saturation * 0.038, t, sm);
      oscs[0].frequency.setTargetAtTime(110 + p.warmth * 70, t, sm);
      oscs[1].frequency.setTargetAtTime(110.6 + p.warmth * 70 + p.texture * 2, t, sm);
      oscs[2].frequency.setTargetAtTime(165.1 + p.saturation * 30, t, sm);
      bass.frequency.setTargetAtTime(45 + p.darkness * 50, t, sm);
      bassGain.gain.setTargetAtTime(0.012 + p.darkness * 0.26, t, sm);
      lightF.frequency.setTargetAtTime(900 + Math.pow(p.brightness, 3) * 7000, t, sm);
      lightG.gain.setTargetAtTime(0.015 * Math.pow(p.brightness, 4) * (1 - p.saturation) * 6, t, sm);
      grainG.gain.setTargetAtTime(0.003 + p.texture * 0.08, t, sm);
    });
    master.gain.linearRampToValueAtTime(0.45, t0 + 1);
    master.gain.setValueAtTime(0.45, t0 + duration - 1);
    master.gain.linearRampToValueAtTime(0, t0 + duration);
    const end = t0 + duration + 0.1;
    [...oscs, bass, noise].forEach(o => o.stop(end));

    const bar = document.createElement('span'); bar.className = 'bar'; bar.innerHTML = '<i></i>';
    btn.textContent = '■ stop'; btn.appendChild(bar); btn.classList.add('playing');
    let raf;
    const tick = () => {
      const k = Math.min(1, (audio.currentTime - t0) / duration);
      bar.firstChild.style.width = (k * 100) + '%';
      if (k < 1 && audio.state !== 'closed') raf = requestAnimationFrame(tick); else finish();
    };
    raf = requestAnimationFrame(tick);
    function finish() {
      cancelAnimationFrame(raf);
      if (audio.state !== 'closed') audio.close();
      btn.textContent = '▶ listen to the image'; btn.classList.remove('playing'); stop = null;
    }
    return finish;
  }

  btn.addEventListener('click', async () => {
    if (stop) { stop(); return; }
    btn.textContent = '… reading image';
    try { stop = await play(btn.dataset.src, 40); }
    catch (e) { btn.textContent = '▶ listen to the image'; console.error(e); }
  });
})();
