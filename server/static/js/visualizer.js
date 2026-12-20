// Hardware-Accelerated Dynamic Liquid Ambient Glow Controller
class AuroraVisualizer {
  constructor() {
    this.root = document.documentElement;
  }

  setPlaying(_) {
    // Pure CSS hardware gradient handles presentation with 0% CPU
  }

  updateColorsFromImage(imgElement) {
    if (!imgElement || !imgElement.complete) return;
    try {
      const offCanvas = document.createElement('canvas');
      const offCtx = offCanvas.getContext('2d');
      offCanvas.width = 24;
      offCanvas.height = 24;
      offCtx.drawImage(imgElement, 0, 0, 24, 24);
      const imgData = offCtx.getImageData(0, 0, 24, 24).data;

      let rSum = 0, gSum = 0, bSum = 0, count = 0;
      let rMax = 0, gMax = 0, bMax = 0;

      for (let i = 0; i < imgData.length; i += 16) {
        const r = imgData[i];
        const g = imgData[i + 1];
        const b = imgData[i + 2];
        const brightness = (r * 299 + g * 587 + b * 114) / 1000;
        if (brightness > 35 && brightness < 225) {
          rSum += r; gSum += g; bSum += b;
          count++;
          if (r + g + b > rMax + gMax + bMax) {
            rMax = r; gMax = g; bMax = b;
          }
        }
      }

      if (count > 0) {
        const avgR = Math.round(rSum / count);
        const avgG = Math.round(gSum / count);
        const avgB = Math.round(bSum / count);

        const glow1 = `rgba(${rMax}, ${gMax}, ${bMax}, 0.35)`;
        const glow2 = `rgba(${avgR}, ${avgG}, ${avgB}, 0.28)`;
        const glow3 = `rgba(${Math.round(avgB * 0.8)}, ${Math.round(avgR * 0.9)}, ${Math.round(avgG * 1.1)}, 0.22)`;

        this.root.style.setProperty('--glow-1', glow1);
        this.root.style.setProperty('--glow-2', glow2);
        this.root.style.setProperty('--glow-3', glow3);
      }
    } catch (e) {
      // Fallback
    }
  }
}

window.visualizer = new AuroraVisualizer();
