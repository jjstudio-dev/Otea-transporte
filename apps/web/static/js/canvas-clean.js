// Navegadores con protección contra huellas (Brave con Shields, Firefox con resistFingerprinting) alteran ±1 una parte
// de los píxeles que se leen de un canvas, incluso de uno vacío. Cesium dibuja cada etiqueta en un canvas y lo lee para
// medirla y calcular su contorno (SDF): con un alfa de 1 en el fondo, cada letra queda rodeada de un moteado negro.
// Se limpia solo la lectura (≤2 → 0, ≥253 → 255) y solo si el navegador la altera. El relieve lee de un OffscreenCanvas,
// que este contexto no toca.
const farbled = () => {
  try {
    const c = document.createElement("canvas");
    c.width = c.height = 32;
    return c.getContext("2d").getImageData(0, 0, 32, 32).data.some(Boolean);
  } catch { return false; }
};

if (farbled()) {
  const read = CanvasRenderingContext2D.prototype.getImageData;
  CanvasRenderingContext2D.prototype.getImageData = function getImageData(...args) {
    const img = read.apply(this, args), d = img.data;
    for (let i = 0; i < d.length; i++) d[i] = d[i] <= 2 ? 0 : d[i] >= 253 ? 255 : d[i];
    return img;
  };
}
