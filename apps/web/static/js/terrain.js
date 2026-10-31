// Relieve 3D sin key: TerrainProvider de Cesium que lee teselas de altura Terrarium (PNG, XYZ en
// Web Mercator) por el proxy del core (/v1/tiles/terrain.terrarium/...). Altura = R·256 + G + B/256 − 32768 m.
/* global Cesium */

const SIZE = 65;                // muestras por lado del heightmap (Cesium interpola entre ellas)
const MAX_LEVEL = 15;

/** Preferencias del 3D en este dispositivo (dependen de su tarjeta gráfica). */
export const MAP3D_DEFAULTS = { terrain: true, exaggeration: 1.5, quality: "balanced" };

export function makeTerrariumProvider(layerId) {
  const tilingScheme = new Cesium.WebMercatorTilingScheme();
  const ellipsoid = tilingScheme.ellipsoid;
  const levelZeroError = Cesium.TerrainProvider.getEstimatedLevelZeroGeometricErrorForAHeightmap(
    ellipsoid, SIZE, tilingScheme.getNumberOfXTilesAtLevel(0));
  const canvas = new OffscreenCanvas(256, 256);
  const g = canvas.getContext("2d", { willReadFrequently: true });

  async function heights(x, y, level) {
    const resp = await fetch(`/v1/tiles/${layerId}/${level}/${x}/${y}`);
    if (!resp.ok) throw new Error(`relieve ${resp.status}`);
    const bmp = await createImageBitmap(await resp.blob());
    g.clearRect(0, 0, 256, 256);
    g.drawImage(bmp, 0, 0, 256, 256);
    const px = g.getImageData(0, 0, 256, 256).data;
    const out = new Float32Array(SIZE * SIZE);
    for (let j = 0; j < SIZE; j++) {
      const py = Math.min(255, Math.round((j / (SIZE - 1)) * 255));
      for (let i = 0; i < SIZE; i++) {
        const k = (py * 256 + Math.min(255, Math.round((i / (SIZE - 1)) * 255))) * 4;
        out[j * SIZE + i] = Math.max(-500, px[k] * 256 + px[k + 1] + px[k + 2] / 256 - 32768);   // el mar, plano
      }
    }
    return out;
  }

  return {
    tilingScheme,
    errorEvent: new Cesium.Event(),
    credit: new Cesium.Credit("Relieve: Terrain Tiles (AWS Open Data)"),
    hasWaterMask: false,
    hasVertexNormals: false,
    availability: undefined,
    ready: true,
    readyPromise: Promise.resolve(true),
    getLevelMaximumGeometricError: (level) => levelZeroError / (1 << level),
    getTileDataAvailable: (x, y, level) => level <= MAX_LEVEL,
    loadTileDataAvailability: () => undefined,
    requestTileGeometry(x, y, level) {
      return heights(x, y, level).then((buffer) => new Cesium.HeightmapTerrainData({
        buffer, width: SIZE, height: SIZE, childTileMask: level < MAX_LEVEL ? 15 : 0,
      })).catch(() => new Cesium.HeightmapTerrainData({ buffer: new Float32Array(SIZE * SIZE), width: SIZE, height: SIZE }));
    },
  };
}
