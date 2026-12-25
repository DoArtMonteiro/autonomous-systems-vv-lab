'use strict';

const drawTerrain = (() => {
  const plate = document.createElement('canvas');
  plate.width = 1000;
  plate.height = 620;
  const ink = plate.getContext('2d');
  const fade = ink.createLinearGradient(0, 0, 850, 620);
  fade.addColorStop(0, '#ac6846');
  fade.addColorStop(.6, '#834831');
  fade.addColorStop(1, '#573526');
  ink.fillStyle = fade;
  ink.fillRect(0, 0, plate.width, plate.height);

  function landform(x, y, width, height, count, colors, phase) {
    for (let ring = 0; ring < count; ring++) {
      const scale = 1 - ring / (count + 1);
      ink.beginPath();
      for (let point = 0; point <= 80; point++) {
        const angle = point / 80 * Math.PI * 2;
        const edge = 1 + .11 * Math.sin(angle * 3 + phase) + .12 * Math.cos(angle * 5 + phase + ring / 15);
        const px = x + Math.cos(angle) * width * scale * edge + ring * 2;
        const py = y + Math.sin(angle) * height * scale * edge - ring * 2;
        if (point === 0) ink.moveTo(px, py);
        else ink.lineTo(px, py);
      }
      ink.closePath();
      ink.fillStyle = colors[Math.floor(ring / 3) % colors.length];
      ink.strokeStyle = '#fff0cc29';
      ink.lineWidth = 1;
      ink.fill();
      ink.stroke();
    }
  }

  landform(90, 100, 370, 228, 15, ['#a86645', '#b57653', '#bd815b', '#a96e51', '#995c44'], 1);
  landform(829, 134, 291, 254, 13, ['#874a32', '#995b41', '#a3674d', '#ad765a', '#b18162'], 3);
  landform(80, 635, 275, 190, 10, ['#915738', '#9c6544', '#a67250', '#b8845b'], 2);
  landform(796, 510, 386, 183, 15, ['#aa7959', '#b98965', '#c59b75', '#d2ad85', '#ddbc96'], 2.3);

  for (let i = 0; i < 4600; i++) {
    const x = (i * 331 + i % 17 * 13) % 1000;
    const y = (i * 173 + i % 29 * 19) % 620;
    ink.fillStyle = i % 3 ? '#25191320' : '#f6dab644';
    ink.fillRect(x, y, i % 3 + 1, 1);
  }

  ink.strokeStyle = '#f3dfb92c';
  ink.lineWidth = 1;
  for (let x = 40; x < 1000; x += 115) {
    for (let y = 55; y < 620; y += 86) {
      ink.beginPath();
      ink.moveTo(x - 4, y);
      ink.lineTo(x + 4, y);
      ink.moveTo(x, y - 4);
      ink.lineTo(x, y + 4);
      ink.stroke();
    }
  }

  ink.beginPath();
  ink.moveTo(20, 516);
  ink.bezierCurveTo(270, 510, 234, 335, 436, 331);
  ink.bezierCurveTo(645, 320, 675, 384, 980, 258);
  ink.strokeStyle = '#4d3023';
  ink.lineWidth = 10;
  ink.stroke();
  ink.strokeStyle = '#e5b98b';
  ink.lineWidth = 2;
  ink.setLineDash([6, 8]);
  ink.stroke();
  ink.setLineDash([]);

  ink.fillStyle = '#f6debd';
  ink.font = '600 13px "Segoe UI", sans-serif';
  ink.fillText('CRISTA OESTE', 148, 174);
  ink.fillText('PASSAGEM DE NACRE', 414, 301);
  ink.fillStyle = '#4e382a';
  ink.fillText('SALINA', 754, 521);

  return (context, state, heading) => {
    const x = state.x * 10;
    const y = state.y * 6.2;
    context.clearRect(0, 0, 1000, 620);
    context.drawImage(plate, 0, 0);
    if (state.wind) {
      context.strokeStyle = '#fff3d4aa';
      context.lineWidth = 2;
      for (let i = 0; i < state.wind; i++) {
        const wx = 800 + i * 31;
        const wy = 107 + i * 13;
        context.beginPath();
        context.moveTo(wx, wy);
        context.quadraticCurveTo(wx + 18, wy + 10, wx + 26, wy + 40);
        context.lineTo(wx + 16, wy + 36);
        context.moveTo(wx + 26, wy + 40);
        context.lineTo(wx + 30, wy + 29);
        context.stroke();
      }
    }
    if (state.target) {
      const tx = state.target.x * 10;
      const ty = state.target.y * 6.2;
      if (state.mode === 'auto' && (tx !== x || ty !== y)) {
        context.beginPath();
        context.moveTo(x, y);
        context.lineTo(tx, ty);
        context.strokeStyle = '#fff3d4';
        context.lineWidth = 2;
        context.setLineDash([5, 6]);
        context.stroke();
        context.setLineDash([]);
      }
      context.beginPath();
      context.arc(tx, ty, 15, 0, Math.PI * 2);
      context.strokeStyle = '#fff3d4';
      context.lineWidth = 2;
      context.stroke();
    }
    context.save();
    context.translate(x, y);
    context.rotate(heading);
    context.fillStyle = '#33251e';
    for (const column of [-13, 5]) {
      context.fillRect(column, -12, 8, 24);
    }
    context.fillStyle = state.fault ? '#ffb37b' : '#eee4cd';
    context.fillRect(-14, -8, 28, 16);
    context.fillStyle = '#a34227';
    context.fillRect(-6, -6, 9, 12);
    context.fillStyle = '#38291f';
    context.fillRect(8, -5, 7, 10);
    context.restore();
  };
})();
